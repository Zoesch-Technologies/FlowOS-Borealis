#!/usr/bin/env python3
"""Capture actual native Pi4 QEMU boot stages; QMP stdio, serial file (no socket)."""
import json,os,subprocess,sys,time
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1]
qemu=sys.argv[1] if len(sys.argv)>1 else "qemu-system-aarch64"
kernel=sys.argv[2] if len(sys.argv)>2 else str(root/"build/kernel8.img")
out=root/"build/celestial-captures";out.mkdir(parents=True,exist_ok=True)
serial=out/"boot.log"
serial.write_bytes(b"")
err=(out/"qemu.stderr").open("wb")
p=subprocess.Popen([qemu,"-M","raspi4b","-kernel",kernel,"-display","none","-serial",f"file:{serial}","-monitor","none","-qmp","stdio"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err)
log=b"";captures={}
try:
 def receive():
  line=p.stdout.readline()
  if not line:raise RuntimeError("QEMU QMP closed")
  return json.loads(line)
 def command(cmd,**args):
  p.stdin.write(json.dumps({"execute":cmd,"arguments":args}).encode()+b"\n");p.stdin.flush()
  while True:
   v=receive()
   if "return" in v:return v["return"]
   if "error" in v:raise RuntimeError(v["error"])
 receive();command("qmp_capabilities")
 def snap(name):
  command("stop")
  path=out/(name+".ppm")
  command("screendump",filename=str(path))
  Image.open(path).save(out/(name+".png"))
  command("cont")
  captures[name]=str(path)
  print("CAPTURE",name,flush=True)
 milestones=[(b"CELESTIAL_SPLASH_RENDERED","01-celestial-initial"),(b"STAGE 02: Radio power mailbox","02-celestial-motion"),(b"STAGE 04d:","03-celestial-motion"),(b"Preparing FlowOS Borealis desktop","04-before-desktop"),(b"READY_INTERACTIVE","05-desktop")]
 deadline=time.monotonic()+180
 while time.monotonic()<deadline:
  data=serial.read_bytes()
  if len(data)>len(log):
   print(data[len(log):].decode(errors="replace"),end="",flush=True);log=data
  for marker,name in milestones:
   if marker in log and name not in captures:snap(name)
  if b"READY_INTERACTIVE" in log or p.poll() is not None:break
  time.sleep(.06)
finally:
 p.terminate()
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
 err.close()
assert b"CELESTIAL_SPLASH_RENDERED" in log and b"READY_INTERACTIVE" in log, "native boot marker missing"
assert "01-celestial-initial" in captures and "05-desktop" in captures
print("PASS real fullscreen boot and desktop reached")
