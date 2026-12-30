#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:?}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
python3 - <<'PY'
from pathlib import Path
p=Path('build/pi4')
s=(p/'kernel_pi4_all.flow').read_text().split('Define kernel main',1)[0]
(p/'gates.flow').write_text(s+Path('tests/astral_release_gates.flow').read_text())
PY
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/gates.flow | tr -d ' '; cat build/pi4/gates.flow; } > build/pi4/gates.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/gates.in > build/pi4/gates.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/gates.hex || { grep FLOW_ERR build/pi4/gates.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/gates.hex > build/pi4/gates.img
timeout 8 "$QEMU_PI4" -M raspi4b -kernel build/pi4/gates.img -display none -serial stdio -monitor none > build/pi4/gates.log 2>&1 || test "$?" = 124
cat build/pi4/gates.log
grep -q ASTRAL_GATES_DONE build/pi4/gates.log
test "$(grep -c '^PASS ' build/pi4/gates.log)" = 20
! grep -q '^FAIL ' build/pi4/gates.log
