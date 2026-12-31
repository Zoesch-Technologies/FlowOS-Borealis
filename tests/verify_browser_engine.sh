#!/usr/bin/env bash
# Native ARM64 QEMU raspi4b verification of Step 3:
#   - BorealisJS embed API (origin/borealis-js js_embed.flow) inside 0x0A760000 arena
#   - Tolerant HTML5/CSS/entity parser, <video>/<audio> placeholder nodes, forms
#   - Live HTTPS fetch + DOM parse of example.com and lite.cnn.com
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"

python3 -u - <<'PY'
import os, selectors, subprocess, sys, time
from pathlib import Path

def emit_str(var, s):
    lines = []
    for i, b in enumerate(s.encode()):
        lines.append(f"    Run mem write u8 with ({var} plus {i}), {b}")
    lines.append(f"    Run mem write u8 with ({var} plus {len(s.encode())}), 0")
    return "\n".join(lines)

sample_html = '<!doctype html><html><head><title>Borealis &amp; JS</title><script>console.log("BJS=" + (6 * 7));</script></head><body><h1>Hello Borealis</h1><p style="color:#38bdf8">Welcome &mdash; <a href="/next">Click here</a></p><video src="demo.mp4" width="320" height="180"></video><form action="/search"><input type="text" name="q" placeholder="Search"><button>Go</button></form></body></html>'

flow_test = f"""
Define teng put dec with v as whole number
    If v is below 0
        Run uart putc with 45
        Set v to 0 minus v
    End if
    If v is 0
        Run uart putc with 48
        Return
    End if
    Set buf to (result of bbro scratch base) plus 450000
    Set n to result of bnet put dec with (buf, v)
    Set i to 0
    While i is below n
        Run uart putc with (result of mem read u8 with (buf plus i))
        Increase i by 1
    End while
End definition

Define teng put bytes with ptr as whole number and n as whole number
    Set i to 0
    While i is below n
        Set c to result of mem read u8 with (ptr plus i)
        If c is at least 32 and c is at most 126
            Run uart putc with c
        End if
        Increase i by 1
    End while
End definition

Define kernel main
    Run pi uart0 init
    Run ca store init with (result of bbro ca base)
    Set tls st to result of bbro tls base
    Run mem write u64 with (tls st plus 72), 1
    Run bntp init with (tls st plus 1152)
    Run bbro js init

    # 1. Local HTML5 + CSS + <video> + <form> + inline BorealisJS <script> test
    Set hbuf to (result of bbro scratch base) plus 300000
    Set ubuf to (result of bbro scratch base) plus 350000
{emit_str("hbuf", sample_html)}
{emit_str("ubuf", "https://local.test/")}
    Run bdom parse html with hbuf, {len(sample_html.encode())}, ubuf, 19, 1

    Set dh to result of bdom hdr
    Set tbase to result of bdom str base
    Run uart puts with "LOCAL_TITLE="
    Run teng put bytes with (tbase plus (result of mem read u64 with (dh plus 16))), (result of mem read u64 with (dh plus 24))
    Run uart puts with " NODES="
    Run teng put dec with (result of mem read u64 with (dh plus 0))
    Run uart puts with " MEDIA="
    Run teng put dec with (result of mem read u64 with (dh plus 64))
    Run uart puts with " FORMS="
    Run teng put dec with (result of mem read u64 with (dh plus 72))
    Run uart puts with " JS_ERR="
    Run teng put dec with (result of bbro js err code)
    Run uart puts with " JS_CON="
    Run teng put bytes with (result of bbro js console ptr), (result of bbro js console len)
    Run uart putc with 10

    # 2. Live HTTPS example.com -> DOM parse
{emit_str("ubuf", "https://example.com/")}
    Set rc1 to result of bnet get url with (ubuf, 20)
    Run bdom parse html with (result of bnet http body ptr), (result of bnet http body len), ubuf, 20, 1
    Run uart puts with "LIVE_EXAMPLE CODE="
    Run teng put dec with rc1
    Run uart puts with " TITLE="
    Run teng put bytes with (tbase plus (result of mem read u64 with (dh plus 16))), (result of mem read u64 with (dh plus 24))
    Run uart puts with " NODES="
    Run teng put dec with (result of mem read u64 with (dh plus 0))
    Run uart putc with 10

    # 3. Live HTTPS lite.cnn.com -> DOM parse
{emit_str("ubuf", "https://lite.cnn.com/")}
    Set rc2 to result of bnet get url with (ubuf, 21)
    Run bdom parse html with (result of bnet http body ptr), (result of bnet http body len), ubuf, 21, 0
    Run uart puts with "LIVE_CNN CODE="
    Run teng put dec with rc2
    Run uart puts with " TITLE="
    Run teng put bytes with (tbase plus (result of mem read u64 with (dh plus 16))), (result of mem read u64 with (dh plus 24))
    Run uart puts with " NODES="
    Run teng put dec with (result of mem read u64 with (dh plus 0))
    Run uart putc with 10

    Run uart puts with "BROWSER_ENGINE_DONE"
    Run uart putc with 10
    While 1 is 1
        Set idle to 0
    End while
End definition
"""
Path("build/pi4/browser-engine-vectors.flow").write_text(flow_test)

cat_files = [
    "crypto/sha256.flow", "crypto/sha3.flow", "security/x25519.flow", "security/chacha20_poly1305.flow",
    "security/tls13_core.flow", "kernel/bcm2711_uart.flow",
    "kernel/media_decode_pi4.flow", "kernel/media_png_pi4.flow", "kernel/media_jpeg_pi4.flow",
    "kernel/media_wav_pi4.flow", "kernel/media_avi_pi4.flow",
    "kernel/crypto_sha512.flow", "kernel/crypto_aes_gcm.flow",
    "kernel/crypto_rsa_pss.flow", "kernel/crypto_ecdsa.flow",
    "kernel/tls13_ca_store.flow", "kernel/tls13_ntp.flow",
    "kernel/tls13_x509_browser.flow", "kernel/tls13_browser.flow",
    "kernel/borealis_browser_net.flow",
    "kernel/js_platform_arm64.flow", "kernel/js_mem.flow", "kernel/js_gc.flow",
    "kernel/js_lexer.flow", "kernel/js_parser.flow", "kernel/js_compiler.flow",
    "kernel/js_vm.flow", "kernel/js_builtins.flow", "kernel/js_builtins2.flow",
    "kernel/js_regexp.flow", "kernel/js_embed.flow",
    "kernel/borealis_browser_js.flow",
    "kernel/borealis_browser_html.flow",
    "build/pi4/browser-engine-vectors.flow",
]
combined = "".join(Path(f).read_text() + "\n" for f in cat_files)
combined += "\n" + Path("tests/browser_native_transport_stub.flow").read_text() + "\n"
old = "Define btls test bridge allowed returning whole number\n    Return 0\nEnd definition"
new = old.replace("Return 0", "Return 1")
assert combined.count(old) == 1
combined = combined.replace(old, new, 1)
Path("build/pi4/browser-engine-all.flow").write_text(combined)
nlines = combined.count("\n")
Path("build/pi4/browser-engine.in").write_text(f"arm64-pi4\n1\n{nlines}\n" + combined)
subprocess.run(["build/bin/flowc_pi4"], stdin=open("build/pi4/browser-engine.in", "rb"), stdout=open("build/pi4/browser-engine.hex", "wb"), env={"PATH": ""})
hex_text = Path("build/pi4/browser-engine.hex").read_text()
if "FLOW_ARM64_HEX_BEGIN" not in hex_text:
    for ln in hex_text.splitlines():
        if "FLOW_ERR" in ln or "Error" in ln:
            print(ln)
    raise SystemExit("flowc_pi4 failed!")
subprocess.run([os.environ["FLOW_DIR"] + "/build/hex2bin", "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"],
               stdin=open("build/pi4/browser-engine.hex", "rb"), stdout=open("build/pi4/browser-engine.img", "wb"), check=True)
print(f"Compiled build/pi4/browser-engine.img ({Path('build/pi4/browser-engine.img').stat().st_size} bytes)")

sys.path.insert(0, "scripts")
from qemu_net_bridge import QemuNetBridge
p = subprocess.Popen(
    [os.environ.get("QEMU_PI4", "qemu-system-aarch64"), "-M", "raspi4b", "-kernel", "build/pi4/browser-engine.img",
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
            if any("BROWSER_ENGINE_DONE" in l for l in out_lines): break
finally:
    brg.close_all()
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()

full = "\n".join(out_lines)
assert "LOCAL_TITLE=Borealis & JS" in full, "HTML title/entity decode failed"
assert "MEDIA=1" in full, "VIDEO placeholder node failed"
assert "FORMS=2" in full, "Form parsing failed"
assert "JS_ERR=0" in full and "JS_CON=BJS=42" in full, "BorealisJS embed eval failed"
assert "LIVE_EXAMPLE CODE=200 TITLE=Example Domain" in full, "Live example.com DOM parse failed"
assert "LIVE_CNN CODE=200" in full, "Live lite.cnn.com DOM parse failed"
print("PASS: ALL BOREALISJS + HTML5/CSS/MEDIA/FORM + LIVE DOM TESTS PASSED!")
PY
