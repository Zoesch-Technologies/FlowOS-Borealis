#!/usr/bin/env bash
# Test the real native ARM64 WPA2 key derivation against Python's reference.
# This does not access a radio, Wi-Fi credentials or any network.
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
mkdir -p build/pi4
cat crypto/sha3.flow crypto/sha256.flow crypto/wpa2_psk.flow \
    kernel/bcm2711_uart.flow tests/wpa2_vectors.flow > build/pi4/wpa2-vector.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/wpa2-vector.flow | tr -d ' '; cat build/pi4/wpa2-vector.flow; } > build/pi4/wpa2-vector.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/wpa2-vector.in > build/pi4/wpa2-vector.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/wpa2-vector.hex
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/wpa2-vector.hex > build/pi4/wpa2-vector.img
python3 - <<'PYEOF'
import hashlib, os, selectors, subprocess, time
from pathlib import Path
qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
cmd = [qemu, "-M", "raspi4b", "-kernel", "build/pi4/wpa2-vector.img",
       "-display", "none", "-serial", "stdio", "-monitor", "none"]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
log = b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if p.poll() is not None:
                log += p.stdout.read()
                break
            for key, _ in sel.select(0.5):
                data = os.read(key.fileobj.fileno(), 4096)
                if data: log += data
            if b"VECTOR_DONE" in log: break
finally:
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
    Path("build/qemu-wpa2-vector.log").write_bytes(log)
print(log.decode(errors="replace"))
expected = [b"SHA1=" + hashlib.sha1(b"abc").hexdigest().upper().encode(),
            b"PMK=" + hashlib.pbkdf2_hmac("sha1", b"password", b"IEEE", 4096, 32).hex().upper().encode(),
            b"STATUS=1", b"INVALID=0", b"VECTOR_DONE"]
for marker in expected:
    assert marker in log, f"missing reference value: {marker!r}"
print("PASS: native ARM64 SHA-1 and WPA2 PMK match reference; short passphrase rejected")
PYEOF
