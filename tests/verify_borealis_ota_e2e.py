#!/usr/bin/env python3
"""Booted QEMU raspi4b UI E2E test & Dark/Light screenshot capture for Settings -> Updates."""
from __future__ import annotations

import os
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_borealis_files_e2e as f2e
from verify_borealis_storage import make_borealis_mbr_disk

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build/pi4/ota-e2e"
SHOTS = Path(os.environ.get("BOREALIS_OTA_SHOTS", str(ROOT / "artifacts/ota-screenshots"))).resolve()
OTA_BASE = 670040064


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    (ROOT / "build/pi4/storage-work").mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    f2e.WORK = WORK
    f2e.KERNEL = Path(os.environ.get("KERNEL_IMG", str(ROOT / "build/pi4/kernel8-testdisk.img"))).resolve()

    mbr_in = WORK / "ota_e2e_mbr.img"
    make_borealis_mbr_disk(mbr_in)

    sess = f2e.BootedSession(mbr_in)
    try:
        sess.wait_serial(b"INPUT_LOOP_READY", timeout=90.0)
        sess.drain(0.6)

        # Open Settings via keyboard shortcut '2' (WiFi Settings / Settings appid=1) or tray click
        # Let's click Settings in the bottom tray (or press '2' -> check window(1))
        # Tray has 8 icons, tray_pitch=116, centered at 1920 -> check idx of appid=1
        # Pressing '2' opens Settings directly on desktop; let's also try clicking tray if needed
        sess.key(b"2")
        sess.drain(0.6)
        try:
            wx, wy, ww, wh = sess.window(1)
        except AssertionError:
            # Fallback: click tray icon for Settings (idx 7: 1920/2 + 3.5*116)
            for idx in range(8):
                tx = int((1920 - 8 * 116) // 2 + idx * 116 + 58)
                sess.click(tx, 1020)
                sess.drain(0.3)
                try:
                    wx, wy, ww, wh = sess.window(1)
                    break
                except AssertionError:
                    pass
            else:
                raise

        print(f"PASS Settings window open at ({wx},{wy}) {ww}x{wh}", flush=True)
        # Window client area starts at y = wy + 48 (titlebar_h=48)
        cy = wy + 48

        # Click "Updates" in sidebar: iy = 60, row 6 -> ry = 60 + 252 + 19 = 331, rx = 100
        sess.click(wx + 100, cy + 331)
        sess.drain(0.6)

        # Capture Dark mode screenshot (ready state)
        dark_path = SHOTS / "updates_dark.png"
        sess.screenshot(dark_path)
        print(f"PASS Captured dark mode screenshot: {dark_path}", flush=True)

        # Click "Automatically check on start" toggle (prefy = 318, toggle at px+pw-42, y = 355)
        sbw = 224 if 224 <= ww // 3 else 176
        px = sbw + 24
        pw = ww - sbw - 48
        sess.click(wx + px + pw - 42, cy + 355)
        sess.drain(0.5)
        autock = struct.unpack("<Q", sess.mem(OTA_BASE + 40, 8))[0]
        assert autock == 1, f"Expected auto_check=1 after toggle click, got {autock}"
        print("PASS Automatically check on start toggle switched ON", flush=True)

        # Click "Check for updates" button (rx = px + 100, ry = 258)
        sess.click(wx + px + 100, cy + 258)
        sess.drain(0.6)
        ost, errc = struct.unpack("<QQ", sess.mem(OTA_BASE, 16))
        assert ost == 8 and errc == 1, f"Expected no-network error (state=8, err=1) in QEMU without NIC, got state={ost}, err={errc}"
        print("PASS Check for updates reported plain-English no-network error cleanly", flush=True)

        # Switch to Light theme: click Display (row 3 -> ry = 60 + 126 + 19 = 205)
        sess.click(wx + 100, cy + 205)
        sess.drain(0.5)
        # Click Light button (rx = px + pw - 70, ry = 292)
        sess.click(wx + px + pw - 70, cy + 292)
        sess.drain(0.5)
        # Click Updates again (ry = 331)
        sess.click(wx + 100, cy + 331)
        sess.drain(0.6)

        light_path = SHOTS / "updates_light.png"
        sess.screenshot(light_path)
        print(f"PASS Captured light mode screenshot: {light_path}", flush=True)
        print("BOREALIS_OTA_E2E_DONE: 5 passed, 0 failed", flush=True)
        return 0
    finally:
        sess.close()


if __name__ == "__main__":
    raise SystemExit(main())
