#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat crypto/sha3.flow shared/flow_font.flow shared/flow_gfx_arm64.flow kernel/bcm2711_uart.flow kernel/astral_art_pi4.flow kernel/astral_celestial_pi4.flow tests/celestial_vectors.flow > build/pi4/celestial-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/celestial-all.flow | tr -d ' '; cat build/pi4/celestial-all.flow; } > build/pi4/celestial.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/celestial.in > build/pi4/celestial.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/celestial.hex || { grep FLOW_ERR build/pi4/celestial.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/celestial.hex > build/pi4/celestial-raw.img
python3 - <<'PY'
from pathlib import Path
from scripts.pack_astral_art import pack, ART_ADDRESS, ART_OFFSET, EMULATOR_MARKER
import struct
raw=Path('build/pi4/celestial-raw.img').read_bytes()
root=Path('assets/borealis')
legacy=pack(raw,root,with_celestial=False)
full=pack(raw,root,with_celestial=True)
assert full.startswith(legacy)
trailer=full[len(legacy):]
assert trailer[:8]==b'CELS0002' and struct.unpack_from('<I',trailer,8)[0]==len(trailer)
assert ART_ADDRESS+len(full)-ART_OFFSET<EMULATOR_MARKER
Path('build/pi4/celestial-packed.img').write_bytes(full)
print('PASS fullscreen trailer preserves legacy payload prefix and reserved RAM bound')
PY
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
for name, count in [('raw',9),('packed',26)]:
 p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel',f'build/pi4/celestial-{name}.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 log=b''
 try:
  with selectors.DefaultSelector() as sel:
   sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+120
   while time.monotonic()<deadline:
    if p.poll() is not None:
     log+=p.stdout.read();break
    for key,_ in sel.select(.5): log+=os.read(key.fileobj.fileno(),4096)
    if b'CELESTIAL_COMPONENT_OK' in log or b'CELESTIAL_COMPONENT_FAIL' in log:break
 finally:
  p.terminate()
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:p.kill();p.wait()
 print(name,log.decode(errors='replace'))
 assert b'CELESTIAL_COMPONENT_OK' in log and b'FAIL ' not in log and log.count(b'PASS ')==count
 if name=='packed': assert b'CELESTIAL_ASSET_DONE' in log
 print(f'PASS {count} native {name} Celestial assertions')
PY
