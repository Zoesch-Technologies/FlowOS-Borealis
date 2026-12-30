#!/usr/bin/env python3
"""Capture Storage views from a separate test-only kernel. Never used for releases."""
import os, sys, struct, subprocess, concurrent.futures
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.dont_write_bytecode = True
flow = Path(os.environ.get("FLOW_DIR", "/workspace/astral-review/flow-90cf4f2"))
out = Path(os.environ.get("BOREALIS_CAPTURE_OUT", "/workspace/astral-review/borealis-full-ui-shots/usb-storage"))
out.mkdir(parents=True, exist_ok=True)
work = root / "build" / "storage-capture"
work.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root / "tests"))
sys.path.insert(0, str(root / "scripts"))
import verify_borealis_files_e2e as e
import build_borealis_image as image

MIB = 1024 * 1024

def run(args, **kw):
    subprocess.run([str(a) for a in args], check=True, **kw)

def build(refusal):
    name = "refusal" if refusal else "normal"
    d = work / name
    d.mkdir(exist_ok=True)
    src = (root / "build/pi4/kernel_pi4_all.flow").read_text()
    disk_sectors = 62552064 if not refusal else 62552064
    parts = [image.P1_LEN, image.P2_LEN, image.P3_LEN,
             image.P4_INIT_LEN if refusal else (disk_sectors - image.P4_START) // 2048 * 2048]
    starts = [image.P1_START, image.P2_START, image.P3_START, image.P4_START]
    free = [100*MIB, 62*MIB, 100*MIB, (31*MIB if refusal else 28000*MIB)]
    values = {0:1, 8:2, 16:4, 24:disk_sectors, 32:0, 40:1, 48:1,
              56:0 if refusal else 2, 64:5 if refusal else 0}
    types = [12,131,12,7]
    for i in range(4):
        total = parts[i]*512
        ent = 128+i*96
        values.update({ent:1, ent+8:types[i], ent+16:[1,2,1,3][i], ent+24:i+1,
                       ent+32:starts[i], ent+40:parts[i], ent+48:total,
                       ent+56:free[i], ent+64:total-free[i], ent+72:1})
    lines = ['    Run uart putln with "BOREALIS_TEST_STORAGE_OVERVIEW"']
    for off in range(0,512,8):
        lines.append(f"    Run mem write u64 with ((result of pi part overview default addr) plus {off}), {values.get(off,0)}")
    a=src.index("Define bapp settings storage draw with ")
    target="    Set snap to result of bapp storage load"
    b=src.index(target,a)
    src=src[:b]+"\n".join(lines)+"\n"+src[b:]
    inp=d/"kernel.in"
    inp.write_text(f"arm64-pi4\n1\n{src.count(chr(10))}\n"+src)
    with inp.open("rb") as fi, (d/"kernel.hex").open("wb") as fo:
        run([root/"build/bin/flowc_pi4"],stdin=fi,stdout=fo,env={})
    hx=(d/"kernel.hex").read_text(errors="replace")
    if "FLOW_ARM64_HEX_BEGIN" not in hx:
        raise RuntimeError("\n".join(l for l in hx.splitlines() if "FLOW_ERR" in l)[:3000])
    with (d/"kernel.hex").open("rb") as fi,(d/"kernel.raw").open("wb") as fo:
        run([flow/"build/hex2bin","FLOW_ARM64_HEX_BEGIN","FLOW_ARM64_HEX_END"],stdin=fi,stdout=fo)
    k=d/"kernel8.img"
    run(["python3","scripts/pack_wifi_firmware.py",d/"kernel.raw","firmware/test-supplicant",k],stdout=subprocess.DEVNULL)
    run(["python3","scripts/pack_astral_audio.py",k,"assets/audio/Astral-Celestial-Hum-3.5s.wav"],stdout=subprocess.DEVNULL)
    run(["python3","scripts/pack_astral_art.py",k,"assets/borealis"],stdout=subprocess.DEVNULL)
    run(["python3","scripts/pack_borealis_ui.py",k,"assets/borealis-ui","assets/licenses"],stdout=subprocess.DEVNULL)
    return k

def capture(k, refusal):
    e.KERNEL=k
    e.WORK=k.parent
    s=e.BootedSession(None)
    try:
        s.wait_serial(b"INPUT_LOOP_READY",90)
        s.drain(.5)
        s.click(64,22); s.key(b"settings"); s.key(b"\r"); s.drain(.5)
        def click(x,y):
            wx,wy,w,h=s.window(1)
            s.click(wx+1+x,wy+48+y)
        wx,wy,w,h=s.window(1)
        tx=(1920-w)//2; ty=44+(976-44-h)//2
        s.drag(wx+180,wy+24,tx+180,ty+24)
        for theme in ("dark","light"):
            click(100,205)
            _,_,w,h=s.window(1)
            cw=w-2; sbw=224 if 224<=cw//3 else 176
            px=sbw+24; pw=cw-sbw-48
            click(px+pw-(122 if theme=="light" else 236)+52,293)
            click(100,247)
            s.drain(.7)
            stem="storage-growth-refusal" if refusal else "storage-usb"
            s.screenshot(out/f"{theme}-{stem}.png")
            snap=s.mem(60096512+26176,512)
            assert struct.unpack_from("<Q",snap,0)[0]==1
            assert struct.unpack_from("<Q",snap,64)[0]==(5 if refusal else 0)
        assert b"BOREALIS_TEST_STORAGE_OVERVIEW" in s.log
    finally:
        s.close()

if __name__=="__main__":
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        kernels=list(pool.map(build,[False,True]))
    for refusal,k in enumerate(kernels):
        capture(k,bool(refusal))
