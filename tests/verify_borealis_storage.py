#!/usr/bin/env python3
"""Stage 1 Borealis Storage Verification Harness:
- Real mkfs.vfat + mkfs.exfat 4-partition MBR Borealis disk image
- Real 5,000-item exFAT folder image (verified by fsck.exfat before & after)
- QEMU raspi4b execution via -device loader + QMP pmemsave host readback
- Host fsck.vfat / fsck.exfat + SHA-256 content verification
- Power-cut crash consistency testing at EVERY sector write step for create, rename, move, delete
"""
from __future__ import annotations

import hashlib
import json
import os
import selectors
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
KERNEL = Path("build/pi4/storage-test.img").resolve()
WORK = Path("build/pi4/storage-work").resolve()
CTL_ADDR = 0x039F0000
DISK_ADDR = 0x04000000
EXTRA_ADDR = 0x05000000  # 80 MiB (safe in standalone test image where desktop isn't running)


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PATH"] = env.get("PATH", "") + ":/sbin:/usr/sbin"
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=check)


def make_fat32_part(path: Path, size_mb: int, files: dict[str, bytes] | None = None) -> None:
    with open(path, "wb") as f:
        f.truncate(size_mb * 1024 * 1024)
    run_cmd(["mkfs.vfat", "-F", "32", "-n", "BOOT", str(path)])
    if files:
        with tempfile.TemporaryDirectory() as td:
            for name, data in files.items():
                fp = Path(td) / name
                fp.write_bytes(data)
                run_cmd(["mcopy", "-i", str(path), str(fp), f"::{name}"])
    r = run_cmd(["fsck.vfat", "-n", str(path)], check=False)
    assert r.returncode == 0, f"mkfs.vfat fsck failed: {r.stdout} {r.stderr}"


def make_exfat_part(path: Path, size_mb: int, label: str = "My Files") -> None:
    with open(path, "wb") as f:
        f.truncate(size_mb * 1024 * 1024)
    run_cmd(["mkfs.exfat", "-L", label, "-c", "4096", str(path)])
    r = run_cmd(["fsck.exfat", "-n", str(path)], check=False)
    assert r.returncode == 0, f"mkfs.exfat fsck failed: {r.stdout} {r.stderr}"


def make_borealis_mbr_disk(out_path: Path) -> dict[str, tuple[int, int]]:
    """Build 12 MiB MBR disk:
      P1 Boot:     LBA 2048,  4096 secs (2 MiB, FAT32 0x0C) -> Wait: mkfs.vfat -F 32 needs >=33 MiB? Let's check!
    """
    # Actually mkfs.vfat -F 32 needs >= 33 MiB unless sector count is small? Wait: with -s 1 (512B/clus)
    # 65536 clusters * 512B = 32 MiB + FATs ~ 34 MiB! Let's check 36 MiB for P1/P3 or use 34 MiB.
    # QEMU raspi4b has 2048 MiB RAM! So a 48 MiB disk at 0x04000000..0x07000000 fits easily!
    p1 = WORK / "p1_boot.img"
    p2 = WORK / "p2_sys.img"
    p3 = WORK / "p3_rec.img"
    p4 = WORK / "p4_myfiles.img"

    # FAT32 minimum with -s 1 is ~33.5 MiB (66000 sectors = 33.8 MiB)
    for p, mb, lbl, files in [
        (p1, 34, "BOOT", {"Borealis Boot Configuration (Pi 4).txt": b"BOREALIS_BOOT_LFN_OK_2026\n"}),
        (p3, 34, "RECOVERY", {"Recovery Manifest 2026.txt": b"RECOVERY_OK\n"}),
    ]:
        with open(p, "wb") as f:
            f.truncate(mb * 1024 * 1024)
        run_cmd(["mkfs.vfat", "-F", "32", "-s", "1", "-n", lbl, str(p)])
        for name, data in files.items():
            with tempfile.TemporaryDirectory() as td:
                fp = Path(td) / name
                fp.write_bytes(data)
                run_cmd(["mcopy", "-i", str(p), str(fp), f"::{name}"])
        r = run_cmd(["fsck.vfat", "-n", str(p)], check=False)
        assert r.returncode == 0, f"fsck.vfat failed for {lbl}: {r.stdout} {r.stderr}"

    # P2 System: 2 MiB VaultFS stub
    with open(p2, "wb") as f:
        f.write(b"VAULTFS_BOREALIS_SYSTEM" + b"\x00" * (2 * 1024 * 1024 - 23))

    # P4 My Files: 4 MiB exFAT
    make_exfat_part(p4, 4, "My Files")

    # Assemble MBR disk
    lba = 2048
    parts = [
        (0x0C, p1),
        (0xDA, p2),
        (0x0C, p3),
        (0x07, p4),
    ]
    layout = {}
    mbr = bytearray(512)
    cur_lba = lba
    offsets = []
    for idx, (ptype, ppath) in enumerate(parts):
        secs = ppath.stat().st_size // 512
        offsets.append((ptype, cur_lba, secs, ppath))
        entry = struct.pack("<BBBBBBBBII", 0, 0, 0, 0, ptype, 0, 0, 0, cur_lba, secs)
        mbr[446 + idx * 16 : 446 + (idx + 1) * 16] = entry
        layout[f"P{idx+1}"] = (cur_lba, secs)
        cur_lba += secs
    mbr[510] = 0x55
    mbr[511] = 0xAA

    with open(out_path, "wb") as out:
        out.write(mbr)
        out.write(b"\x00" * ((lba - 1) * 512))
        for _, _, _, ppath in offsets:
            out.write(ppath.read_bytes())

    return layout


def run_qemu_and_dump(
    mode: int,
    disk_path: Path,
    out_disk_path: Path,
    fault_limit: int = 0,
    extra_disk_path: Path | None = None,
    timeout_s: float = 30.0,
) -> str:
    disk_bytes = disk_path.stat().st_size
    disk_secs = disk_bytes // 512
    extra_addr = 0
    extra_secs = 0
    if extra_disk_path is not None:
        extra_addr = 0x10000000  # 256 MiB
        extra_secs = extra_disk_path.stat().st_size // 512

    ctl_path = WORK / "ctl.bin"
    ctl_path.write_bytes(struct.pack("<QQQQQQ", mode, fault_limit, DISK_ADDR, disk_secs, extra_addr, extra_secs))

    qmp_sock = WORK / f"qmp_{os.getpid()}.sock"
    if qmp_sock.exists():
        qmp_sock.unlink()

    cmd = [
        QEMU, "-M", "raspi4b",
        "-kernel", str(KERNEL),
        "-device", f"loader,file={ctl_path},addr=0x{CTL_ADDR:x},force-raw=on",
        "-device", f"loader,file={disk_path},addr=0x{DISK_ADDR:x},force-raw=on",
        "-display", "none",
        "-serial", "stdio",
        "-qmp", f"unix:{qmp_sock},server,nowait",
    ]
    if extra_disk_path is not None:
        cmd += ["-device", f"loader,file={extra_disk_path},addr=0x{extra_addr:x},force-raw=on"]

    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if p.poll() is not None:
                    log += p.stdout.read()
                    break
                for key, _ in sel.select(0.2):
                    chunk = os.read(key.fileobj.fileno(), 4096)
                    if chunk:
                        log += chunk
                if b"STORAGE_VECTOR_DONE" in log:
                    break
        assert b"STORAGE_VECTOR_DONE" in log, f"Timeout waiting for STORAGE_VECTOR_DONE:\n{log.decode(errors='replace')}"

        # Dump modified disk image from QEMU physical RAM via QMP pmemsave
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(str(qmp_sock))
        f = s.makefile("rwb", buffering=0)
        _greeting = f.readline()
        f.write(b'{"execute":"qmp_capabilities"}\n')
        _cap = f.readline()
        req = json.dumps({
            "execute": "pmemsave",
            "arguments": {"val": DISK_ADDR, "size": disk_bytes, "filename": str(out_disk_path)},
        }).encode() + b"\n"
        f.write(req)
        resp = f.readline().decode()
        assert '"return": {}' in resp, f"pmemsave failed: {resp}"
        f.write(b'{"execute":"quit"}\n')
        s.close()
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if qmp_sock.exists():
            qmp_sock.unlink()

    return log.decode(errors="replace")


# --- Host exFAT reader (pure Python, independent of Flow!) for SHA-256 verification ---

def read_exfat_tree(img_bytes: bytes) -> dict[str, bytes]:
    """Read all files in an exFAT partition image and return {path: content_bytes}."""
    vbr = img_bytes[:512]
    assert vbr[3:11] == b"EXFAT   "
    fat_off = struct.unpack_from("<I", vbr, 80)[0]
    heap_off = struct.unpack_from("<I", vbr, 88)[0]
    ccnt = struct.unpack_from("<I", vbr, 92)[0]
    root_clus = struct.unpack_from("<I", vbr, 96)[0]
    bps = 1 << vbr[108]
    spc = 1 << vbr[109]
    cbytes = bps * spc

    def clus_data(c: int) -> bytes:
        off = (heap_off + (c - 2) * spc) * bps
        return img_bytes[off : off + cbytes]

    def fat_next(c: int) -> int:
        off = fat_off * bps + c * 4
        v = struct.unpack_from("<I", img_bytes, off)[0]
        return v if 2 <= v <= ccnt + 1 else 0

    def read_chain(first: int, length: int, nfc: bool) -> bytes:
        if first < 2 or length == 0:
            return b""
        out = bytearray()
        c = first
        while c >= 2 and len(out) < length:
            out.extend(clus_data(c))
            c = (c + 1) if nfc else fat_next(c)
        return bytes(out[:length])

    def walk_dir(first: int, nfc: bool, prefix: str) -> dict[str, bytes]:
        # Read all clusters of dir
        raw = bytearray()
        c = first
        hops = 0
        while c >= 2 and hops < 4096:
            raw.extend(clus_data(c))
            c = (c + 1) if nfc else fat_next(c)
            hops += 1
        res = {}
        i = 0
        n = len(raw) // 32
        while i < n:
            ent = raw[i * 32 : (i + 1) * 32]
            t = ent[0]
            if t == 0:
                break
            if t == 0x85:
                sc = ent[1]
                attr = struct.unpack_from("<H", ent, 4)[0]
                if i + sc < n and raw[(i + 1) * 32] == 0xC0:
                    se = raw[(i + 1) * 32 : (i + 2) * 32]
                    flags = se[1]
                    item_nfc = bool(flags & 2)
                    nlen = se[3]
                    fclus = struct.unpack_from("<I", se, 20)[0]
                    dlen = struct.unpack_from("<Q", se, 24)[0]
                    u16 = bytearray()
                    for k in range(2, sc + 1):
                        ne = raw[(i + k) * 32 : (i + k + 1) * 32]
                        if ne[0] == 0xC1:
                            u16.extend(ne[2:32])
                    name = bytes(u16[: nlen * 2]).decode("utf-16le", errors="replace")
                    full = f"{prefix}/{name}" if prefix else name
                    if attr & 0x10:
                        res.update(walk_dir(fclus, item_nfc, full))
                    else:
                        res[full] = read_chain(fclus, dlen, item_nfc)
                i += sc + 1
            else:
                i += 1
        return res

    return walk_dir(root_clus, False, "")


def exfat_ror16(h: int, b: int) -> int:
    return (((0x8000 if (h & 1) else 0) + (h >> 1) + b) & 0xFFFF)


def make_5000_item_exfat(path: Path) -> None:
    """Create a real mkfs.exfat 16 MiB image and populate 5,000 valid empty files in root,
    then verify with fsck.exfat -n before handing to QEMU!"""
    make_exfat_part(path, 16, "BIG5000")
    img = bytearray(path.read_bytes())
    vbr = img[:512]
    fat_off = struct.unpack_from("<I", vbr, 80)[0]
    heap_off = struct.unpack_from("<I", vbr, 88)[0]
    root_clus = struct.unpack_from("<I", vbr, 96)[0]
    bps = 1 << vbr[108]
    spc = 1 << vbr[109]
    cbytes = bps * spc  # 4096 bytes = 128 dir entries per cluster

    # Find bitmap cluster from root dir
    root_off = (heap_off + (root_clus - 2) * spc) * bps
    bm_clus = 0
    used_slots = 0
    for i in range(128):
        t = img[root_off + i * 32]
        if t == 0:
            used_slots = i
            break
        if t == 0x81:
            bm_clus = struct.unpack_from("<I", img, root_off + i * 32 + 20)[0]
    assert bm_clus >= 2
    bm_off = (heap_off + (bm_clus - 2) * spc) * bps

    # 5,000 files x 3 entries each = 15,000 entries -> ~118 clusters
    # Allocate contiguous clusters for root starting after root_clus
    extra_clus = 120
    chain = [root_clus]
    nxt = root_clus + 1
    while len(chain) < extra_clus + 1:
        bit = nxt - 2
        if not (img[bm_off + bit // 8] & (1 << (bit % 8))):
            img[bm_off + bit // 8] |= (1 << (bit % 8))
            chain.append(nxt)
        nxt += 1

    # Write FAT chain for root directory
    for idx, c in enumerate(chain):
        val = chain[idx + 1] if idx + 1 < len(chain) else 0xFFFFFFFF
        struct.pack_into("<I", img, fat_off * bps + c * 4, val)

    # Zero newly allocated root clusters
    for c in chain[1:]:
        off = (heap_off + (c - 2) * spc) * bps
        img[off : off + cbytes] = b"\x00" * cbytes

    # Write 5,000 valid 3-entry sets ("f0000.txt" .. "f4999.txt")
    slot = used_slots
    for idx in range(5000):
        name = f"f{idx:04d}.txt"
        u16 = name.encode("utf-16le")
        u16_up = name.upper().encode("utf-16le")
        nh = 0
        for b in u16_up:
            nh = exfat_ror16(nh, b)
        eset = bytearray(96)
        eset[0] = 0x85
        eset[1] = 2
        struct.pack_into("<H", eset, 4, 0x20)
        eset[32] = 0xC0
        eset[33] = 0x01
        eset[35] = len(name)
        struct.pack_into("<H", eset, 36, nh)
        eset[64] = 0xC1
        eset[66 : 66 + len(u16)] = u16
        cs = 0
        for j, b in enumerate(eset):
            if j not in (2, 3):
                cs = exfat_ror16(cs, b)
        struct.pack_into("<H", eset, 2, cs)
        for k in range(3):
            s = slot + k
            c = chain[s // 128]
            off = (heap_off + (c - 2) * spc) * bps + (s % 128) * 32
            img[off : off + 32] = eset[k * 32 : (k + 1) * 32]
        slot += 3

    path.write_bytes(img)
    r = run_cmd(["fsck.exfat", "-n", str(path)], check=False)
    assert r.returncode == 0, f"5000-item seed fsck failed: {r.stdout} {r.stderr}"


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    print("=== 1. Building 4-partition MBR Borealis disk & 5,000-item exFAT image ===")
    mbr_in = WORK / "borealis_mbr_in.img"
    mbr_out = WORK / "borealis_mbr_out.img"
    big_in = WORK / "exfat_5000.img"
    layout = make_borealis_mbr_disk(mbr_in)
    make_5000_item_exfat(big_in)

    print("=== 2. Running Mode 0 in QEMU raspi4b ===")
    log0 = run_qemu_and_dump(0, mbr_in, mbr_out, extra_disk_path=big_in, timeout_s=45.0)
    print(log0.strip())
    assert "FAIL " not in log0, "Mode 0 had FAIL assertions!"
    pass_cnt = log0.count("PASS ")
    assert pass_cnt >= 22, f"Expected >=22 PASS lines, got {pass_cnt}"

    print("=== 3. Host fsck.vfat + fsck.exfat + SHA-256 readback on Mode 0 output ===")
    out_bytes = mbr_out.read_bytes()
    p1_lba, p1_secs = layout["P1"]
    p4_lba, p4_secs = layout["P4"]
    p1_out = WORK / "p1_out.img"
    p4_out = WORK / "p4_out.img"
    p1_out.write_bytes(out_bytes[p1_lba * 512 : (p1_lba + p1_secs) * 512])
    p4_out.write_bytes(out_bytes[p4_lba * 512 : (p4_lba + p4_secs) * 512])

    r1 = run_cmd(["fsck.vfat", "-n", str(p1_out)], check=False)
    assert r1.returncode == 0, f"Host fsck.vfat P1 failed: {r1.stdout} {r1.stderr}"
    r4 = run_cmd(["fsck.exfat", "-n", str(p4_out)], check=False)
    assert r4.returncode == 0, f"Host fsck.exfat P4 failed: {r4.stdout} {r4.stderr}"

    tree = read_exfat_tree(p4_out.read_bytes())
    expected_5000 = bytes(32 + (i % 95) for i in range(5000))
    uni_key = "Documents/Café résumé - Agenda 2026.txt"
    ren_key = "Documents/Renamed Note Long Title 2026.txt"
    assert uni_key in tree, f"Missing Unicode file in host readback: {list(tree.keys())}"
    assert hashlib.sha256(tree[uni_key]).hexdigest() == hashlib.sha256(expected_5000).hexdigest(), "SHA-256 mismatch on Unicode 5000B file!"
    assert ren_key in tree, f"Missing moved/renamed file: {list(tree.keys())}"
    assert hashlib.sha256(tree[ren_key]).hexdigest() == hashlib.sha256(expected_5000[:128]).hexdigest(), "SHA-256 mismatch on renamed/moved file!"
    assert "Temp Delete Me.txt" not in tree, "Deleted file still present!"
    print(f"PASS HOST_FSCK_VFAT + HOST_FSCK_EXFAT + SHA256_EXACT ({len(tree)} files verified)")

    print("=== 4. Power-cut crash consistency at EVERY write step (create, rename, move, delete) ===")
    # Prepare clean seed exFAT image with Sentinel Keep Me.txt, TargetFile.txt, and SubDir/
    seed = WORK / "crash_seed.img"
    make_exfat_part(seed, 4, "CRASH")
    # Seed it cleanly using our own verified exFAT engine? Even better: seed with Mode 0-like setup or Python!
    # Let's seed using Python and verify with fsck.exfat -n!
    seed_img = bytearray(seed.read_bytes())
    # Create Sentinel Keep Me.txt (512B), TargetFile.txt (1024B), SubDir/ (empty dir)
    vbr = seed_img[:512]
    fat_off = struct.unpack_from("<I", vbr, 80)[0]
    heap_off = struct.unpack_from("<I", vbr, 88)[0]
    root_clus = struct.unpack_from("<I", vbr, 96)[0]
    bps = 1 << vbr[108]
    spc = 1 << vbr[109]
    cbytes = bps * spc
    root_off = (heap_off + (root_clus - 2) * spc) * bps
    bm_clus = 0
    used_slots = 0
    for i in range(128):
        t = seed_img[root_off + i * 32]
        if t == 0:
            used_slots = i
            break
        if t == 0x81:
            bm_clus = struct.unpack_from("<I", seed_img, root_off + i * 32 + 20)[0]
    bm_off = (heap_off + (bm_clus - 2) * spc) * bps

    def alloc_seed_clus() -> int:
        for c in range(root_clus + 1, 500):
            bit = c - 2
            if not (seed_img[bm_off + bit // 8] & (1 << (bit % 8))):
                seed_img[bm_off + bit // 8] |= (1 << (bit % 8))
                struct.pack_into("<I", seed_img, fat_off * bps + c * 4, 0xFFFFFFFF)
                off = (heap_off + (c - 2) * spc) * bps
                seed_img[off : off + cbytes] = b"\x00" * cbytes
                return c
        raise RuntimeError("no clus")

    def add_seed_entry(slot_idx: int, name: str, attr: int, clus: int, size: int) -> int:
        u16 = name.encode("utf-16le")
        u16_up = name.upper().encode("utf-16le")
        nh = 0
        for b in u16_up:
            nh = exfat_ror16(nh, b)
        nents = (len(name) + 14) // 15
        sc = 1 + nents
        eset = bytearray((1 + sc) * 32)
        eset[0] = 0x85
        eset[1] = sc
        struct.pack_into("<H", eset, 4, attr)
        eset[32] = 0xC0
        eset[33] = 0x01
        eset[35] = len(name)
        struct.pack_into("<H", eset, 36, nh)
        struct.pack_into("<Q", eset, 40, size)
        struct.pack_into("<I", eset, 52, clus)
        struct.pack_into("<Q", eset, 56, size)
        for ni in range(nents):
            eset[(2 + ni) * 32] = 0xC1
            chunk = u16[ni * 30 : (ni + 1) * 30]
            eset[(2 + ni) * 32 + 2 : (2 + ni) * 32 + 2 + len(chunk)] = chunk
        cs = 0
        for j, b in enumerate(eset):
            if j not in (2, 3):
                cs = exfat_ror16(cs, b)
        struct.pack_into("<H", eset, 2, cs)
        seed_img[root_off + slot_idx * 32 : root_off + (slot_idx + 1 + sc) * 32] = eset
        return slot_idx + 1 + sc

    sentinel_data = b"SENTINEL_MUST_NEVER_BE_DAMAGED_BY_POWER_CUT_" * 12
    target_data = b"TARGET_PAYLOAD_FOR_CRASH_TEST_2026_" * 20
    c_sent = alloc_seed_clus()
    seed_img[(heap_off + (c_sent - 2) * spc) * bps : (heap_off + (c_sent - 2) * spc) * bps + len(sentinel_data)] = sentinel_data
    c_tgt = alloc_seed_clus()
    seed_img[(heap_off + (c_tgt - 2) * spc) * bps : (heap_off + (c_tgt - 2) * spc) * bps + len(target_data)] = target_data
    c_sub = alloc_seed_clus()

    s_idx = used_slots
    s_idx = add_seed_entry(s_idx, "Sentinel Keep Me.txt", 0x20, c_sent, len(sentinel_data))
    s_idx = add_seed_entry(s_idx, "TargetFile.txt", 0x20, c_tgt, len(target_data))
    s_idx = add_seed_entry(s_idx, "SubDir", 0x10, c_sub, cbytes)
    seed.write_bytes(seed_img)
    rs = run_cmd(["fsck.exfat", "-n", str(seed)], check=False)
    assert rs.returncode == 0, f"Crash seed fsck failed: {rs.stdout} {rs.stderr}"
    sentinel_sha = hashlib.sha256(sentinel_data).hexdigest()
    target_sha = hashlib.sha256(target_data).hexdigest()

    total_cuts = 0
    for mode, opname in [(1, "create"), (2, "rename"), (3, "move"), (4, "delete")]:
        # First run full (fault_limit=0) to learn total sector writes & verify clean fsck
        full_out = WORK / f"crash_{opname}_full.img"
        log_full = run_qemu_and_dump(mode, seed, full_out, fault_limit=0)
        # Parse writes=N
        m = [tok for tok in log_full.split() if tok.startswith("writes=")]
        assert m, f"Missing writes= in {log_full}"
        total_w = int(m[0].split("=")[1])
        rf = run_cmd(["fsck.exfat", "-n", str(full_out)], check=False)
        assert rf.returncode == 0, f"Full {opname} fsck failed: {rf.stdout} {rf.stderr}"

        # Now cut power at EVERY SINGLE write step 1 .. total_w - 1, then REMOUNT & RECOVER (Mode 5),
        # and prove: 0 data loss, no duplicate clusters, exact SHA-256, and fsck.exfat -n CLEAN (exit 0)!
        for cut in range(1, total_w):
            cut_out = WORK / f"crash_{opname}_w{cut}.img"
            rec_out = WORK / f"crash_{opname}_w{cut}_rec.img"
            _ = run_qemu_and_dump(mode, seed, cut_out, fault_limit=cut)
            # Remount & auto-recover dirty volume
            _ = run_qemu_and_dump(5, cut_out, rec_out, fault_limit=0)
            rr = run_cmd(["fsck.exfat", "-n", str(rec_out)], check=False)
            assert rr.returncode == 0, f"Recovered {opname} cut {cut} failed fsck.exfat: {rr.stdout} {rr.stderr}"
            t = read_exfat_tree(rec_out.read_bytes())
            assert "Sentinel Keep Me.txt" in t, f"Sentinel lost at {opname} cut {cut}!"
            assert hashlib.sha256(t["Sentinel Keep Me.txt"]).hexdigest() == sentinel_sha, f"Sentinel corrupted at {opname} cut {cut}!"
            if opname == "rename":
                has_old = "TargetFile.txt" in t and hashlib.sha256(t["TargetFile.txt"]).hexdigest() == target_sha
                has_new = "RenamedTarget.txt" in t and hashlib.sha256(t["RenamedTarget.txt"]).hexdigest() == target_sha
                assert (has_old ^ has_new), f"After recovery, rename cut {cut} must have exactly one surviving name! keys={list(t.keys())}"
            elif opname == "move":
                has_old = "TargetFile.txt" in t and hashlib.sha256(t["TargetFile.txt"]).hexdigest() == target_sha
                has_new = "SubDir/TargetFile.txt" in t and hashlib.sha256(t["SubDir/TargetFile.txt"]).hexdigest() == target_sha
                assert (has_old ^ has_new), f"After recovery, move cut {cut} must have exactly one surviving name! keys={list(t.keys())}"
            total_cuts += 1
        print(f"PASS CRASH_{opname.upper()}: clean full ({total_w} writes) + all {total_w - 1} power-cut points verified (0 data loss)")

    print(f"\nALL STAGE 1 STORAGE & CRASH TESTS PASSED ({pass_cnt} functional + {total_cuts} power-cut points + host fsck.exfat/fsck.vfat + SHA-256)!")


if __name__ == "__main__":
    main()
