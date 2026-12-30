#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export CHECKPOINT="$PWD"
FLOW_DIR="${FLOW_DIR:?Set FLOW_DIR to restored Flow checkout}"
QEMU_PI4="${QEMU_PI4:?Set QEMU_PI4 to genuine QEMU raspi4b executable}"
mkdir -p build/pi4
python3 tests/generate_avi_storage_vectors.py
cat "$CHECKPOINT/kernel/bcm2711_uart.flow" "$CHECKPOINT/kernel/fat32_usb_pi4.flow" "$CHECKPOINT/kernel/media_decode_pi4.flow" "$CHECKPOINT/kernel/media_png_pi4.flow" "$CHECKPOINT/kernel/media_jpeg_pi4.flow" "$CHECKPOINT/kernel/media_wav_pi4.flow" "$CHECKPOINT/kernel/media_avi_pi4.flow" "$CHECKPOINT/kernel/media_storage_pi4.flow" "$CHECKPOINT/shared/flow_gfx_arm64.flow" "$CHECKPOINT/kernel/media_render_pi4.flow" tests/avi_storage_vectors.flow > build/pi4/avi-storage-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/avi-storage-all.flow | tr -d ' '; cat build/pi4/avi-storage-all.flow; } > build/pi4/avi-storage.in
env -i PATH="" "$CHECKPOINT/build/bin/flowc_pi4" < build/pi4/avi-storage.in > build/pi4/avi-storage.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/avi-storage.hex || { grep FLOW_ERR build/pi4/avi-storage.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/avi-storage.hex > build/pi4/avi-storage.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/avi-storage.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'MEDIA_STORAGE_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
n=64
assert b'MEDIA_STORAGE_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==n,(n,log)
print(f'PASS {n} native FAT32-to-media decode assertions')
PY
