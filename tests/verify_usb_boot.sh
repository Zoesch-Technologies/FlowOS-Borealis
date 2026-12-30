#!/usr/bin/env bash
# This is a NO-SD kernel/firmware fallback emulation gate, not a USB or Wi-Fi certification.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path("scripts").resolve()))
from pack_wifi_firmware import *
from pack_astral_art import pack as pack_art
from pack_astral_audio import pack as pack_audio
raw = Path("build/pi4/kernel8.raw").read_bytes()
image = Path("build/kernel8.img").read_bytes()
fwdir = Path(Path("build/pi4/wifi-firmware-dir.txt").read_text().strip())
blobs = [(fwdir / n).read_bytes() for n in NAMES]
original = pack(raw, blobs)
assert image == pack_art(pack_audio(original, Path("assets/audio/Astral-Celestial-Hum-3.5s.wav").read_bytes()), Path("assets/borealis"), with_celestial=True), "kernel bundle differs from repository firmware or art"
assert image[:len(raw)] == raw
assert HEADER.unpack_from(image, OFFSET) == (MAGIC, 1, *(len(b) for b in blobs))
assert image[OFFSET + HEADER.size:len(original)] == b"".join(blobs)
for invalid in ((b"", blobs), (b"x" * (OFFSET-RESERVED_BSS+1), blobs), (raw, [b"x", blobs[1], blobs[2]])):
    try:
        pack(*invalid)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid bundle size accepted")
print("PASS: exact payload, header, memory bounds and invalid input checks")
PY
# QEMU injects the raw kernel; this does NOT emulate USB mass-storage boot.
python3 - <<'PYEOF'
import os, selectors, subprocess, time
from pathlib import Path
qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
base_cmd = [qemu, "-M", "raspi4b", "-kernel", "build/kernel8.img",
            "-display", "none", "-serial", "stdio", "-monitor", "none"]

def boot(name, extra, storage_markers):
    p = subprocess.Popen(base_cmd + extra, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = b""
    requested = False
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if p.poll() is not None:
                    log += p.stdout.read()
                    break
                for key, _ in sel.select(0.5):
                    data = os.read(key.fileobj.fileno(), 4096)
                    if data: log += data
                if b"READY_INTERACTIVE" in log and not requested:
                    p.stdin.write(b"2"); p.stdin.flush()
                    requested = True
                if b"VIEW_WIFI_SETTINGS_OK" in log: break
    finally:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
        Path(f"build/qemu-{name}.log").write_bytes(log)
    print(log.decode(errors="replace"))
    fwdir = Path(Path("build/pi4/wifi-firmware-dir.txt").read_text().strip())
    fw_size = (fwdir / "brcmfmac43455-sdio.bin").stat().st_size
    for marker in storage_markers + (f"FW_BIN={fw_size}".encode(), b"NVRAM_RAW=2074",
                   b"NVRAM_PACK=1748", b"CLM=2676", b"DESKTOP_RENDERED_OK",
                   b"READY_INTERACTIVE", b"INPUT_LOOP_READY", b"FB_DOUBLE_PAGE_READY", b"ASTRAL_SPLASH_RENDERED", b"ASTRAL_WALLPAPER_READY", b"ORIGINAL_HOME_RENDERED", b"VIEW_WIFI_SETTINGS_OK"):
        assert marker in log, f"{name}: missing marker {marker!r}"
    print(f"PASS: {name} kernel boot, exact Wi-Fi firmware and settings rendering")

boot("no-sd", [], (b"EMMC2_DEFERRED_USB", b"WIFI_BOOT_BUNDLE_OK", b"STAGE 04d: SDIO card response", b"OPTIONAL_PROBES_DEFERRED_USB"))
boot("with-sd", ["-drive", "file=build/flowos-pi4.img,if=sd,format=raw,snapshot=on",
                  "-device","loader,addr=0x00f00000,data=1431127377,data-len=4",
                  "-device","loader,addr=0x00f00004,data=1414743380,data-len=4"],
     (b"EMMC2_OK FAT32=1",))
print("Physical USB and Wi-Fi remain unverified.")
PYEOF
