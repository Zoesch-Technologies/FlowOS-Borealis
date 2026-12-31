#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
mkdir -p build/pi4

python3 - <<'PYGEN'
import hashlib, hmac, subprocess, tempfile
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec, padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

def emit_bytes(buf_expr, data: bytes) -> str:
    lines = []
    for i, b in enumerate(data):
        lines.append(f"    Run mem write u8 with ({buf_expr} plus {i}), {b}")
    return "\n".join(lines)

# Generate deterministic-format real RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384 test vectors via Python cryptography/OpenSSL
msg = b"FlowOS Borealis TLS 1.3 Crypto Vector Message"
h256 = hashlib.sha256(msg).digest()
h384 = hashlib.sha384(msg).digest()

rsa2048_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
rsa2048_pub = rsa2048_key.public_key().public_numbers()
rsa2048_mod = rsa2048_pub.n.to_bytes(256, "big")
rsa2048_pkcs1_256 = rsa2048_key.sign(msg, padding.PKCS1v15(), hashes.SHA256())
rsa2048_pss_256 = rsa2048_key.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
rsa2048_pss_384 = rsa2048_key.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA384()), salt_length=48), hashes.SHA384())

rsa4096_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
rsa4096_pub = rsa4096_key.public_key().public_numbers()
rsa4096_mod = rsa4096_pub.n.to_bytes(512, "big")
rsa4096_pkcs1_384 = rsa4096_key.sign(msg, padding.PKCS1v15(), hashes.SHA384())

p256_key = ec.generate_private_key(ec.SECP256R1())
p256_pub = p256_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
p256_sig = p256_key.sign(msg, ec.ECDSA(hashes.SHA256()))

p384_key = ec.generate_private_key(ec.SECP384R1())
p384_pub = p384_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
p384_sig = p384_key.sign(msg, ec.ECDSA(hashes.SHA384()))

# NIST SP 800-38D AES-128-GCM Test Case 4 & AES-256-GCM Test Case 16
aes128_key = bytes.fromhex("feffe9928665731c6d6a8f9467308308")
aes128_iv  = bytes.fromhex("cafebabefacedbaddecaf888")
aes128_aad = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
aes128_pt  = bytes.fromhex("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39")
aes128_ct_tag = AESGCM(aes128_key).encrypt(aes128_iv, aes128_pt, aes128_aad)
aes128_ct, aes128_tag = aes128_ct_tag[:-16], aes128_ct_tag[-16:]

aes256_key = bytes.fromhex("feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308")
aes256_ct_tag = AESGCM(aes256_key).encrypt(aes128_iv, aes128_pt, aes128_aad)
aes256_ct, aes256_tag = aes256_ct_tag[:-16], aes256_ct_tag[-16:]

# Expected hashes
exp_sha384_abc = hashlib.sha384(b"abc").hexdigest().upper()
exp_sha512_abc = hashlib.sha512(b"abc").hexdigest().upper()
exp_hmac384 = hmac.new(bytes([0x0b]*20), b"Hi There", hashlib.sha384).hexdigest().upper()

# RFC 7748 X25519 Section 6.1 vector
x25519_sk = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
x25519_pk = bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
exp_x25519 = bytes.fromhex("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742").hex().upper()

# Write expected markers to json for runner
import json
Path("build/pi4/browser-crypto-expected.json").write_text(json.dumps({
    "SHA384_ABC": exp_sha384_abc,
    "SHA512_ABC": exp_sha512_abc,
    "HMAC384": exp_hmac384,
    "AES128_TAG": aes128_tag.hex().upper(),
    "AES256_TAG": aes256_tag.hex().upper(),
    "X25519": exp_x25519,
}))

flow = f"""
Define put hex bytes with ptr as whole number and n as whole number
    Set i to 0
    While i is below n
        Set b to result of mem read u8 with (ptr plus i)
        Set hi to result of bshr with (b, 4)
        Set lo to result of band with (b, 15)
        If hi is below 10
            Run uart putc with (48 plus hi)
        Otherwise
            Run uart putc with (55 plus hi)
        End if
        If lo is below 10
            Run uart putc with (48 plus lo)
        Otherwise
            Run uart putc with (55 plus lo)
        End if
        Increase i by 1
    End while
End definition

Define kernel main
    Set base to 67108864
    Set scr to base plus 65536
    Set out to base plus 4096

    # 1. SHA-384("abc") & SHA-512("abc")
    Run mem write u8 with (base plus 0), 97
    Run mem write u8 with (base plus 1), 98
    Run mem write u8 with (base plus 2), 99
    Run sha384 hash with base, 3, out, scr
    Run uart puts with "SHA384_ABC="
    Run put hex bytes with out, 48
    Run uart putc with 10

    Run sha512 hash with base, 3, out, scr
    Run uart puts with "SHA512_ABC="
    Run put hex bytes with out, 64
    Run uart putc with 10

    # 2. HMAC-SHA384 RFC 4231 Test Case 1
    Set kbuf to base plus 128
    Set i to 0
    While i is below 20
        Run mem write u8 with (kbuf plus i), 11
        Increase i by 1
    End while
    Set mbuf to base plus 256
{emit_bytes("mbuf", b"Hi There")}
    Run hmac sha384 with kbuf, 20, mbuf, 8, out, scr
    Run uart puts with "HMAC384="
    Run put hex bytes with out, 48
    Run uart putc with 10

    # 3. AES-128-GCM Seal + Open + Tamper reject
    Set ak to base plus 512
    Set aiv to base plus 560
    Set aaad to base plus 592
    Set apt to base plus 640
    Set act to base plus 768
    Set atag to base plus 896
    Set adec to base plus 960
{emit_bytes("ak", aes128_key)}
{emit_bytes("aiv", aes128_iv)}
{emit_bytes("aaad", aes128_aad)}
{emit_bytes("apt", aes128_pt)}
    Run aes gcm seal with ak, 16, aiv, aaad, {len(aes128_aad)}, apt, {len(aes128_pt)}, act, atag, scr
    Run uart puts with "AES128_TAG="
    Run put hex bytes with atag, 16
    Run uart putc with 10
    Set ok128 to result of aes gcm open with (ak, 16, aiv, aaad, {len(aes128_aad)}, act, {len(aes128_pt)}, atag, adec, scr)
    Set eq128 to result of brsa ct eq with (apt, adec, {len(aes128_pt)})
    # Tamper 1 bit in tag -> must fail (return 0)
    Run mem write u8 with atag, (result of bxor with ((result of mem read u8 with (atag)), 1))
    Set bad128 to result of aes gcm open with (ak, 16, aiv, aaad, {len(aes128_aad)}, act, {len(aes128_pt)}, atag, adec, scr)
    Run uart puts with "AES128_OK="
    Run uart put dec with ok128
    Run uart puts with " EQ="
    Run uart put dec with eq128
    Run uart puts with " BAD="
    Run uart put dec with bad128
    Run uart putc with 10

    # 4. AES-256-GCM Seal + Open
{emit_bytes("ak", aes256_key)}
    Run aes gcm seal with ak, 32, aiv, aaad, {len(aes128_aad)}, apt, {len(aes128_pt)}, act, atag, scr
    Run uart puts with "AES256_TAG="
    Run put hex bytes with atag, 16
    Run uart putc with 10
    Set ok256 to result of aes gcm open with (ak, 32, aiv, aaad, {len(aes128_aad)}, act, {len(aes128_pt)}, atag, adec, scr)
    Set eq256 to result of brsa ct eq with (apt, adec, {len(aes128_pt)})
    Run uart puts with "AES256_OK="
    Run uart put dec with ok256
    Run uart puts with " EQ="
    Run uart put dec with eq256
    Run uart putc with 10

    # 5. X25519 RFC 7748 Section 6.1
    Set xsk to base plus 1024
    Set xpk to base plus 1088
{emit_bytes("xsk", x25519_sk)}
{emit_bytes("xpk", x25519_pk)}
    Run x25519 scalarmult with out, xsk, xpk, scr
    Run uart puts with "X25519="
    Run put hex bytes with out, 32
    Run uart putc with 10

    # 6. RSA-2048 PKCS#1 v1.5 (SHA-256), RSA-PSS (SHA-256 & SHA-384), and RSA-4096 PKCS#1 (SHA-384)
    Set h256b to base plus 2048
    Set h384b to base plus 2112
    Set rmod to base plus 4096
    Set rsig to base plus 5120
{emit_bytes("h256b", h256)}
{emit_bytes("h384b", h384)}
{emit_bytes("rmod", rsa2048_mod)}
{emit_bytes("rsig", rsa2048_pkcs1_256)}
    Set r1 to result of brsa pkcs1 verify with (rmod, 256, 65537, rsig, 256, h256b, 0, scr)
    Run mem write u8 with (rsig plus 10), (result of bxor with ((result of mem read u8 with (rsig plus 10)), 1))
    Set r1bad to result of brsa pkcs1 verify with (rmod, 256, 65537, rsig, 256, h256b, 0, scr)

{emit_bytes("rsig", rsa2048_pss_256)}
    Set r2 to result of brsa pss verify with (rmod, 256, 65537, rsig, 256, h256b, 0, scr)
    Run mem write u8 with (rsig plus 10), (result of bxor with ((result of mem read u8 with (rsig plus 10)), 1))
    Set r2bad to result of brsa pss verify with (rmod, 256, 65537, rsig, 256, h256b, 0, scr)

{emit_bytes("rsig", rsa2048_pss_384)}
    Set r3 to result of brsa pss verify with (rmod, 256, 65537, rsig, 256, h384b, 1, scr)

{emit_bytes("rmod", rsa4096_mod)}
{emit_bytes("rsig", rsa4096_pkcs1_384)}
    Set r4 to result of brsa pkcs1 verify with (rmod, 512, 65537, rsig, 512, h384b, 1, scr)

    Run uart puts with "RSA_TESTS="
    Run uart put dec with r1
    Run uart puts with ","
    Run uart put dec with r1bad
    Run uart puts with ","
    Run uart put dec with r2
    Run uart puts with ","
    Run uart put dec with r2bad
    Run uart puts with ","
    Run uart put dec with r3
    Run uart puts with ","
    Run uart put dec with r4
    Run uart putc with 10

    # 7. ECDSA P-256 (SHA-256) & P-384 (SHA-384) + tamper reject
    Set epub to base plus 8192
    Set esig to base plus 8448
{emit_bytes("epub", p256_pub)}
{emit_bytes("esig", p256_sig)}
    Set e1 to result of ecdsa verify with (0, epub, {len(p256_pub)}, h256b, esig, {len(p256_sig)}, scr)
    Run mem write u8 with (esig plus 8), (result of bxor with ((result of mem read u8 with (esig plus 8)), 1))
    Set e1bad to result of ecdsa verify with (0, epub, {len(p256_pub)}, h256b, esig, {len(p256_sig)}, scr)

{emit_bytes("epub", p384_pub)}
{emit_bytes("esig", p384_sig)}
    Set e2 to result of ecdsa verify with (1, epub, {len(p384_pub)}, h384b, esig, {len(p384_sig)}, scr)
    Run mem write u8 with (esig plus 8), (result of bxor with ((result of mem read u8 with (esig plus 8)), 1))
    Set e2bad to result of ecdsa verify with (1, epub, {len(p384_pub)}, h384b, esig, {len(p384_sig)}, scr)

    Run uart puts with "ECDSA_TESTS="
    Run uart put dec with e1
    Run uart puts with ","
    Run uart put dec with e1bad
    Run uart puts with ","
    Run uart put dec with e2
    Run uart puts with ","
    Run uart put dec with e2bad
    Run uart putc with 10
    Run uart puts with "BROWSER_CRYPTO_DONE"
    Run uart putc with 10
    While 1 is 1
        Set idle to 0
    End while
End definition
"""
Path("build/pi4/browser-crypto-vectors.flow").write_text(flow)
PYGEN

cat crypto/sha256.flow crypto/sha3.flow security/x25519.flow security/chacha20_poly1305.flow \
    kernel/bcm2711_uart.flow kernel/crypto_sha512.flow kernel/crypto_aes_gcm.flow \
    kernel/crypto_rsa_pss.flow kernel/crypto_ecdsa.flow \
    build/pi4/browser-crypto-vectors.flow > build/pi4/browser-crypto-all.flow

{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/browser-crypto-all.flow | tr -d ' '; cat build/pi4/browser-crypto-all.flow; } > build/pi4/browser-crypto.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/browser-crypto.in > build/pi4/browser-crypto.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/browser-crypto.hex || { grep -E "FLOW_ERR|Error" build/pi4/browser-crypto.hex | head -n 30 >&2; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/browser-crypto.hex > build/pi4/browser-crypto.img

python3 - <<'PYRUN'
import json, os, selectors, subprocess, time
from pathlib import Path
qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
cmd = [qemu, "-M", "raspi4b", "-kernel", "build/pi4/browser-crypto.img",
       "-display", "none", "-serial", "stdio", "-monitor", "none"]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
log = b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if p.poll() is not None:
                log += p.stdout.read()
                break
            for key, _ in sel.select(0.5):
                data = os.read(key.fileobj.fileno(), 4096)
                if data: log += data
            if b"BROWSER_CRYPTO_DONE" in log: break
finally:
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
text = log.decode(errors="replace")
print(text)
exp = json.loads(Path("build/pi4/browser-crypto-expected.json").read_text())
for k, v in exp.items():
    needle = f"{k}={v}"
    assert needle in text, f"MISMATCH for {k}: expected {needle}"
for needle in [
    "AES128_OK=1 EQ=1 BAD=0",
    "AES256_OK=1 EQ=1",
    "RSA_TESTS=1,0,1,0,1,1",
    "ECDSA_TESTS=1,0,1,0",
    "BROWSER_CRYPTO_DONE",
]:
    assert needle in text, f"MISSING: {needle}"
print("PASS: ALL ARM64 Browser Crypto KATs (SHA-384/512, HMAC-SHA384, AES-128/256-GCM, X25519, RSA-2048/4096 PKCS1/PSS, ECDSA P-256/P-384) PASSED!")
PYRUN
