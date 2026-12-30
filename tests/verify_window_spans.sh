#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to the pinned Flow checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow tests/window_span_vectors.flow > build/pi4/window-spans.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/window-spans.flow | tr -d ' '; cat build/pi4/window-spans.flow; } > build/pi4/window-spans.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/window-spans.in > build/pi4/window-spans.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/window-spans.hex || { grep FLOW_ERR build/pi4/window-spans.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/window-spans.hex > build/pi4/window-spans.img
timeout 8 "$QEMU_PI4" -M raspi4b -kernel build/pi4/window-spans.img -display none -serial stdio -monitor none > build/pi4/window-spans.log 2>&1 || test "$?" = 124
cat build/pi4/window-spans.log
grep -q WINDOW_SPANS_DONE build/pi4/window-spans.log
! grep -q '^FAIL ' build/pi4/window-spans.log
test "$(grep -c '^PASS ' build/pi4/window-spans.log)" = 46
