#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
python3 tests/verify_marketplace_seed.py
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow shared/flow_gfx_arm64.flow kernel/ui_marketplace_pi4.flow tests/marketplace_vectors.flow > build/pi4/market-vector-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/market-vector-all.flow | tr -d ' '; cat build/pi4/market-vector-all.flow; } > build/pi4/market-vector.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/market-vector.in > build/pi4/market-vector.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/market-vector.hex || { grep FLOW_ERR build/pi4/market-vector.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/market-vector.hex > build/pi4/market-vector.img
timeout 5 "$QEMU_PI4" -M raspi4b -kernel build/pi4/market-vector.img -display none -serial stdio -monitor none > build/pi4/market-vector.log 2>&1 || test "$?" = 124
cat build/pi4/market-vector.log
grep -q '^MARKET_VECTOR_DONE' build/pi4/market-vector.log
test "$(grep -c '^PASS ' build/pi4/market-vector.log)" = 28
! grep -q '^FAIL ' build/pi4/market-vector.log
