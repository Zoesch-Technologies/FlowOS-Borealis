#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow shared/flow_gfx_arm64.flow kernel/ui_cursor_pi4.flow tests/gfx_vectors.flow > build/pi4/gfx-vector-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/gfx-vector-all.flow | tr -d ' '; cat build/pi4/gfx-vector-all.flow; } > build/pi4/gfx-vector.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/gfx-vector.in > build/pi4/gfx-vector.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/gfx-vector.hex || { grep FLOW_ERR build/pi4/gfx-vector.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/gfx-vector.hex > build/pi4/gfx-vector.img
timeout 5 "$QEMU_PI4" -M raspi4b -kernel build/pi4/gfx-vector.img -display none -serial stdio -monitor none > build/pi4/gfx-vector.log 2>&1 || test "$?" = 124
cat build/pi4/gfx-vector.log
grep -q '^GFX_VECTOR_DONE' build/pi4/gfx-vector.log
test "$(grep -c '^PASS ' build/pi4/gfx-vector.log)" = 9
! grep -q '^FAIL ' build/pi4/gfx-vector.log
