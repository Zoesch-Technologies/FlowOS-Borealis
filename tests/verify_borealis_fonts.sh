#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:=/workspace/astral-review/flow-90cf4f2}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4

if [ ! -x build/bin/flowc_pi4 ]; then
    cat compiler/frontend.flow compiler/checker.flow compiler/native_arm64.flow compiler/pi4_driver.flow > compiler/flowc_pi4.flow
    { printf 'native-x64\n1\n'; wc -l < compiler/flowc_pi4.flow | tr -d ' '; cat compiler/flowc_pi4.flow; } > build/pi4/flowc_pi4.in
    env -i PATH="" "$FLOW_DIR/bootstrap/linux-x86_64/flowc_native" < build/pi4/flowc_pi4.in > build/pi4/flowc_pi4.hex
    "$FLOW_DIR/build/hex2bin" FLOW_ELF_HEX_BEGIN FLOW_ELF_HEX_END < build/pi4/flowc_pi4.hex > build/bin/flowc_pi4
    chmod +x build/bin/flowc_pi4
fi

cat     kernel/bcm2711_uart.flow     kernel/bcm2711_fb.flow     shared/flow_gfx_arm64.flow     kernel/borealis_assets_pi4.flow     kernel/borealis_block_pi4.flow     kernel/borealis_exfat_pi4.flow     kernel/borealis_fat32_lfn_pi4.flow     kernel/borealis_fonts_pi4.flow     tests/borealis_fonts_vectors.flow     > build/pi4/borealis_fonts_test.flow

{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_fonts_test.flow | tr -d ' '; cat build/pi4/borealis_fonts_test.flow; } > build/pi4/borealis_fonts_test.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_fonts_test.in > build/pi4/borealis_fonts_test.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_fonts_test.hex || { grep FLOW_ERR build/pi4/borealis_fonts_test.hex | head -n 20 >&2; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_fonts_test.hex > build/pi4/borealis_fonts_test.raw
python3 scripts/pack_borealis_ui.py build/pi4/borealis_fonts_test.raw assets/borealis-ui assets/licenses

QEMU_PI4="$QEMU_PI4" python3 tests/verify_borealis_fonts.py
