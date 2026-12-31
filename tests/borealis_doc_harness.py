
"""Test-only full-kernel harness: replaces kernel main with native test code."""
from __future__ import annotations
import json, os, re, selectors, shutil, socket, struct, subprocess, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
CTL = 0x039F0000
DISK = 0x10000000
IN1 = 0x0A000000
IN2 = 0x0A020000
DOCIO = 59834368 + 135168
WM = 125829120
APPBASE = 0x07000000

def source_list():
    s = (ROOT / "scripts/build-pi4-image.sh").read_text()
    start = s.index("cat \\\n    crypto/sha3.flow")
    end = s.index("> build/pi4/kernel_pi4_all.flow", start)
    body = s[start:end].replace("\\\n", " ")
    out = []
    for t in body.split()[1:]:
        if t == '"$EXPAND_MODE_FLOW"':
            t = "kernel/expand_mode_enabled.flow"
        elif "BOREALIS_TEST_DISK_MOD" in t:
            t = "kernel/borealis_test_disk_off.flow"
        out.append(t.strip('"'))
    return out

def get_fn(s, name):
    for m in re.finditer(r'^Define ([^\n]*)', s, re.M):
        n = re.split(r'\s+with\s+|\s+returning\s+', m[1].strip())[0]
        if n == name:
            e = s.index("End definition", m.start()) + len("End definition")
            return s[m.start():e]
    raise KeyError(name)

def replace_fn(s, name, new):
    old = get_fn(s, name)
    return s.replace(old, new, 1)

def build(work: Path, test: str, uart_queue=False, usb_model=False, ota_fixture_pubkey=None, ota_mbox_model=False, ota_fixture_current_version=None) -> Path:
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    flow = Path(os.environ.get("FLOW_DIR", "/workspace/astral-review/flow-90cf4f2"))
    compiler = ROOT / "build/bin/flowc_pi4"
    if not compiler.exists():
        compiler.parent.mkdir(parents=True, exist_ok=True)
        c = "".join((ROOT / "compiler" / f).read_text() for f in ["frontend.flow", "checker.flow", "native_arm64.flow", "pi4_driver.flow"])
        p = work / "compiler.in"
        p.write_text(f"native-x64\n1\n{len(c.splitlines())}\n{c}")
        h = subprocess.check_output([str(flow / "bootstrap/linux-x86_64/flowc_native")], stdin=p.open("rb"), env={"PATH": ""})
        hp = work / "compiler.hex"; hp.write_bytes(h)
        with hp.open("rb") as i, compiler.open("wb") as o:
            subprocess.run([str(flow / "build/hex2bin"), "FLOW_ELF_HEX_BEGIN", "FLOW_ELF_HEX_END"], stdin=i, stdout=o, check=True)
        compiler.chmod(0o755)
    s = "".join((ROOT / f).read_text().rstrip("\n") + "\n" for f in source_list())
    main = get_fn(s, "kernel main")
    s = s.replace(main, "", 1)
    if uart_queue:
        s = replace_fn(s, "uart try getc", f"""Define uart try getc returning whole number
    Set qb to {CTL + 512}
    Set qn to result of mem read u64 with (qb)
    Set qi to result of mem read u64 with (qb plus 8)
    If qi is at least qn
        Return 0
    End if
    Run mem write u64 with (qb plus 8), (qi plus 1)
    Return result of mem read u8 with (qb plus 16 plus qi)
End definition""")
    if usb_model:
        ctl = CTL + 256
        specs = [
            ("present", "kind as whole number and handle as whole number", "kind, handle", "Return 1"),
            ("read", "kind as whole number and handle as whole number and lba as whole number and dst as whole number", "kind, handle, lba, dst", "Run bblk copy with dst, (handle plus lba multiplied by 512), 512\n        Return 1"),
            ("write", "kind as whole number and handle as whole number and lba as whole number and src as whole number", "kind, handle, lba, src", "Run bblk copy with (handle plus lba multiplied by 512), src, 512\n        Return 1"),
            ("flush", "kind as whole number and handle as whole number", "kind, handle", "Return 1"),
        ]
        for idx, (op, params, args, action) in enumerate(specs):
            name = "bblk hw " + op
            original = get_fn(s, name)
            renamed = "dt original " + op
            s = s.replace(original, original.replace("Define " + name, "Define " + renamed, 1), 1)
            s += f"""
Define {name} with {params} returning whole number
    If kind is 1
        If result of mem read u64 with ({ctl + idx*8}) is 1
            Return 0
        End if
        {action}
    End if
    Return result of {renamed} with ({args})
End definition
"""
    if ota_fixture_current_version is not None:
        if ota_fixture_pubkey is None or not usb_model or not ota_mbox_model:
            raise ValueError("Version override requires a disposable, fully modeled OTA harness")
        if not isinstance(ota_fixture_current_version, int) or not 0 < ota_fixture_current_version < 2**31:
            raise ValueError("Invalid fixture version")
        s = replace_fn(s, "ota current ver", f"Define ota current ver returning whole number\n    Return {ota_fixture_current_version}\nEnd definition")
    if ota_fixture_pubkey is not None:
        if len(ota_fixture_pubkey) != 65 or ota_fixture_pubkey[0] != 4:
            raise ValueError("OTA fixture needs an uncompressed P-256 public key")
        lines = ["Define ota pubkey fill with dst as whole number"]
        lines += [f"    Run mem write u8 with (dst plus {i}), {v}" for i, v in enumerate(ota_fixture_pubkey)]
        lines.append("End definition")
        s = replace_fn(s, "ota pubkey fill", "\n".join(lines))
    if ota_mbox_model:
        # Test-only protocol model: enforce SET -> GET -> NOTIFY, inject refusal.
        ctl = CTL + 320
        fail = CTL + 48
        s = replace_fn(s, "mbox call", f"""Define mbox call with buf addr as whole number and chan as whole number returning whole number
    Set n to result of mem read u64 with ({ctl})
    Set tag to result of mem read u32 with (buf addr plus 8)
    Set mode to result of mem read u64 with ({fail})
    If chan is not 8
        Return 0
    End if
    If n is 0 and tag is 229476 and result of mem read u32 with (buf addr plus 20) is 1
        Run mem write u64 with {ctl}, 1
        If mode is 1
            Return 0
        End if
        Run mem write u32 with (buf addr plus 16), 2147483652
        Return 1
    End if
    If n is 1 and tag is 196708
        Run mem write u64 with {ctl}, 2
        If mode is 2
            Return 0
        End if
        Run mem write u32 with (buf addr plus 16), 2147483652
        If mode is not 3
            Run mem write u32 with (buf addr plus 20), 1
        End if
        Return 1
    End if
    If n is 2 and tag is 196680
        Run mem write u64 with {ctl}, 3
        If mode is 4
            Return 0
        End if
        Return 1
    End if
    Return 0
End definition""")
    s += "\n" + test + "\n"
    inp = work / "test.in"
    inp.write_text(f"arm64-pi4\n1\n{len(s.splitlines())}\n{s}")
    with inp.open("rb") as f:
        h = subprocess.run([str(compiler)], stdin=f, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={"PATH": ""}).stdout
    hp = work / "test.hex"; hp.write_bytes(h)
    if b"\n" not in h or b"FLOW_ARM64_HEX_BEGIN" not in h.splitlines():
        msg = h.decode(errors="replace").strip()[:2000]
        lines = s.splitlines()
        m = re.search(r'FLOW_ERR:\d+:(\d+):', msg)
        if m:
            n = int(m[1]) + 3
            msg += "\n" + "\n".join(lines[max(0, n-3):n+2])
        raise RuntimeError(msg)
    img = work / "test.img"
    with hp.open("rb") as i, img.open("wb") as o:
        subprocess.run([str(flow / "build/hex2bin"), "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"], stdin=i, stdout=o, check=True)
    return img

class Result:
    def __init__(self, log, disk, control):
        self.log, self.disk, self.control = log, disk, control

def run(kernel: Path, work: Path, mode=0, disk: bytes | None = None, fault=0,
        first=b"", second=b"", option=0, timeout=60) -> Result:
    tmp = Path(tempfile.mkdtemp(prefix="run-", dir=work))
    try:
        ctl = struct.pack("<10Q", mode, fault, DISK, len(disk or b"") // 512, len(first), len(second), option, 0, 0, 0)
        cmd = [QEMU, "-M", "raspi4b", "-kernel", str(kernel), "-display", "none", "-serial", "stdio"]
        (tmp / "ctl").write_bytes(ctl)
        cmd += ["-device", f"loader,file={tmp/'ctl'},addr=0x{CTL:x},force-raw=on"]
        for name, addr, data in [("disk", DISK, disk), ("in1", IN1, first), ("in2", IN2, second)]:
            if data:
                (tmp / name).write_bytes(data)
                cmd += ["-device", f"loader,file={tmp/name},addr=0x{addr:x},force-raw=on"]
        # Local TCP QMP works in sandboxes where Unix-domain socket creation
        # is prohibited. Bind only loopback, never expose control externally.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            qport = reservation.getsockname()[1]
        cmd += ["-qmp", f"tcp:127.0.0.1:{qport},server=on,wait=off"]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = b""
        try:
            deadline = time.monotonic() + timeout
            with selectors.DefaultSelector() as sel:
                sel.register(p.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    for key, _ in sel.select(.1):
                        chunk = os.read(key.fileobj.fileno(), 65536)
                        log += chunk
                    if b"DOC_TEST_DONE" in log or p.poll() is not None:
                        break
            if b"DOC_TEST_DONE" not in log:
                raise RuntimeError(f"Test mode {mode}, fault {fault} timed out:\n{log.decode(errors='replace')}")
            out = b""
            with socket.create_connection(("127.0.0.1", qport), timeout=20) as sock:
                sock.settimeout(20)
                f = sock.makefile("rwb", buffering=0)
                f.readline()
                def q(name, args=None):
                    req = {"execute": name}
                    if args is not None: req["arguments"] = args
                    f.write(json.dumps(req).encode() + b"\n")
                    while True:
                        r = json.loads(f.readline())
                        if "error" in r: raise RuntimeError(r)
                        if "return" in r: return r
                q("qmp_capabilities")
                if disk is not None:
                    q("pmemsave", {"val": DISK, "size": len(disk), "filename": str(tmp / "out")})
                    out = (tmp / "out").read_bytes()
                q("pmemsave", {"val": CTL, "size": 1024, "filename": str(tmp / "cout")})
                control = (tmp / "cout").read_bytes()
            return Result(log.decode(errors="replace"), out, control)
        finally:
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill(); p.wait()
            p.stdout.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

INIT = f"""Define dt eq with got as whole number and expected as whole number and label as text
    If got is expected
        Run uart puts with "PASS "
    Otherwise
        Run uart puts with "FAIL "
        Run uart put dec with got
        Run uart puts with " expected "
        Run uart put dec with expected
        Run uart puts with " "
    End if
    Run uart putln with label
End definition

Define dt reset
    Run bblk init
    Run exfat init
    Run fat32l init
    Run fops init
    Run docio init
    Set wm to result of bwm base
    Run bblk clear with wm, 8192
    Run mem write u64 with wm, 1
    Run mem write u64 with (wm plus 8), 1920
    Run mem write u64 with (wm plus 16), 1080
    Set ab to {APPBASE}
    Run bblk clear with ab, 819200
    Run mem write u64 with (wm plus 216), ab
    Run bblk clear with (result of bfiles base), 32768
    Run bblk clear with {CTL + 512}, 256
    Set ctl to {CTL}
    If result of mem read u64 with (ctl plus 24) is greater than 0
        Set dev to result of bblk register drive with (3, (result of mem read u64 with (ctl plus 16)), (result of mem read u64 with (ctl plus 24)), 0, 0, "RAM")
        Set np to result of bblk scan drive with (dev)
    End if
    Set slot to result of bwm open window with (8, 40, 60, 1140, 800)
    Run mem write u64 with (wm plus 32), slot
End definition

Define dt put with dst as whole number and s as text returning whole number
    Return result of fops put cstr with (dst, s)
End definition

Define dt name returning whole number
    Return {CTL + 1024}
End definition

Define dt write with appid as whole number and folder as whole number and s as text and overwrite as whole number returning whole number
    Set n to result of fops put cstr with ({CTL + 1024}, s)
    Return result of docio write file with (appid, folder, {CTL + 1024}, n, overwrite)
End definition

Define dt read with appid as whole number and folder as whole number and s as text returning whole number
    Set n to result of fops put cstr with ({CTL + 1024}, s)
    Return result of docio read file with (appid, folder, {CTL + 1024}, n)
End definition
"""

FINISH = """
    Run uart puts with "DOC_WRITES "
    Run uart put dec with (result of bblk write count)
    Run uart putln with ""
    Run uart putln with "DOC_TEST_DONE"
    While 1 is 1
        Set spin to 0
    End while
End definition
"""

def report(res: Result):
    print(res.log.strip(), flush=True)
    assert not re.search(r'^FAIL', res.log, re.M), res.log
