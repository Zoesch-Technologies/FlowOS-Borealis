#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
cat kernel/bcm2711_uart.flow kernel/pcie_bcm2711.flow kernel/pcie_firmware_pi4.flow kernel/usb_xhci_arm64_full.flow kernel/usb_msc_pi4.flow kernel/fat32_usb_pi4.flow kernel/vault_notes_pi4.flow kernel/borealis_usb_csw_hook_off.flow tests/hid_vectors.flow > build/pi4/hid-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/hid-all.flow | tr -d ' '; cat build/pi4/hid-all.flow; } > build/pi4/hid.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/hid.in > build/pi4/hid.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/hid.hex || { grep FLOW_ERR build/pi4/hid.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/hid.hex > build/pi4/hid.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/hid.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+30
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'HID_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
assert b'HID_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b'PASS ')==96
print('PASS 96 native xHCI HID event and PCIe translation assertions, synthetic hardware only')
PY
