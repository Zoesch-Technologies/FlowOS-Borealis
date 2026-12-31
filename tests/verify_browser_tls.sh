#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
mkdir -p build/pi4

python3 -u - <<'PYTEST'
import datetime, hashlib, os, selectors, socket, ssl, struct, subprocess, tempfile, threading, time
from pathlib import Path
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

# 1. Generate local test CA + 4 leaf certs (valid, expired, wrong-host, self-signed)
def make_cert(cn, san_list, issuer_cert, issuer_key, subj_key, nb, na, is_ca=False):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    issuer = issuer_cert.subject if issuer_cert else name
    b = (x509.CertificateBuilder()
         .subject_name(name)
         .issuer_name(issuer)
         .public_key(subj_key.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(nb)
         .not_valid_after(na)
         .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True))
    if san_list:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in san_list]), critical=False)
    return b.sign(issuer_key, hashes.SHA256())

now = datetime.datetime.now(datetime.timezone.utc)
ca_key = ec.generate_private_key(ec.SECP256R1())
ca_cert = make_cert("FlowOS Local Test CA", None, None, ca_key, ca_key, now - datetime.timedelta(days=10), now + datetime.timedelta(days=365), is_ca=True)

leaf_key = ec.generate_private_key(ec.SECP256R1())
valid_cert = make_cert("good.local", ["good.local"], ca_cert, ca_key, leaf_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=30))
expired_cert = make_cert("expired.local", ["expired.local"], ca_cert, ca_key, leaf_key, now - datetime.timedelta(days=30), now - datetime.timedelta(days=1))
wrong_cert = make_cert("other.local", ["other.local"], ca_cert, ca_key, leaf_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=30))
self_key = ec.generate_private_key(ec.SECP256R1())
self_cert = make_cert("self.local", ["self.local"], None, self_key, self_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=30))

# Pack local test CA record (640 B) so guest can append it as test root CA #N
subj_hash = hashlib.sha256(ca_cert.subject.public_bytes()).digest()
pub_bytes = ca_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
ca_rec = bytearray(640)
ca_rec[0:32] = subj_hash
struct.pack_into("<Q", ca_rec, 32, 2) # ECDSA P-256
struct.pack_into("<Q", ca_rec, 40, 65)
struct.pack_into("<Q", ca_rec, 48, 0)
struct.pack_into("<Q", ca_rec, 56, int(ca_cert.not_valid_before_utc.timestamp()))
struct.pack_into("<Q", ca_rec, 64, int(ca_cert.not_valid_after_utc.timestamp()))
ca_rec[72:72+65] = pub_bytes
ca_rec[584:584+20] = b"FlowOS Local Test CA"

def u64_expr(v):
    if v <= 0x7FFFFFFFFFFFFFFF: return str(v)
    return f"(result of bor with ((result of bshl with ({(v>>32)&0xFFFFFFFF}, 32)), {v&0xFFFFFFFF}))"

ca_inject_lines = []
for w in range(0, 640, 8):
    v = struct.unpack_from("<Q", ca_rec, w)[0]
    if v != 0:
        ca_inject_lines.append(f"    Run mem write u64 with (test ca rec plus {w}), {u64_expr(v)}")

def emit_str(buf, s: str):
    return "\n".join(f"    Run mem write u8 with ({buf} plus {i}), {b}" for i, b in enumerate(s.encode()))

# Emit ARM64 Flow test runner
flow_test = f"""
Define put cstr with ptr as whole number
    Set i to 0
    While i is below 64
        Set ch to result of mem read u8 with (ptr plus i)
        If ch is 0
            Return
        End if
        Run uart putc with ch
        Increase i by 1
    End while
End definition

Define test site with st as whole number and hbuf as whole number and hlen as whole number and port as whole number and ca base as whole number and ca cnt as whole number and label as text
    Set rc to result of btls connect with (st, hbuf, hlen, port, ca base, ca cnt)
    Run uart puts with label
    Run uart puts with "="
    Run uart put dec with rc
    If rc is 1
        Run uart puts with " CIPHER="
        Run uart put dec with (result of mem read u64 with (st plus 16))
        Run uart puts with " ROOT="
        Run put cstr with (st plus 224)
        # Send HTTP/1.1 GET /
        Set req to st plus 102400
        # Send HTTP/1.1 GET request
{emit_str("req", "GET / HTTP/1.1\r\nHost: ")}
        Set rp to 22
        Set i to 0
        While i is below hlen
            Run mem write u8 with (req plus rp), (result of mem read u8 with (hbuf plus i))
            Increase rp by 1
            Increase i by 1
        End while
{emit_str("(req plus rp)", "\r\nUser-Agent: FlowBrowser/1.0\r\nConnection: close\r\n\r\n")}
        Increase rp by 53
        Set sok to result of btls send with (st, req, rp)
        Set rx to st plus 106496
        Set rlen to result of btls recv with (st, rx, 256)
        Run uart puts with " HTTP_BYTES="
        Run uart put dec with rlen
        If rlen is at least 12
            Run uart puts with " STATUS="
            Set si to 0
            While si is below 12
                Run uart putc with (result of mem read u8 with (rx plus si))
                Increase si by 1
            End while
        End if
        Run btls close with st
    End if
    Run uart putc with 10
End definition

Define kernel main
    Run pi uart0 init
    Set base to 167772160
    Set ca base to base plus 65536
    Set st to base plus 196608
    Set hbuf to base plus 393216

    # Initialize Mozilla Root CA store (146 roots) + append 1 local test CA at index 146
    Run ca store init with ca base
    Set mozilla cnt to result of ca store count
    Set test ca rec to ca base plus mozilla cnt multiplied by 640
    Set zi to 0
    While zi is below 640
        Run mem write u64 with (test ca rec plus zi), 0
        Increase zi by 8
    End while
{chr(10).join(ca_inject_lines)}

    # Enable QEMU UART host bridge (test harness only)
    Run mem write u64 with (st plus 72), 1
    Run bntp init with (st plus 1152)

    # Test 0: Unsynced clock MUST fail closed with -6 (don't auto-sync for this one: test bx509 directly or force)
    # First sync via NTP for tests 1..8
    Set ntp ok to result of btls sync ntp with (st)
    Run uart puts with "NTP_SYNC="
    Run uart put dec with ntp ok
    Run uart putc with 10

    # Local TLS 1.3 cert validation tests (port 18441..18444)
{emit_str("hbuf", "good.local")}
    Run test site with st, hbuf, 10, 18441, ca base, (mozilla cnt plus 1), "LOCAL_VALID"

{emit_str("hbuf", "expired.local")}
    Run test site with st, hbuf, 13, 18442, ca base, (mozilla cnt plus 1), "LOCAL_EXPIRED"

{emit_str("hbuf", "wrong.local")}
    Run test site with st, hbuf, 11, 18443, ca base, (mozilla cnt plus 1), "LOCAL_WRONGHOST"

{emit_str("hbuf", "self.local")}
    Run test site with st, hbuf, 10, 18444, ca base, (mozilla cnt plus 1), "LOCAL_SELFSIGNED"

    # Unsynced clock test (reset NTP state + disable auto-sync? No, btls connect auto-syncs if bridge=1; verify bntp unsynced returns -6 directly!)
    Run bntp init with (st plus 1152)
    Set unsync rc to result of bx509 verify chain with ((st plus 1536), 1, hbuf, 10, 0, 0, ca base, mozilla cnt, (st plus 96), (st plus 102400))
    Run uart puts with "UNSYNC_CLOCK="
    Run uart put dec with unsync rc
    Run uart putc with 10
    Set ntp ok2 to result of btls sync ntp with (st)

    # REAL LIVE INTERNET HTTPS TESTS against the 146 Mozilla Root CAs ONLY (mozilla_cnt, NOT test CA)!
{emit_str("hbuf", "example.com")}
    Run test site with st, hbuf, 11, 443, ca base, mozilla cnt, "LIVE_EXAMPLE"

{emit_str("hbuf", "en.wikipedia.org")}
    Run test site with st, hbuf, 16, 443, ca base, mozilla cnt, "LIVE_WIKIPEDIA"

{emit_str("hbuf", "duckduckgo.com")}
    Run test site with st, hbuf, 14, 443, ca base, mozilla cnt, "LIVE_DUCKDUCKGO"

{emit_str("hbuf", "text.npr.org")}
    Run test site with st, hbuf, 12, 443, ca base, mozilla cnt, "LIVE_NPR"

    Run uart puts with "BROWSER_TLS_DONE"
    Run uart putc with 10
    While 1 is 1
        Set idle to 0
    End while
End definition
"""
Path("build/pi4/browser-tls-vectors.flow").write_text(flow_test)

# Compile ARM64 test kernel
cat_files = [
    "crypto/sha256.flow", "crypto/sha3.flow", "security/x25519.flow", "security/chacha20_poly1305.flow",
    "security/tls13_core.flow", "kernel/bcm2711_uart.flow",
    "kernel/crypto_sha512.flow", "kernel/crypto_aes_gcm.flow",
    "kernel/crypto_rsa_pss.flow", "kernel/crypto_ecdsa.flow",
    "kernel/tls13_ca_store.flow", "kernel/tls13_ntp.flow",
    "kernel/tls13_x509_browser.flow", "kernel/tls13_browser.flow",
    "build/pi4/browser-tls-vectors.flow",
]
combined = "".join(Path(f).read_text() + "\n" for f in cat_files)
combined += "\n" + Path("tests/browser_native_transport_stub.flow").read_text() + "\n"
old = "Define btls test bridge allowed returning whole number\n    Return 0\nEnd definition"
new = old.replace("Return 0", "Return 1")
assert combined.count(old) == 1
combined = combined.replace(old, new, 1)
Path("build/pi4/browser-tls-all.flow").write_text(combined)
nlines = combined.count("\n")
Path("build/pi4/browser-tls.in").write_text(f"arm64-pi4\n1\n{nlines}\n" + combined)
r = subprocess.run(["build/bin/flowc_pi4"], stdin=open("build/pi4/browser-tls.in", "rb"), stdout=open("build/pi4/browser-tls.hex", "wb"), env={"PATH": ""})
hex_text = Path("build/pi4/browser-tls.hex").read_text()
if "FLOW_ARM64_HEX_BEGIN" not in hex_text:
    for ln in hex_text.splitlines():
        if "FLOW_ERR" in ln or "Error" in ln:
            print(ln)
    raise SystemExit("flowc_pi4 failed!")
subprocess.run([os.environ["FLOW_DIR"] + "/build/hex2bin", "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"],
               stdin=open("build/pi4/browser-tls.hex", "rb"), stdout=open("build/pi4/browser-tls.img", "wb"), check=True)
print(f"Compiled build/pi4/browser-tls.img ({Path('build/pi4/browser-tls.img').stat().st_size} bytes)")

# Start 4 local TLS 1.3 servers in background threads
td = tempfile.TemporaryDirectory()
servers = []
def start_tls_server(port, cert, key):
    cp = Path(td.name) / f"c{port}.pem"
    kp = Path(td.name) / f"k{port}.pem"
    cp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(str(cp), str(kp))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(4)
    srv.settimeout(1.0)
    stop_ev = threading.Event()
    def loop():
        while not stop_ev.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            try:
                with ctx.wrap_socket(conn, server_side=True) as tls:
                    tls.settimeout(5.0)
                    tls.recv(1024)
                    tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 17\r\nConnection: close\r\n\r\nHello Borealis OK")
            except Exception:
                pass
            finally:
                try: conn.close()
                except Exception: pass
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    servers.append((stop_ev, srv))

start_tls_server(18441, valid_cert, leaf_key)
start_tls_server(18442, expired_cert, leaf_key)
start_tls_server(18443, wrong_cert, leaf_key)
start_tls_server(18444, self_cert, self_key)

import sys
sys.path.insert(0, "scripts")
from qemu_net_bridge import QemuNetBridge

overrides = {
    ("good.local", 18441): ("127.0.0.1", 18441),
    ("expired.local", 18442): ("127.0.0.1", 18442),
    ("wrong.local", 18443): ("127.0.0.1", 18443),
    ("self.local", 18444): ("127.0.0.1", 18444),
}

qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
p = subprocess.Popen(
    [qemu, "-M", "raspi4b", "-kernel", "build/pi4/browser-tls.img",
     "-display", "none", "-serial", "stdio", "-monitor", "none"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
)
bridge = QemuNetBridge(lambda b: (p.stdin.write(b), p.stdin.flush()), host_overrides=overrides)
out_lines = []
buf = b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if p.poll() is not None:
                break
            for key, _ in sel.select(0.2):
                chunk = os.read(key.fileobj.fileno(), 4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    line = raw_line.decode(errors="replace").rstrip("\r")
                    if not bridge.handle_line(line):
                        print(line, flush=True)
                        out_lines.append(line)
            if any("BROWSER_TLS_DONE" in l for l in out_lines):
                break
finally:
    bridge.close_all()
    for ev, srv in servers:
        ev.set()
        try: srv.close()
        except Exception: pass
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
    td.cleanup()

full = "\n".join(out_lines)
assert "NTP_SYNC=1" in full, "NTP sync failed"
assert "LOCAL_VALID=1 " in full and "STATUS=HTTP/1.1 200" in full, "LOCAL_VALID failed"
assert "LOCAL_EXPIRED=-2" in full, "LOCAL_EXPIRED not rejected with -2"
assert "LOCAL_WRONGHOST=-4" in full, "LOCAL_WRONGHOST not rejected with -4"
assert "LOCAL_SELFSIGNED=-1" in full, "LOCAL_SELFSIGNED not rejected with -1"
assert "UNSYNC_CLOCK=-6" in full, "UNSYNC_CLOCK not rejected with -6"
assert "LIVE_EXAMPLE=1 " in full and "STATUS=HTTP/1.1 200" in full, "LIVE_EXAMPLE failed"
assert "LIVE_WIKIPEDIA=1 " in full, "LIVE_WIKIPEDIA failed"
assert "LIVE_DUCKDUCKGO=1 " in full, "LIVE_DUCKDUCKGO failed"
assert "LIVE_NPR=1 " in full, "LIVE_NPR failed"
print("PASS: ALL LOCAL CERT VALIDATION & REAL LIVE INTERNET TLS 1.3 TESTS PASSED!")
PYTEST
