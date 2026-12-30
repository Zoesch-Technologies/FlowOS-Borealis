#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
from pathlib import Path
import sys,struct
sys.path.insert(0,str(Path("scripts").resolve()))
from pack_wifi_firmware import pack as wifi,NAMES
from pack_astral_audio import pack as audio,AUDIO_OFFSET,HEADER
from pack_astral_art import pack as art
raw=Path("build/pi4/kernel8.raw").read_bytes()
fw=Path(Path("build/pi4/wifi-firmware-dir.txt").read_text().strip())
image=Path("build/kernel8.img").read_bytes()
assert image==art(audio(wifi(raw,[(fw/n).read_bytes() for n in NAMES]), Path("assets/audio/Astral-Celestial-Hum-3.5s.wav").read_bytes()),Path("assets/borealis"), with_celestial=True)
assert HEADER.unpack_from(image,AUDIO_OFFSET)[2]==0
print("PASS exact firmware, audio, art; generic autoplay disabled")
PY
python3 - <<'PY'
import os,re,selectors,subprocess,time
from pathlib import Path
qemu=os.environ.get("QEMU_PI4","qemu-system-aarch64")
p=subprocess.Popen([qemu,"-M","raspi4b","-kernel","build/kernel8.img","-display","none","-serial","stdio","-monitor","none"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
log=b""
steps=[(b"READY_INTERACTIVE",b"2"),(b"VIEW_WIFI_SETTINGS_OK",b"h"),(b"VIEW_APP=15",b"t"),(b"AUDIO_TEST_STATUS=",b"s"),(b"AUDIO_STOP_STATUS=4",b"1"),(b"VIEW_DESKTOP_OK",b"q"),(b"VIEW_APP=19",b"\r")]
i=0; cursor=0
try:
 with selectors.DefaultSelector() as sel:
  sel.register(p.stdout,selectors.EVENT_READ)
  deadline=time.monotonic()+55
  while time.monotonic()<deadline and p.poll() is None:
   for key,_ in sel.select(.2):
    log+=os.read(key.fileobj.fileno(),4096)
   if i<len(steps):
    needle,cmd=steps[i]
    pos=log.find(needle,cursor)
    if pos>=0:
     cursor=pos+len(needle)
     p.stdin.write(cmd);p.stdin.flush();i+=1
   if b"POWER_HALT_READY" in log: break
finally:
 p.terminate()
 try:p.wait(timeout=3)
 except subprocess.TimeoutExpired:p.kill();p.wait()
 Path("build/audio-integration-qemu.log").write_bytes(log)
print(log.decode(errors="replace"))
assert b"AUDIO_BOOT_STATUS=1" in log
assert b"AUDIO_TEST_STATUS=" in log
m=re.search(rb"AUDIO_TEST_STATUS=(\d+)",log)
assert m and int(m.group(1)) in (10,11,12,13,14), "QEMU test must fail closed before audio startup"
assert b"AUDIO_STOP_STATUS=4" in log
assert b"POWER_HALT_READY" in log
assert i==len(steps)
print("PASS QEMU default disabled, settings keyboard navigation, explicit test fail-closed, Stop, home and halt")
PY
