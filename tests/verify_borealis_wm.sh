#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4

cat kernel/bcm2711_uart.flow kernel/bcm2711_fb.flow shared/flow_gfx_arm64.flow kernel/borealis_assets_pi4.flow kernel/borealis_theme_pi4.flow kernel/borealis_components_pi4.flow kernel/borealis_overlays_pi4.flow kernel/borealis_wm_pi4.flow tests/borealis_wm_vectors.flow > build/pi4/borealis_wm.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_wm.flow | tr -d ' '; cat build/pi4/borealis_wm.flow; } > build/pi4/borealis_wm.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_wm.in > build/pi4/borealis_wm.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_wm.hex || { grep FLOW_ERR build/pi4/borealis_wm.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_wm.hex > build/pi4/borealis_wm.raw
python3 scripts/pack_borealis_ui.py build/pi4/borealis_wm.raw assets/borealis-ui assets/licenses
timeout 12 "$QEMU_PI4" -M raspi4b -kernel build/pi4/borealis_wm.raw -display none -serial stdio -monitor none > build/pi4/borealis_wm.log 2>&1 || test "$?" = 124
cat build/pi4/borealis_wm.log
grep -q BOREALIS_WM_DONE build/pi4/borealis_wm.log
test "$(grep -c '^PASS ' build/pi4/borealis_wm.log)" = 52
! grep -q '^FAIL ' build/pi4/borealis_wm.log
