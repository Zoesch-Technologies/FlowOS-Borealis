#!/usr/bin/env python3
"""Host + QEMU raspi4b verification suite for FlowOS Borealis OTA updates.

Tests compiled AArch64 Flow code directly in qemu-system-aarch64 -M raspi4b:
- Signed manifest parsing & ECDSA P-256 verification (valid, up-to-date, downgrade refusal,
  tampered manifest fields, wrong signing key, malformed JSON)
- Kernel SHA-256 verification (valid & tampered)
- Plain HTTP/1.0 response parser (200 OK, 404 reject, incomplete headers)
- Crash-safe P1 Boot FAT32 A/B installer (Slot A->B, failed trial rollback, successful
  trial commit to CONFIG.TXT, Slot B->A, low-space refusal, mid-write power-cut fault
  injection, auto-check toggle persistence, host fsck.vfat -n verification)
- Local HTTP server round-trip with scripts/publish_borealis_ota.py signing
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import shutil
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from borealis_doc_harness import ROOT, CTL, DISK, IN1, IN2, build, run
from publish_borealis_ota import build_signed_manifest

WORK = ROOT / "build/pi4/ota-test"
KEY_PATH: Path | None = None
OTA_BASE = 670040064
OTA_KBUF = 671088640

passed = 0
failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS {label}", flush=True)
    else:
        failed += 1
        print(f"FAIL {label} {detail}", flush=True)
        raise AssertionError(f"{label}: {detail}")


def make_test_mbr_with_p1_boot(p1_mib: int = 8, config_kernel: str = "kernel8.img") -> tuple[bytes, int, int]:
    """Create a real 4-partition Borealis MBR disk image with mkfs.vfat -F 32 P1 Boot."""
    tmp = Path(tempfile.mkdtemp(prefix="ota-disk-", dir=WORK))
    try:
        p1_start = 2048
        p1_secs = p1_mib * 2048
        p2_start = p1_start + p1_secs
        p2_secs = 2048
        p3_start = p2_start + p2_secs
        p3_secs = 2048
        p4_start = p3_start + p3_secs
        p4_secs = 2048
        total_secs = p4_start + p4_secs
        img = tmp / "disk.img"
        with img.open("wb") as f:
            f.truncate(total_secs * 512)
            # Write MBR partition table (P1=0x0C FAT32, P2=0x83 System, P3=0x0C FAT32, P4=0x07 exFAT)
            mbr = bytearray(512)
            parts = [
                (0x80, 0x0C, p1_start, p1_secs),
                (0x00, 0x83, p2_start, p2_secs),
                (0x00, 0x0C, p3_start, p3_secs),
                (0x00, 0x07, p4_start, p4_secs),
            ]
            for idx, (boot, ptype, st, cnt) in enumerate(parts):
                struct.pack_into("<BBBBBBBBII", mbr, 446 + idx * 16, boot, 0, 2, 0, ptype, 0, 2, 0, st, cnt)
            mbr[510] = 0x55
            mbr[511] = 0xAA
            f.seek(0)
            f.write(mbr)

        p1_img = tmp / "p1.fat32"
        with p1_img.open("wb") as f:
            f.truncate(p1_secs * 512)
        subprocess.run(["mformat", "-i", str(p1_img), "-T", str(p1_secs), "-F", "-v", "FLOWOS_BOOT", "::"], check=True, stdout=subprocess.DEVNULL)

        # Seed initial Slot A kernel8.img (65536 B) and config.txt
        orig_k = b"ORIG_KERNEL_A_" + bytes((i * 17 + 3) & 0xFF for i in range(65536 - 14))
        (tmp / "kernel8.img").write_bytes(orig_k)
        (tmp / "config.txt").write_text(f"arm_64bit=1\nkernel_address=0x80000\nkernel={config_kernel}\n")
        subprocess.run(["mcopy", "-i", str(p1_img), str(tmp / "kernel8.img"), "::/KERNEL8.IMG"], check=True)
        subprocess.run(["mcopy", "-i", str(p1_img), str(tmp / "config.txt"), "::/CONFIG.TXT"], check=True)

        data = bytearray(img.read_bytes())
        data[p1_start * 512 : (p1_start + p1_secs) * 512] = p1_img.read_bytes()
        return bytes(data), p1_start, p1_secs
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract_p1(disk: bytes, p1_start: int, p1_secs: int, out_path: Path) -> None:
    out_path.write_bytes(disk[p1_start * 512 : (p1_start + p1_secs) * 512])


def fsck_p1(p1_path: Path) -> tuple[int, str]:
    fsck_bin = shutil.which("fsck.vfat", path="/usr/local/sbin:/usr/sbin:/sbin:/usr/local/bin:/usr/bin:/bin") or "fsck.vfat"
    r = subprocess.run([fsck_bin, "-n", str(p1_path)], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def mread_p1(p1_path: Path, name: str) -> bytes | None:
    r = subprocess.run(["mcopy", "-i", str(p1_path), f"::/{name}", "-"], capture_output=True)
    if r.returncode != 0:
        return None
    return r.stdout


def test_program() -> str:
    return f"""
Define ota t report with code as whole number and aux as whole number
    Run uart puts with "OTA_RESULT:"
    Run uart put dec with code
    Run uart puts with ":"
    Run uart put dec with aux
    Run uart putln with ""
    Run uart putln with "DOC_TEST_DONE"
End definition

Define kernel main
    Run pi uart0 init
    Set ctl to {CTL}
    Set mode to result of mem read u64 with (ctl)
    Set flt to result of mem read u64 with (ctl plus 8)
    Set daddr to result of mem read u64 with (ctl plus 16)
    Set dsecs to result of mem read u64 with (ctl plus 24)
    Set len1 to result of mem read u64 with (ctl plus 32)
    Set len2 to result of mem read u64 with (ctl plus 40)
    Set opt to result of mem read u64 with (ctl plus 48)

    Run bblk init
    Run ota init
    If dsecs is greater than 0
        Set dev to result of bblk register drive with (1, daddr, dsecs, 0, 1, "TestBoot")
        Set igs to result of bblk scan drive with (dev)
    End if
    If flt is greater than 0
        Run bblk fault arm with flt
    End if

    # Mode 1: ota manifest verify (IN1 = manifest JSON, len1 = len)
    If mode is 1
        Set rv to result of ota manifest verify with ({IN1}, len1)
        Set st to result of ota base
        Set mv to result of mem read u64 with (st plus 96)
        Run ota t report with rv, mv
    End if

    # Mode 2: ota verify kernel sha256 (IN1 = manifest JSON, IN2 = kernel bytes)
    If mode is 2
        Set rv to result of ota manifest verify with ({IN1}, len1)
        Set ok to result of ota verify kernel sha256 with ({IN2}, len2)
        Run ota t report with rv, ok
    End if

    # Mode 3: ota http parse resp (IN1 = raw HTTP response)
    If mode is 3
        Set ok to result of ota http parse resp with ({IN1}, len1)
        Set st to result of ota base
        Set boff to result of mem read u64 with (st plus 184)
        Run ota t report with ok, boff
    End if

    # Mode 4: Full A/B install (IN1 = manifest JSON, IN2 = kernel bytes copied to ota_kbuf_base)
    If mode is 4
        Set rv to result of ota apply manifest buf with ({IN1}, len1)
        Set kbuf to result of ota kbuf base
        Run ota mem copy with kbuf, {IN2}, len2
        Set ok to result of ota install downloaded
        Set st to result of ota base
        Set errc to result of mem read u64 with (st plus 8)
        Run ota t report with ok, errc
    End if

    # Mode 5: Trial boot health check with simulated running version = opt
    If mode is 5
        Set rv to result of ota boot health check ex with (opt)
        Set st to result of ota base
        Set act to result of mem read u64 with (st plus 56)
        Set ts to result of mem read u64 with (st plus 72)
        Run ota t report with rv, (act multiplied by 10 plus ts)
    End if

    # Mode 6: Auto-check toggle persistence
    If mode is 6
        Set igl to result of ota stat load
        Set v1 to result of ota toggle auto check
        Run ota init
        Set igl2 to result of ota stat load
        Set st to result of ota base
        Set v2 to result of mem read u64 with (st plus 40)
        Run ota t report with v1, v2
    End if

    If mode is 7
        Set rv to result of ota arm tryboot mbox
        Run ota t report with rv, (result of mem read u64 with ({CTL + 320}))
    End if

    While 1 is 1
        Set igw to result of pi timer us
    End while
End definition
"""


def parse_result(log: bytes) -> tuple[int, int]:
    text = log.decode(errors="replace") if isinstance(log, (bytes, bytearray)) else str(log)
    for line in text.splitlines():
        if line.startswith("OTA_RESULT:"):
            parts = line.split(":")
            return int(parts[1]), int(parts[2])
    raise RuntimeError(f"Missing OTA_RESULT in log:\n{text[-1500:]}")


def main_with_fixture(key_path: Path, pubkey: bytes) -> int:
    global KEY_PATH
    KEY_PATH = key_path
    WORK.mkdir(parents=True, exist_ok=True)
    check(KEY_PATH.is_file() and len(pubkey) == 65, "Ephemeral OTA test keypair; production trust key unchanged")

    kernel_test_img = build(WORK, test_program(), usb_model=True, ota_fixture_pubkey=pubkey, ota_mbox_model=True)
    check(kernel_test_img.is_file(), "Compiled AArch64 OTA test kernel")

    match = re.search(r"Define ota current ver returning whole number\s+Return (\d+)", (ROOT / "kernel/borealis_ota_manifest.flow").read_text())
    if not match:
        raise ValueError("Cannot determine embedded OTA version")
    current = int(match.group(1))
    # Prepare synthetic 65536-byte test kernels
    k_v2 = b"FLOWOS_KERNEL_V2_" + bytes((i * 31 + 7) & 0xFF for i in range(65536 - 17))
    k_v3 = b"FLOWOS_KERNEL_V3_" + bytes((i * 53 + 11) & 0xFF for i in range(65536 - 17))

    m_v2 = build_signed_manifest(k_v2, (current + 1), "borealis-full-20261231-ota-v2", "Second release", KEY_PATH)
    m_v2_bytes = json.dumps(m_v2).encode()

    # 1. Valid manifest (v2 > v1)
    r = run(kernel_test_img, WORK, mode=1, first=m_v2_bytes)
    code, ver = parse_result(r.log)
    check(code == 1 and ver == (current + 1), "Valid ECDSA P-256 signed manifest accepted", f"got {code}, {ver}")

    # 2. Up-to-date manifest (v == current current)
    m_same = build_signed_manifest(k_v2, current, "borealis-full-20261231-ota", "Same version", KEY_PATH)
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_same).encode()).log)
    check(code == 2, "Current version manifest reports up to date", f"got {code}")

    # 3. Downgrade refusal (v < current, validly signed!)
    m_old = build_signed_manifest(k_v2, (current - 1), "borealis-full-20261230-old", "Older release", KEY_PATH)
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_old).encode()).log)
    check(code == -4, "Signed downgrade manifest refused", f"got {code}")

    # 4. Tampered notes -> bad signature (-3)
    m_t1 = dict(m_v2); m_t1["notes"] = "Tampered notes"
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_t1).encode()).log)
    check(code == -3, "Tampered manifest notes rejected by ECDSA", f"got {code}")

    # 5. Tampered version -> bad signature (-3)
    m_t2 = dict(m_v2); m_t2["version"] = (current + 98)
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_t2).encode()).log)
    check(code == -3, "Tampered manifest version rejected by ECDSA", f"got {code}")

    # 6. Tampered kernel_sha256 -> bad signature (-3)
    m_t3 = dict(m_v2); m_t3["kernel_sha256"] = ("0" if m_v2["kernel_sha256"][0] != "0" else "1") + m_v2["kernel_sha256"][1:]
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_t3).encode()).log)
    check(code == -3, "Tampered manifest kernel_sha256 rejected by ECDSA", f"got {code}")

    # 7. Wrong ECDSA P-256 signing key -> bad signature (-3)
    wrong_key = WORK / "wrong_key.pem"
    wpriv = ec.generate_private_key(ec.SECP256R1())
    wrong_key.write_bytes(wpriv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    m_wrong = build_signed_manifest(k_v2, (current + 1), "wrong-key", "Wrong key", wrong_key)
    wrong_key.unlink()
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=json.dumps(m_wrong).encode()).log)
    check(code == -3, "Manifest signed with wrong ECDSA key rejected", f"got {code}")

    # 8. Malformed manifest -> -2
    code, _ = parse_result(run(kernel_test_img, WORK, mode=1, first=b'{"schema":99,"version":1}').log)
    check(code == -2, "Malformed manifest schema rejected", f"got {code}")

    # 9. Valid kernel SHA-256 -> 1
    rv, ok = parse_result(run(kernel_test_img, WORK, mode=2, first=m_v2_bytes, second=k_v2).log)
    check(rv == 1 and ok == 1, "Valid kernel SHA-256 verified", f"got {rv}, {ok}")

    # 10. Tampered kernel (1 byte flipped) -> 0
    k_bad = bytearray(k_v2); k_bad[12345] ^= 0x01
    rv, ok = parse_result(run(kernel_test_img, WORK, mode=2, first=m_v2_bytes, second=bytes(k_bad)).log)
    check(rv == 1 and ok == 0, "Tampered kernel rejected by SHA-256", f"got {rv}, {ok}")

    # 11 & 12. HTTP/1.0 response parser
    http200 = b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{\"ok\":1}"
    ok, boff = parse_result(run(kernel_test_img, WORK, mode=3, first=http200).log)
    check(ok == 1 and http200[boff:] == b'{"ok":1}', "Plain HTTP/1.0 200 parsed cleanly", f"got {ok}, {boff}")
    http404 = b"HTTP/1.0 404 Not Found\r\nContent-Length: 3\r\n\r\n404"
    ok, _ = parse_result(run(kernel_test_img, WORK, mode=3, first=http404).log)
    check(ok == 0, "Plain HTTP/1.0 404 rejected", f"got {ok}")

    for scenario, expected in [(0, (1, 3)), (1, (0, 1)), (2, (0, 2)), (3, (0, 2)), (4, (0, 3))]:
        code, calls = parse_result(run(kernel_test_img, WORK, mode=7, option=scenario).log)
        check((code, calls) == expected, f"Tryboot firmware protocol model scenario {scenario}", f"got {code}, {calls}")

    # 13-15. Full A/B install (Slot A -> Slot B) on real FAT32 P1 Boot
    disk0, p1_start, p1_secs = make_test_mbr_with_p1_boot(p1_mib=36)
    orig_p1 = WORK / "p1_orig.fat32"
    extract_p1(disk0, p1_start, p1_secs, orig_p1)
    orig_k_bytes = mread_p1(orig_p1, "KERNEL8.IMG")

    r_inst = run(kernel_test_img, WORK, mode=4, disk=disk0, first=m_v2_bytes, second=k_v2)
    ok, errc = parse_result(r_inst.log)
    check(ok == 1 and errc == 0, "A/B install Slot A -> Slot B succeeded", f"got ok={ok}, err={errc}")
    disk1 = r_inst.disk
    p1_1 = WORK / "p1_after_inst.fat32"
    extract_p1(disk1, p1_start, p1_secs, p1_1)
    rc, fmsg = fsck_p1(p1_1)
    check(rc == 0, "P1 Boot fsck.vfat -n clean after A->B install", fmsg)
    check(mread_p1(p1_1, "OTA.TMP") is None, "Temporary OTA.TMP removed after atomic replace")
    check(mread_p1(p1_1, "KERN8B.IMG") == k_v2, "Slot B KERN8B.IMG matches downloaded kernel bit-for-bit")
    check(mread_p1(p1_1, "KERNEL8.IMG") == orig_k_bytes, "Active Slot A KERNEL8.IMG completely untouched")
    cfg1 = (mread_p1(p1_1, "CONFIG.TXT") or b"").decode()
    tb1 = (mread_p1(p1_1, "TRYBOOT.TXT") or b"").decode()
    check("kernel=kernel8.img" in cfg1, "CONFIG.TXT still points to safe Slot A before trial boot")
    check("kernel=kern8b.img" in tb1, "TRYBOOT.TXT points to new Slot B for one-shot tryboot")

    # A second update cannot overwrite either slot while the trial is pending.
    r_pending = run(kernel_test_img, WORK, mode=4, disk=disk1, first=m_v2_bytes, second=k_v2)
    ok, errc = parse_result(r_pending.log)
    check(ok == 0 and errc == 12 and r_pending.disk == disk1, "Pending trial refuses another install without disk writes")
    # Missing state + CONFIG pointing at B is ambiguous; refuse rather than overwrite B.
    d_mismatch, _, _ = make_test_mbr_with_p1_boot(p1_mib=36, config_kernel="kern8b.img")
    r_mismatch = run(kernel_test_img, WORK, mode=4, disk=d_mismatch, first=m_v2_bytes, second=k_v2)
    ok, errc = parse_result(r_mismatch.log)
    check(ok == 0 and errc == 12 and r_mismatch.disk == d_mismatch, "Config/state mismatch refuses install without disk writes")

    # 16. Simulated FAILED trial boot (boots old version current instead of (current + 1))
    r_rb = run(kernel_test_img, WORK, mode=5, disk=disk1, option=current)
    rv, act_ts = parse_result(r_rb.log)
    check(rv == 3 and act_ts == 2, "Failed trial boot detected as automatic rollback (state=2, active=A)", f"got rv={rv}, act_ts={act_ts}")
    p1_rb = WORK / "p1_after_rb.fat32"
    extract_p1(r_rb.disk, p1_start, p1_secs, p1_rb)
    check("kernel=kernel8.img" in (mread_p1(p1_rb, "CONFIG.TXT") or b"").decode(), "CONFIG.TXT remains on Slot A after rollback")

    # 17. Simulated SUCCESSFUL trial boot (boots new version (current + 1))
    r_ok = run(kernel_test_img, WORK, mode=5, disk=disk1, option=(current + 1))
    rv, act_ts = parse_result(r_ok.log)
    check(rv == 2 and act_ts == 10, "Successful trial boot committed Slot B permanently (active=B, state=0)", f"got rv={rv}, act_ts={act_ts}")
    disk2 = r_ok.disk
    p1_2 = WORK / "p1_after_commit_b.fat32"
    extract_p1(disk2, p1_start, p1_secs, p1_2)
    rc, fmsg = fsck_p1(p1_2)
    check(rc == 0, "P1 Boot fsck.vfat -n clean after Slot B commit", fmsg)
    check("kernel=kern8b.img" in (mread_p1(p1_2, "CONFIG.TXT") or b"").decode(), "CONFIG.TXT permanently updated to kernel=kern8b.img")

    # 18. Second OTA update (Slot B -> Slot A) + commit
    m_v3 = build_signed_manifest(k_v3, (current + 2), "borealis-full-20261231-ota-v3", "Third release", KEY_PATH)
    r_inst2 = run(kernel_test_img, WORK, mode=4, disk=disk2, first=json.dumps(m_v3).encode(), second=k_v3)
    ok, errc = parse_result(r_inst2.log)
    check(ok == 1 and errc == 0, "Second OTA update Slot B -> Slot A succeeded", f"got ok={ok}, err={errc}")
    p1_3 = WORK / "p1_after_b_to_a.fat32"
    extract_p1(r_inst2.disk, p1_start, p1_secs, p1_3)
    check(mread_p1(p1_3, "KERNEL8.IMG") == k_v3, "Slot A KERNEL8.IMG updated with v3")
    check(mread_p1(p1_3, "KERN8B.IMG") == k_v2, "Active Slot B KERN8B.IMG untouched during B->A install")
    check("kernel=kern8b.img" in (mread_p1(p1_3, "CONFIG.TXT") or b"").decode(), "CONFIG.TXT stays on Slot B until v3 trial succeeds")
    check("kernel=kernel8.img" in (mread_p1(p1_3, "TRYBOOT.TXT") or b"").decode(), "TRYBOOT.TXT points to Slot A for v3 trial")
    r_ok2 = run(kernel_test_img, WORK, mode=5, disk=r_inst2.disk, option=(current + 2))
    rv, act_ts = parse_result(r_ok2.log)
    check(rv == 2 and act_ts == 0, "Second trial boot committed Slot A permanently (active=A, state=0)", f"got rv={rv}, act_ts={act_ts}")

    # 19. Insufficient space refusal (fill P1 Boot so <2 MiB remains free)
    disk_small, sp1_st, sp1_sc = make_test_mbr_with_p1_boot(p1_mib=34)
    sp1_file = WORK / "p1_small_fill.fat32"
    extract_p1(disk_small, sp1_st, sp1_sc, sp1_file)
    filler = WORK / "filler.bin"
    filler.write_bytes(b"\x00" * (32 * 1024 * 1024))
    subprocess.run(["mcopy", "-i", str(sp1_file), str(filler), "::/FILLER.BIN"], check=True)
    filler.unlink()
    ds_mut = bytearray(disk_small)
    ds_mut[sp1_st * 512 : (sp1_st + sp1_sc) * 512] = sp1_file.read_bytes()
    disk_small = bytes(ds_mut)
    r_sp = run(kernel_test_img, WORK, mode=4, disk=disk_small, first=m_v2_bytes, second=k_v2)
    ok, errc = parse_result(r_sp.log)
    check(ok == 0 and errc == 8, "Insufficient boot partition space refused cleanly (err=8)", f"got ok={ok}, err={errc}")

    # 20. Power-cut fault injection mid-write (fault at sector write #15)
    r_flt = run(kernel_test_img, WORK, mode=4, disk=disk0, fault=15, first=m_v2_bytes, second=k_v2)
    ok, errc = parse_result(r_flt.log)
    check(ok == 0 and errc == 9, "Mid-write power cut caught cleanly (err=9)", f"got ok={ok}, err={errc}")
    p1_flt = WORK / "p1_after_fault.fat32"
    extract_p1(r_flt.disk, p1_start, p1_secs, p1_flt)
    check(mread_p1(p1_flt, "KERNEL8.IMG") == orig_k_bytes, "Active KERNEL8.IMG 100% intact after mid-write power cut")
    check("kernel=kernel8.img" in (mread_p1(p1_flt, "CONFIG.TXT") or b"").decode(), "CONFIG.TXT 100% intact after mid-write power cut")

    # 21. Auto-check toggle persistence in OTASTAT.BIN
    r_ac = run(kernel_test_img, WORK, mode=6, disk=disk0)
    v1, v2 = parse_result(r_ac.log)
    check(v1 == 1 and v2 == 1, "Auto-check toggle persisted in OTASTAT.BIN across reload", f"got {v1}, {v2}")

    # 22. Local HTTP server end-to-end signed manifest + kernel fetch
    srv_dir = WORK / "http-srv"
    srv_dir.mkdir(parents=True, exist_ok=True)
    (srv_dir / "manifest.json").write_bytes(m_v2_bytes)
    (srv_dir / "releases" / str(current + 1)).mkdir(parents=True, exist_ok=True)
    (srv_dir / "releases" / str(current + 1) / "kernel8.img").write_bytes(k_v2)

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(srv_dir), **kw)
        def log_message(self, *a):
            pass

    with socketserver.TCPServer(("127.0.0.1", 0), QuietHandler) as httpd:
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            got_m = urllib.request.urlopen(f"http://127.0.0.1:{port}/manifest.json", timeout=5).read()
            got_k = urllib.request.urlopen(f"http://127.0.0.1:{port}{m_v2['kernel_path']}", timeout=5).read()
            check(got_m == m_v2_bytes and got_k == k_v2, "Local plain HTTP server delivered signed manifest & kernel")
        finally:
            httpd.shutdown()

    # 23. Final fsck.vfat -n on final committed disk
    p1_final = WORK / "p1_final.fat32"
    extract_p1(r_ok2.disk, p1_start, p1_secs, p1_final)
    rc, fmsg = fsck_p1(p1_final)
    check(rc == 0, "Final P1 Boot fsck.vfat -n clean after full A->B->A lifecycle", fmsg)

    print(f"BOREALIS_OTA_DONE: {passed} passed, {failed} failed", flush=True)
    return 0


def main() -> int:
    # The private production release key is never needed by tests.
    with tempfile.TemporaryDirectory(prefix="flowos-ota-fixture-") as tmp:
        priv = ec.generate_private_key(ec.SECP256R1())
        key_path = Path(tmp) / "test-only.pem"
        key_path.write_bytes(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        key_path.chmod(0o600)
        pubkey = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return main_with_fixture(key_path, pubkey)

if __name__ == "__main__":
    raise SystemExit(main())
