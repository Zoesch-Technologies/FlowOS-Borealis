#!/usr/bin/env python3
"""Real-input QEMU capture for Borealis Wi-Fi, Sound & Diagnostics (Dark & Light)
plus test-only simulated Wi-Fi list/password/open/error captures (NOT in release builds)."""
import os, sys, time, socket, subprocess, tempfile, threading
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "verification" / "borealis-wifi-sound"
OUT.mkdir(parents=True, exist_ok=True)
QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
FLOW_DIR = Path(os.environ["FLOW_DIR"])
LOGS = {}
MONITOR = {}

def drain(ser, proc, mon):
    data = bytearray()
    LOGS[ser] = data
    while True:
        try:
            import select
            r, _, _ = select.select([ser], [], [], 0.2)
            if r:
                chunk = ser.recv(65536)
                if not chunk:
                    break
                data.extend(chunk)
            elif proc.poll() is not None:
                break
        except (OSError, ValueError):
            break


def start_qemu(kernel_path: Path):
    td = tempfile.TemporaryDirectory()
    mon_sock = Path(td.name) / "mon.sock"
    ser_sock = Path(td.name) / "ser.sock"
    cmd = [
        QEMU, "-M", "raspi4b", "-kernel", str(kernel_path),
        "-display", "none",
        "-serial", f"unix:{ser_sock},server=on,wait=off",
        "-monitor", f"unix:{mon_sock},server=on,wait=off",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # Wait for sockets
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if ser_sock.exists() and mon_sock.exists():
            break
        if proc.poll() is not None:
            raise RuntimeError(f"QEMU exited early: {proc.stdout.read().decode(errors='replace')}")
        time.sleep(0.05)
    ser = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ser.connect(str(ser_sock))
    mon = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    mon.connect(str(mon_sock))
    mon.setblocking(False)
    threading.Thread(target=drain, args=(ser, proc, mon), daemon=True).start()
    monlog = bytearray()
    def drain_mon():
        import select
        while proc.poll() is None:
            try:
                r, _, _ = select.select([mon], [], [], 0.2)
                if r:
                    chunk = mon.recv(65536)
                    if not chunk:
                        break
                    monlog.extend(chunk)
            except (OSError, ValueError):
                break
    threading.Thread(target=drain_mon, daemon=True).start()
    MONITOR[mon] = monlog
    return td, proc, ser, mon

def wait_serial(ser, needle: bytes, timeout=90.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        buf = bytes(LOGS[ser])
        if needle in buf:
            return buf
        time.sleep(0.05)
    raise RuntimeError(f"Timeout waiting for {needle!r}; got tail: {bytes(LOGS[ser])[-1200:]!r}")

def send_ser(ser, data: bytes, delay=0.35):
    ser.sendall(data)
    time.sleep(delay)

def type_text(ser, data: bytes):
    for c in data:
        ser.sendall(bytes([c]))
        time.sleep(0.06)
    time.sleep(0.5)

def click(ser, x: int, y: int, delay=0.45):
    send_ser(ser, f"\x1b[<0;{x};{y}M".encode(), delay=0.12)
    send_ser(ser, f"\x1b[<0;{x};{y}m".encode(), delay=delay)

def screendump(mon, out_png: Path):
    with tempfile.TemporaryDirectory() as td:
        ppm = Path(td) / "screen.ppm"
        error = None
        for attempt in range(3):
            ppm.unlink(missing_ok=True)
            mon.sendall(f"screendump {ppm}\n".encode())
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if ppm.exists() and ppm.stat().st_size > 100000:
                    try:
                        with Image.open(ppm) as src:
                            src.load()
                            raw = ppm.read_bytes()
                            # PPM pixels must be complete before converting.
                            if len(raw) < src.size[0] * src.size[1] * 3:
                                time.sleep(0.1)
                                continue
                            im = src.convert("RGB")
                        if out_png.name.startswith("sim-"):
                            draw = ImageDraw.Draw(im)
                            text = "SIMULATED TEST DATA - not a real Wi-Fi scan"
                            try:
                                font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24)
                            except OSError:
                                font = ImageFont.load_default()
                            tw = draw.textlength(text, font=font)
                            x = (im.width - tw) / 2
                            y = im.height - 190
                            draw.rounded_rectangle((x-16, y-8, x+tw+16, y+36), radius=8, fill=(20,20,20))
                            draw.text((x, y), text, font=font, fill=(255,255,255))
                        im.save(out_png)
                        print(f"CAPTURED {im.size[0]}x{im.size[1]} -> {out_png.relative_to(ROOT)}", flush=True)
                        return
                    except OSError as e:
                        error = e
                time.sleep(0.1)
        logs = "\n".join(bytes(v)[-1200:].decode(errors="replace") for v in LOGS.values())
        raise RuntimeError(f"Screenshot failed: {out_png.name}; monitor={bytes(MONITOR.get(mon,b''))[-1000:]!r}; serial={logs!r}; error={error}")

def stop_qemu(td, proc, ser, mon):
    try: ser.close()
    except Exception: pass
    try: mon.close()
    except Exception: pass
    proc.terminate()
    try: proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    td.cleanup()

def verify_uncached_boot():
    td, proc, ser, mon = start_qemu(ROOT / "build" / "kernel8-uncached.img")
    try:
        log = wait_serial(ser, b"INPUT_LOOP_READY", timeout=120.0)
        assert b"MMU_CACHE_DISABLED_BY_BUILD" in log, "Expected uncached marker"
        assert b"BOREALIS_WM_READY" in log, "Expected BOREALIS_WM_READY"
        print("UNCACHED_KERNEL_BOOT_OK")
    finally:
        stop_qemu(td, proc, ser, mon)

def capture_real_kernel():
    td, proc, ser, mon = start_qemu(ROOT / "build" / "kernel8.img")
    try:
        log = wait_serial(ser, b"INPUT_LOOP_READY", timeout=90.0)
        assert b"MMU_CACHE_ENABLED" in log, "Expected MMU_CACHE_ENABLED"
        assert b"BOREALIS_WM_READY" in log, "Expected BOREALIS_WM_READY"
        print("CACHED_KERNEL_BOOT_OK")
        time.sleep(0.4)

        # Open Settings via real click on Settings tray icon (slot 6 of 8 at 1920x1080 or 1280x720)
        # First detect screen size with a quick probe or just press '2' -> wait: let's check tray / top-right Quick Settings!
        # Actually, clicking Quick Settings top-right or sending '2' — let's check screendump size first!
        probe = OUT / "_probe.png"
        screendump(mon, probe)
        w, h = Image.open(probe).size
        probe.unlink(missing_ok=True)
        print(f"Framebuffer size: {w}x{h}")

        # Open Quick Settings (top-right: sw-50, 22), then click Wi-Fi tile (sw-396+80, 44+10+45)
        click(ser, w - 50, 22, delay=0.5)
        screendump(mon, OUT / "quick-settings-dark.png")
        click(ser, w - 396 + 80, 44 + 10 + 45, delay=0.6)
        screendump(mon, OUT / "wifi-dark.png")

        # Settings window default geometry:
        # sw=w, sh=h; default_w = min(1060, w-80), default_h = min(720, h-172)
        # cidx=0 -> wx = max(48, (w - ww)//2 - 110), wy = 82
        ww = min(1060, w - 80)
        wh = min(720, h - 172)
        wx = max(48, (w - ww) // 2 - 110)
        wy = 82
        th = 48
        # Sidebar tabs: rx=80, ry = 60 + tab*42 + 18 (tabs 0..5); tab 8 (Fonts): ry = 60 + 7*42 + 18; tab 6 (Diagnostics): ry = 430
        def click_tab(tab_idx):
            ry = 430 if tab_idx == 6 else (60 + tab_idx * 42 + 18)
            click(ser, wx + 1 + 80, wy + th + ry, delay=0.55)

        # Tab 2: Sound -> click Test startup sound button, then capture
        click_tab(2)
        sbw = 176 if 224 > ww // 3 else 224
        px = sbw + 24
        # Click "Test startup sound" (rx = px + 100, ry = 220)
        click(ser, wx + 1 + px + 100, wy + th + 220, delay=1.5)
        screendump(mon, OUT / "sound-dark.png")

        # Tab 6: Diagnostics (Dark)
        click_tab(6)
        screendump(mon, OUT / "diagnostics-dark.png")

        # Switch to Light mode via Quick Settings -> Appearance toggle
        click(ser, w - 50, 22, delay=0.45)
        click(ser, w - 396 + 80, 44 + 10 + 125, delay=0.55)
        # Close Quick Settings by clicking outside (or click Settings window)
        click(ser, wx + 100, wy + 24, delay=0.45)

        # Diagnostics (Light)
        screendump(mon, OUT / "diagnostics-light.png")

        # Sound (Light): stop playback and show the resulting state
        click_tab(2)
        click(ser, wx + 1 + px + 299, wy + th + 220, delay=0.7)
        screendump(mon, OUT / "sound-light.png")

        # Wi-Fi (Light)
        click_tab(0)
        screendump(mon, OUT / "wifi-light.png")
    finally:
        stop_qemu(td, proc, ser, mon)

def build_and_capture_simulated():
    # Test-only simulated Wi-Fi build (NEVER in release builds!)
    sim_dir = ROOT / "build" / "borealis-wifi-sound"
    sim_dir.mkdir(parents=True, exist_ok=True)
    src = (ROOT / "build" / "pi4" / "kernel_pi4_all.flow").read_text()
    # Inject a test-only simulated network list right after bwm attach services (ONLY in this temp test kernel)
    hook = "Run bwm attach services with wifi st, eth st, appbase, arm mem, board rev, fullusb st"
    assert hook in src
    sim_inject = hook + """
                # TEST-ONLY SIMULATED WI-FI DATA (NOT IN RELEASE BUILDS)
                Run mem write u64 with (wifi st plus 104), 6
                Run mem write u64 with (scan st plus 0), 2
                Run mem write u64 with (scan st plus 8), 7
                Run mem write u64 with (scan st plus 24), 1
                # Net 0: Studio-5G (WPA2, -48 dBm)
                Set srec to scan st plus 256
                Run mem write u64 with srec, 9
                Run mem write u8 with (srec plus 8), 83
                Run mem write u8 with (srec plus 9), 116
                Run mem write u8 with (srec plus 10), 117
                Run mem write u8 with (srec plus 11), 100
                Run mem write u8 with (srec plus 12), 105
                Run mem write u8 with (srec plus 13), 111
                Run mem write u8 with (srec plus 14), 45
                Run mem write u8 with (srec plus 15), 53
                Run mem write u8 with (srec plus 16), 71
                Run mem write u64 with (srec plus 48), (0 minus 48)
                Run mem write u64 with (srec plus 56), 2
                # Net 1: Home-WiFi (WPA2, -60 dBm)
                Set srec to scan st plus 256 plus 128
                Run mem write u64 with srec, 9
                Run mem write u8 with (srec plus 8), 72
                Run mem write u8 with (srec plus 9), 111
                Run mem write u8 with (srec plus 10), 109
                Run mem write u8 with (srec plus 11), 101
                Run mem write u8 with (srec plus 12), 45
                Run mem write u8 with (srec plus 13), 87
                Run mem write u8 with (srec plus 14), 105
                Run mem write u8 with (srec plus 15), 70
                Run mem write u8 with (srec plus 16), 105
                Run mem write u64 with (srec plus 48), (0 minus 60)
                Run mem write u64 with (srec plus 56), 2
                # Net 2: Cafe-Guest (Open, -65 dBm)
                Set srec to scan st plus 256 plus 256
                Run mem write u64 with srec, 10
                Run mem write u8 with (srec plus 8), 67
                Run mem write u8 with (srec plus 9), 97
                Run mem write u8 with (srec plus 10), 102
                Run mem write u8 with (srec plus 11), 101
                Run mem write u8 with (srec plus 12), 45
                Run mem write u8 with (srec plus 13), 71
                Run mem write u8 with (srec plus 14), 117
                Run mem write u8 with (srec plus 15), 101
                Run mem write u8 with (srec plus 16), 115
                Run mem write u8 with (srec plus 17), 116
                Run mem write u64 with (srec plus 48), (0 minus 65)
                Run mem write u64 with (srec plus 56), 1
                # Net 3: Lab-Mesh (WPA2, -72 dBm)
                Set srec to scan st plus 256 plus 384
                Run mem write u64 with srec, 8
                Run mem write u8 with (srec plus 8), 76
                Run mem write u8 with (srec plus 9), 97
                Run mem write u8 with (srec plus 10), 98
                Run mem write u8 with (srec plus 11), 45
                Run mem write u8 with (srec plus 12), 77
                Run mem write u8 with (srec plus 13), 101
                Run mem write u8 with (srec plus 14), 115
                Run mem write u8 with (srec plus 15), 104
                Run mem write u64 with (srec plus 48), (0 minus 72)
                Run mem write u64 with (srec plus 56), 2
                # Net 4: Garage-IoT (WPA2, -82 dBm)
                Set srec to scan st plus 256 plus 512
                Run mem write u64 with srec, 10
                Run mem write u8 with (srec plus 8), 71
                Run mem write u8 with (srec plus 9), 97
                Run mem write u8 with (srec plus 10), 114
                Run mem write u8 with (srec plus 11), 97
                Run mem write u8 with (srec plus 12), 103
                Run mem write u8 with (srec plus 13), 101
                Run mem write u8 with (srec plus 14), 45
                Run mem write u8 with (srec plus 15), 73
                Run mem write u8 with (srec plus 16), 111
                Run mem write u8 with (srec plus 17), 84
                Run mem write u64 with (srec plus 48), (0 minus 82)
                Run mem write u64 with (srec plus 56), 2
                # Net 5: Office-North (WPA2, -68 dBm)
                Set srec to scan st plus 256 plus 640
                Run mem write u64 with srec, 12
                Run mem write u8 with (srec plus 8), 79
                Run mem write u8 with (srec plus 9), 102
                Run mem write u8 with (srec plus 10), 102
                Run mem write u8 with (srec plus 11), 105
                Run mem write u8 with (srec plus 12), 99
                Run mem write u8 with (srec plus 13), 101
                Run mem write u8 with (srec plus 14), 45
                Run mem write u8 with (srec plus 15), 78
                Run mem write u8 with (srec plus 16), 111
                Run mem write u8 with (srec plus 17), 114
                Run mem write u8 with (srec plus 18), 116
                Run mem write u8 with (srec plus 19), 104
                Run mem write u64 with (srec plus 48), (0 minus 68)
                Run mem write u64 with (srec plus 56), 2
                # Net 6: Lobby-Open (Open, -75 dBm)
                Set srec to scan st plus 256 plus 768
                Run mem write u64 with srec, 10
                Run mem write u8 with (srec plus 8), 76
                Run mem write u8 with (srec plus 9), 111
                Run mem write u8 with (srec plus 10), 98
                Run mem write u8 with (srec plus 11), 98
                Run mem write u8 with (srec plus 12), 121
                Run mem write u8 with (srec plus 13), 45
                Run mem write u8 with (srec plus 14), 79
                Run mem write u8 with (srec plus 15), 112
                Run mem write u8 with (srec plus 16), 101
                Run mem write u8 with (srec plus 17), 110
                Run mem write u64 with (srec plus 48), (0 minus 75)
                Run mem write u64 with (srec plus 56), 1
"""
    sim_flow = sim_dir / "sim_kernel.flow"
    sim_flow.write_text(src.replace(hook, sim_inject, 1))
    lines = sim_flow.read_text().count("\n")
    sim_in = sim_dir / "sim_kernel.in"
    sim_in.write_text(f"arm64-pi4\n1\n{lines}\n" + sim_flow.read_text())
    sim_hex = sim_dir / "sim_kernel.hex"
    with sim_in.open("rb") as fi, sim_hex.open("wb") as fo:
        subprocess.run([str(ROOT / "build" / "bin" / "flowc_pi4")], stdin=fi, stdout=fo, check=True, env={})
    sim_raw = sim_dir / "sim_kernel.raw"
    with sim_hex.open("rb") as fi, sim_raw.open("wb") as fo:
        subprocess.run([str(FLOW_DIR / "build" / "hex2bin"), "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"], stdin=fi, stdout=fo, check=True)
    sim_img = sim_dir / "sim_kernel8.img"
    subprocess.run(["python3", str(ROOT / "scripts" / "pack_wifi_firmware.py"), str(sim_raw), "firmware/test-supplicant", str(sim_img)], check=True)
    subprocess.run(["python3", str(ROOT / "scripts" / "pack_astral_audio.py"), str(sim_img), "assets/audio/Astral-Celestial-Hum-3.5s.wav"], check=True)
    subprocess.run(["python3", str(ROOT / "scripts" / "pack_astral_art.py"), str(sim_img), "assets/borealis"], check=True)
    subprocess.run(["python3", str(ROOT / "scripts" / "pack_borealis_ui.py"), str(sim_img), "assets/borealis-ui", "assets/licenses"], check=True)

    td, proc, ser, mon = start_qemu(sim_img)
    try:
        wait_serial(ser, b"INPUT_LOOP_READY", timeout=90.0)
        time.sleep(0.35)
        probe = OUT / "_probe2.png"
        screendump(mon, probe)
        w, h = Image.open(probe).size
        probe.unlink(missing_ok=True)
        ww = min(1060, w - 80)
        wh = min(720, h - 172)
        wx = max(48, (w - ww) // 2 - 110)
        wy = 82
        th = 48
        sbw = 176 if 224 > ww // 3 else 224
        px = sbw + 24

        # Open Quick Settings -> click Wi-Fi tile to open Settings > Wi-Fi
        click(ser, w - 50, 22, delay=0.45)
        click(ser, w - 396 + 80, 44 + 10 + 45, delay=0.6)
        screendump(mon, OUT / "sim-wifi-list-dark.png")

        # Click Row 0 (Studio-5G, WPA2) -> Password entry screen, type 10 chars (masked)
        click(ser, wx + 1 + px + 120, wy + th + 254 + 20, delay=0.5)
        type_text(ser, b"MyPass1234")
        screendump(mon, OUT / "sim-wifi-password-dark.png")

        # Press Esc to cancel back to list
        send_ser(ser, b"\x1b", delay=0.45)

        # Click Row 2 (Cafe-Guest, Open) -> Explicit Open Network Confirmation
        click(ser, wx + 1 + px + 120, wy + th + 254 + 2 * 64 + 20, delay=0.5)
        screendump(mon, OUT / "sim-wifi-open-confirm-dark.png")

        # Cancel back to list, switch to Light mode, capture Light list
        send_ser(ser, b"\x1b", delay=0.45)
        click(ser, w - 50, 22, delay=0.45)
        click(ser, w - 396 + 80, 44 + 10 + 125, delay=0.55)
        click(ser, wx + 100, wy + 24, delay=0.45)
        screendump(mon, OUT / "sim-wifi-list-light.png")

        # Light-mode password and open-network confirmation
        click(ser, wx + 1 + px + 120, wy + th + 254 + 20, delay=0.5)
        type_text(ser, b"MyPass1234")
        screendump(mon, OUT / "sim-wifi-password-light.png")
        click(ser, wx + 1 + px + 162 + 40, wy + th + 200 + 176 + 18, delay=0.5)

        click(ser, wx + 1 + px + 120, wy + th + 254 + 2 * 64 + 20, delay=0.5)
        screendump(mon, OUT / "sim-wifi-open-confirm-light.png")
        click(ser, wx + 1 + px + 204 + 40, wy + th + 200 + 164 + 18, delay=0.5)

        # Switch back to Dark, click Scan on simulated kernel (no physical radio -> real scan error path!)
        click(ser, w - 50, 22, delay=0.45)
        click(ser, w - 396 + 80, 44 + 10 + 125, delay=0.55)
        click(ser, wx + 100, wy + 24, delay=0.45)
        pw = ww - sbw - 48
        click(ser, wx + 1 + px + pw - 70, wy + th + 210 + 15, delay=1.2)
        screendump(mon, OUT / "sim-wifi-error-dark.png")
        click(ser, w - 50, 22, delay=0.45)
        click(ser, w - 396 + 80, 44 + 10 + 125, delay=0.55)
        click(ser, wx + 100, wy + 24, delay=0.45)
        screendump(mon, OUT / "sim-wifi-error-light.png")
    finally:
        stop_qemu(td, proc, ser, mon)

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "all":
        verify_uncached_boot()
    if mode in ("all", "real"):
        capture_real_kernel()
    if mode in ("all", "sim"):
        build_and_capture_simulated()
    print("ALL_CAPTURES_DONE")
