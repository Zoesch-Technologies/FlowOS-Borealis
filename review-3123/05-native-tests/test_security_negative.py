"""Native FlowOS Borealis security negative test harness (QEMU raspi4b).

Matches the convention of qualification/entropy/test_entropy_drbg.py:
  - Builds a native arm64-pi4 image from the exact checkout modules
  - Prints UART lines: "PASS <name>" / "FAIL <name>" and "SECURITY_NEGATIVE_DONE"
  - Fails immediately if any check prints FAIL or the sentinel is missing.

Environment overrides:
  BOREALIS_SOURCE   Path to FlowOS/Borealis checkout (with v2 manifest + hardening patches merged)
  QEMU_PI4          Path to qemu-pi4 binary
"""
from pathlib import Path
import os, selectors, subprocess, time

ROOT = Path(os.environ.get("BOREALIS_SOURCE", str(Path(__file__).resolve().parents[2])))
HERE = ROOT / "build/pi4/qualification-security-negative"
HERE.mkdir(parents=True, exist_ok=True)
FLOWC = ROOT / "build/bin/flowc_pi4"
HEX2BIN = ROOT.parent / "flow/build/hex2bin"
QEMU = Path(os.environ.get("QEMU_PI4", str(ROOT.parent / "qemu-tools/qemu-pi4")))

# Disjoint scratch addresses in safe RAM region (outside 0x07200000..0x07208000 trust arena).
BUF = 0x07040000      # 512 B input payload buffer
OUT = 0x07040400      # 512 B output buffer
OUT2 = 0x07040800     # 512 B secondary output / meta buffer
SCR = 0x07041000      # 32 KiB scratch for ECDSA / crypto
ENT = 0x07049000      # 4 KiB entropy context

ln = ["Define kernel main", "    Run pi uart0 init"]


def a(s: str) -> None:
    ln.append("    " + s)


def check(expr: str, label: str) -> None:
    a("If " + expr)
    a(f'    Run uart putln with "PASS {label}"')
    a("Otherwise")
    a(f'    Run uart putln with "FAIL {label}"')
    a("End if")


def emit(ptr: int, data: bytes) -> None:
    for i, b in enumerate(data):
        a(f"Run mem write u8 with ({ptr} plus {i}), {b}")


def json_uint_test(label: str, payload: bytes, key: str, expected: str) -> None:
    emit(BUF, payload)
    a(f'Set rc to result of ota json read uint with ({BUF},{len(payload)},"{key}")')
    check(expected, label)


# ---------------------------------------------------------------------------
# 1. OTA JSON manifest parser (v2 patch)
# ---------------------------------------------------------------------------
json_uint_test("json_valid_uint", b'{"version":1,"size":12345}', "size", "rc is 12345")
json_uint_test("json_nested_obj_ignored", b'{"nested":{"size":999},"size":42}', "size", "rc is 42")
json_uint_test("json_nested_arr_ignored", b'{"arr":[{"size":999}],"size":7}', "size", "rc is 7")
json_uint_test("json_unclosed_root_rejected", b'{"size":1', "size", "rc is below 0")
json_uint_test("json_trailing_garbage_rejected", b'{"size":1} x', "size", "rc is below 0")
json_uint_test("json_duplicate_key_rejected", b'{"size":1,"size":2}', "size", "rc is below 0")
json_uint_test("json_19digit_overflow_rejected", b'{"size":1234567890123456789}', "size", "rc is below 0")
json_uint_test("json_double_comma_rejected", b'{"a":1,,"size":2}', "size", "rc is below 0")
json_uint_test("json_unclosed_array_rejected", b'{"arr":[1,2,"size":3}', "size", "rc is below 0")

# ---------------------------------------------------------------------------
# 2. ECDSA DER canonicality & curve guard (Low hardening patch)
# ---------------------------------------------------------------------------
valid_der = bytes.fromhex("300702020080020101")
emit(BUF, valid_der)
a(f"Set rc to result of ecdsa parse der sig with ({BUF},{len(valid_der)},{OUT},{OUT2},32)")
check("rc is 1", "ecdsa_der_valid_high_bit_pad")

redun_der = bytes.fromhex("30070202007f020101")
emit(BUF, redun_der)
a(f"Set rc to result of ecdsa parse der sig with ({BUF},{len(redun_der)},{OUT},{OUT2},32)")
check("rc is 0", "ecdsa_der_redundant_zero_rejected")

dblzero_der = bytes.fromhex("300702020000020101")
emit(BUF, dblzero_der)
a(f"Set rc to result of ecdsa parse der sig with ({BUF},{len(dblzero_der)},{OUT},{OUT2},32)")
check("rc is 0", "ecdsa_der_double_zero_rejected")

neg_der = bytes.fromhex("3006020180020101")
emit(BUF, neg_der)
a(f"Set rc to result of ecdsa parse der sig with ({BUF},{len(neg_der)},{OUT},{OUT2},32)")
check("rc is 0", "ecdsa_der_negative_msb_rejected")

# Invalid curve IDs (curve must be 0 or 1)
a(f"Run mem write u8 with {OUT}, 4")
a(f"Set rc to result of ecdsa verify with (2,{OUT},65,{OUT2},{BUF},{len(valid_der)},{SCR})")
check("rc is 0", "ecdsa_curve_2_rejected")
a(f"Set rc to result of ecdsa verify with (99,{OUT},65,{OUT2},{BUF},{len(valid_der)},{SCR})")
check("rc is 0", "ecdsa_curve_99_rejected")

# ---------------------------------------------------------------------------
# 3. Signed UTC DER validator (utcv der valid)
# ---------------------------------------------------------------------------
emit(BUF, redun_der)
a(f"Set rc to result of utcv der valid with ({BUF},{len(redun_der)})")
check("rc is 0", "utcv_der_redundant_zero_rejected")

trunc_der = bytes.fromhex("30060202008002")
emit(BUF, trunc_der)
a(f"Set rc to result of utcv der valid with ({BUF},{len(trunc_der)})")
check("rc is 0", "utcv_der_truncated_rejected")

# ---------------------------------------------------------------------------
# 4. DNS compression pointer bounds (net dns name decode)
# ---------------------------------------------------------------------------
# Valid DNS name: \x07example\x03com\x00 starting at offset 12
dns_ok = b"\x00" * 12 + b"\x07example\x03com\x00"
emit(BUF, dns_ok)
a(f"Set rc to result of net dns name decode with ({BUF},{len(dns_ok)},12,{OUT},{OUT2})")
check("rc is 1", "dns_valid_name_decoded")

# Self-referential pointer loop at offset 12 pointing to offset 12 (0xC00C)
dns_loop = b"\x00" * 12 + b"\xC0\x0C"
emit(BUF, dns_loop)
a(f"Set rc to result of net dns name decode with ({BUF},{len(dns_loop)},12,{OUT},{OUT2})")
check("rc is 0", "dns_pointer_loop_rejected")

# Forward compression pointer at offset 12 pointing to offset 14 (0xC00E)
dns_fwd = b"\x00" * 12 + b"\xC0\x0E\x01a\x00"
emit(BUF, dns_fwd)
a(f"Set rc to result of net dns name decode with ({BUF},{len(dns_fwd)},12,{OUT},{OUT2})")
check("rc is 0", "dns_forward_pointer_rejected")

# ---------------------------------------------------------------------------
# 5. Fail-closed production gates
# ---------------------------------------------------------------------------
check("result of btls native production authorized is 0", "gate_native_tls_disabled")
check("result of tls13 peer trust ready is 0", "gate_core_peer_trust_disabled")
check("result of x509 provisioned pin is 0", "gate_x509_pin_disabled")
check("result of utcv pin addr is 0", "gate_time_pin_disabled")

a(f"Run pi entropy init with {ENT}")
emit(OUT, b"\xff" * 32)
a(f"Set rc to result of pi entropy generate with ({ENT},{OUT},32)")
check(f"rc is 0 and result of mem read u64 with ({OUT}) is 0", "gate_entropy_generate_disabled_and_wiped")

a('Run uart putln with "SECURITY_NEGATIVE_DONE"')
a("While 1 is 1")
a("    Run cpu pause")
a("End while")
ln.append("End definition")

modules = [
    "crypto/sha256.flow",
    "crypto/sha3.flow",
    "kernel/bcm2711_uart.flow",
    "kernel/borealis_ota_manifest.flow",
    "kernel/crypto_rsa_pss.flow",
    "kernel/crypto_ecdsa.flow",
    "kernel/net_services_codec.flow",
    "security/entropy_pi4.flow",
    "security/hmac_drbg.flow",
    "security/time_pi_counter.flow",
    "security/time_authority_pin_disabled.flow",
    "security/time_authority_signed.flow",
    "security/x509_trust_disabled.flow",
    "security/tls13_core.flow",
    "security/tls13_platform_pi4.flow",
]

src = "\n".join((ROOT / m).read_text() for m in modules) + "\n" + "\n".join(ln) + "\n"
(HERE / "test.in").write_text(f"arm64-pi4\n1\n{src.count(chr(10))}\n" + src)

with (HERE / "test.in").open("rb") as f, (HERE / "test.hex").open("wb") as o:
    subprocess.run([FLOWC], stdin=f, stdout=o, env={"PATH": ""}, check=True)

hex_out = (HERE / "test.hex").read_text()
assert "FLOW_ARM64_HEX_BEGIN" in hex_out, "\n".join(
    x for x in hex_out.splitlines() if "FLOW_ERR" in x
)

with (HERE / "test.hex").open("rb") as f, (HERE / "test.img").open("wb") as o:
    subprocess.run(
        [HEX2BIN, "FLOW_ARM64_HEX_BEGIN", "FLOW_ARM64_HEX_END"],
        stdin=f,
        stdout=o,
        check=True,
    )

proc = subprocess.Popen(
    [QEMU, "-M", "raspi4b", "-kernel", str(HERE / "test.img"),
     "-display", "none", "-serial", "stdio", "-monitor", "none"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
log = b""
try:
    with selectors.DefaultSelector() as sel:
        sel.register(proc.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            for k, _ in sel.select(0.2):
                chunk = os.read(k.fileobj.fileno(), 4096)
                if chunk:
                    log += chunk
            if b"SECURITY_NEGATIVE_DONE" in log or proc.poll() is not None:
                break
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()

text = log.decode(errors="replace")
print(text)
(HERE / "native-tests.log").write_text(text)
assert "SECURITY_NEGATIVE_DONE" in text and "FAIL " not in text
print("PASS", sum(line.startswith("PASS ") for line in text.splitlines()), "native security negative checks")
