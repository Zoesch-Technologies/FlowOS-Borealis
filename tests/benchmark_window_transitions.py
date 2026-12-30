#!/usr/bin/env python3
"""Alternating QEMU full-kernel UART transitions. Reports wall time, not Pi timings."""
import argparse, os, selectors, statistics, subprocess, time
from pathlib import Path

def run(path, qemu):
    p=subprocess.Popen([qemu,"-M","raspi4b","-kernel",str(path),"-display","none","-serial","stdio","-monitor","none"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    out={}
    log=b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ)
            def wait(marker,pos=0,timeout=90):
                nonlocal log
                start=time.monotonic()
                while time.monotonic()-start<timeout:
                    if marker in log[pos:]:
                        return time.monotonic()-start
                    if p.poll() is not None:break
                    for k,_ in sel.select(.04):
                        log+=os.read(k.fileobj.fileno(),4096)
                raise RuntimeError(f"Missing {marker!r}: {log[-1500:]!r}")
            def command(name,key,marker):
                pos=len(log)
                p.stdin.write(key);p.stdin.flush()
                out[name]=wait(marker,pos)
            wait(b"INPUT_LOOP_READY")
            command("Settings",b"2",b"VIEW_WIFI_SETTINGS_OK")
            command("Home from Settings",b"1",b"VIEW_DESKTOP_OK")
            command("Calculator",b"3",b"VIEW_APP=2")
            command("Home from Calculator",b"\x1b",b"VIEW_DESKTOP_OK")
            command("Notes",b"4",b"VIEW_APP=3")
            command("Home from Notes",b"\x1b",b"VIEW_DESKTOP_OK")
            command("Terminal",b"5",b"VIEW_APP=4")
            command("Home from Terminal",b"\x1b",b"VIEW_DESKTOP_OK")
            command("Launcher",b"l",b"VIEW_APP=17")
            command("Home from Launcher",b"\x1b",b"VIEW_DESKTOP_OK")
            fb=[s for s in log.decode(errors="replace").splitlines() if "FB_OK " in s]
            if not fb:raise RuntimeError("No framebuffer")
            print(f"Run {path.name}: {fb[0]}, {out}",flush=True)
            return out
    finally:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("baseline",type=Path)
    ap.add_argument("candidate",type=Path)
    ap.add_argument("--repetitions",type=int,default=3)
    args=ap.parse_args()
    qemu=os.environ.get("QEMU_PI4","qemu-system-aarch64")
    values={label:[] for label in ("baseline","candidate")}
    for i in range(args.repetitions):
        # Alternate ordering to reduce systematic warming/order bias.
        order=("baseline","candidate") if i%2==0 else ("candidate","baseline")
        for label in order:values[label].append(run(getattr(args,label),qemu))
    print("Transition | baseline median ms | candidate median ms | ratio")
    for key in values["baseline"][0]:
        b=statistics.median(x[key] for x in values["baseline"])*1000
        c=statistics.median(x[key] for x in values["candidate"])*1000
        print(f"{key} | {b:.1f} | {c:.1f} | {b/c:.2f}x")

if __name__=="__main__":main()
