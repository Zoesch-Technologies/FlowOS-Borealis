#!/usr/bin/env bash
# Native ARM64 wire-format and parser checks, no live network or real radio.
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
mkdir -p build/pi4
python3 tests/network_fixtures.py
# These packet-only fixtures do not boot a framebuffer or initialize radio.
# The production stage helper is exercised in the separate boot test.
# Link the exact production library set, replacing only kernel main.
python3 - <<'PYLIB'
from pathlib import Path
p=Path("build/pi4")
s=(p/"kernel_pi4_all.flow").read_text()
s=s.split("Define kernel main",1)[0]
(p/"network-vector-all.flow").write_text(s+(p/"network-vector.flow").read_text())
PYLIB
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/network-vector-all.flow | tr -d ' '; cat build/pi4/network-vector-all.flow; } > build/pi4/network-vector.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/network-vector.in > build/pi4/network-vector.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/network-vector.hex || { grep FLOW_ERR build/pi4/network-vector.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/network-vector.hex > build/pi4/network-vector.img
python3 tests/network_fixtures.py --run
