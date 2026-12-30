#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4

# 1. Host Python checks: memory-map overlap rejection & OFL reserved-name enforcement
python3 - << 'PYTEST'
import sys
from pathlib import Path
sys.path.insert(0, "scripts")
import pack_borealis_ui as p

# Overlap must raise ValueError
try:
    p.check_memory_map([("a", 0xA00000, 0xD00001), ("b", 0xD00000, 0xE00000)])
    raise SystemExit("FAIL overlap not rejected")
except ValueError:
    print("PASS host overlap check rejects overlapping regions")

# Reserved Font Name must raise ValueError
try:
    p.verify_ofl_compliance(Path("assets/licenses"), "Comfortaa Bitmap")
    raise SystemExit("FAIL OFL reserved font name not rejected")
except ValueError:
    print("PASS host OFL check rejects Reserved Font Name")

p.verify_ofl_compliance(Path("assets/licenses"), p.CONVERTED_FONT_NAME)
print("PASS host OFL check accepts Borealis Sans with licence files")
PYTEST

# 2. Native ARM64 QEMU vectors with real packed BOREUI01 bundle
cat kernel/bcm2711_uart.flow kernel/bcm2711_fb.flow shared/flow_gfx_arm64.flow kernel/borealis_assets_pi4.flow tests/borealis_assets_vectors.flow > build/pi4/borealis_assets.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_assets.flow | tr -d ' '; cat build/pi4/borealis_assets.flow; } > build/pi4/borealis_assets.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_assets.in > build/pi4/borealis_assets.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_assets.hex || { grep FLOW_ERR build/pi4/borealis_assets.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_assets.hex > build/pi4/borealis_assets.raw
python3 scripts/pack_borealis_ui.py build/pi4/borealis_assets.raw assets/borealis-ui assets/licenses
timeout 10 "$QEMU_PI4" -M raspi4b -kernel build/pi4/borealis_assets.raw -display none -serial stdio -monitor none > build/pi4/borealis_assets.log 2>&1 || test "$?" = 124
cat build/pi4/borealis_assets.log
grep -q BOREALIS_ASSETS_DONE build/pi4/borealis_assets.log
test "$(grep -c '^PASS ' build/pi4/borealis_assets.log)" = 22
! grep -q '^FAIL ' build/pi4/borealis_assets.log
