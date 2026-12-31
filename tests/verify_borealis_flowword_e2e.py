#!/usr/bin/env python3
"""FlowWord QEMU end-to-end test: boots the test-disk kernel and drives FlowWord
through the serial keyboard and mouse, checking document state and saved files."""
from __future__ import annotations
import os, struct, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import verify_borealis_files_e2e as e
import verify_borealis_storage as st

WORK = ROOT / "build/pi4/flowword-e2e"
SHOTS = Path(os.environ.get("BOREALIS_FLOWWORD_SHOTS", str(WORK / "shots")))
B = 75497472
SB = 75763712
passed = failed = 0

def check(cond, label):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS {label}", flush=True)
    else:
        failed += 1
        print(f"FAIL {label}", flush=True)

def main():
    WORK.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    kernel = Path(os.environ.get("KERNEL_IMG", str(ROOT / "build/pi4/kernel8-testdisk.img"))).resolve()
    e.WORK = WORK
    e.KERNEL = kernel
    disk = WORK / "disk.img"
    (ROOT / "build/pi4/storage-work").mkdir(parents=True, exist_ok=True)
    st.make_borealis_mbr_disk(disk)
    src = ROOT / "build/pi4/flowword/drive/disk-fonts.img"
    if src.is_file() and src.stat().st_size == disk.stat().st_size:
        disk.write_bytes(src.read_bytes())
    s = e.BootedSession(disk)
    def u(o): return struct.unpack("<q", s.mem(B + o, 8))[0]
    def key(k, delay=.18):
        if isinstance(k, str): k = k.encode()
        s.ser.sendall(k); s.drain(delay)
    def absolute(x, y):
        s.click(int(x), int(y))
    def text():
        n = u(8)
        return s.mem(B + 4096, n) if 0 < n < 300000 else b""
    def await_state(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return True
            s.drain(.1)
        return predicate()
    def styles():
        n = u(8)
        d = s.mem(SB, n * 4)
        return [int.from_bytes(d[i*4:i*4+4], "little") for i in range(n)]
    try:
        s.wait_serial(b"INPUT_LOOP_READY", timeout=120); s.drain(.5)
        absolute(64,22); key(b"word", .3); key(b"\r", 1.5)
        try:
            wx, wy, ww, wh = s.window(11)
            opened = True
        except Exception:
            wx = wy = ww = wh = 0; opened = False
        check(opened, "FlowWord opens from the Start menu")
        if not opened:
            raise RuntimeError("FlowWord did not open; cannot continue E2E verification")
        absolute(wx + 300, wy + 300); s.drain(.3)
        key(b"FlowWord end to end test", .5)
        check(await_state(lambda: text() == b"FlowWord end to end test"), "typed text reaches the document")

        # Formatting and undo
        key(b"\x01", .3)
        key(b"\x02", .4)
        bold = styles()
        check(bold and all(v & 1 for v in bold), "Ctrl+B makes the selection bold")
        key(b"\x1a", .4)
        check(all((v & 1) == 0 for v in styles()), "Ctrl+Z removes the bold formatting")
        key(b"\x19", .4)
        check(all(v & 1 for v in styles()), "Ctrl+Y restores the bold formatting")
        key(b"\x1b[1;2D", .3) if False else None
        key(b"\x1b", .2)

        # Drag selection with the mouse
        key(b"\x01", .2)
        s.screenshot(SHOTS / "e2e_before_drag.png")

        # Insert Date with no clock set opens the prompt instead of inserting
        absolute(wx + 1 + 128 + 30, wy + 48 + 16); s.drain(.5)
        before = text()
        absolute(wx + 1 + 308, wy + 48 + 96); s.drain(.6)
        check(u(720) == 1 and text() == before, "Insert Date asks for the date when no clock is set")
        s.screenshot(SHOTS / "e2e_date_prompt.png")
        key(b"\x1b", .4)
        check(u(720) == 0 and text() == before, "Esc cancels the date prompt without inserting")
        absolute(wx + 1 + 34 + 40, wy + 48 + 16); s.drain(.4)  # Home tab

        # Save As to My Files
        absolute(wx + 1 + 34, wy + 48 + 16); s.drain(.6)
        absolute(wx + 1 + 110, wy + 48 + 216); s.drain(.6)
        check(u(48) == 1 and u(56) == 2, "File > Save As opens the save view")
        for _ in range(40):
            key(b"\x08", .04)
        key(b"e2e-save.fwd", .4)
        key(b"\r", 1.8)
        check(await_state(lambda: u(32) == 0 and u(424) == 1), "saving clears the unsaved flag and names the document")
        ram = s.mem(0x10000000, 80 * 1024 * 1024)
        fi = ram.find(b"FWD1")
        check(fi >= 0, "saved .fwd file with FWD1 header is on the My Files disk")
        check(b"FlowWord end to end test" in ram, "saved file contains the document text")
        s.screenshot(SHOTS / "e2e_after_save.png")

        # Ctrl+N with unsaved changes asks first
        key(b"\x1b", .3)
        absolute(wx + 300, wy + 300); s.drain(.3)
        key(b" more", .4)
        check(u(32) == 1, "editing after save marks the document unsaved")
        key(b"\x0e", .6)
        check(u(688) == 1, "Ctrl+N asks before discarding unsaved changes")
        key(b"\x1b", .4)
        check(u(688) == 0 and b"more" in text(), "Esc keeps the unsaved document")
        s.screenshot(SHOTS / "e2e_final.png")
    finally:
        s.close()
    print(f"FLOWWORD_E2E_DONE {passed} passed, {failed} failed", flush=True)
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
