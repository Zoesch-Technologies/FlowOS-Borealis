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
import hashlib
import json
import os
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
) -> dict:
    if version <= 0:
        raise ValueError("version must be a positive integer")
    if "\n" in label or "\r" in label or "\n" in notes or "\r" in notes:
        raise ValueError("label and notes must be single-line strings")
    kpath = kernel_path or f"/releases/{version}/kernel8.img"
    if not kpath.startswith("/"):
        raise ValueError("kernel_path must start with /")

    ksize = len(kernel_bytes)
    ksha = hashlib.sha256(kernel_bytes).hexdigest()
    payload = canonical_manifest_payload(version, label, notes, kpath, ksize, ksha)

    priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(priv, ec.EllipticCurvePrivateKey):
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


def main() -> int:
    ap = argparse.ArgumentParser(description="Sign and publish a FlowOS Borealis OTA release.")
    ap.add_argument("--kernel", required=True, type=Path, help="Path to kernel8.img")
    ap.add_argument("--version", required=True, type=int, help="Monotonic integer version (e.g. 2026123102)")
    ap.add_argument("--label", required=True, help="Human-readable About label")
    ap.add_argument("--notes", default="Stability and feature improvements.", help="Short release notes")
    ap.add_argument("--key", type=Path, default=Path(DEFAULT_KEY), help="Path to ECDSA P-256 private key PEM")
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

    kernel_bytes = args.kernel.read_bytes()
    manifest = build_signed_manifest(kernel_bytes, args.version, args.label, args.notes, args.key)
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
