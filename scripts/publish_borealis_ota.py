#!/usr/bin/env python3
"""Build, sign, and publish a FlowOS Borealis OTA update to Cloudflare R2 + Worker.

Usage:
  python3 scripts/publish_borealis_ota.py \
    --kernel build/kernel8.img \
    --version 2026123102 \
    --label borealis-full-20261231-ota-test \
    --notes "Test over-the-air update."

Requires:
  - Local ECDSA P-256 private key (default: /workspace/astral-review/borealis-ota-keys/ota_p256_private.pem)
  - CLOUDFLARE_API_TOKEN environment variable (never printed)
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

DEFAULT_ACCOUNT = "dfc9fcc2fd8feb14fe36496681b97198"
DEFAULT_BUCKET = "borealis-ota"
DEFAULT_BASE_URL = "http://borealis-ota.zoeschlucas.workers.dev"
DEFAULT_KEY = "/workspace/astral-review/borealis-ota-keys/ota_p256_private.pem"


def canonical_manifest_payload(
    version: int,
    label: str,
    notes: str,
    kernel_path: str,
    kernel_size: int,
    kernel_sha256: str,
) -> bytes:
    """Canonical signing string — must match kernel/borealis_ota_manifest.flow byte-for-byte."""
    text = (
        "FLOWOS-BOREALIS-OTA-V1\n"
        f"version={version}\n"
        f"label={label}\n"
        f"notes={notes}\n"
        f"kernel_path={kernel_path}\n"
        f"kernel_size={kernel_size}\n"
        f"kernel_sha256={kernel_sha256}\n"
    )
    return text.encode("utf-8")


def build_signed_manifest(
    kernel_bytes: bytes,
    version: int,
    label: str,
    notes: str,
    key_path: Path,
    kernel_path: str | None = None,
    key_password: bytes | None = None,
) -> dict:
    if version <= 0:
        raise ValueError("version must be a positive integer")
    if "\n" in label or "\r" in label or "\n" in notes or "\r" in notes:
        raise ValueError("label and notes must be single-line strings")
    kpath = kernel_path or f"/releases/{version}/kernel8.img"
    if not kpath.startswith("/"):
        raise ValueError("kernel_path must start with /")

    ksize = len(kernel_bytes)
    if not 65536 <= ksize <= 15204352:
        raise ValueError("kernel size exceeds native Pi 4 boot image bounds")
    ksha = hashlib.sha256(kernel_bytes).hexdigest()
    payload = canonical_manifest_payload(version, label, notes, kpath, ksize, ksha)

    priv = serialization.load_pem_private_key(key_path.read_bytes(), password=key_password)
    if not isinstance(priv, ec.EllipticCurvePrivateKey) or not isinstance(priv.curve, ec.SECP256R1):
        raise ValueError("Signing key must be an ECDSA P-256 private key")
    sig_der = priv.sign(payload, ec.ECDSA(hashes.SHA256()))
    # Self-verify before publishing
    priv.public_key().verify(sig_der, payload, ec.ECDSA(hashes.SHA256()))

    return {
        "schema": 1,
        "version": version,
        "label": label,
        "notes": notes,
        "kernel_path": kpath,
        "kernel_size": ksize,
        "kernel_sha256": ksha,
        "sig_alg": "ecdsa-p256-sha256",
        "signature": sig_der.hex(),
    }


def cf_r2_put(account_id: str, bucket: str, key: str, data: bytes, content_type: str, token: str) -> None:
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/r2/buckets/{bucket}/objects/{key.lstrip('/')}"
    req = urllib.request.Request(url, data=data, method="PUT")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"R2 PUT {key} returned HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"R2 PUT {key} failed: HTTP {e.code}: {body}") from None


def verify_plain_http(url: str, expected_bytes: bytes | None = None, expected_len: int | None = None) -> None:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise RuntimeError(f"Unexpected redirect ({code}) from {url} to {newurl}; Pi needs plain HTTP")

    opener = urllib.request.build_opener(NoRedirect())
    req = urllib.request.Request(url, method="GET" if expected_bytes is not None else "HEAD")
    with opener.open(req, timeout=30) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Plain HTTP check for {url} returned {resp.status}")
        if expected_bytes is not None:
            got = resp.read()
            if got != expected_bytes:
                raise RuntimeError(f"Plain HTTP body mismatch for {url}")
        if expected_len is not None:
            cl = int(resp.headers.get("Content-Length", "-1"))
            if cl != expected_len:
                raise RuntimeError(f"Plain HTTP Content-Length mismatch for {url}: got {cl}, expected {expected_len}")


def require_bootstrap_identity(key_path: Path, version: int, label: str, key_password: bytes | None = None) -> None:
    """Refuse a manifest that cannot be accepted/committed by the compiled OTA client."""
    root = Path(__file__).resolve().parent.parent
    code = (root / "kernel/borealis_ota_manifest.flow").read_text()
    ver = re.search(r"Define ota current ver returning whole number\s+Return (\d+)", code)
    lab = re.search(r'Define ota current label returning text\s+Return "([^"]+)"', code)
    block = code.split("Define ota pubkey fill with dst as whole number", 1)[1].split("End definition", 1)[0]
    vals = re.findall(r"mem write u8 with \(dst plus (\d+)\), (\d+)", block)
    if len(vals) != 65 or [int(i) for i, _ in vals] != list(range(65)):
        raise ValueError("OTA trust anchor layout is invalid")
    embedded = bytes(int(v) for _, v in vals)
    priv = serialization.load_pem_private_key(key_path.read_bytes(), password=key_password)
    if not isinstance(priv, ec.EllipticCurvePrivateKey) or not isinstance(priv.curve, ec.SECP256R1):
        raise ValueError("Signing key must be P-256")
    supplied = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    if supplied != embedded:
        raise ValueError("Signing key does not match the public key embedded in this source")
    if not ver or int(ver.group(1)) != version or not lab or lab.group(1) != label:
        raise ValueError("Version/label must match ota current ver/label in the kernel source; bump and rebuild before signing")


def require_release_lineage(kernel_bytes: bytes) -> None:
    """Do not sign a fresh-image identity as an update for existing Key2 disks."""
    from build_borealis_image import BOREALIS_ID_KERNEL_OFFSET, SECTOR_SIZE, build_borealis_id_block
    import struct
    root = Path(__file__).resolve().parent.parent
    expected = bytes.fromhex((root / "security/borealis_ota_lineage.hex").read_text())
    if len(expected) != SECTOR_SIZE:
        raise ValueError("Invalid OTA lineage sector length")
    lo, hi, disk_sig = struct.unpack_from("<QQI", expected, 24)
    serial = struct.unpack_from("<I", expected, 80)[0]
    if expected != build_borealis_id_block(lo, hi, disk_sig, serial) or not all((lo, hi, disk_sig, serial)):
        raise ValueError("Invalid OTA lineage sector")
    off = BOREALIS_ID_KERNEL_OFFSET
    if len(kernel_bytes) != off + SECTOR_SIZE or kernel_bytes[off:off + SECTOR_SIZE] != expected:
        raise ValueError("Kernel identity differs from the pinned Key2 OTA lineage")


def require_verified_release(kernel_bytes: bytes) -> None:
    """Live publishing requires the repository's exact clean release verification."""
    root = Path(__file__).resolve().parent.parent
    p = root / "build/release-check/manifest.json"
    if not p.is_file():
        raise ValueError("Missing full release verification manifest; run verify_borealis_release.py")
    m = json.loads(p.read_text())
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=root, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=all"], cwd=root, text=True)
    if dirty or m.get("status") != "passed" or m.get("clean") is not True or m.get("commit") != commit or m.get("tree") != tree:
        raise ValueError("Release verification does not match a clean current commit")
    if m.get("artifacts", {}).get("kernel8.img") != hashlib.sha256(kernel_bytes).hexdigest():
        raise ValueError("Kernel bytes differ from verified release")


def main() -> int:
    ap = argparse.ArgumentParser(description="Sign and publish a FlowOS Borealis OTA release.")
    ap.add_argument("--kernel", required=True, type=Path, help="Path to kernel8.img")
    ap.add_argument("--version", required=True, type=int, help="Monotonic integer version (e.g. 2026123102)")
    ap.add_argument("--label", required=True, help="Human-readable About label")
    ap.add_argument("--notes", default="Stability and feature improvements.", help="Short release notes")
    ap.add_argument("--key", type=Path, default=Path(DEFAULT_KEY), help="Path to ECDSA P-256 private key PEM")
    ap.add_argument("--encrypted-key", action="store_true", help="Unlock an owner-encrypted backup at an interactive terminal")
    ap.add_argument("--account", default=DEFAULT_ACCOUNT)
    ap.add_argument("--bucket", default=DEFAULT_BUCKET)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--out-manifest", type=Path, default=None, help="Optional local path to save manifest.json")
    ap.add_argument("--dry-run", action="store_true", help="Sign and print manifest without uploading")
    args = ap.parse_args()

    if not args.kernel.is_file():
        print(f"ERROR: kernel file not found: {args.kernel}", file=sys.stderr)
        return 1
    if not args.key.is_file():
        print(f"ERROR: private key not found: {args.key}", file=sys.stderr)
        return 1

    key_password = None
    if args.encrypted_key:
        if not sys.stdin.isatty():
            print("ERROR: encrypted key requires interactive terminal", file=sys.stderr)
            return 1
        key_password = getpass.getpass("Owner-only key backup passphrase: ").encode()
    kernel_bytes = args.kernel.read_bytes()
    try:
        require_bootstrap_identity(args.key, args.version, args.label, key_password)
        require_release_lineage(kernel_bytes)
        if not args.dry_run:
            require_verified_release(kernel_bytes)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    manifest = build_signed_manifest(kernel_bytes, args.version, args.label, args.notes, args.key, key_password=key_password)
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")

    if args.out_manifest:
        args.out_manifest.parent.mkdir(parents=True, exist_ok=True)
        args.out_manifest.write_bytes(manifest_bytes)

    if args.dry_run:
        print(manifest_bytes.decode("utf-8"))
        return 0

    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not token:
        print("ERROR: CLOUDFLARE_API_TOKEN is not set", file=sys.stderr)
        return 1

    kkey = manifest["kernel_path"].lstrip("/")
    print(f"Uploading {args.kernel} ({len(kernel_bytes)} bytes) -> r2://{args.bucket}/{kkey} ...")
    cf_r2_put(args.account, args.bucket, kkey, kernel_bytes, "application/octet-stream", token)
    # Manifest is the release pointer; publish it only after the immutable
    # versioned object has been independently read back byte for byte.
    base = args.base_url.rstrip("/")
    verify_plain_http(f"{base}{manifest['kernel_path']}", expected_bytes=kernel_bytes)
    print(f"Uploading manifest.json ({len(manifest_bytes)} bytes) -> r2://{args.bucket}/manifest.json ...")
    cf_r2_put(args.account, args.bucket, "manifest.json", manifest_bytes, "application/json", token)

    base = args.base_url.rstrip("/")
    print(f"Verifying plain HTTP serving at {base}/manifest.json ...")
    verify_plain_http(f"{base}/manifest.json", expected_bytes=manifest_bytes)
    verify_plain_http(f"{base}{manifest['kernel_path']}", expected_len=len(kernel_bytes))
    print(f"PUBLISHED OK: {base}/manifest.json (version={args.version}, label={args.label}, sha256={manifest['kernel_sha256']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
