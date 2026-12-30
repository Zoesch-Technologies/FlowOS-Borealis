#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
{
  cat kernel/bcm2711_uart.flow kernel/fat32_usb_pi4.flow kernel/vault_notes_pi4.flow
  # Test the actual app integration without unrelated graphics/network symbols.
  sed -n '/^Define net clear bytes /,/^End definition$/p; /^Define net copy bytes /,/^End definition$/p' kernel/net_dhcp_pi4.flow
  sed -n '/^Define ui note storage action /,/^End definition$/p' kernel/ui_service_apps.flow
  cat tests/vault_notes_vectors.flow
} > build/pi4/notes-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/notes-all.flow | tr -d ' '; cat build/pi4/notes-all.flow; } > build/pi4/notes.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/notes.in > build/pi4/notes.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/notes.hex || { grep FLOW_ERR build/pi4/notes.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/notes.hex > build/pi4/notes.img
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os
p=subprocess.Popen([sys.argv[1],'-M','raspi4b','-kernel','build/pi4/notes.img','-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b''
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+90
  while time.monotonic()<deadline:
   if p.poll() is not None:
    log+=p.stdout.read();break
   for key,_ in sel.select(.5):
    log+=os.read(key.fileobj.fileno(),4096)
   if b'NOTES_VECTOR_DONE' in log:break
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
print(log.decode(errors='replace'))
assert b'NOTES_VECTOR_DONE' in log and b'FAIL ' not in log and log.count(b"PASS ")==259 and log.count(b"CASE crash")==84
print(f'PASS {log.count(b"PASS ")} native Notes CRC/history, crash matrix, write-scope and actual UI integration assertions')
PY
