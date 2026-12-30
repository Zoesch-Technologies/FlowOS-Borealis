#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"

build_test_kernel() {
  local mode_flow="$1"
  local out_img="$2"
  {
    cat kernel/bcm2711_uart.flow         kernel/fat32_usb_pi4.flow         kernel/borealis_partitions_pi4.flow         "$mode_flow"         kernel/borealis_expand_pi4.flow         kernel/vault_notes_pi4.flow         tests/borealis_partitions_vectors.flow
  } > build/pi4/borealis-parts-test-all.flow

  { printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis-parts-test-all.flow | tr -d ' '; cat build/pi4/borealis-parts-test-all.flow; } > build/pi4/borealis-parts-test.in
  env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis-parts-test.in > build/pi4/borealis-parts-test.hex
  grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis-parts-test.hex || { grep FLOW_ERR build/pi4/borealis-parts-test.hex; exit 1; }
  "$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis-parts-test.hex > "$out_img"
}

build_test_kernel kernel/expand_mode_enabled.flow  build/pi4/borealis-parts-test.img
build_test_kernel kernel/expand_mode_disabled.flow build/pi4/borealis-parts-test-disabled.img

QEMU_PI4="$QEMU_PI4" python3 tests/verify_borealis_partitions.py
