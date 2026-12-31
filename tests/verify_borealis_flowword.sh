#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4

cat kernel/borealis_clock_pi4.flow kernel/bcm2711_uart.flow kernel/bcm2711_fb.flow shared/flow_gfx_arm64.flow kernel/borealis_assets_pi4.flow kernel/borealis_theme_pi4.flow kernel/borealis_components_pi4.flow kernel/borealis_overlays_pi4.flow kernel/borealis_wm_pi4.flow kernel/borealis_flowword_pi4.flow tests/borealis_flowword_vectors.flow > build/pi4/borealis_flowword.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_flowword.flow | tr -d ' '; cat build/pi4/borealis_flowword.flow; } > build/pi4/borealis_flowword.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_flowword.in > build/pi4/borealis_flowword.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_flowword.hex || { grep FLOW_ERR build/pi4/borealis_flowword.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_flowword.hex > build/pi4/borealis_flowword.raw
python3 scripts/pack_borealis_ui.py build/pi4/borealis_flowword.raw assets/borealis-ui assets/licenses
timeout 20 "$QEMU_PI4" -M raspi4b -kernel build/pi4/borealis_flowword.raw -display none -serial stdio -monitor none > build/pi4/borealis_flowword.log 2>&1 || test "$?" = 124
cat build/pi4/borealis_flowword.log
grep -q FLOWWORD_VEC_DONE build/pi4/borealis_flowword.log
test "$(grep -c '^PASS ' build/pi4/borealis_flowword.log)" = 19
! grep -q '^FAIL ' build/pi4/borealis_flowword.log
