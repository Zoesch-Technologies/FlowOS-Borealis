#!/usr/bin/env python3
"""Host + AArch64 QEMU verification for FlowOS Borealis Font Library."""
from __future__ import annotations

import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
KERNEL = ROOT / "build" / "pi4" / "borealis_fonts_test.raw"
SPECIMEN_DIR = Path(os.environ.get("BOREALIS_SPECIMEN_DIR", "/workspace/astral-review/borealis-fonts-specimen"))


def host_verify() -> None:
    cat_json = json.loads((ROOT / "fonts" / "catalog.json").read_text())
    fams = cat_json["families"]
    assert len(fams) == 34, f"Expected 34 families, got {len(fams)}"
    cat_path = ROOT / "assets" / "fonts" / "CATALOG.BFN"
    cat_data = cat_path.read_bytes()
    magic, ver, fcnt, esz, tot_faces, tot_bytes, _ = struct.unpack_from("<8sIIIIII", cat_data, 0)
    assert magic == b"BFNCAT01" and ver == 1 and fcnt == 34 and esz == 64 and tot_bytes == len(cat_data)
    print(f"PASS host_catalog_binary_valid ({fcnt} families, {tot_faces} faces)")

    manifest_txt = (ROOT / "fonts" / "MANIFEST.md").read_text()
    for f in fams:
        lic_p = ROOT / f["license_file"]
        assert lic_p.is_file() and lic_p.stat().st_size > 200, f"Missing license {lic_p}"
        lic_t = lic_p.read_text(errors="replace")
        for rn in f.get("reserved_names", []):
            assert rn.lower() not in f["borealis_name"].lower(), f"Reserved name {rn} in {f['borealis_name']}"
        assert f["borealis_name"] in manifest_txt and f["upstream_name"] in manifest_txt
        for st in f["faces"]:
            bfn = ROOT / "assets" / "fonts" / f"{f['prefix']}_{st}.BFN"
            data = bfn.read_bytes()
            fm, fv, fid, sid, scnt, gcnt, kcnt, soff, koff, fbytes = struct.unpack_from("<8sIHBBHHIII", data, 0)
            assert fm == b"BFNFAC01" and fv == 1 and fid == f["family_id"] and scnt == 5 and gcnt == 206 and fbytes == len(data)
            # Verify kerning table is strictly sorted
            prev_k = -1
            for ki in range(kcnt):
                k, _kv = struct.unpack_from("<Hh", data, koff + ki * 4)
                assert k > prev_k, f"Unsorted kerning table in {bfn.name}"
                prev_k = k
    print("PASS host_all_108_faces_licenses_manifest_valid")


def build_font_boot_disk(path: Path) -> None:
    # 32 MiB MBR disk with P1 Boot FAT32 at LBA 2048 (63488 sectors = 31 MiB)
    total_secs = 81920
    p1_start = 2048
    p1_len = total_secs - p1_start
    with path.open("wb") as f:
        f.truncate(total_secs * 512)
        mbr = bytearray(512)
        struct.pack_into("<I", mbr, 440, 0x424F4654)
        struct.pack_into("<BBBBBBBBII", mbr, 446, 0x80, 0, 2, 0, 0x0C, 0xFE, 0xFF, 0xFF, p1_start, p1_len)
        mbr[510] = 0x55
        mbr[511] = 0xAA
        f.seek(0)
        f.write(mbr)
    target = f"{path}@@{p1_start * 512}"
    subprocess.run(["mformat", "-i", target, "-T", str(p1_len), "-F", "-v", "FLOWOS_BOOT", "::"], check=True)
    subprocess.run(["mmd", "-i", target, "::/fonts"], check=True)
    bfns = sorted((ROOT / "assets" / "fonts").glob("*.BFN"))
    subprocess.run(["mcopy", "-i", target, *[str(p) for p in bfns], "::/fonts/"], check=True)


def qmp_cmd(sock: socket.socket, cmd: dict) -> dict:
    sock.sendall((json.dumps(cmd) + "\n").encode())
    buf = b""
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
        for line in buf.splitlines():
            obj = json.loads(line.decode())
            if "return" in obj or "error" in obj:
                return obj
    return {}


def dump_fb_png(raw_path: Path, png_path: Path) -> Image.Image:
    raw = raw_path.read_bytes()
    # BGRA32 -> RGB
    img = Image.frombytes("RGB", (1920, 1080), raw, "raw", "BGRX")
    png_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(png_path)
    return img


def run_qemu_vectors() -> None:
    with tempfile.TemporaryDirectory(prefix="bfnt-qemu-") as td:
        td_p = Path(td)
        disk_p = td_p / "font_boot.img"
        build_font_boot_disk(disk_p)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            qmp_port = reserve.getsockname()[1]
        serial_log = td_p / "serial.log"

        proc = subprocess.Popen(
            [
                QEMU, "-M", "raspi4b",
                "-kernel", str(KERNEL),
                "-device", f"loader,file={disk_p},addr=0x10000000,force-raw=on",
                "-display", "none",
                "-serial", f"file:{serial_log}",
                "-qmp", f"tcp:127.0.0.1:{qmp_port},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.time() + 90
            text = ""
            while time.time() < deadline:
                if serial_log.is_file():
                    text = serial_log.read_text(errors="replace")
                    if "BOREALIS_FONTS_DONE" in text:
                        break
                if proc.poll() is not None:
                    break
                time.sleep(0.25)

            print(text, flush=True)
            assert "BOREALIS_FONTS_DONE" in text, "Fonts vector run did not complete: " + (proc.stderr.read().decode(errors="replace") if proc.poll() is not None else "timeout")
            assert not re.search(r"^FAIL ", text, re.M), "One or more QEMU font vectors failed"

            # Dump both QEMU-rendered specimen framebuffer pages via QMP pmemsave!
            if os.environ.get("BOREALIS_DUMP_SPECIMEN", "0") == "1":
                s = socket.create_connection(("127.0.0.1", qmp_port), timeout=10)
                s.recv(4096)  # greeting
                qmp_cmd(s, {"execute": "qmp_capabilities"})
                p1_raw = td_p / "spec1.raw"
                p2_raw = td_p / "spec2.raw"
                qmp_cmd(s, {"execute": "pmemsave", "arguments": {"val": 0x05000000, "size": 1920 * 1080 * 4, "filename": str(p1_raw)}})
                qmp_cmd(s, {"execute": "pmemsave", "arguments": {"val": 0x05800000, "size": 1920 * 1080 * 4, "filename": str(p2_raw)}})
                s.close()
                SPECIMEN_DIR.mkdir(parents=True, exist_ok=True)
                im1 = dump_fb_png(p1_raw, SPECIMEN_DIR / "borealis-fonts-specimen-page1.png")
                im2 = dump_fb_png(p2_raw, SPECIMEN_DIR / "borealis-fonts-specimen-page2.png")
                full = Image.new("RGB", (1920, 2160))
                full.paste(im1, (0, 0))
                full.paste(im2, (0, 1080))
                full.save(SPECIMEN_DIR / "borealis-fonts-specimen.png")
                print(f"PASS qemu_specimen_sheet_dumped ({SPECIMEN_DIR / 'borealis-fonts-specimen.png'})")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    host_verify()
    run_qemu_vectors()
    return 0


if __name__ == "__main__":
    sys.exit(main())
