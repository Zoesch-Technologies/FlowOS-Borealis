#!/usr/bin/env python3
"""Test-only kernel: serve an older two-partition drive through the USB disk API.

The kernel's actual USB storage boot, USB block-device registration, partition
scan, Files app, and Settings app remain unchanged. No SD device is initialized.
Never package this test kernel.
"""
import os, re, sys, time, struct, subprocess, tempfile, zipfile, json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.dont_write_bytecode = True
sys.path.insert(0, str(root / "tests"))
import verify_borealis_files_e2e as e

flow = Path(os.environ.get("FLOW_DIR", "/workspace/astral-review/flow-90cf4f2"))
out = Path(os.environ.get("BOREALIS_LEGACY_OUT", "/workspace/astral-review/borealis-full-ui-shots/legacy-usb"))
work = root / "build" / "legacy-usb"
DISK = 0x10000000

def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("PASS " + msg, flush=True)

def replace_function(src, name, body):
    pattern = re.compile(r"^(Define " + re.escape(name) + r" with [^\n]*\n).*?^End definition$", re.M | re.S)
    matches = list(pattern.finditer(src))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one definition of {name}, found {len(matches)}")
    m = matches[0]
    return src[:m.start()] + m.group(1) + "".join("    " + l + "\n" for l in body.splitlines()) + "End definition" + src[m.end():]

def run(args, **kw):
    subprocess.run([str(a) for a in args], check=True, **kw)

def main():
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    stage = Path("/workspace/astral-review/borealis-stage1-release/FlowOS-Borealis-Stage1-Pi4-image.zip")
    disk = work / "legacy.img"
    with zipfile.ZipFile(stage) as z:
        names = [n for n in z.namelist() if n.endswith(".img")]
        assert len(names) == 1
        disk.write_bytes(z.read(names[0]))
    data = disk.read_bytes()
    assert data[510:512] == b"\x55\xaa"
    assert data[450] == 12 and data[466] == 0x83 and data[478:510] == bytes(32)
    p1 = struct.unpack_from("<I", data, 454)[0]
    assert data[p1*512+82:p1*512+90] == b"FAT32   "
    loaded = len(data)//512
    # A larger USB drive containing the unchanged older two-partition image.
    sectors = 1024*1024*1024//512

    src = Path(os.environ.get("BOREALIS_LEGACY_SOURCE", root / "build/pi4/kernel_pi4_all.flow")).read_text()
    src = replace_function(src, "pi usb storage link present", "Return 1")
    src = replace_function(src, "pi usb notes media exclusive", "Return 1")
    src = replace_function(src, "pi usb disk open", f"""Run mem write u64 with (xst plus 3168), {sectors-1}
Run mem write u64 with (xst plus 3176), 512
Run mem write u64 with (xst plus 3160), 1
Run mem write u64 with (xst plus 2744), 0
Run mem write u64 with (xst plus 2784), {DISK + 0x10000000}
Return 1""")
    src = replace_function(src, "pi usb disk read sector", f"""If lba is below 0 or lba is at least {sectors}
    Return 0
End if
Run bblk clear with dst, 512
If lba is below {loaded}
    Run bblk copy with dst, ({DISK} plus lba multiplied by 512), 512
End if
Return 1""")
    for name in ("pi usb bot expand write", "pi usb bot expand sync", "bblk hw write"):
        src = replace_function(src, name, """Run uart putln with "BOREALIS_TEST_LEGACY_USB_UNEXPECTED_WRITE"
Return 0""")
    anchor = "                Run bblk init\n"
    assert src.count(anchor) == 1
    src = src.replace(anchor, """                Run uart putln with "BOREALIS_TEST_LEGACY_USB"
                Set legacy test boot to result of pi borealis storage boot with (fullusb st)
""" + anchor)
    inp = work / "kernel.in"
    inp.write_text(f"arm64-pi4\n1\n{src.count(chr(10))}\n" + src)
    hexp = work / "kernel.hex"
    with inp.open("rb") as fi, hexp.open("wb") as fo:
        run([root/"build/bin/flowc_pi4"], stdin=fi, stdout=fo, env={})
    text = hexp.read_text(errors="replace")
    if "FLOW_ARM64_HEX_BEGIN" not in text:
        raise RuntimeError("\n".join([l for l in text.splitlines() if l.strip()][:30]))
    with hexp.open("rb") as fi, (work/"kernel.raw").open("wb") as fo:
        run([flow/"build/hex2bin","FLOW_ARM64_HEX_BEGIN","FLOW_ARM64_HEX_END"],stdin=fi,stdout=fo)
    k = work/"kernel8.img"
    for args in [
        ["scripts/pack_wifi_firmware.py",work/"kernel.raw","firmware/test-supplicant",k],
        ["scripts/pack_astral_audio.py",k,"assets/audio/Astral-Celestial-Hum-3.5s.wav"],
        ["scripts/pack_astral_art.py",k,"assets/borealis"],
        ["scripts/pack_borealis_ui.py",k,"assets/borealis-ui","assets/licenses"],
    ]:
        run(["python3",*args],stdout=subprocess.DEVNULL)

    e.KERNEL=k
    e.WORK=work
    # The legacy QEMU descriptor is not used by this kernel; load the image itself.
    original = subprocess.Popen
    def popen(cmd,*args,**kw):
        if isinstance(cmd,list) and cmd and str(cmd[0])==str(e.QEMU):
            cmd=list(cmd)+["-device",f"loader,file={disk},addr=0x{DISK:x},force-raw=on"]
        return original(cmd,*args,**kw)
    s=None
    subprocess.Popen=popen
    try:
        s=e.BootedSession(None)
    finally:
        subprocess.Popen=original
    try:
        s.wait_serial(b"INPUT_LOOP_READY",90)
        s.drain(.5)
        q=lambda b,o:struct.unpack_from("<q",b,o)[0]
        blk=s.mem(58720256,1280+16*128)
        ov=s.mem(117497856,512)
        driver=blk[256:384]
        parts=[]
        for i in range(q(blk,16)):
            p=blk[1280+i*128:1280+(i+1)*128]
            parts.append([q(p,o) for o in range(0,128,8)])
        print("BLOCK", {"drives":q(blk,8),"kind":q(driver,8),"legacy":q(driver,120),"parts":q(blk,16)})
        print("OVERVIEW", {"valid":q(ov,0),"layout":q(ov,8),"count":q(ov,16),"expand_state":q(ov,56),"expand_reason":q(ov,64)})
        (out/"legacy-usb-data.json").write_text(json.dumps({
            "drive_count":q(blk,8),"drive_kind":q(driver,8),"legacy_drive":q(driver,120),
            "block_partitions":[{"active":p[0],"drive":p[1],"partition":p[2]} for p in parts],
            "overview":{"valid":q(ov,0),"layout":q(ov,8),"count":q(ov,16),
                        "sizes":[q(ov,128+i*96+48) for i in range(2)]}
        },indent=2)+"\n")
        check(b"BOREALIS_TEST_LEGACY_USB" in s.log,"legacy USB test kernel started")
        check(q(blk,8)==1 and q(driver,8)==1 and q(driver,120)==1,
              "block layer registered one USB drive as an older two-partition drive")
        check(q(blk,16)==2 and [p[2] for p in parts]==[1,2] and all(p[1]==0 for p in parts),
              "block layer contains only USB partitions 1 and 2")
        check(q(ov,0)==1 and q(ov,8)==1 and q(ov,16)==2,
              "USB overview generated from the drive reports the older two-partition layout")
        check(q(ov,56)==4 and q(ov,64)==3,
              "expansion leaves the older USB layout unchanged with reason 3")
        check([q(ov,128+i*96+48) for i in range(2)]==[131072*512,129024*512],
              "USB overview reports the original Boot and System sizes")

        def launch(app,name):
            s.click(64,22);s.key(name.encode());s.key(b"\r");s.drain(.8)
            # A busy host can delay the desktop response beyond the initial wait.
            deadline = time.monotonic() + 15
            while True:
                try:
                    x,y,w,h=s.window(app)
                    break
                except AssertionError:
                    if time.monotonic() >= deadline or s.proc.poll() is not None:
                        raise
                    s.drain(.25)
            s.drag(x+180,y+24,(1920-w)//2+180,44+(976-44-h)//2+24)
            return s.window(app)

        x,y,w,h=launch(6,"files")
        check(struct.unpack("<q",s.mem(60096512+208,8))[0]==1,
              "Files selects the older-drive message instead of the no-drive message")
        s.screenshot(out/"dark-files-legacy-usb.png")
        s.click(x+w-24,y+24)
        x,y,w,h=launch(1,"settings")

        def click(cx,cy):
            x,y,w,h=s.window(1)
            s.click(x+1+cx,y+48+cy)

        def theme(light):
            click(100,205)
            _,_,w,h=s.window(1)
            cw=w-2;sbw=224 if 224<=cw//3 else 176
            px=sbw+24;pw=cw-sbw-48
            click(px+pw-(122 if light else 236)+52,293)

        theme(False);click(100,247);s.drain(.6)
        snap=s.mem(60096512+26176,512)
        check(snap==ov,"Settings Storage uses the cached USB overview")
        s.screenshot(out/"dark-settings-legacy-usb.png")
        theme(True);click(100,247);s.drain(.6)
        s.screenshot(out/"light-settings-legacy-usb.png")
        x,y,w,h=s.window(1);s.click(x+w-24,y+24)
        launch(6,"files")
        s.screenshot(out/"light-files-legacy-usb.png")
        check(b"BOREALIS_TEST_LEGACY_USB_UNEXPECTED_WRITE" not in s.log,
              "older USB drive was not modified")
    finally:
        if s is not None:
            (work/"serial.log").write_bytes(s.log)
            s.close()

if __name__=="__main__":
    main()
