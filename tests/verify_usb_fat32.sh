#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
cat kernel/bcm2711_uart.flow kernel/fat32_usb_pi4.flow tests/fat32_usb_vectors.flow > build/pi4/fat-usb-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/fat-usb-all.flow | tr -d ' '; cat build/pi4/fat-usb-all.flow; } > build/pi4/fat-usb.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/fat-usb.in > build/pi4/fat-usb.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/fat-usb.hex || { grep FLOW_ERR build/pi4/fat-usb.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/fat-usb.hex > build/pi4/fat-usb.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/fat-usb.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+30
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'FAT_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
assert b'FAT_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==19
print('PASS 19 native synthetic FAT32 sector, directory, chain and bounds assertions')
PY
