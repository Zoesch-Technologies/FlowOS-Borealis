#!/usr/bin/env python3
"""Owner-controlled P-256 rotation. No private material is printed or committed."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "kernel/borealis_ota_manifest.flow"
REPO = "zoeschlucas-design/FlowOS-Borealis"
ENV = "borealis-ota-release"
BRANCH = "borealis-release-approved"
SECRET = "BOREALIS_OTA_SIGNING_KEY"

def public_point(key):
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 public key")
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)

def fingerprint(key):
    return hashlib.sha256(public_point(key)).hexdigest()

def write_new(path, data, mode):
    path = path.expanduser().resolve()
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

def ensure_outside_repo(path):
    path = path.expanduser().resolve()
    if ROOT == path or ROOT in path.parents:
        raise ValueError("Keep the encrypted private key outside the repository")
    return path

def generate(private, public, password):
    private = ensure_outside_repo(private)
    if private.exists() or public.exists():
        raise ValueError("Refusing to overwrite an existing key or public key")
    if len(password) < 16:
        raise ValueError("Choose a backup passphrase of at least 16 characters")
    key = ec.generate_private_key(ec.SECP256R1())
    write_new(private, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.BestAvailableEncryption(password)), 0o600)
    write_new(public, key.public_key().public_bytes(serialization.Encoding.PEM,
               serialization.PublicFormat.SubjectPublicKeyInfo), 0o644)
    return fingerprint(key.public_key())

def read_public(path):
    return serialization.load_pem_public_key(path.read_bytes())

def pinned_point(source):
    m = re.search(r"(Define ota pubkey fill with dst as whole number\n)(.*?)(\nEnd definition)", source, re.S)
    if not m:
        raise ValueError("Missing native trust anchor")
    pairs = re.findall(r"mem write u8 with \(dst plus (\d+)\), (\d+)", m.group(2))
    if len(pairs) != 65 or [int(i) for i, _ in pairs] != list(range(65)):
        raise ValueError("Unexpected trust anchor layout")
    return m, bytes(int(v) for _, v in pairs)

def pin(source, key, expected_old):
    m, prior = pinned_point(source)
    if hashlib.sha256(prior).hexdigest() != expected_old:
        raise ValueError("Current trust anchor fingerprint differs; refusing to overwrite")
    point = public_point(key)
    if point == prior:
        raise ValueError("Replacement key is already pinned")
    body = "\n".join(f"    Run mem write u8 with (dst plus {i}), {value}" for i, value in enumerate(point))
    return source[:m.start(2)] + body + source[m.end(2):]

def gh_json(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True))

def require_protected_env():
    base = f"repos/{REPO}/environments/{ENV}"
    env = gh_json(base)
    policy = env.get("deployment_branch_policy") or {}
    if not policy.get("custom_branch_policies"):
        raise ValueError("Configure an environment policy allowing only the approved release branch")
    policies = gh_json(base + "/deployment-branch-policies").get("branch_policies", [])
    if len(policies) != 1 or policies[0].get("name") != BRANCH or policies[0].get("type") != "branch":
        raise ValueError("Release environment must allow only the exact approved release branch")
    inventory = gh_json(base + "/secrets?per_page=100")
    if inventory.get("total_count", 0) != len(inventory.get("secrets", [])):
        raise ValueError("Secret inventory is incomplete; refusing to overwrite")
    if any(s.get("name") == SECRET for s in inventory.get("secrets", [])):
        raise ValueError("Signing secret already exists; refusing to replace it automatically")
    # A private repository on some GitHub plans has no review gate. Do not silently use repository secrets.
    reviewers = [r for r in env.get("protection_rules", []) if r.get("type") == "required_reviewers"]
    if not reviewers:
        raise ValueError("No required deployment reviewer; use owner-controlled local signing instead")

def install_secret(private, password, source):
    private = ensure_outside_repo(private)
    key = serialization.load_pem_private_key(private.read_bytes(), password=password)
    if public_point(key.public_key()) != pinned_point(source)[1]:
        raise ValueError("Encrypted backup does not match the pinned native public key")
    require_protected_env()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    subprocess.run(["gh", "secret", "set", SECRET, "--repo", REPO, "--env", ENV],
                   input=pem, check=True, stdout=subprocess.DEVNULL)
    inventory = gh_json(f"repos/{REPO}/environments/{ENV}/secrets?per_page=100")
    if not any(s.get("name") == SECRET for s in inventory.get("secrets", [])):
        raise ValueError("Secret upload could not be verified")
    return fingerprint(key.public_key())

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    x = sub.add_parser("generate")
    x.add_argument("--private", type=Path, required=True)
    x.add_argument("--public", type=Path, required=True)
    sub.add_parser("fingerprint")
    x = sub.add_parser("pin")
    x.add_argument("--public", type=Path, required=True)
    x.add_argument("--expected-old", required=True)
    x = sub.add_parser("install-secret")
    x.add_argument("--private", type=Path, required=True)
    a = p.parse_args()
    try:
        if a.action == "generate":
            if not sys.stdin.isatty():
                raise ValueError("Use an interactive trusted terminal for private backup encryption")
            pw = getpass.getpass("Choose owner-only backup passphrase: ")
            if pw != getpass.getpass("Confirm passphrase: "):
                raise ValueError("Passphrases differ")
            print("Public key fingerprint:", generate(a.private, a.public, pw.encode()))
        elif a.action == "fingerprint":
            print(hashlib.sha256(pinned_point(SOURCE.read_text())[1]).hexdigest())
        elif a.action == "pin":
            text = SOURCE.read_text()
            key = read_public(a.public)
            updated = pin(text, key, a.expected_old)
            SOURCE.write_text(updated)
            print("New embedded public key fingerprint:", fingerprint(key))
        else:
            if not sys.stdin.isatty():
                raise ValueError("Use an interactive trusted terminal to unlock the encrypted backup")
            print("Verified secret stored; public fingerprint:", install_secret(a.private,
                  getpass.getpass("Backup passphrase: ").encode(), SOURCE.read_text()))
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError, TypeError) as e:
        print("ERROR:", str(e), file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
