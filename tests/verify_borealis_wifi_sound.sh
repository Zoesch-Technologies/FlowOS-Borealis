#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to pinned Flow compiler checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/borealis-wifi-sound
if [ ! -x build/bin/flowc_pi4 ] || [ ! -f build/pi4/kernel_pi4_all.flow ]; then
    FLOW_DIR="$FLOW_DIR" bash scripts/build-pi4-image.sh > build/borealis-wifi-sound/build.log 2>&1
fi
python3 - <<'PY'
from pathlib import Path
s = Path('build/pi4/kernel_pi4_all.flow').read_text().split('Define kernel main', 1)[0]
Path('build/borealis-wifi-sound/vectors.flow').write_text(s + Path('tests/borealis_wifi_sound_vectors.flow').read_text())
PY
f=build/borealis-wifi-sound/vectors.flow
{ printf 'arm64-pi4\n1\n'; wc -l < "$f" | tr -d ' '; cat "$f"; } > build/borealis-wifi-sound/vectors.in
env -i PATH="" build/bin/flowc_pi4 < build/borealis-wifi-sound/vectors.in > build/borealis-wifi-sound/vectors.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/borealis-wifi-sound/vectors.hex || { grep FLOW_ERR build/borealis-wifi-sound/vectors.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/borealis-wifi-sound/vectors.hex > build/borealis-wifi-sound/vectors.raw
python3 scripts/pack_borealis_ui.py build/borealis-wifi-sound/vectors.raw assets/borealis-ui assets/licenses
timeout 15 "$QEMU_PI4" -M raspi4b -kernel build/borealis-wifi-sound/vectors.raw -display none -serial stdio -monitor none > build/borealis-wifi-sound/vectors.log 2>&1 || test "$?" = 124
cat build/borealis-wifi-sound/vectors.log
grep -q BOREALIS_WIFI_SOUND_DONE build/borealis-wifi-sound/vectors.log
test "$(grep -c '^PASS ' build/borealis-wifi-sound/vectors.log)" = 38
! grep -q '^FAIL ' build/borealis-wifi-sound/vectors.log
