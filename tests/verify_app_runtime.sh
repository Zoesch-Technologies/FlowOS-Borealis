#!/usr/bin/env bash
# Native complete-kernel UI navigation under QEMU. No physical USB/network claim.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
import os, selectors, subprocess, time
from pathlib import Path
q=os.environ.get("QEMU_PI4","qemu-system-aarch64")
p=subprocess.Popen([q,"-M","raspi4b","-kernel","build/kernel8.img","-display","none","-serial","stdio","-monitor","none"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
log=b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout,selectors.EVENT_READ)
        def wait(marker,pos=0,secs=50):
            global log
            start=time.monotonic()
            while time.monotonic()-start<secs:
                if marker in log[pos:]:
                    return time.monotonic()-start
                if p.poll() is not None: break
                for k,_ in sel.select(.2):
                    log+=os.read(k.fileobj.fileno(),4096)
            raise AssertionError(f"Missing {marker!r}\n{log[-2000:]!r}")
        def command(cmd, marker, desc):
            pos=len(log)
            p.stdin.write(cmd);p.stdin.flush()
            elapsed=wait(marker,pos)
            print(f"PASS {desc} QEMU {elapsed:.3f}s")
        wait(b"INPUT_LOOP_READY")
        command(b"2", b"VIEW_WIFI_SETTINGS_OK","Settings")
        command(b"1", b"VIEW_DESKTOP_OK","Home")
        before=len(log)
        command(b"2", b"VIEW_WIFI_SETTINGS_OK","Settings repeat")
        assert b"VIEW_CACHE_HIT" in log[before:], "repeat Settings did not reuse page in double-buffer QEMU"
        command(b"1", b"VIEW_DESKTOP_OK","Home repeat")
        command(b"w",b"DESKTOP_DETAILS_CHANGED","Session detail toggle")
        command(b"w",b"DESKTOP_DETAILS_CHANGED","Session detail restore")
        command(b"r",b"DESKTOP_REFRESHED","Refresh snapshot")
        command(b"l",b"VIEW_APP=17","Keyboard All apps")
        command(b"b",b"VIEW_APP=5","Keyboard Bench via All apps")
        command(b"\x1b",b"VIEW_DESKTOP_OK","Bench exits")
        command(b"3", b"VIEW_APP=2","Calculator")
        # Calculator digits 1 and 2 must not route away from the app.
        p.stdin.write(b"1+2=");p.stdin.flush();time.sleep(.3)
        command(b"\x1b",b"VIEW_DESKTOP_OK","Calculator exits")
        command(b"4", b"VIEW_APP=3","Notes")
        p.stdin.write(b"hello j");p.stdin.flush();time.sleep(.3)
        command(b"\x1b",b"VIEW_DESKTOP_OK","Notes exits")
        assert b"SSID (max 32 bytes" not in log, "typing j entered credential console"
        command(b"5", b"VIEW_APP=4","Terminal")
        p.stdin.write(b"help\r");p.stdin.flush();time.sleep(.3)
        command(b"\x1b",b"VIEW_DESKTOP_OK","Terminal exits")
        command(b"6", b"VIEW_APP=6","Files no-device handling")
        command(b"\x1b",b"VIEW_DESKTOP_OK","Files exits")
        command(b"7", b"VIEW_APP=7","Network diagnostic")
        p.stdin.write(b"t");p.stdin.flush();time.sleep(.3)
        command(b"\x1b",b"VIEW_DESKTOP_OK","Network diagnostic exits")
        command(b"m", b"VIEW_APP=18","Marketplace catalog")
        command(b"\x1b",b"VIEW_DESKTOP_OK","Marketplace exits")
        command(b"8", b"VIEW_APP=8", "FlowCode editor")
        command(b"\x1b", b"VIEW_DESKTOP_OK", "FlowCode returns Home")
        command(b"9", b"VIEW_APP=11", "FlowWord editor")
        p.stdin.write(b"FlowOS");p.stdin.flush();time.sleep(.3)
        command(b"\x1b", b"VIEW_DESKTOP_OK", "FlowWord returns Home")
        command(b"q", b"VIEW_APP=19", "Shutdown confirmation")
        command(b"\x1b", b"VIEW_DESKTOP_OK", "Shutdown cancel")
        command(b"q", b"VIEW_APP=19", "Shutdown confirmation again")
        command(b"\r", b"POWER_HALT_READY", "Explicit safe halt")
        print("PASS native full-kernel launcher, caching, no-device app navigation and halt")
finally:
    p.terminate()
    try:p.wait(timeout=5)
    except subprocess.TimeoutExpired:p.kill();p.wait()
    Path("build/qemu-app-runtime.log").write_bytes(log)
PY
