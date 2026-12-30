#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to the pinned Flow checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow tests/mmu_cache_vectors.flow > build/pi4/mmu-cache.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/mmu-cache.flow | tr -d ' '; cat build/pi4/mmu-cache.flow; } > build/pi4/mmu-cache.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/mmu-cache.in > build/pi4/mmu-cache.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/mmu-cache.hex || { grep FLOW_ERR build/pi4/mmu-cache.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/mmu-cache.hex > build/pi4/mmu-cache.img
timeout 10 "$QEMU_PI4" -M raspi4b -kernel build/pi4/mmu-cache.img -display none -serial stdio -monitor none > build/pi4/mmu-cache.log 2>&1 || test "$?" = 124
cat build/pi4/mmu-cache.log
grep -q MMU_CACHE_VECTORS_DONE build/pi4/mmu-cache.log
! grep -q '^FAIL ' build/pi4/mmu-cache.log
test "$(grep -c '^PASS ' build/pi4/mmu-cache.log)" = 38
