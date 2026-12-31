#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat \
    kernel/bcm2711_uart.flow \
    kernel/js_platform_arm64.flow \
    kernel/js_mem.flow \
    kernel/js_gc.flow \
    kernel/js_lexer.flow \
    kernel/js_parser.flow \
    kernel/js_compiler.flow \
    kernel/js_regexp.flow \
    kernel/js_vm.flow \
    kernel/js_builtins.flow \
    kernel/js_builtins2.flow \
    kernel/js_embed.flow \
    tests/borealis_js_vectors.flow \
    > build/pi4/borealis_js.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/borealis_js.flow | tr -d ' '; cat build/pi4/borealis_js.flow; } > build/pi4/borealis_js.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/borealis_js.in > build/pi4/borealis_js.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/borealis_js.hex || { grep FLOW_ERR build/pi4/borealis_js.hex | head -20; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/borealis_js.hex > build/pi4/borealis_js.img
timeout 20 "$QEMU_PI4" -M raspi4b -kernel build/pi4/borealis_js.img -display none -serial stdio -monitor none > build/pi4/borealis_js.log 2>&1 || test "$?" = 124
cat build/pi4/borealis_js.log
grep -q BOREALIS_JS_DONE build/pi4/borealis_js.log
test "$(grep -c '^PASS ' build/pi4/borealis_js.log)" = 30
! grep -q '^FAIL ' build/pi4/borealis_js.log
