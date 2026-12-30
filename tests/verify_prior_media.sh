#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-$(realpath ../flow)}"
QEMU_PI4="${QEMU_PI4:-$(realpath ../qemu-pi4)}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow shared/flow_gfx_arm64.flow kernel/media_decode_pi4.flow kernel/media_png_pi4.flow kernel/media_jpeg_pi4.flow kernel/media_wav_pi4.flow kernel/media_avi_pi4.flow kernel/media_render_pi4.flow tests/media_vectors.flow > build/pi4/media-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/media-all.flow | tr -d ' '; cat build/pi4/media-all.flow; } > build/pi4/media.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/media.in > build/pi4/media.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/media.hex || { grep FLOW_ERR build/pi4/media.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/media.hex > build/pi4/media.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/media.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'MEDIA_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
n=int(open('tests/bmp-qoi-expected-count.txt').read())
assert b'MEDIA_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==n,(n,log)
print(f'PASS {n} native image decode and framebuffer render assertions')
PY
