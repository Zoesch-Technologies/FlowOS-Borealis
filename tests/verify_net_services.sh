#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
mkdir -p build/pi4
python3 tests/service_fixtures.py
# Link the exact production library set, replacing only kernel main.
python3 - <<'PYLIB'
from pathlib import Path
p=Path("build/pi4")
s=(p/"kernel_pi4_all.flow").read_text()
s=s.split("Define kernel main",1)[0]
(p/"service-vector-all.flow").write_text(s+(p/"service-vector.flow").read_text())
PYLIB
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/service-vector-all.flow | tr -d ' '; cat build/pi4/service-vector-all.flow; } > build/pi4/service-vector.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/service-vector.in > build/pi4/service-vector.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/service-vector.hex || { grep FLOW_ERR build/pi4/service-vector.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/service-vector.hex > build/pi4/service-vector.img
python3 tests/service_fixtures.py --run
