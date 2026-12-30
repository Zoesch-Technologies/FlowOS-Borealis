#!/usr/bin/env python3
"""
Reusable FlowOS 2 Borealis 1080p demo video capture script.

Boots a given kernel (--kernel) or disk image (--image) in QEMU (-M raspi4b),
drives the desktop with smooth real SGR mouse and keyboard input, draws a crisp
pointer at the exact injected (mx, my) coordinates on every frame, and encodes
a 45-60 second 1080p H.264 MP4 video with ffmpeg.

Usage:
  python3 scripts/capture_borealis_demo.py \
      --kernel build/kernel8.img \
      --out /workspace/astral-review/borealis-stage2-shots/borealis-stage2-demo.mp4
"""
import argparse
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from PIL import Image, ImageDraw


def draw_cursor(im: Image.Image, x: int, y: int) -> None:
    """Draw a crisp 24px vector arrow cursor at the exact injected (x, y)."""
    draw = ImageDraw.Draw(im, "RGBA")
    # Drop shadow offset (+2, +2)
    shadow = [
        (x + 2, y + 2),
        (x + 2, y + 25),
        (x + 8, y + 19),
        (x + 13, y + 28),
        (x + 16, y + 26),
        (x + 11, y + 17),
        (x + 19, y + 17),
    ]
    draw.polygon(shadow, fill=(0, 0, 0, 120))
    # Dark outline + white arrow fill
    pts = [
        (x, y),
        (x, y + 23),
        (x + 6, y + 17),
        (x + 11, y + 26),
        (x + 14, y + 24),
        (x + 9, y + 15),
        (x + 17, y + 15),
    ]
    draw.polygon(pts, fill=(255, 255, 255, 255), outline=(12, 18, 32, 255))


def ease_in_out(t: float) -> float:
    return 3 * t * t - 2 * t * t * t


class BorealisDemoRecorder:
    def __init__(self, kernel: str | None, image: str | None, qemu_bin: str, fps: int, frames_dir: str):
        self.fps = fps
        self.frames_dir = frames_dir
        self.frame_idx = 0
        self.mx = 960
        self.my = 540
        self.tmp_ppm = os.path.join(frames_dir, "_cur.ppm")
        self.qmp_path = os.path.join(frames_dir, "qmp.sock")
        self.ser_path = os.path.join(frames_dir, "ser.sock")

        cmd = [
            qemu_bin, "-M", "raspi4b",
            "-display", "none",
            "-serial", f"unix:{self.ser_path},server=on,wait=off",
            "-qmp", f"unix:{self.qmp_path},server=on,wait=off",
            "-monitor", "none",
        ]
        if kernel:
            cmd += ["-kernel", kernel]
        if image:
            cmd += ["-drive", f"file={image},if=sd,format=raw"]

        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while (not os.path.exists(self.qmp_path) or not os.path.exists(self.ser_path)) and time.time() - t0 < 15:
            time.sleep(0.1)

        self.qmp = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.qmp.connect(self.qmp_path)
        self.qmp.settimeout(15)
        self.qmp_r = self.qmp.makefile("rb")
        self.qmp_r.readline()
        self.qmp_cmd({"execute": "qmp_capabilities"})

        self.ser = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.ser.connect(self.ser_path)
        self.ser.settimeout(0.05)

    def qmp_cmd(self, obj: dict) -> dict:
        self.qmp.sendall((json.dumps(obj) + "\n").encode())
        while True:
            line = self.qmp_r.readline()
            if not line:
                raise RuntimeError("QMP socket closed unexpectedly")
            msg = json.loads(line.decode())
            if "return" in msg or "error" in msg:
                return msg

    def drain(self) -> None:
        try:
            while self.ser.recv(4096):
                pass
        except Exception:
            pass

    def wait_desktop(self, settle_s: float = 7.5) -> None:
        t0 = time.time()
        buf = b""
        while time.time() - t0 < 15.0:
            try:
                chunk = self.ser.recv(4096)
                if chunk:
                    buf += chunk
                    if b"FB_OK" in buf:
                        break
            except socket.timeout:
                pass
        time.sleep(settle_s)
        self.drain()
        # Nudge pointer to center to wake desktop render if idle
        self._send_raw(f"\x1b[<35;{self.mx};{self.my}M".encode())
        time.sleep(0.3)
        self.drain()

    def _send_raw(self, data: bytes) -> None:
        self.ser.sendall(data)

    def capture_frame(self, repeat: int = 1) -> None:
        self.qmp_cmd({"execute": "screendump", "arguments": {"filename": self.tmp_ppm}})
        im = Image.open(self.tmp_ppm).convert("RGB")
        draw_cursor(im, self.mx, self.my)
        first_path = os.path.join(self.frames_dir, f"frame_{self.frame_idx:05d}.png")
        im.save(first_path, compress_level=1)
        self.frame_idx += 1
        for _ in range(repeat - 1):
            dup_path = os.path.join(self.frames_dir, f"frame_{self.frame_idx:05d}.png")
            os.link(first_path, dup_path)
            self.frame_idx += 1

    def hold(self, seconds: float) -> None:
        n = max(1, int(round(seconds * self.fps)))
        self.capture_frame(repeat=n)

    def move_to(self, tx: int, ty: int, duration: float = 0.65) -> None:
        steps = max(3, int(round(duration * self.fps)))
        sx, sy = self.mx, self.my
        for i in range(1, steps + 1):
            t = ease_in_out(i / steps)
            nx = int(round(sx + (tx - sx) * t))
            ny = int(round(sy + (ty - sy) * t))
            self.mx, self.my = nx, ny
            self._send_raw(f"\x1b[<35;{nx};{ny}M".encode())
            time.sleep(0.025)
            self.drain()
            self.capture_frame(1)

    def click(self, tx: int, ty: int, move_s: float = 0.55, hold_after: float = 0.45) -> None:
        self.move_to(tx, ty, duration=move_s)
        self._send_raw(f"\x1b[<0;{tx};{ty}M".encode())
        time.sleep(0.06)
        self.capture_frame(1)
        self._send_raw(f"\x1b[<0;{tx};{ty}m".encode())
        time.sleep(0.18)
        self.drain()
        self.hold(hold_after)

    def drag(self, sx: int, sy: int, tx: int, ty: int, move_s: float = 0.45, drag_s: float = 0.9, pause_before_release: float = 0.35, hold_after: float = 0.5) -> None:
        self.move_to(sx, sy, duration=move_s)
        self._send_raw(f"\x1b[<0;{sx};{sy}M".encode())
        time.sleep(0.06)
        self.capture_frame(1)
        steps = max(4, int(round(drag_s * self.fps)))
        for i in range(1, steps + 1):
            t = ease_in_out(i / steps)
            nx = int(round(sx + (tx - sx) * t))
            ny = int(round(sy + (ty - sy) * t))
            self.mx, self.my = nx, ny
            # SGR button-0 motion is 32
            self._send_raw(f"\x1b[<32;{nx};{ny}M".encode())
            time.sleep(0.035)
            self.drain()
            self.capture_frame(1)
        if pause_before_release > 0:
            self.hold(pause_before_release)
        self._send_raw(f"\x1b[<0;{tx};{ty}m".encode())
        time.sleep(0.22)
        self.drain()
        self.hold(hold_after)

    def type_text(self, text: str, per_char_frames: int = 2) -> None:
        for ch in text:
            self._send_raw(ch.encode())
            time.sleep(0.04)
            self.drain()
            self.capture_frame(repeat=per_char_frames)

    def send_key(self, data: bytes, wait_s: float = 0.25, hold_after: float = 0.45) -> None:
        self._send_raw(data)
        time.sleep(wait_s)
        self.drain()
        self.hold(hold_after)

    def close(self) -> None:
        for obj in (self.qmp_r, self.qmp, self.ser):
            try:
                obj.close()
            except Exception:
                pass
        self.proc.terminate()
        try:
            self.proc.wait(timeout=4)
        except Exception:
            self.proc.kill()


def run_demo_choreography(rec: BorealisDemoRecorder) -> None:
    # 1. Desktop (Dark aurora, top bar, bottom dock)
    rec.hold(3.0)

    # 2. Start menu + live type-to-search ('not' -> Notes)
    rec.click(64, 22, move_s=0.65, hold_after=0.8)
    rec.type_text("not", per_char_frames=3)
    rec.hold(0.6)
    rec.send_key(b"\r", wait_s=0.35, hold_after=0.7)

    # 3. Notes typing (Notes opens at cidx=0: x=420, y=82, w=860, h=620)
    rec.type_text("FlowOS 2 Borealis - real input demo!", per_char_frames=1)
    rec.hold(1.3)

    # 4. Drag & Snap Notes to left half (title bar at (800, 106) -> left edge (8, 360))
    rec.drag(800, 106, 8, 360, move_s=0.45, drag_s=0.85, pause_before_release=0.55, hold_after=0.7)

    # 5. Open several more windows: Calculator (via Start) & FlowCode (via dock)
    rec.click(64, 22, move_s=0.55, hold_after=0.45)
    rec.type_text("calc", per_char_frames=2)
    rec.send_key(b"\r", wait_s=0.35, hold_after=0.6)

    # Snap Calculator to right half (cidx=1: w=420, x=(1920-420)/2-110+44=684, y=120 -> title at (860, 144))
    rec.drag(860, 144, 1912, 360, move_s=0.45, drag_s=0.85, pause_before_release=0.55, hold_after=0.7)

    # Open FlowCode from Start search
    rec.click(64, 22, move_s=0.55, hold_after=0.4)
    rec.type_text("code", per_char_frames=2)
    rec.send_key(b"\r", wait_s=0.4, hold_after=0.7)

    # 6. Resize, Maximize, Unmaximize, Minimize FlowCode
    # FlowCode at cidx=2: w=1140, h=740, x=(1920-1140)/2-110+88=368, y=82+76=158
    # Bottom-right corner: (368+1140-4, 158+740-4) = (1504, 894)
    rec.drag(1504, 894, 1340, 780, move_s=0.55, drag_s=0.75, pause_before_release=0.1, hold_after=0.6)

    # Maximize button after resize (x=368, new w=976 -> max button at x+w-72 = 1272, y+24 = 182)
    rec.click(1272, 182, move_s=0.45, hold_after=1.5)

    # Unmaximize (top-right maximized: x=0, w=1920 -> max button at 1920-72=1848, y=44+24=68)
    rec.click(1848, 68, move_s=0.5, hold_after=0.7)

    # Minimize FlowCode (min button at 1272-48=1224, y=182)
    rec.click(1224, 182, move_s=0.4, hold_after=0.9)

    # === FILES SCENE (replace or expand when windowed Files merges) ===
    # Click Files icon on bottom dock (slot 0 of 8 centered at 116px pitch: x=553, y=1008)
    rec.click(553, 1008, move_s=0.65, hold_after=3.0)
    # Press Esc to return from current full-screen Files to Borealis desktop
    rec.send_key(b"\x1b", wait_s=0.4, hold_after=0.7)
    # === END FILES SCENE ===

    # 7. Settings (open via dock slot 6: x=1249, y=1008; explore Display & About)
    rec.click(1249, 1008, move_s=0.55, hold_after=0.9)
    # Settings at cidx=3: w=1060, h=720, x=(1920-1060)/2-110+132=452, y=82+114=196
    # Sidebar Display item (~x=550, y=380), About item (~x=550, y=460)
    rec.click(550, 380, move_s=0.45, hold_after=1.2)
    rec.click(550, 460, move_s=0.4, hold_after=1.1)

    # 8. Switch live to Light mode via Quick Settings (top-right status icons -> Appearance toggle)
    rec.click(1860, 22, move_s=0.65, hold_after=0.75)
    rec.click(1624, 183, move_s=0.4, hold_after=1.2)
    rec.send_key(b"\x1b", wait_s=0.3, hold_after=1.4)

    # Open Light Start menu briefly, dismiss, and sweep across Light aurora desktop
    rec.click(64, 22, move_s=0.65, hold_after=1.4)
    rec.send_key(b"\x1b", wait_s=0.3, hold_after=1.2)
    rec.move_to(1180, 540, duration=0.8)
    rec.hold(3.5)


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture a 45-60s 1080p FlowOS 2 Borealis demo video via real input.")
    ap.add_argument("--kernel", help="Path to Pi 4 kernel image (e.g. build/kernel8.img)")
    ap.add_argument("--image", help="Path to Pi 4 SD/USB disk image (optional)")
    ap.add_argument("--out", default="/workspace/astral-review/borealis-stage2-shots/borealis-stage2-demo.mp4",
                    help="Output MP4 path")
    ap.add_argument("--fps", type=int, default=15, help="Output video FPS (default: 15)")
    ap.add_argument("--qemu", default=os.environ.get("QEMU_PI4", "qemu-system-aarch64"), help="QEMU binary")
    args = ap.parse_args()

    if not args.kernel and not args.image:
        ap.error("Provide --kernel and/or --image")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    frames_dir = tempfile.mkdtemp(prefix="borealis_demo_")
    rec = BorealisDemoRecorder(args.kernel, args.image, args.qemu, args.fps, frames_dir)
    try:
        print(f"Booting FlowOS 2 Borealis in QEMU ({args.kernel or args.image})...")
        rec.wait_desktop(settle_s=7.5)
        print("Desktop ready — recording real-input demo choreography...")
        run_demo_choreography(rec)
        dur = rec.frame_idx / float(args.fps)
        print(f"Captured {rec.frame_idx} frames ({dur:.1f}s @ {args.fps} fps). Encoding MP4...")
    finally:
        rec.close()

    ff = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-framerate", str(args.fps),
        "-i", os.path.join(frames_dir, "frame_%05d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "medium", "-crf", "20", "-movflags", "+faststart",
        args.out,
    ]
    subprocess.run(ff, check=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"Wrote demo video: {args.out} ({os.path.getsize(args.out)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
