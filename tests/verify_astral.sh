#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
QEMU_PI4="${QEMU_PI4:-qemu-system-aarch64}"
mkdir -p build/pi4
cat kernel/bcm2711_uart.flow shared/flow_gfx_arm64.flow kernel/astral_art_pi4.flow kernel/astral_celestial_pi4.flow tests/astral_vectors.flow > build/pi4/astral-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/astral-all.flow | tr -d ' '; cat build/pi4/astral-all.flow; } > build/pi4/astral.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/astral.in > build/pi4/astral.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/astral.hex || { grep FLOW_ERR build/pi4/astral.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/astral.hex > build/pi4/astral.raw
python3 - <<'PY'
from pathlib import Path
from scripts.pack_astral_art import ART_OFFSET, ART_ADDRESS, CONFIG_ADDRESS, EMULATOR_MARKER, read_art, pack, pack_wall_rows, expand_rgb565
import struct
root=Path("assets/borealis")
kernel=Path("build/pi4/astral.raw").read_bytes()
logo=read_art(root,"boot",(400,400))
wall=read_art(root,"wallpaper",(1920,1080))
old=kernel+bytes(ART_OFFSET-len(kernel))+struct.pack("<8sIIII",b"ASRL0001",400,400,1920,1080)+logo+wall
new=pack(kernel,root,with_celestial=False)
assert len(new)<len(old)
assert ART_ADDRESS+len(new)-ART_OFFSET < min(CONFIG_ADDRESS,EMULATOR_MARKER)
assert new[ART_OFFSET+24:ART_OFFSET+24+len(logo)]==logo
# Validate exact equality of all 2,073,600 RGB565-expanded pixels.
encoded=pack_wall_rows(wall)
offs=struct.unpack_from("<1081I",encoded)
assert offs[0]==0 and offs[-1]*4==len(encoded)-4324
for y in range(1080):
 wanted=[expand_rgb565(v) for v in struct.unpack_from("<1920H",wall,y*3840)]
 got=[]
 for i in range(offs[y],offs[y+1]):
  token=struct.unpack_from("<I",encoded,4324+i*4)[0]
  assert token>>24
  got.extend([token&0xffffff]*(token>>24))
 assert got==wanted,(y,len(got))
Path("build/pi4/astral-old.img").write_bytes(old)
Path("build/pi4/astral-new.img").write_bytes(new)
print(f"PASS exact pixel equality and reserved memory bound; image bytes {len(old)} → {len(new)}")
PY
python3 - "$QEMU_PI4" <<'PY'
import sys, subprocess, selectors, time, os, re
records={}
for name in ("old","new"):
 p=subprocess.Popen([sys.argv[1],"-M","raspi4b","-kernel",f"build/pi4/astral-{name}.img","-display","none","-serial","stdio","-monitor","none"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 log=b""
 try:
  with selectors.DefaultSelector() as sel:
   sel.register(p.stdout,selectors.EVENT_READ); deadline=time.monotonic()+60
   while time.monotonic()<deadline:
    if p.poll() is not None:
     log+=p.stdout.read();break
    for key,_ in sel.select(.5): log+=os.read(key.fileobj.fileno(),4096)
    if b"ART_VECTOR_DONE" in log: break
 finally:
  p.terminate()
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:p.kill();p.wait()
 text=log.decode(errors="replace")
 print(name,text)
 assert "ART_VECTOR_DONE" in text
 rows=re.findall(r"WALL (\d+x\d+) OK (\d+) TICKS (\d+) SUM (\d+) HASH (\d+)",text)
 assert len(rows)==3 and all(row[1]=="1" for row in rows)
 records[name]={row[0]:row[2:] for row in rows}
expected={"1920x1080","1280x720","1024x768"}
assert set(records["old"])==set(records["new"])==expected
for mode in sorted(expected):
 before=records["old"][mode];after=records["new"][mode]
 assert before[1:]==after[1:],(mode,before,after)
 print(f"PASS {mode} exact native checksum; decode speedup {int(before[0])/int(after[0]):.2f}x")
PY
