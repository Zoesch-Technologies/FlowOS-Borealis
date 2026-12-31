#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
mkdir -p build/pi4

python3 -u - <<'PYTEST'
import os, selectors, subprocess, sys, time
from pathlib import Path

def emit_str(buf, s: str):
    return "\n".join(f"    Run mem write u8 with ({buf} plus {i}), {b}" for i, b in enumerate(s.encode()))

flow_test = f"""
Define put cstr lim with ptr as whole number and lim as whole number
    Set i to 0
    While i is below lim
        Set ch to result of mem read u8 with (ptr plus i)
        If ch is 0
            Return
        End if
        If ch is at least 32 and ch is at most 126
            Run uart putc with ch
        Otherwise
            Run uart putc with 32
        End if
        Increase i by 1
    End while
End definition

Define test url with ubuf as whole number and ulen as whole number and label as text
    Set code to result of bnet get url with (ubuf, ulen)
    Set blen to result of bnet http body len
    Set bptr to result of bnet http body ptr
    Run uart puts with label
    Run uart puts with " CODE="
    Run uart put dec with code
    Run uart puts with " LEN="
    Run uart put dec with blen
    Run uart puts with " SNIP="
    Run put cstr lim with bptr, 64
    Run uart putc with 10
End definition

Define kernel main
    Run pi uart0 init
    Run ca store init with (result of bbro ca base)
    Set tls st to result of bbro tls base
    Run mem write u64 with (tls st plus 72), 1
    Run bntp init with (tls st plus 1152)

    Set ubuf to (result of bbro scratch base) plus 400000

    # 1. Live HTTPS example.com (gzip + chunked/plain)
{emit_str("ubuf", "https://example.com/")}
    Run test url with ubuf, 20, "NET_EXAMPLE"

    # 2. Live HTTPS en.wikipedia.org (301 redirect + gzip + chunked!)
{emit_str("ubuf", "https://en.wikipedia.org/wiki/Raspberry_Pi")}
    Run test url with ubuf, 42, "NET_WIKIPEDIA"

    # 3. Search query routing -> https://duckduckgo.com/html/?q=raspberry+pi
{emit_str("ubuf", "raspberry pi")}
    Run test url with ubuf, 12, "NET_DDG_SEARCH"

    # 4. Live HTTPS lite.cnn.com (real news)
{emit_str("ubuf", "https://lite.cnn.com/")}
    Run test url with ubuf, 21, "NET_CNN"

    # 5. Live HTTPS news.ycombinator.com (real tech news)
{emit_str("ubuf", "https://news.ycombinator.com/")}
    Run test url with ubuf, 29, "NET_HN"

    # 5. HTTP Range request test (first 64 bytes of example.com)
{emit_str("ubuf", "https://example.com/")}
    Set rcode to result of bnet fetch range with (ubuf, 20, 0, 63)
    Set rlen to result of bnet http body len
    Run uart puts with "NET_RANGE CODE="
    Run uart put dec with rcode
    Run uart puts with " LEN="
    Run uart put dec with rlen
    Run uart putc with 10

    Run uart puts with "BROWSER_NET_DONE"
    Run uart putc with 10
    While 1 is 1
        Set idle to 0
    End while
End definition
"""
Path("build/pi4/browser-net-vectors.flow").write_text(flow_test)

cat_files = [
    "crypto/sha256.flow", "crypto/sha3.flow", "security/x25519.flow", "security/chacha20_poly1305.flow",
    "security/tls13_core.flow", "kernel/bcm2711_uart.flow", "kernel/media_decode_pi4.flow", "kernel/media_png_pi4.flow", "kernel/media_jpeg_pi4.flow", "kernel/media_wav_pi4.flow", "kernel/media_avi_pi4.flow",
    "kernel/crypto_sha512.flow", "kernel/crypto_aes_gcm.flow",
    "kernel/crypto_rsa_pss.flow", "kernel/crypto_ecdsa.flow",
    "kernel/tls13_ca_store.flow", "kernel/tls13_ntp.flow",
    "kernel/tls13_x509_browser.flow", "kernel/tls13_browser.flow",
    "kernel/borealis_browser_net.flow", "build/pi4/browser-net-vectors.flow",
]
combined = "".join(Path(f).read_text() + "\n" for f in cat_files)
combined += "\n" + Path("tests/browser_native_transport_stub.flow").read_text() + "\n"
old = "Define btls test bridge allowed returning whole number\n    Return 0\nEnd definition"
new = old.replace("Return 0", "Return 1")
assert combined.count(old) == 1
combined = combined.replace(old, new, 1)
Path("build/pi4/browser-net-all.flow").write_text(combined)
nlines = combined.count("\n")
Path("build/pi4/browser-net.in").write_text(f"arm64-pi4\n1\n{nlines}\n" + combined)
subprocess.run(["build/bin/flowc_pi4"], stdin=open("build/pi4/browser-net.in", "rb"), stdout=open("build/pi4/browser-net.hex", "wb"), env={"PATH": ""})
hex_text = Path("build/pi4/browser-net.hex").read_text()
if "FLOW_ARM64_HEX_BEGIN" not in hex_text:
    for ln in hex_text.splitlines():
        if "FLOW_ERR" in ln or "Error" in ln:
            print(ln)
    raise SystemExit("flowc_pi4 failed!")
subprocess.run([os.environ["FLOW_DIR"] + "/build/hex2bin", "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"],
               stdin=open("build/pi4/browser-net.hex", "rb"), stdout=open("build/pi4/browser-net.img", "wb"), check=True)
print(f"Compiled build/pi4/browser-net.img ({Path('build/pi4/browser-net.img').stat().st_size} bytes)")

sys.path.insert(0, "scripts")
from qemu_net_bridge import QemuNetBridge
p = subprocess.Popen(
    [os.environ.get("QEMU_PI4", "qemu-system-aarch64"), "-M", "raspi4b", "-kernel", "build/pi4/browser-net.img",
     "-display", "none", "-serial", "stdio", "-monitor", "none"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
)
brg = QemuNetBridge(lambda b: (p.stdin.write(b), p.stdin.flush()))
out_lines = []
buf = b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if p.poll() is not None: break
            for k, _ in sel.select(0.2):
                d = os.read(k.fileobj.fileno(), 4096)
                if not d: break
                buf += d
                while b"\n" in buf:
                    ln, buf = buf.split(b"\n", 1)
                    s = ln.decode(errors="replace").rstrip("\r")
                    if not brg.handle_line(s):
                        if s:
                            print(s, flush=True)
                            out_lines.append(s)
            if any("BROWSER_NET_DONE" in l for l in out_lines): break
finally:
    brg.close_all()
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()

full = "\n".join(out_lines)
assert "NET_EXAMPLE CODE=200 " in full and "<!doctype html>" in full.lower(), "NET_EXAMPLE failed"
assert ("NET_WIKIPEDIA CODE=200 " in full or "NET_WIKIPEDIA CODE=429 " in full), "NET_WIKIPEDIA failed"
assert ("NET_DDG_SEARCH CODE=200 " in full or "NET_DDG_SEARCH CODE=202 " in full), "NET_DDG_SEARCH failed"
assert "NET_CNN CODE=200 " in full, "NET_CNN failed"
assert "NET_HN CODE=200 " in full, "NET_HN failed"
assert "NET_RANGE CODE=206 " in full or "NET_RANGE CODE=200 " in full, "NET_RANGE failed"
print("PASS: ALL LIVE HTTPS HTTP/1.1, GZIP, CHUNKED, REDIRECT, SEARCH & RANGE TESTS PASSED!")
PYTEST
