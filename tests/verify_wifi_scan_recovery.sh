#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:?}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/scan-recovery
python3 - <<'PY'
from pathlib import Path
s=Path('build/pi4/kernel_pi4_all.flow').read_text().split('Define kernel main',1)[0]
for name in ('brcm control exchange','brcm cfg backplane window','sdio cmd53 write bytes','brcm services receive frame'):
    decl='Define '+name+' with'
    assert s.count(decl)==1,name
    s=s.replace(decl,'Define unused actual '+name+' with',1)
Path('build/scan-recovery/vectors.flow').write_text(s+Path('tests/wifi_scan_recovery_vectors.flow').read_text())
PY
f=build/scan-recovery/vectors.flow
{ printf 'arm64-pi4\n1\n'; wc -l < "$f" | tr -d ' '; cat "$f"; } > build/scan-recovery/vectors.in
env -i PATH="" build/bin/flowc_pi4 < build/scan-recovery/vectors.in > build/scan-recovery/vectors.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/scan-recovery/vectors.hex || { grep FLOW_ERR build/scan-recovery/vectors.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/scan-recovery/vectors.hex > build/scan-recovery/vectors.img
timeout 10 "$QEMU_PI4" -M raspi4b -kernel build/scan-recovery/vectors.img -display none -serial stdio -monitor none > build/scan-recovery/vectors.log 2>&1 || test "$?" = 124
cat build/scan-recovery/vectors.log
grep -q WIFI_SCAN_RECOVERY_DONE build/scan-recovery/vectors.log
test "$(grep -c '^PASS ' build/scan-recovery/vectors.log)" = 84
! grep -q '^FAIL ' build/scan-recovery/vectors.log
