#!/usr/bin/env python3
import os,sys,subprocess,time,socket,tempfile
from pathlib import Path
from PIL import Image
if len(sys.argv)!=4: raise SystemExit("capture_desktop.py KERNEL WIDTHxHEIGHT OUTPUT_PREFIX")
kernel,mode,prefix=sys.argv[1:]
qemu=os.environ.get("QEMU_PI4","qemu-system-aarch64")
with tempfile.TemporaryDirectory() as t:
    mon=Path(t)/"monitor.sock"; serial=Path(prefix+".serial")
    cmd=[qemu,"-M","raspi4b","-kernel",kernel,"-display","none","-serial",f"file:{serial}","-monitor","stdio"]
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            if serial.exists() and b"INPUT_LOOP_READY" in serial.read_bytes():break
            if p.poll()!=None: raise RuntimeError(p.stdout.read().decode(errors="replace"))
            time.sleep(.1)
        else: raise RuntimeError("Boot timeout")
        ppm=Path(prefix+".ppm").resolve()
        p.stdin.write(f"screendump {ppm}\n".encode())
        p.stdin.flush()
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if ppm.exists() and ppm.stat().st_size>1000000:
                time.sleep(.25);break
            time.sleep(.1)
        im=Image.open(ppm)
        actual="%dx%d"%im.size
        assert actual==mode,(actual,mode)
        im.save(prefix+".png")
        print(f"CAPTURED {actual} from complete native kernel: {prefix}.png")
    finally:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
