#!/usr/bin/env python3
"""Minimal FlowOS Borealis FLOWOS-UTC-V1 signed time-authority server & local keygen.

Matches security/time_authority_signed.flow exactly:
  Request  (48 bytes):  b"FLOWOS-UTC-V1\x00\x00\x00" (16 B) || nonce (32 B)
  Response (61+sig B):  domain (16 B) || nonce (32 B) || epoch_ms BE64 (8 B)
                        || uncertainty_ms BE32 (4 B) || der_sig_len u8 (1 B)
                        || ECDSA-SHA256-P256 canonical DER sig (<= 72 B)

Usage:
  1. Generate a dedicated P-256 keypair locally (writes public-only Flow pin):
       python3 flowos_utc_authority_server.py --keygen --out-dir ./utc_keys
  2. Run the time-authority TCP server:
       python3 flowos_utc_authority_server.py --key ./utc_keys/time_authority_priv.pem --bind 0.0.0.0 --port 8123
"""
import argparse, hashlib, os, socketserver, struct, time
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

DOMAIN = b"FLOWOS-UTC-V1\x00\x00\x00"
REQ_LEN = 48
MAX_SIG_LEN = 72


def build_response(priv_key: ec.EllipticCurvePrivateKey, req: bytes, uncertainty_ms: int = 500) -> bytes:
    if len(req) != REQ_LEN or req[:16] != DOMAIN:
        raise ValueError("invalid FLOWOS-UTC-V1 request")
    nonce = req[16:48]
    if nonce == b"\x00" * 32:
        raise ValueError("zero nonce rejected")
    if not (1 <= uncertainty_ms <= 10000):
        raise ValueError("uncertainty_ms must be 1..10000")
    epoch_ms = int(time.time() * 1000)
    if not (1 <= epoch_ms <= 253402300799999):
        raise ValueError("epoch_ms out of range")
    body = DOMAIN + nonce + struct.pack(">QI", epoch_ms, uncertainty_ms)
    assert len(body) == 60
    sig = priv_key.sign(body, ec.ECDSA(hashes.SHA256()))
    if len(sig) > MAX_SIG_LEN:
        raise ValueError("DER signature exceeds 72 bytes")
    return body + struct.pack("B", len(sig)) + sig


def emit_flow_pin(pub_bytes_65: bytes, dest: Path, pin_addr: int = 119570432) -> None:
    """Emit a public-key-only Flow module for utcv pin addr (outside 0x07200000..0x07208000)."""
    assert len(pub_bytes_65) == 65 and pub_bytes_65[0] == 0x04
    lines = [
        "# Generated dedicated FlowOS UTC Time-Authority P-256 PUBLIC key pin.",
        "# Public key only (never contains private key). Pin address is 0x07208000 (outside staging).",
        f"# SHA-256(pub65): {hashlib.sha256(pub_bytes_65).hexdigest()}",
        "Define utcv pin init",
    ]
    for i, b in enumerate(pub_bytes_65):
        lines.append(f"    Run mem write u8 with ({pin_addr} plus {i}), {b}")
    lines += [
        "    Run arm dsb",
        "End definition",
        "",
        "Define utcv pin addr returning whole number",
        f"    Return {pin_addr}",
        "End definition",
        "",
    ]
    dest.write_text("\n".join(lines), encoding="utf-8")


def keygen(out_dir: Path, pin_addr: int) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_path = out_dir / "time_authority_priv.pem"
    priv_path.write_bytes(
        priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    os.chmod(priv_path, 0o600)
    pub65 = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    pin_flow = out_dir / "time_authority_pin_pi4.flow"
    emit_flow_pin(pub65, pin_flow, pin_addr=pin_addr)
    print(f"Wrote private key (mode 0600): {priv_path}")
    print(f"Wrote public Flow pin module:  {pin_flow}")
    print(f"Public key SHA-256:            {hashlib.sha256(pub65).hexdigest()}")


class UtcHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(5.0)
        chunks = []
        total = 0
        while total < REQ_LEN:
            part = self.request.recv(REQ_LEN - total)
            if not part:
                return
            chunks.append(part)
            total += len(part)
        # Expect orderly client write half-close (no trailing bytes)
        req = b"".join(chunks)
        try:
            resp = build_response(self.server.priv_key, req, self.server.uncertainty_ms)
        except ValueError:
            return
        self.request.sendall(resp)
        try:
            self.request.shutdown(1)
        except OSError:
            pass


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--keygen", action="store_true")
    p.add_argument("--out-dir", type=Path, default=Path("./utc_keys"))
    p.add_argument("--pin-addr", type=int, default=119570432, help="0x07208000 (immediately after bootstrap arena)")
    p.add_argument("--key", type=Path)
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8123)
    p.add_argument("--uncertainty-ms", type=int, default=500)
    args = p.parse_args()
    if args.keygen:
        keygen(args.out_dir, args.pin_addr)
        return
    if not args.key:
        raise SystemExit("--key is required when running the server")
    priv = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
    if not isinstance(priv, ec.EllipticCurvePrivateKey) or priv.curve.name != "secp256r1":
        raise SystemExit("key must be a P-256 (secp256r1) private key")
    with socketserver.ThreadingTCPServer((args.bind, args.port), UtcHandler) as srv:
        srv.daemon_threads = True
        srv.allow_reuse_address = True
        srv.priv_key = priv
        srv.uncertainty_ms = args.uncertainty_ms
        print(f"Serving FLOWOS-UTC-V1 on {args.bind}:{args.port} (uncertainty={args.uncertainty_ms} ms)")
        srv.serve_forever()


if __name__ == "__main__":
    main()
