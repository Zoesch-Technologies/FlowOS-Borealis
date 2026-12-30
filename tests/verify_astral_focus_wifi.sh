#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:?}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
for test in desktop_focus_vectors wifi_ui_vectors; do
    python3 - "$test" <<'PY'
from pathlib import Path
import sys
p=Path('build/pi4')
s=(p/'kernel_pi4_all.flow').read_text().split('Define kernel main',1)[0]
(p/'extra.flow').write_text(s+Path('tests/'+sys.argv[1]+'.flow').read_text())
PY
    { printf 'arm64-pi4\n1\n'; wc -l < build/pi4/extra.flow | tr -d ' '; cat build/pi4/extra.flow; } > build/pi4/extra.in
    env -i PATH="" build/bin/flowc_pi4 < build/pi4/extra.in > build/pi4/extra.hex
    grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/extra.hex || { grep FLOW_ERR build/pi4/extra.hex; exit 1; }
    "$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/extra.hex > build/pi4/extra.img
    timeout 8 "$QEMU_PI4" -M raspi4b -kernel build/pi4/extra.img -display none -serial stdio -monitor none > "build/pi4/$test.log" 2>&1 || test "$?" = 124
    cat "build/pi4/$test.log"
    ! grep -q '^FAIL ' "build/pi4/$test.log"
    if [ "$test" = desktop_focus_vectors ]; then
        test "$(grep -c '^PASS ' "build/pi4/$test.log")" = 33
    else
        grep -q WIFI_UI_DONE "build/pi4/$test.log"
        test "$(grep -c '^PASS ' "build/pi4/$test.log")" = 26
    fi
done
