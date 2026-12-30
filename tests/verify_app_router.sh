#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
{ cat kernel/bcm2711_uart.flow; sed '/# A simple native application frame/,$d' kernel/ui_app_router.flow; cat tests/app_router_vectors.flow; } > build/pi4/router-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/router-all.flow | tr -d ' '; cat build/pi4/router-all.flow; } > build/pi4/router.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/router.in > build/pi4/router.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/router.hex || { grep FLOW_ERR build/pi4/router.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/router.hex > build/pi4/router.img
timeout 5 "$QEMU_PI4" -M raspi4b -kernel build/pi4/router.img -display none -serial stdio -monitor none > build/pi4/router.log 2>&1 || test "$?" = 124
cat build/pi4/router.log
grep -q '^ROUTER_VECTOR_DONE' build/pi4/router.log
test "$(grep -c '^PASS ' build/pi4/router.log)" = 65
! grep -q '^FAIL ' build/pi4/router.log
