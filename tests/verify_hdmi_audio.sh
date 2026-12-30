#!/usr/bin/env bash
# HDMI 0 startup-sound display/timing vectors with mocked firmware replies and HDMI0 MMIO registers.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${FLOW_DIR:?Set FLOW_DIR to the pinned Flow checkout}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/hdmi-audio
if [ ! -x build/bin/flowc_pi4 ] || [ ! -f build/pi4/kernel_pi4_all.flow ]; then
    FLOW_DIR="$FLOW_DIR" bash scripts/build-pi4-image.sh > build/hdmi-audio/build.log 2>&1
fi
python3 - <<'PY'
from pathlib import Path
s=Path('build/pi4/kernel_pi4_all.flow').read_text().split('Define kernel main',1)[0]
for decl, repl in [
    ('Define pi audio query with', 'Define unused actual pi audio query with'),
    ('Define pi audio reg read with', 'Define unused actual pi audio reg read with'),
]:
    assert s.count(decl)==1, f"expected 1 {decl}, got {s.count(decl)}"
    s=s.replace(decl, repl, 1)
Path('build/hdmi-audio/vectors.flow').write_text(s+Path('tests/hdmi_audio_vectors.flow').read_text())
PY
f=build/hdmi-audio/vectors.flow
{ printf 'arm64-pi4\n1\n'; wc -l < "$f" | tr -d ' '; cat "$f"; } > build/hdmi-audio/vectors.in
env -i PATH="" build/bin/flowc_pi4 < build/hdmi-audio/vectors.in > build/hdmi-audio/vectors.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/hdmi-audio/vectors.hex || { grep FLOW_ERR build/hdmi-audio/vectors.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/hdmi-audio/vectors.hex > build/hdmi-audio/vectors.img
timeout 20 "$QEMU_PI4" -M raspi4b -kernel build/hdmi-audio/vectors.img -display none -serial stdio -monitor none > build/hdmi-audio/vectors.log 2>&1 || test "$?" = 124
cat build/hdmi-audio/vectors.log
grep -q HDMI_AUDIO_VECTORS_DONE build/hdmi-audio/vectors.log
! grep -q '^FAIL ' build/hdmi-audio/vectors.log
test "$(grep -c '^PASS ' build/hdmi-audio/vectors.log)" = "${HDMI_AUDIO_EXPECTED:-103}"
