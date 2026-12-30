#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow shared/flow_gfx_arm64.flow kernel/ui_cursor_pi4.flow tests/viewcache_vectors.flow > build/pi4/viewcache-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/viewcache-all.flow | tr -d ' '; cat build/pi4/viewcache-all.flow; } > build/pi4/viewcache.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/viewcache.in > build/pi4/viewcache.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/viewcache.hex || { grep FLOW_ERR build/pi4/viewcache.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/viewcache.hex > build/pi4/viewcache.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/viewcache.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+30
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'VIEWCACHE_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
assert b'VIEWCACHE_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==16
print('PASS 16 native page-cache, exact signature, cursor hide, bounds and fallback assertions')
PY
