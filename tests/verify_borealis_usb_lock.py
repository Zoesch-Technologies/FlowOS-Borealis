#!/usr/bin/env python3
"""USB MSC lock / save harness driver.

Runs build/pi4/lock.img (real usb_msc_pi4.flow, vault_notes_pi4.flow and
borealis_block_hw_pi4.flow) in QEMU raspi4b against the RAM xHCI model.
The test-only hook (tests/borealis_usb_csw_hook.flow) writes a valid CSW
after the kernel clears its CSW buffer. Completion events are pre-queued
through the serial console, so success, failure (bad completion code) and
timeout (no event) can be placed at the command, data or status stage.
Recovery events (EP0 transfer events for Bulk-Only Reset and the two
CLEAR_FEATURE(HALT) requests, command completions for Set TR Dequeue) are
pre-queued too, standing for "the drive responds again".
No debugger is used.
"""
import json, os, socket, struct, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get("LOCK_WORK", "/workspace/astral-review/bfull-work/lock"))
WORK.mkdir(parents=True, exist_ok=True)
QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
X = 33558528
ST = X + 3072
NL = bytes([10])

passes = 0
fails = 0
lines = []

def check(cond, msg):
    global passes, fails
    tag = "PASS" if cond else "FAIL"
    if cond:
        passes += 1
    else:
        fails += 1
    line = f"  {tag} {msg}"
    print(line, flush=True)
    lines.append(line)

class Harness:
    def __init__(self):
        qs = WORK / "qmp.sock"; ss = WORK / "ser.sock"
        for s in (qs, ss):
            if s.exists():
                s.unlink()
        self.p = subprocess.Popen([QEMU, "-M", "raspi4b", "-kernel", str(ROOT / "build/pi4/lock.img"),
                                   "-display", "none", "-serial", f"unix:{ss},server,nowait",
                                   "-qmp", f"unix:{qs},server,nowait"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dl = time.monotonic() + 10
        while not (qs.exists() and ss.exists()) and time.monotonic() < dl:
            time.sleep(0.05)
        self.ser = socket.socket(socket.AF_UNIX); self.ser.connect(str(ss)); self.ser.settimeout(0.1)
        q = socket.socket(socket.AF_UNIX); q.connect(str(qs)); self.qf = q.makefile("rwb", buffering=0)
        self.qf.readline(); self.qf.write(b'{"execute":"qmp_capabilities"}' + NL); self.qf.readline()
        self.log = bytearray()
        self.drain(2.0)
        assert b"LK_READY" in self.log, bytes(self.log)
        self.ev = 0
        self.ini = 1
        self.outi = 1
        self.ci = 0

    def qmp(self, o):
        self.qf.write(json.dumps(o).encode() + NL)
        while True:
            j = json.loads(self.qf.readline())
            if "return" in j or "error" in j:
                return j

    def mem(self, addr, n):
        f = WORK / "m.bin"
        self.qmp({"execute": "pmemsave", "arguments": {"val": addr, "size": n, "filename": str(f)}})
        return f.read_bytes()

    def u64(self, a):
        return struct.unpack("<Q", self.mem(a, 8))[0]

    def drain(self, sec):
        dl = time.monotonic() + sec
        while time.monotonic() < dl:
            try:
                c = self.ser.recv(4096)
                if c:
                    self.log.extend(c)
            except socket.timeout:
                pass

    def cmd(self, c, sec=0.25):
        n = len(self.log)
        self.ser.sendall((c + chr(10)).encode())
        self.drain(sec)
        return bytes(self.log[n:]).decode(errors="replace").strip()

    def state(self):
        s = self.cmd("K")
        parts = s.split()
        d = {}
        for i, t in enumerate(parts):
            if t in ("LOCK", "BLOCKED", "READY", "NOTES", "ATTEMPTS", "EVIDX"):
                d[t] = int(parts[i + 1])
        d["raw"] = s
        return d

    # event queue helpers
    def bulk_ev(self, cc, stage):
        if stage == "in":
            self.cmd(f"T {self.ev} {cc} 0 2 1 {self.ini}"); self.ini = (self.ini + 1) % 63
        else:
            self.cmd(f"T {self.ev} {cc} 0 3 0 {self.outi}"); self.outi = (self.outi + 1) % 63
        self.ev += 1

    def ep0_ev(self):
        self.cmd(f"T {self.ev} 1 0 1 0 0"); self.ev += 1

    def cmd_ev(self):
        self.cmd(f"D {self.ev} 1 {self.ci}"); self.ci = (self.ci + 1) % 63
        self.ev += 1

    def queue_write(self, fail_stage=None, kind="fail"):
        """Queue events for one WRITE(10): CBW out, data out, CSW in.
        fail_stage in None/'command'/'data'/'status'; kind 'fail' or 'timeout'.
        A timed-out stage still submits its TRB, so its ring index advances."""
        stages = [("command", "out"), ("data", "out"), ("status", "in")]
        for name, direction in stages:
            if name == fail_stage:
                if kind == "fail":
                    self.bulk_ev(4, direction)  # completion code 4 = USB Transaction Error
                else:
                    if direction == "in":
                        self.ini = (self.ini + 1) % 63
                    else:
                        self.outi = (self.outi + 1) % 63
                return
            self.bulk_ev(1, direction)

    def queue_recovery(self):
        for _ in range(3):
            self.ep0_ev()   # Bulk-Only Mass Storage Reset, CLEAR_HALT IN, CLEAR_HALT OUT
        self.cmd_ev(); self.cmd_ev()  # Set TR Dequeue Pointer on IN and OUT rings

    def sync_indices(self):
        self.ini = self.u64(ST + 56) & 0xFFFFFFFF
        self.outi = self.u64(ST + 64) & 0xFFFFFFFF
        self.ci = self.u64(X + 56)
        self.ev = self.u64(X + 72)

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()

def result_of(resp, name):
    for ln in resp.splitlines():
        parts = ln.split()
        if parts and parts[0] == name:
            d = {"r": int(parts[1])}
            for i, t in enumerate(parts):
                if t in ("LOCK", "BLOCKED", "READY", "NOTES", "ATTEMPTS"):
                    d[t] = int(parts[i + 1])
            return d
    return None

def main():
    h = Harness()
    # sanity: hook fills CSW
    h.queue_write()
    r = result_of(h.cmd("F 657408", 0.6), "FW")
    check(r is not None and r["r"] == 1 and r["LOCK"] == 0 and r["BLOCKED"] == 0,
          f"normal Files write succeeds, lock free: {r}")
    h.queue_write()
    r = result_of(h.cmd("N 133121", 0.6), "NW")
    check(r is not None and r["r"] == 1 and r["LOCK"] == 0 and r["BLOCKED"] == 0,
          f"normal Notes write succeeds, lock free: {r}")
    csw = h.mem(49291264 + 64, 13)
    check(csw[:4] == struct.pack("<I", 0x53425355) and csw[8:12] == bytes(4) and csw[12] == 0,
          f"CSW left by hook has signature, residue 0, status 0: {csw.hex()}")
    # hook disabled: CSW stays cleared -> invalid CSW -> failure (shows the hook is what makes success)
    h.cmd("C 1")
    h.queue_write(); h.queue_recovery()
    r = result_of(h.cmd("F 657408", 0.8), "FW")
    check(r is not None and r["r"] == 0 and r["LOCK"] == 0, f"with hook disabled the cleared CSW is rejected: {r}")
    h.cmd("C 0")
    h.sync_indices()

    for who, letter, name, lba in (("Files", "F", "FW", 657408), ("Notes", "N", "NW", 133121)):
        for stage in ("command", "data", "status"):
            for kind in ("fail", "timeout"):
                if who == "Notes":
                    h.cmd("V")  # stands for Notes re-validation on the next save
                h.queue_write(stage, kind)
                h.queue_recovery()
                wait = 12.0 if kind == "timeout" else 8.0
                t0 = time.monotonic()
                r = result_of(h.cmd(f"{letter} {lba}", wait), name)
                dt = time.monotonic() - t0
                check(r is not None and r["r"] == 0,
                      f"{who} write, {kind} at {stage} stage: save reported failed ({r['r'] if r else None})")
                st = h.state()
                check(st.get("LOCK") == 0, f"{who} {kind} at {stage}: lock free ({st['raw']})")
                check(st.get("BLOCKED") == 0 and st.get("READY") == 1,
                      f"{who} {kind} at {stage}: recovery unblocked storage and restored ready (blocked={st.get('BLOCKED')} ready={st.get('READY')} attempts={st.get('ATTEMPTS')})")
                h.sync_indices()
                if who == "Notes":
                    h.cmd("V")
                h.queue_write()
                r2 = result_of(h.cmd(f"{letter} {lba}", 0.6), name)
                check(r2 is not None and r2["r"] == 1 and r2["LOCK"] == 0,
                      f"{who} {kind} at {stage}: next {who} write succeeds once the drive responds again ({r2})")
                h.sync_indices()

    # repeated failures: three separate failures in a row must each recover
    for i in range(3):
        h.queue_write("data", "fail"); h.queue_recovery()
        r = result_of(h.cmd("F 657408", 0.8), "FW")
        h.sync_indices()
        h.queue_write()
        r2 = result_of(h.cmd("F 657408", 0.6), "FW")
        h.sync_indices()
        check(r and r["r"] == 0 and r2 and r2["r"] == 1,
              f"repeated failure #{i+1}: failed={r['r'] if r else None}, next write={r2['r'] if r2 else None}, {h.state()['raw']}")

    # recovery itself fails (drive does not answer the reset): storage stays blocked
    h.queue_write("command", "fail")
    r = result_of(h.cmd("F 657408", 8.0), "FW")
    st = h.state()
    check(r and r["r"] == 0 and st.get("LOCK") == 0 and st.get("BLOCKED") == 1,
          f"failed recovery (no reset response) keeps storage blocked, lock free: {st['raw']}")
    h.close()
    print(f"USB LOCK HARNESS: {passes} passed, {fails} failed")
    (WORK / "usb_lock_results.txt").write_text(chr(10).join(lines) + chr(10) + f"{passes} passed, {fails} failed" + chr(10))
    return 0 if fails == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
