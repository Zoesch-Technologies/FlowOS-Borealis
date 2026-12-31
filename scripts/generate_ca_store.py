#!/usr/bin/env python3
"""
Generate kernel/tls13_ca_store.flow from the system Mozilla NSS Root CA bundle
(/etc/ssl/certs/ca-certificates.crt, Debian ca-certificates, MPL-2.0).
"""
import datetime, hashlib, re, struct, subprocess
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec

BUNDLE = Path("/etc/ssl/certs/ca-certificates.crt")
OUT_FLOW = Path("kernel/tls13_ca_store.flow")
OUT_DOC = Path("docs/BROWSER_CA_STORE.md")

pem_data = BUNDLE.read_bytes()
certs = re.findall(b"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem_data, re.S)

pkg_ver = subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", "ca-certificates"]).decode().strip()
now_utc = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)

records = []
skipped = 0
for pem in certs:
    cert = x509.load_pem_x509_certificate(pem)
    nb = cert.not_valid_before_utc
    na = cert.not_valid_after_utc
    if na < now_utc:
        skipped += 1
        continue
    pub = cert.public_key()
    key_type = 0
    key_bytes = b""
    rsa_e = 0
    if isinstance(pub, rsa.RSAPublicKey):
        nums = pub.public_numbers()
        mod_len = (pub.key_size + 7) // 8
        if mod_len not in (256, 384, 512) or nums.e < 3 or (nums.e & 1) == 0 or nums.e > 0xFFFFFFFF:
            skipped += 1
            continue
        key_type = 1
        key_bytes = nums.n.to_bytes(mod_len, "big")
        rsa_e = nums.e
    elif isinstance(pub, ec.EllipticCurvePublicKey):
        cname = pub.curve.name
        if cname == "secp256r1":
            key_type = 2
        elif cname == "secp384r1":
            key_type = 3
        else:
            skipped += 1
            continue
        key_bytes = pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    else:
        skipped += 1
        continue

    subj_der = cert.subject.public_bytes()
    subj_hash = hashlib.sha256(subj_der).digest()
    cn_attrs = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    cn = cn_attrs[0].value if cn_attrs else "Trusted Root CA"
    cn_bytes = cn.encode("ascii", errors="replace")[:55]

    rec = bytearray(640)
    rec[0:32] = subj_hash
    struct.pack_into("<Q", rec, 32, key_type)
    struct.pack_into("<Q", rec, 40, len(key_bytes))
    struct.pack_into("<Q", rec, 48, rsa_e)
    struct.pack_into("<Q", rec, 56, int(nb.timestamp()))
    struct.pack_into("<Q", rec, 64, int(na.timestamp()))
    rec[72:72+len(key_bytes)] = key_bytes
    rec[584:584+len(cn_bytes)] = cn_bytes
    records.append((cn, key_type, len(key_bytes), bytes(rec)))

print(f"Parsed {len(certs)} certs from bundle: packed {len(records)} Mozilla Root CAs (skipped {skipped} expired/unsupported)")

def u64_expr(val: int) -> str:
    if val <= 0x7FFFFFFFFFFFFFFF:
        return str(val)
    hi = (val >> 32) & 0xFFFFFFFF
    lo = val & 0xFFFFFFFF
    return f"(result of bor with ((result of bshl with ({hi}, 32)), {lo}))"

lines = [
    f"# FlowOS Borealis Bundled Mozilla Root CA Store",
    f"# Source: /etc/ssl/certs/ca-certificates.crt (Debian ca-certificates {pkg_ver}, Mozilla NSS CA List)",
    f"# License: MPL-2.0 (Mozilla Public License 2.0)",
    f"# Total packed Root CAs: {len(records)} (RSA 2048/3072/4096 + ECDSA P-256/P-384)",
    f"# Record stride: 640 bytes (8-byte aligned). Zero-words omitted (caller zeroes arena first).",
    "",
]

CHUNK = 12
num_chunks = (len(records) + CHUNK - 1) // CHUNK
for ci in range(num_chunks):
    lines.append(f"Define ca store load chunk{ci} with base as whole number")
    for idx in range(ci * CHUNK, min((ci + 1) * CHUNK, len(records))):
        _, _, _, rec = records[idx]
        off_base = idx * 640
        for w in range(0, 640, 8):
            val = struct.unpack_from("<Q", rec, w)[0]
            if val != 0:
                lines.append(f"    Run mem write u64 with (base plus {off_base + w}), {u64_expr(val)}")
    lines.append("End definition")
    lines.append("")

lines.append("Define ca store count returning whole number")
lines.append(f"    Return {len(records)}")
lines.append("End definition")
lines.append("")
lines.append("Define ca store init with base as whole number")
lines.append(f"    Set i to 0")
lines.append(f"    While i is below {len(records) * 640}")
lines.append(f"        Run mem write u64 with (base plus i), 0")
lines.append(f"        Increase i by 8")
lines.append(f"    End while")
for ci in range(num_chunks):
    lines.append(f"    Run ca store load chunk{ci} with base")
lines.append("End definition")
lines.append("")

OUT_FLOW.write_text("\n".join(lines))

doc_lines = [
    "# FlowOS Borealis Browser Root CA Store",
    "",
    f"- **Source**: Mozilla NSS Root CA Store via Debian ca-certificates package version {pkg_ver} (/etc/ssl/certs/ca-certificates.crt)",
    "- **License**: Mozilla Public License 2.0 (MPL-2.0)",
    f"- **Packed Root CAs**: {len(records)} active roots (RSA 2048/3072/4096-bit and ECDSA P-256/P-384)",
    "- **Generator**: scripts/generate_ca_store.py -> kernel/tls13_ca_store.flow",
    "",
    "## Included Root CAs (sample)",
    "",
]
for cn, kt, kl, _ in records[:20]:
    kname = {1: f"RSA-{kl*8}", 2: "ECDSA-P256", 3: "ECDSA-P384"}[kt]
    doc_lines.append(f"- {cn} ({kname})")
doc_lines.append(f"- ... and {len(records) - 20} more Mozilla Root CAs.")
OUT_DOC.write_text("\n".join(doc_lines) + "\n")
print(f"Wrote {OUT_FLOW} ({OUT_FLOW.stat().st_size} bytes, {len(lines)} lines) and {OUT_DOC}")
