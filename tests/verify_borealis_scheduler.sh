#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow kernel/borealis_scheduler.flow tests/borealis_scheduler_vectors.flow > build/pi4/borealis_scheduler.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_scheduler.flow | tr -d ' '; cat build/pi4/borealis_scheduler.flow; } > build/pi4/borealis_scheduler.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_scheduler.in > build/pi4/borealis_scheduler.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_scheduler.hex || { grep FLOW_ERR build/pi4/borealis_scheduler.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_scheduler.hex > build/pi4/borealis_scheduler.img
timeout 8 "$QEMU_PI4" -M raspi4b -kernel build/pi4/borealis_scheduler.img -display none -serial stdio -monitor none > build/pi4/borealis_scheduler.log 2>&1 || test "$?" = 124
cat build/pi4/borealis_scheduler.log
grep -q BOREALIS_SCHEDULER_DONE build/pi4/borealis_scheduler.log
test "$(grep -c '^PASS ' build/pi4/borealis_scheduler.log)" = 26
! grep -q '^FAIL ' build/pi4/borealis_scheduler.log
