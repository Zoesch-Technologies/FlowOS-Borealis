#!/usr/bin/env python3
"""Booted Emulator E2E Test & Real Screenshot Capture for FlowOS Borealis Files.
- Attaches a real 4-partition MBR image (mkfs.vfat P1/P3, VaultFS P2, mkfs.exfat P4)
  as a RAM-backed test drive via the test-only BFTST001 descriptor at 0x039F0000.
- Drives Files via real injected SGR mouse + keyboard input over UART.
- Captures real 1920x1080 framebuffer screenshots via QMP screendump:
    1. files_list.png         (Details/List view with text preview)
    2. files_grid.png         (Grid view with 48px icons)
    3. files_rightclick.png   (Right-click context menu)
    4. files_copy_progress.png (Cooperative Copy progress bar / Duplicate)
    5. files_trash.png        (Trash view)
    6. files_small.png        (Small window with adaptive toolbar)
    7. files_nodrive.png      (No-drive clean state)
- Dumps the modified 4-partition disk image via QMP pmemsave and verifies P4 with
  host fsck.exfat -n + exact SHA-256 readback!
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path
from PIL import Image

from verify_borealis_storage import make_borealis_mbr_disk, read_exfat_tree, run_cmd, exfat_ror16

QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
KERNEL = Path(os.environ.get("KERNEL_IMG", "build/pi4/kernel8-testdisk.img")).resolve()
WORK = Path("build/pi4/files-e2e").resolve()
SHOTS = Path(os.environ.get("BOREALIS_SHOTS", "artifacts/files-screenshots")).resolve()
CTL_ADDR = 0x039F0000
DISK_ADDR = 0x10000000  # 256 MiB (disjoint from all kernel/WM buffers)
MAGIC_BFTST001 = 0x42465454


def seed_p4_realistic_files(mbr_path: Path, p4_lba: int, p4_secs: int) -> dict[str, bytes]:
    """Populate P4 My Files exFAT with realistic folders & files matching files-design-preview.png."""
    disk = bytearray(mbr_path.read_bytes())
    p4_off = p4_lba * 512
    img = bytearray(disk[p4_off : p4_off + p4_secs * 512])

    vbr = img[:512]
    fat_off = struct.unpack_from("<I", vbr, 80)[0]
    heap_off = struct.unpack_from("<I", vbr, 88)[0]
    root_clus = struct.unpack_from("<I", vbr, 96)[0]
    bps = 1 << vbr[108]
    spc = 1 << vbr[109]
    cbytes = bps * spc
    root_off = (heap_off + (root_clus - 2) * spc) * bps

    bm_clus = 0
    root_slot = 0
    for i in range(128):
        t = img[root_off + i * 32]
        if t == 0:
            root_slot = i
            break
        if t == 0x81:
            bm_clus = struct.unpack_from("<I", img, root_off + i * 32 + 20)[0]
    bm_off = (heap_off + (bm_clus - 2) * spc) * bps

    def alloc_chain(nbytes: int) -> int:
        nclus = max(1, (nbytes + cbytes - 1) // cbytes)
        chain = []
        for c in range(root_clus + 1, 900):
            bit = c - 2
            if not (img[bm_off + bit // 8] & (1 << (bit % 8))):
                img[bm_off + bit // 8] |= (1 << (bit % 8))
                chain.append(c)
                if len(chain) == nclus:
                    break
        assert len(chain) == nclus
        for idx, c in enumerate(chain):
            nxt = chain[idx + 1] if idx + 1 < len(chain) else 0xFFFFFFFF
            struct.pack_into("<I", img, fat_off * bps + c * 4, nxt)
            off = (heap_off + (c - 2) * spc) * bps
            img[off : off + cbytes] = b"\x00" * cbytes
        return chain[0], chain

    def write_chain(chain: list[int], data: bytes) -> None:
        pos = 0
        for c in chain:
            off = (heap_off + (c - 2) * spc) * bps
            chunk = data[pos : pos + cbytes]
            img[off : off + len(chunk)] = chunk
            pos += len(chunk)

    def put_entry(dir_clus: int, slot: int, name: str, attr: int, fclus: int, size: int) -> int:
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
        struct.pack_into("<I", eset, 52, fclus)
        struct.pack_into("<Q", eset, 56, size)
        for ni in range(nents):
            eset[(2 + ni) * 32] = 0xC1
            ch = u16[ni * 30 : (ni + 1) * 30]
            eset[(2 + ni) * 32 + 2 : (2 + ni) * 32 + 2 + len(ch)] = ch
        cs = 0
        for j, b in enumerate(eset):
            if j not in (2, 3):
                cs = exfat_ror16(cs, b)
        struct.pack_into("<H", eset, 2, cs)
        doff = (heap_off + (dir_clus - 2) * spc) * bps
        img[doff + slot * 32 : doff + (slot + 1 + sc) * 32] = eset
        return slot + 1 + sc

    # Root folders matching sidebar Favorites
    doc_clus, _ = alloc_chain(cbytes)
    root_slot = put_entry(root_clus, root_slot, "Documents", 0x10, doc_clus, cbytes)
    for fname in ("Downloads", "Pictures", "Music", "Videos", "Desktop"):
        fc, _ = alloc_chain(cbytes)
        root_slot = put_entry(root_clus, root_slot, fname, 0x10, fc, cbytes)

    # Files inside Documents matching files-design-preview.png
    expected = {}
    dslot = 0
    for sub in ("Invoices", "Letters", "Recipes", "Travel plans"):
        sc, _ = alloc_chain(cbytes)
        dslot = put_entry(doc_clus, dslot, sub, 0x10, sc, cbytes)

    agenda = b"Team meeting\n1. Review last week's notes\n2. Plan for January\n3. Questions and ideas\n"
    garden = b"Spring planting notes\n- Tomatoes\n- Basil\n- Mint\n"
    big = (b"BOREALIS_COOPERATIVE_COPY_PAYLOAD_LINE_2026\n") * 1500  # ~66 KB (17 clusters)

    files = [
        ("Meeting agenda.txt", agenda),
        ("Garden notes.txt", garden),
        ("BigReport.txt", big),
        ("Sunset at the lake.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 512),
        ("Old receipts.zip", b"PK\x03\x04" + b"\x00" * 512),
        ("Morning mix.wav", b"RIFF\x00\x02\x00\x00WAVE" + b"\x00" * 512),
        ("Notes backup.fpk", b"FPK1" + b"\x00" * 512),
    ]
    for name, data in files:
        fc, ch = alloc_chain(len(data))
        write_chain(ch, data)
        dslot = put_entry(doc_clus, dslot, name, 0x20, fc, len(data))
        expected[f"Documents/{name}"] = data

    # Verify P4 clean with fsck.exfat before booting!
    p4_chk = WORK / "p4_seed_chk.img"
    p4_chk.write_bytes(img)
    r = run_cmd(["fsck.exfat", "-n", str(p4_chk)], check=False)
    assert r.returncode == 0, f"Seed P4 fsck failed: {r.stdout} {r.stderr}"

    disk[p4_off : p4_off + len(img)] = img
    mbr_path.write_bytes(disk)
    return expected


class BootedSession:
    def __init__(self, disk_path: Path | None):
        with socket.socket() as first, socket.socket() as second:
            first.bind(("127.0.0.1", 0))
            second.bind(("127.0.0.1", 0))
            self.ser_port = first.getsockname()[1]
            self.qmp_port = second.getsockname()[1]
        self.qmp_sock = WORK / "unused-qmp.sock"
        self.ser_sock = WORK / "unused-ser.sock"
        cmd = [
            QEMU, "-M", "raspi4b", "-kernel", str(KERNEL),
            "-display", "none",
            "-serial", f"tcp:127.0.0.1:{self.ser_port},server=on,wait=on",
            "-qmp", f"tcp:127.0.0.1:{self.qmp_port},server=on,wait=off",
        ]
        if disk_path is not None:
            dsecs = disk_path.stat().st_size // 512
            ctl = WORK / "bftst_ctl.bin"
            ctl.write_bytes(struct.pack("<QQQ", MAGIC_BFTST001, DISK_ADDR, dsecs))
            cmd += [
                "-device", f"loader,file={ctl},addr=0x{CTL_ADDR:x},force-raw=on",
                "-device", f"loader,file={disk_path},addr=0x{DISK_ADDR:x},force-raw=on",
            ]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.ser = self._connect_loopback(self.ser_port)
        self.ser.settimeout(0.2)
        self.qmp = self._connect_loopback(self.qmp_port)
        self.qmp.settimeout(30)  # loader-backed test disks can delay QMP greeting
        self.qmp_f = self.qmp.makefile("rwb", buffering=0)
        self.qmp_f.readline()
        self.qmp_f.write(b'{"execute":"qmp_capabilities"}\n')
        self.qmp_f.readline()
        self.log = bytearray()

    def _connect_loopback(self, port: int):
        dl = time.monotonic() + 15.0
        while time.monotonic() < dl:
            try:
                return socket.create_connection(("127.0.0.1", port), timeout=2)
            except OSError:
                time.sleep(0.03)
        raise RuntimeError(f"QEMU loopback socket {port} unavailable")

    def wait_serial(self, marker: bytes, timeout: float = 90.0) -> None:
        dl = time.monotonic() + timeout
        while time.monotonic() < dl:
            try:
                chunk = self.ser.recv(4096)
                if chunk:
                    self.log.extend(chunk)
                    if marker in self.log:
                        return
            except socket.timeout:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError(f"QEMU exited early:\n{self.log.decode(errors='replace')[-2000:]}")
        raise RuntimeError(f"Timeout waiting for {marker!r}:\n{self.log.decode(errors='replace')[-2000:]}")

    def drain(self, sec: float = 0.4) -> None:
        dl = time.monotonic() + sec
        while time.monotonic() < dl:
            try:
                chunk = self.ser.recv(4096)
                if chunk:
                    self.log.extend(chunk)
            except socket.timeout:
                pass

    def click(self, x: int, y: int, btn: int = 0) -> None:
        self.ser.sendall(f"\x1b[<{btn};{x};{y}M".encode())
        time.sleep(0.18)
        self.ser.sendall(f"\x1b[<{btn};{x};{y}m".encode())
        self.drain(0.35)

    def drag(self, x0: int, y0: int, x1: int, y1: int) -> None:
        self.ser.sendall(f"\x1b[<0;{x0};{y0}M".encode())
        time.sleep(0.15)
        self.ser.sendall(f"\x1b[<32;{x1};{y1}M".encode())
        time.sleep(0.25)
        self.ser.sendall(f"\x1b[<0;{x1};{y1}m".encode())
        self.drain(0.4)

    def key(self, seq: bytes) -> None:
        self.ser.sendall(seq)
        self.drain(0.35)

    def screenshot(self, png_path: Path) -> None:
        ppm = WORK / (png_path.stem + ".ppm")
        if ppm.exists():
            ppm.unlink()
        req = json.dumps({"execute": "screendump", "arguments": {"filename": str(ppm)}}).encode() + b"\n"
        self.qmp_f.write(req)
        resp = self.qmp_f.readline().decode()
        assert '"return": {}' in resp, f"screendump failed: {resp}"
        im = Image.open(ppm)
        im.save(png_path)
        print(f"CAPTURED {im.size[0]}x{im.size[1]} -> {png_path}")

    def mem(self, addr: int, size: int) -> bytes:
        out = WORK / f"mem_{os.getpid()}.bin"
        req = json.dumps({"execute": "pmemsave", "arguments": {"val": addr, "size": size, "filename": str(out)}}).encode() + b"\n"
        self.qmp_f.write(req)
        resp = self.qmp_f.readline().decode()
        assert '"return": {}' in resp, f"pmemsave failed: {resp}"
        return out.read_bytes()

    def window(self, app: int) -> tuple[int, int, int, int]:
        data = self.mem(0x07800000, 512 + 8 * 256)
        for i in range(8):
            v = struct.unpack_from("<8q", data, 512 + i * 256)
            if v[0] and v[2] == app:
                return v[4], v[5], v[6], v[7]
        raise AssertionError(f"App {app} has no window")

    def selected_file(self) -> tuple[str, int]:
        b = 60096512
        active = struct.unpack("<q", self.mem(b + 8, 8))[0]
        tab = b + 512 + active * 1024
        sel = struct.unpack("<q", self.mem(tab + 80, 8))[0]
        count = struct.unpack("<q", self.mem(tab + 144, 8))[0]
        bitmap = self.mem(b + 6144, count)
        assert 0 <= sel < count, (sel, count)
        idx = struct.unpack("<H", self.mem(b + 6656 + sel * 2, 2))[0]
        rec = self.mem(b + 32768 + idx * 320, 320)
        n = struct.unpack_from("<q", rec, 72)[0]
        chosen = [i for i, v in enumerate(bitmap) if v]
        assert chosen == [sel], f"Selection bitmap {chosen}, selected index {sel}"
        return rec[80:80+n].decode("utf-8"), sel

    def dump_disk(self, out_path: Path, size_bytes: int) -> None:
        req = json.dumps({"execute": "pmemsave", "arguments": {"val": DISK_ADDR, "size": size_bytes, "filename": str(out_path)}}).encode() + b"\n"
        self.qmp_f.write(req)
        resp = self.qmp_f.readline().decode()
        assert '"return": {}' in resp, f"pmemsave failed: {resp}"

    def close(self) -> None:
        try:
            self.qmp_f.write(b'{"execute":"quit"}\n')
        except Exception:
            pass
        self.ser.close()
        self.qmp.close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        for p in (self.qmp_sock, self.ser_sock):
            if p.exists():
                p.unlink()


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)

    print("=== 1. Creating 4-partition MBR Borealis test disk ===")
    mbr_in = WORK / "e2e_mbr_in.img"
    mbr_out = WORK / "e2e_mbr_out.img"
    layout = make_borealis_mbr_disk(mbr_in)
    p4_lba, p4_secs = layout["P4"]
    expected = seed_p4_realistic_files(mbr_in, p4_lba, p4_secs)

    print("=== 2. Booting full kernel8.img in QEMU raspi4b with test disk ===")
    sess = BootedSession(mbr_in)
    try:
        sess.wait_serial(b"INPUT_LOOP_READY", timeout=90.0)
        sess.drain(0.6)

        # Click Files icon in floating bottom tray (tray_x0 = (1920 - 8*104)/2 = 544; idx 0 center = 544 + 52 = 596, y = 1080 - 60 = 1020)
        sess.click(596, 1020)
        sess.drain(0.5)

        wx, wy, ww, wh = sess.window(6)
        cx, cy, cw, ch = wx + 1, wy + 48, ww - 2, wh - 49
        # Click "Documents" in sidebar: rx=80, ry=132+28+14=174
        sess.click(cx + 80, cy + 196)
        # Click "Meeting agenda.txt" (row 6: 4 folders + BigReport + Garden notes + Meeting agenda -> ry=132+6*32+16=340)
        sess.click(cx + 300, cy + 362)
        sess.screenshot(SHOTS / "files_list.png")

        # Click "Grid" button in toolbar: rx = cw - 186 + 25, ry = 80
        sess.click(cx + cw - 180, cy + 102)
        sess.screenshot(SHOTS / "files_grid.png")

        # The first grid tile is Invoices; right-clicking it must select that tile.
        sess.click(cx + 181 + 10 + 55, cy + 136 + 45, btn=2)
        selected, _ = sess.selected_file()
        assert selected == "Invoices", f"Grid right-click selected wrong item: {selected!r}"
        sess.key(b"\x1b")
        # The second tile is Letters.
        sess.click(cx + 181 + 10 + 128 + 110, cy + 136 + 45)
        selected, _ = sess.selected_file()
        assert selected == "Letters", f"Grid click selected wrong item: {selected!r}"
        print("PASS GRID_CLICKS_SELECT_VISIBLE_TILES")

        # Back to List view: rx = cw - 126 + 25, ry = 80
        sess.click(cx + cw - 110, cy + 102)

        # Right-click on Meeting agenda.txt
        sess.click(cx + 300, cy + 362, btn=2)
        sess.screenshot(SHOTS / "files_rightclick.png")

        # Dismiss context menu with Escape
        sess.key(b"\x1b")

        # Select BigReport.txt (row 4: ry=132+4*32+16=276) and press Ctrl+D for cooperative Duplicate!
        sess.click(cx + 300, cy + 298)
        sess.ser.sendall(b"\x04")  # Ctrl+D
        time.sleep(0.05)
        sess.screenshot(SHOTS / "files_copy_progress.png")
        sess.drain(1.5)
        selected, _ = sess.selected_file()
        assert selected == "BigReport (copy).txt", f"Duplicate did not select the new copy: {selected!r}"
        sess.screenshot(SHOTS / "files_duplicate_selected.png")

        # Right-clicking the original file must select it, rather than the first copy.
        # Copies sort before the original file.
        sess.click(cx + 300, cy + 330, btn=2)
        selected, _ = sess.selected_file()
        assert selected == "BigReport.txt", f"Right-click did not select the target: {selected!r}"
        sess.click(cx + 340, cy + 410)
        sess.drain(1.5)
        selected, _ = sess.selected_file()
        assert selected == "BigReport (copy 2).txt", f"Second duplicate not selected: {selected!r}"
        print("PASS DUPLICATE_SELECTS_NEW_COPY (keyboard and context menu)")

        # Select Garden notes.txt (row 7 after two BigReport copies) and press Delete -> Move to Trash
        sess.click(cx + 300, cy + 394)
        selected, _ = sess.selected_file()
        assert selected == "Garden notes.txt", f"Wrong file selected for Trash: {selected!r}"
        sess.key(b"\x1b[3~")
        # Click Trash in sidebar: rx=80, ry=132+295=427
        sess.click(cx + 80, cy + 449)
        sess.screenshot(SHOTS / "files_trash.png")

        # Return to Documents, toggle Light Mode via Quick Settings + open Calculator via Start Menu to verify Light Aurora, soft shadows, and Calc "+/-"!
        sess.click(cx + 80, cy + 196)
        # Open Quick Settings (top-right status icons), click Appearance tile (1614, 182), dismiss Quick Settings
        sess.click(1860, 22)
        sess.click(1614, 182)
        sess.click(960, 22)
        # Open Start Menu (Super key ESC[29~), search "calc", press Enter -> opens Calculator alongside Files in Light Mode!
        sess.key(b"\x1b[29~")
        sess.key(b"calc")
        sess.key(b"\r")
        sess.screenshot(SHOTS / "files_light.png")
        # Close Calculator (Alt/click? Switch back to Dark Mode via Quick Settings & focus Files for small window test)
        sess.click(1860, 22)
        sess.click(1614, 182)
        sess.click(960, 22)
        sess.click(cx + 80, cy + 196)
        sess.drag(wx + ww - 2, wy + wh - 2, 860, 520)
        sess.screenshot(SHOTS / "files_small.png")

        # Dump modified 4-partition disk image for host fsck.exfat & SHA-256 verification!
        sess.dump_disk(mbr_out, mbr_in.stat().st_size)
    finally:
        sess.close()

    print("=== 3. Host fsck.exfat & SHA-256 verification on booted E2E output ===")
    out_bytes = mbr_out.read_bytes()
    p4_out = WORK / "e2e_p4_out.img"
    p4_out.write_bytes(out_bytes[p4_lba * 512 : (p4_lba + p4_secs) * 512])
    r = run_cmd(["fsck.exfat", "-n", str(p4_out)], check=False)
    assert r.returncode == 0, f"E2E P4 fsck.exfat failed: {r.stdout} {r.stderr}"
    tree = read_exfat_tree(p4_out.read_bytes())
    assert "Documents/BigReport (copy).txt" in tree, f"Duplicate BigReport not found! keys={sorted(tree.keys())}"
    assert hashlib.sha256(tree["Documents/BigReport (copy).txt"]).hexdigest() == hashlib.sha256(expected["Documents/BigReport.txt"]).hexdigest(), "BigReport duplicate SHA-256 mismatch!"
    assert "Documents/Garden notes.txt" not in tree and tree.get("Documents/Meeting agenda.txt") == expected["Documents/Meeting agenda.txt"], "Trash moved the wrong file"
    assert any(k.startswith(".Trash/") and not k.endswith(".meta") for k in tree), f"Trashed item not found in .Trash! keys={sorted(tree.keys())}"
    assert tree.get("Documents/BigReport (copy 2).txt") == expected["Documents/BigReport.txt"], "Second duplicate content mismatch!"
    print(f"PASS BOOTED_E2E_FSCK_EXFAT + SHA256_EXACT ({len(tree)} files on disk)")

    print("=== 4. Booting with NO drive attached for No-Drive screenshot ===")
    sess2 = BootedSession(None)
    try:
        sess2.wait_serial(b"INPUT_LOOP_READY", timeout=90.0)
        sess2.drain(0.5)
        sess2.click(596, 1020)
        sess2.drain(0.5)
        sess2.screenshot(SHOTS / "files_nodrive.png")
    finally:
        sess2.close()

    print("ALL BOOTED E2E & 7 SCREENSHOTS COMPLETE!")


if __name__ == "__main__":
    main()
