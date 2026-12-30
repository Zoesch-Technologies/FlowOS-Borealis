#!/usr/bin/env python3
"""USB MSC lock / save harness driver.

Runs build/pi4/lock.img (real usb_msc_pi4.flow, vault_notes_pi4.flow and
borealis_block_hw_pi4.flow) in QEMU raspi4b against the RAM xHCI model.
- The test-only hook (tests/borealis_usb_csw_hook.flow) writes a valid CSW
  after the kernel clears its CSW buffer.
- Bulk completion events are pre-queued through the serial console, so
  success, failure (bad completion code) and timeout (no event) can be
  placed at the command, data or status stage.
- Recovery answers (EP0 events for Bulk-Only Reset and both
  CLEAR_FEATURE(HALT) requests, command completions for Set TR Dequeue) are
  produced by the RAM-model controller only after the kernel posts those
  EP0 / command TRBs, as real hardware would. Nothing is queued early, so a
  timing-out bulk poll cannot swallow recovery answers.
- Model state is fully reset between cases (command P).
No debugger is used.
"""
import atexit, ctypes, json, os, re, signal, socket, struct, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get("LOCK_WORK", "/workspace/astral-review/bfull-work/lock"))
WORK.mkdir(parents=True, exist_ok=True)
QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
X = 33558528
ST = X + 3072
OUT_RING = 49287168
IN_RING = 49283072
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

def connect(path, proc, deadline):
    while True:
        if proc.poll() is not None:
            raise RuntimeError(f"QEMU exited during startup with code {proc.returncode}")
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.settimeout(30)
            sock.connect(str(path))
            return sock
        except (FileNotFoundError, ConnectionRefusedError):
            sock.close()
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out connecting to QEMU socket {path}")
            time.sleep(0.05)
        except BaseException:
            sock.close()
            raise


def stop_with_parent(parent):
    # Linux terminates QEMU even if the Python runner is killed without cleanup.
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
        if os.getppid() != parent:
            os._exit(1)


class Harness:
    def __init__(self):
        qs = WORK / "qmp.sock"; ss = WORK / "ser.sock"
        for s in (qs, ss):
            s.unlink(missing_ok=True)
        self.ser = None
        self.q = None
        self.qf = None
        self.closed = False
        self.log = bytearray()
        self.stderr_path = WORK / "qemu-stderr.log"
        self.stderr = self.stderr_path.open("wb")
        parent = os.getpid()
        self.p = None
        try:
            self.p = subprocess.Popen([QEMU, "-S", "-M", "raspi4b", "-kernel", str(ROOT / "build/pi4/lock.img"),
                                       "-display", "none", "-serial", f"unix:{ss},server,nowait",
                                       "-qmp", f"unix:{qs},server,nowait"],
                                      stdout=subprocess.DEVNULL, stderr=self.stderr,
                                      preexec_fn=lambda: stop_with_parent(parent))
            atexit.register(self.close)
            deadline = time.monotonic() + 10
            self.ser = connect(ss, self.p, deadline)
            self.ser.settimeout(0.1)
            self.q = connect(qs, self.p, deadline)
            self.qf = self.q.makefile("rwb", buffering=0)
            greeting = self.qf.readline()
            if not greeting or "QMP" not in json.loads(greeting):
                raise RuntimeError(f"Invalid QMP greeting: {greeting!r}")
            self.qmp({"execute": "qmp_capabilities"})
            self.qmp({"execute": "cont"})
            self.wait_for(lambda: b"LK_READY" in self.ready_lines(), 30, "LK_READY")
        except BaseException as e:
            stderr = self.stderr_path.read_bytes()
            self.close()
            if isinstance(e, Exception):
                raise RuntimeError(f"USB harness startup failed: {e}; serial={bytes(self.log)!r}; "
                                   f"QEMU stderr={stderr!r}") from e
            raise

    def ready_lines(self):
        chunks = bytes(self.log).split(NL)
        return [line.strip() for line in chunks[:-1]]

    def qmp(self, o):
        self.qf.write(json.dumps(o).encode() + NL)
        while True:
            raw = self.qf.readline()
            if not raw:
                raise RuntimeError(f"QMP connection closed during {o}")
            j = json.loads(raw)
            if "error" in j:
                raise RuntimeError(f"QMP command failed: {o}: {j['error']}")
            if "return" in j:
                return j

    def wait_for(self, done, timeout, description):
        deadline = time.monotonic() + timeout
        while not done():
            if self.p.poll() is not None:
                raise RuntimeError(f"QEMU exited with code {self.p.returncode} waiting for {description}; "
                                   f"serial tail={bytes(self.log[-2000:])!r}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out after {timeout}s waiting for {description}; "
                                   f"serial tail={bytes(self.log[-2000:])!r}")
            self.ser.settimeout(min(0.2, remaining))
            try:
                c = self.ser.recv(4096)
            except socket.timeout:
                continue
            if c:
                self.log.extend(c)
            else:
                raise RuntimeError(f"Serial connection closed waiting for {description}; "
                                   f"serial tail={bytes(self.log[-2000:])!r}")

    def mem(self, addr, n):
        f = WORK / "m.bin"
        self.qmp({"execute": "pmemsave", "arguments": {"val": addr, "size": n, "filename": str(f)}})
        return f.read_bytes()

    def u64(self, a):
        return struct.unpack("<Q", self.mem(a, 8))[0]

    def cmd(self, c, sec=0.25):
        # Every command used here ends with a complete report line.
        # Previous fixed waits become a minimum allowance, not a fixed delay.
        n = len(self.log)
        self.ser.sendall((c + chr(10)).encode())

        def done():
            complete = bytes(self.log[n:]).split(NL)[:-1]
            return any(re.fullmatch(rb"[A-Z]+ [0-9-]+ LOCK .* EVIDX [0-9-]+", line.strip())
                       for line in complete)

        self.wait_for(done, max(30.0, sec * 2), f"response to {c!r}")
        return bytes(self.log[n:]).decode(errors="replace").strip()

    def state(self):
        s = self.cmd("K")
        parts = s.split()
        d = {}
        for i, t in enumerate(parts):
            if t in ("LOCK", "BLOCKED", "READY", "NOTES", "ATTEMPTS", "EVIDX"):
                d[t] = int(parts[i + 1])
        d["stale"] = self.u64(ST + 216)
        d["raw"] = s
        return d

    def reset(self):
        self.cmd("P")
        self.ini = 1
        self.outi = 1
        self.ev = 0

    def sync(self):
        self.ini = self.u64(ST + 56) & 0xFFFFFFFF
        self.outi = self.u64(ST + 64) & 0xFFFFFFFF
        self.ev = self.u64(X + 72)

    def bulk_ev(self, cc, direction):
        if direction == "in":
            self.cmd(f"T {self.ev} {cc} 0 2 1 {self.ini}"); self.ini = (self.ini + 1) % 63
        else:
            self.cmd(f"T {self.ev} {cc} 0 3 0 {self.outi}"); self.outi = (self.outi + 1) % 63
        self.ev += 1

    def queue_write(self, fail_stage=None, kind="fail"):
        """Events for one WRITE(10): CBW out, data out, CSW in. Returns the
        TRB address of the failed/timed-out stage (or None)."""
        self.sync()
        bad = None
        for name, direction in (("command", "out"), ("data", "out"), ("status", "in")):
            ring, idx = (IN_RING, self.ini) if direction == "in" else (OUT_RING, self.outi)
            if name == fail_stage:
                bad = ring + idx * 16
                if kind == "fail":
                    self.bulk_ev(4, direction)  # completion code 4 = USB Transaction Error
                else:
                    if direction == "in":
                        self.ini = (self.ini + 1) % 63
                    else:
                        self.outi = (self.outi + 1) % 63
                return bad
            self.bulk_ev(1, direction)
        return None

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.p is not None:
                if self.p.poll() is None:
                    self.p.terminate()
                try:
                    self.p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.p.kill()
                    self.p.wait()
        finally:
            for resource in (self.qf, self.q, self.ser, self.stderr):
                if resource is not None:
                    resource.close()
            for name in ("qmp.sock", "ser.sock"):
                (WORK / name).unlink(missing_ok=True)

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

WRITERS = (("Files", "F", "FW", 657408), ("Notes", "N", "NW", 133121))

def write(h, who, wait):
    letter, name, lba = {"Files": ("F", "FW", 657408), "Notes": ("N", "NW", 133121)}[who]
    if who == "Notes":
        h.cmd("V")  # stands for Notes re-validation at the start of the next save
    return result_of(h.cmd(f"{letter} {lba}", wait), name)

def next_writes_ok(h, label):
    for who in ("Files", "Notes"):
        h.queue_write()
        r = write(h, who, 0.6)
        check(r is not None and r["r"] == 1 and r["LOCK"] == 0,
              f"{label}: next {who} write succeeds once the drive responds again ({r})")

def run_cases(h):
    h.reset()
    h.queue_write()
    r = write(h, "Files", 0.6)
    check(r is not None and r["r"] == 1 and r["LOCK"] == 0 and r["BLOCKED"] == 0, f"normal Files write succeeds, lock free: {r}")
    h.queue_write()
    r = write(h, "Notes", 0.6)
    check(r is not None and r["r"] == 1 and r["LOCK"] == 0 and r["BLOCKED"] == 0, f"normal Notes write succeeds, lock free: {r}")
    csw = h.mem(49291264 + 64, 13)
    check(csw[:4] == struct.pack("<I", 0x53425355) and csw[8:12] == bytes(4) and csw[12] == 0,
          f"CSW left by hook has signature, residue 0, status 0: {csw.hex()}")
    h.cmd("C 1")
    h.queue_write()
    r = write(h, "Files", 0.8)
    check(r is not None and r["r"] == 0 and r["LOCK"] == 0, f"with hook disabled the cleared CSW is rejected: {r}")

    for who, _, _, _ in WRITERS:
        for stage in ("command", "data", "status"):
            for kind in ("fail", "timeout"):
                h.reset()
                bad = h.queue_write(stage, kind)
                wait = 12.0 if kind == "timeout" else 8.0
                r = write(h, who, wait)
                label = f"{who} write, {kind} at {stage} stage"
                check(r is not None and r["r"] == 0, f"{label}: save reported failed ({r['r'] if r else None})")
                st = h.state()
                check(st.get("LOCK") == 0, f"{label}: lock free ({st['raw']})")
                check(st.get("BLOCKED") == 0 and st.get("READY") == 1,
                      f"{label}: recovery (reset, clear both halts) unblocked storage and kept it ready (blocked={st.get('BLOCKED')} ready={st.get('READY')})")
                next_writes_ok(h, label)

    # late completion of a timed-out transfer, arriving during recovery
    for when, code in (("during", 1), ("after", 2)):
        h.reset()
        bad = h.queue_write("data", "timeout")
        dci = 3
        h.cmd(f"L {bad} {dci} {code}")
        r = write(h, "Files", 12.0)
        st = h.state()
        label = f"late completion of timed-out data transfer arriving {when} recovery"
        check(r is not None and r["r"] == 0 and st.get("LOCK") == 0 and st.get("BLOCKED") == 0,
              f"{label}: timed-out save reported failed, lock free, recovered ({r}, {st['raw']})")
        next_writes_ok(h, label)

    # more than two recoveries over time
    h.reset()
    for i in range(4):
        stage = ("command", "data", "status", "data")[i]
        kind = ("fail", "timeout", "fail", "timeout")[i]
        h.queue_write(stage, kind)
        r = write(h, "Files" if i % 2 == 0 else "Notes", 12.0)
        st = h.state()
        h.queue_write()
        r2 = write(h, "Files", 0.6)
        h.queue_write()
        r3 = write(h, "Notes", 0.6)
        check(r and r["r"] == 0 and r2 and r2["r"] == 1 and r3 and r3["r"] == 1 and st.get("BLOCKED") == 0,
              f"recovery #{i+1} in a row ({kind} at {stage}): failed={r['r'] if r else None}, next Files={r2['r'] if r2 else None}, next Notes={r3['r'] if r3 else None}, {st['raw']}")

    # drive does not answer the reset: stays blocked, save reported failed
    h.reset()
    h.cmd("Z 0")
    h.queue_write("command", "fail")
    r = write(h, "Files", 10.0)
    st = h.state()
    check(r is not None and r["r"] == 0 and st.get("LOCK") == 0 and st.get("BLOCKED") == 1 and st.get("READY") == 0,
          f"no response to reset: save reported failed, lock free, storage stays blocked ({r}, {st['raw']})")
    h.cmd("Z 1")
    h.queue_write()
    r2 = write(h, "Files", 0.6)
    check(r2 is not None and r2["r"] == 0 and h.state().get("BLOCKED") == 1,
          f"no response to reset: later write still refused while blocked ({r2})")

    # unplugged drive is never marked ready
    h.reset()
    h.cmd("B 0")  # port: no device connected
    h.queue_write()
    r = write(h, "Files", 8.0)
    st = h.state()
    check(r is not None and r["r"] == 0 and st.get("READY") == 0 and st.get("LOCK") == 0,
          f"unplugged before write: write refused, drive not ready ({r}, {st['raw']}, stale={st['stale']})")
    h.reset()
    h.queue_write("status", "fail")
    h.cmd("B 0")  # unplugged while the failing transfer/recovery runs: answers still arrive from model
    r = write(h, "Files", 8.0)
    st = h.state()
    check(st.get("READY") == 0 and st.get("LOCK") == 0,
          f"unplugged during failed transfer: recovery does not mark the drive ready ({r}, {st['raw']}, stale={st['stale']})")
    return True

def main():
    h = Harness()
    try:
        run_cases(h)
    finally:
        (WORK / "serial.log").write_bytes(h.log)
        h.close()
    print(f"USB LOCK HARNESS: {passes} passed, {fails} failed")
    (WORK / "usb_lock_results.txt").write_text(chr(10).join(lines) + chr(10) + f"{passes} passed, {fails} failed" + chr(10))
    return 0 if fails == 0 else 1

def interrupted(signum, frame):
    raise SystemExit(128 + signum)

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    sys.exit(main())
