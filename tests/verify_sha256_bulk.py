#!/usr/bin/env python3
"""Native scalar bulk SHA-256 tests, using hashlib as independent oracle.
Runs the compiled Flow code on QEMU's Pi4 machine; no guest OS or SHA extensions.
Benchmarks the same 64 KiB input using original and bulk paths. Optional full
release kernel is checked byte-for-byte plus a one-byte tamper (both digests).
Virtual timing (--icount) is instruction-proportional, not physical latency.
"""
import argparse, hashlib, os, random, re, selectors, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build/pi4/sha256-bulk"
ADDR = 0x10000000
SCR = 0x02000000
OUT = SCR + 2048
def run_qemu(kernel, payload_file, icount=False):
    q = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
    cmd = [q, "-M", "raspi4b", "-kernel", str(kernel), "-display", "none",
           "-serial", "stdio", "-monitor", "none", "-device",
           f"loader,file={payload_file},addr={ADDR:#x},force-raw=on"]
    if icount:
        cmd += ["-icount", "shift=0,align=off,sleep=off"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    buf = b""; started = time.monotonic()
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            while time.monotonic()-started < 180 and b"SHA256_BULK_DONE" not in buf:
                for key,_ in sel.select(0.2):
                    buf += os.read(key.fileobj.fileno(), 65536)
                if p.poll() is not None:
                    break
        if b"SHA256_BULK_DONE" not in buf:
            raise RuntimeError(f"native harness incomplete: {buf[-4000:]!r}")
        return buf.decode(errors="replace")
    finally:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--payload", type=Path, required=True)
    ap.add_argument("--icount", action="store_true")
    args = ap.parse_args()
    raw = args.payload.read_bytes()
    assert 1 <= len(raw) <= 15204352
    WORK.mkdir(parents=True, exist_ok=True)
    rng = random.Random(12345)
    # Separate random input so tests are not just zero-heavy packed kernel.
    prefix = b"abc" + bytes(rng.randrange(256) for _ in range(65536+32))
    payload = prefix + raw
    (WORK/"payload.bin").write_bytes(payload)
    cases = []
    def case(tag, start, size, ref=False):
        cases.append((tag,start,size,ref))
    case("empty",0,0,True); case("abc",0,3,True)
    for n in [1,2,7,31,32,55,56,57,63,64,65,119,120,127,128,129,255,256,257,1024,16383,16384,16385,32768,65536]:
        case(f"length_{n}",3,n,True if n<=257 or n==65536 else False)
    for off in range(4):
        case(f"align_{off}",4+off,1025,True)
    case("full_release",len(prefix),len(raw),False)
    lines = ["""Define hash emit with label as text and ptr as whole number and elapsed as whole number
    Run uart puts with label
    Run uart puts with " "
    Set i to 0
    While i is below 8
        Run uart put hex32 with (result of sha256 rd be32 with (ptr plus i multiplied by 4))
        Increase i by 1
    End while
    Run uart puts with " "
    Run uart put dec with elapsed
    Run uart putln with ""
End definition

Define hash check with label as text and got as whole number and want as whole number
    If got is want
        Run uart puts with "PASS "
    Otherwise
        Run uart puts with "FAIL "
    End if
    Run uart putln with label
End definition

Define kernel main
    Run pi uart0 init
    Set scr to 33554432
    Set out to scr plus 2048
    Run mem write u32 with (scr minus 4), 324508639
    Run mem write u32 with (scr plus 1024), 324508639
    Run mem write u32 with (out minus 4), 324508639
    Run mem write u32 with (out plus 32), 324508639
    Run mem write u32 with scr, 324508639
    Run arm sha256 blocks with scr, 0, 0, 0, 0
    Run hash check with "zero blocks do not touch memory", (result of mem read u32 with (scr)), 324508639
    Run arm sha256 blocks with scr, 0, 0, 0, 257
    Run hash check with "oversize batch does not touch memory", (result of mem read u32 with (scr)), 324508639
"""]
    expected={}
    for tag,start,n,ref in cases:
        digest=hashlib.sha256(payload[start:start+n]).hexdigest().upper()
        for kind in (["reference","bulk"] if ref else ["bulk"]):
            name=f"{kind}_{tag}"
            fn="sha256 hash" if kind=="reference" else "sha256 hash bulk"
            lines.append(f'''    Set t0 to result of pi timer us
    Run {fn} with {ADDR+start}, {n}, out, scr
    Set tend to result of pi timer us
    Run hash emit with "{name}", out, (tend minus t0)
''')
            expected[name]=digest
    tampered=bytearray(raw); tampered[len(raw)//2]^=1
    lines.append(f'''    Set tamperptr to {ADDR+len(prefix)+len(raw)//2}
    Run mem write u8 with tamperptr, {tampered[len(raw)//2]}
    Set t0 to result of pi timer us
    Run sha256 hash bulk with {ADDR+len(prefix)}, {len(raw)}, out, scr
    Set tend to result of pi timer us
    Run hash emit with "bulk_tampered_release", out, (tend minus t0)
    Run hash check with "scratch lower guard", (result of mem read u32 with (scr minus 4)), 324508639
    Run hash check with "scratch upper guard", (result of mem read u32 with (scr plus 1024)), 324508639
    Run hash check with "output lower guard", (result of mem read u32 with (out minus 4)), 324508639
    Run hash check with "output upper guard", (result of mem read u32 with (out plus 32)), 324508639
    Run uart putln with "SHA256_BULK_DONE"
    While 1 is 1
        Run cpu pause
    End while
End definition
''')
    expected["bulk_tampered_release"]=hashlib.sha256(tampered).hexdigest().upper()
    source = "".join((ROOT/x).read_text().rstrip()+"\n" for x in ["kernel/bcm2711_uart.flow","crypto/sha3.flow","crypto/sha256.flow"])+"\n".join(lines)
    inp=WORK/"vectors.in"; inp.write_text(f"arm64-pi4\n1\n{len(source.splitlines())}\n{source}")
    flow=Path(os.environ["FLOW_DIR"]); compiler=ROOT/"build/bin/flowc_pi4"
    he=WORK/"vectors.hex"; out=WORK/"vectors.img"
    with inp.open("rb") as f,he.open("wb") as h:
        subprocess.run([str(compiler)],stdin=f,stdout=h,env={"PATH":""},check=True)
    assert b"FLOW_ARM64_HEX_BEGIN" in he.read_bytes(),he.read_text()[-1500:]
    with he.open("rb") as h,out.open("wb") as f:
        subprocess.run([str(flow/"build/hex2bin"),"FLOW_ARM64_HEX_BEGIN","FLOW_ARM64_HEX_END"],stdin=h,stdout=f,check=True)
    print(f"Payload: {len(raw)} bytes SHA256 {hashlib.sha256(raw).hexdigest()}",flush=True)
    log=run_qemu(out,WORK/"payload.bin",args.icount)
    (WORK/("icount.log" if args.icount else "wall.log")).write_text(log)
    assert "FAIL " not in log,log
    parsed={}
    for line in log.splitlines():
        m=re.fullmatch(r"(\w+) ([0-9A-F]{64}) (\d+)",line)
        if m:
            parsed[m[1]]=(m[2],int(m[3]))
    for name,digest in expected.items():
        assert name in parsed and parsed[name][0]==digest,(name,parsed.get(name),digest)
        print("PASS",name,parsed[name][0],f"{parsed[name][1]} us")
    assert log.count("PASS ")==6,log
    b=parsed["reference_length_65536"][1];c=parsed["bulk_length_65536"][1]
    print(f"SHA256_BULK_PASS {len(expected)} digest vectors and 6 guard checks; 64KiB reference {b} us, bulk {c} us, speedup {b/c:.2f}x; full {parsed['bulk_full_release'][1]} us",flush=True)
if __name__=="__main__":main()
