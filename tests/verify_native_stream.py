#!/usr/bin/env python3
"""Compile native network library and actual OTA HTTP collector against a radio packet model."""
import os, re, selectors, subprocess, time
from pathlib import Path
root=Path(__file__).resolve().parents[1];os.chdir(root)
work=root/"build/pi4/native-stream";work.mkdir(parents=True,exist_ok=True)
def fn(s,name):
 for m in re.finditer(r"^Define ([^\n]+)",s,re.M):
  if re.split(r"\s+with\s+|\s+returning\s+",m[1].strip())[0]==name:
   return s[m.start():s.index("End definition",m.start())+len("End definition")]
 raise KeyError(name)
files=["crypto/sha3.flow","crypto/sha256.flow","kernel/bcm2711_uart.flow","kernel/net_dhcp_pi4.flow","kernel/net_probe_pi4.flow","kernel/net_services_codec.flow","kernel/net_tcp_pi4.flow"]
s="\n".join(Path(p).read_text() for p in files)
native=Path("kernel/net_native_stream.flow").read_text()
vec=Path("tests/native_stream_vectors.flow").read_text()
for name in ("nstr wifi valid","nstr init","nstr send frame","nstr receive frame"):
 native=native.replace(fn(native,name),"",1)
s+="\n"+native+"\n"
for path,names in [("kernel/borealis_ota_manifest.flow",["ota base","ota kbuf max","ota host name","ota mem copy","ota put str"]),("kernel/borealis_ota_http.flow",["ota http base","ota http build get","ota http parse resp","ota wifi ready","ota wifi http get"])]:
 data=Path(path).read_text()
 s+="\n"+"\n".join(fn(data,name) for name in names)
s+="\n"+vec
inp=work/"vectors.in";inp.write_text(f"arm64-pi4\n1\n{len(s.splitlines())}\n{s}")
he=work/"vectors.hex"; img=work/"vectors.img"
with inp.open("rb") as f,he.open("wb") as h:
 subprocess.run([str(root/"build/bin/flowc_pi4")],stdin=f,stdout=h,env={"PATH":""},check=True)
if b"FLOW_ARM64_HEX_BEGIN" not in he.read_bytes():
 raise RuntimeError("\n".join(x for x in he.read_text().splitlines() if "FLOW_ERR" in x))
with he.open("rb") as h,img.open("wb") as f:
 subprocess.run([str(Path(os.environ["FLOW_DIR"])/"build/hex2bin"),"FLOW_ARM64_HEX_BEGIN","FLOW_ARM64_HEX_END"],stdin=h,stdout=f,check=True)
q=subprocess.Popen([os.environ.get("QEMU_PI4","qemu-system-aarch64"),"-M","raspi4b","-kernel",str(img),"-display","none","-serial","stdio","-monitor","none"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
buf=b"";t=time.monotonic()
try:
 with selectors.DefaultSelector() as sel:
  sel.register(q.stdout,selectors.EVENT_READ)
  while time.monotonic()-t<75 and b"NATIVE_STREAM_DONE" not in buf:
   for k,_ in sel.select(.2):buf+=os.read(k.fileobj.fileno(),65536)
   if q.poll() is not None:break
finally:
 q.terminate();q.wait(timeout=5)
log=buf.decode(errors="replace");print(log)
assert b"NATIVE_STREAM_DONE" in buf and b"FAIL " not in buf and log.count("PASS ")==8,log
