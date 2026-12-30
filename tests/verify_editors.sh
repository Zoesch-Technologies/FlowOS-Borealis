#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
# Link actual portable rendering helpers used by the two apps, not mocks.
python3 - <<'PY'
from pathlib import Path
p=Path('kernel')
defs=[('ui_app_router.flow','ui point inside'),('ui_app_router.flow','ui app base'),('ui_apps_pi4.flow','ui app button'),('ui_apps_pi4.flow','ui app draw bytes'),('ui_pi4.flow','ui draw pill'),('ui_apps_pi4.flow','ui app glyph adv')]
out=[]
for f,n in defs:
 s=(p/f).read_text();a=s.index('Define '+n+' with');b=s.index('End definition',a)+len('End definition');out.append(s[a:b])
Path('build/pi4/editor-shim.flow').write_text('\n'.join(out)+'\n')
PY
cat crypto/sha3.flow shared/flow_font.flow shared/flow_gfx_arm64.flow kernel/bcm2711_uart.flow build/pi4/editor-shim.flow kernel/ui_editors_pi4.flow tests/editor_vectors.flow > build/pi4/editor-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/editor-all.flow | tr -d ' '; cat build/pi4/editor-all.flow; } > build/pi4/editor.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/editor.in > build/pi4/editor.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/editor.hex || { grep FLOW_ERR build/pi4/editor.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/editor.hex > build/pi4/editor.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/editor.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'EDITOR_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
assert b'EDITOR_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==30
print('PASS 30 native source editor, bounded Flow subset, Word formatting, mouse and framebuffer assertions')
PY
