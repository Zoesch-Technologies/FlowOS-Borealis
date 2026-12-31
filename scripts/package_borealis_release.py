#!/usr/bin/env python3
"""Package FlowOS Borealis only after full verification of the exact clean commit."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_borealis_release as v

OUTPUT = Path("/workspace/astral-review/borealis-browser-release")
IMAGE_ZIP = "FlowOS-Borealis-Full-Pi4-image.zip"
KERNEL_ZIP = "FlowOS-Borealis-Full-Pi4-kernel8.zip"


def gate():
    v.require(v.MANIFEST.is_file(), "No release verification run exists. Run scripts/verify_borealis_release.py first.")
    m = json.loads(v.MANIFEST.read_text())
    v.require(m.get("schema") == 1 and m.get("status") == "passed",
              f"Latest release verification did not pass (status: {m.get('status')}).")
    s = v.state()
    v.require(v.clean(s), "Worktree is not clean: " + v.describe(s))
    v.require(m.get("clean") is True, "Verification did not run on a clean worktree.")
    v.require(m.get("commit") == s["commit"] and m.get("tree") == s["tree"],
              f"Verification was for {m.get('commit')}, current commit is {s['commit']}.")

    results = m.get("results", [])
    by_name = {r["name"]: r for r in results}
    v.require(len(by_name) == len(results), "Duplicate verification results.")
    required = {"build_test_kernel", "build_release", "release_contents",
                "boot_kernel8", "boot_kernel8_uncached", "final_consistency"}
    required.update(x[0] for x in v.suites())
    v.require(required.issubset(by_name), f"Missing verification results: {sorted(required-set(by_name))}")
    v.require(set(m.get("expected", [])) == required, "Verification result set differs from the required set.")
    v.require(m.get("usb_lock_present") == bool(v.usb_lock_suites()), "USB lock suite presence changed.")
    for r in results:
        v.require(r["status"] == "PASS" and r.get("failed") == 0 and r.get("passed", 0) > 0
                  and r.get("exit") == 0, f"Verification failed or incomplete: {r['name']}")
        if r["name"] == "usb_lock":
            v.require(r["passed"] == 78, "USB lock/save suite did not pass exactly 78 checks.")
        log = v.ROOT / r["log"]
        v.require(log.is_file() and v.sha(log) == r.get("log_sha256"), f"Verification log changed: {r['name']}")
        if r["name"] in {x[0] for x in v.suites()}:
            v.require(not v.skipped_lines(log.read_text(errors="replace")), f"Verification contains skipped tests: {r['name']}")

    saved = v.WORK / "artifacts"
    hashes = m.get("artifacts", {})
    v.require(set(hashes) == set((*v.ARTIFACTS, "cached.flow", "uncached.flow")), "Artifact record is incomplete.")
    for n, h in hashes.items():
        v.require((saved / n).is_file() and v.sha(saved / n) == h, f"Verified artifact changed: {n}")
    for n in v.ARTIFACTS:
        p = v.ROOT / "build" / n
        v.require(p.is_file() and v.sha(p) == hashes[n], f"Current build differs from verified build: {n}")
    v.verify_source({"cached": saved / "cached.flow", "uncached": saved / "uncached.flow"})
    return m, saved


def main():
    lock = v.acquire_lock()
    try:
        m, saved = gate()
        if len(sys.argv) == 2 and sys.argv[1] == "--check-only":
            print(f"PASS packaging gate for {m['commit']}; no package created.")
            return 0
        v.require(len(sys.argv) == 1, "Usage: package_borealis_release.py [--check-only]")

        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="package-", dir=v.WORK) as td:
            td = Path(td)
            stage = td / "stage"
            stage.mkdir()
            extracted = td / "extracted"
            extracted.mkdir()
            specs = [(IMAGE_ZIP, "flowos-pi4.img"), (KERNEL_ZIP, "kernel8.img")]
            for zname, member in specs:
                with zipfile.ZipFile(stage / zname, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    z.write(saved / member, member)
                with zipfile.ZipFile(stage / zname) as z:
                    v.require(z.testzip() is None, f"{zname} is corrupt.")
                    v.require(z.namelist() == [member], f"{zname} has unexpected contents: {z.namelist()}")
                listing = v.checked([v.tool("unzip"), "-Z1", stage / zname]).decode().splitlines()
                v.require(listing == [member], f"unzip found unexpected contents in {zname}")
                dest = extracted / zname.removesuffix(".zip")
                dest.mkdir()
                v.checked([v.tool("unzip"), "-q", stage / zname, "-d", dest])
                v.require([p.name for p in dest.iterdir()] == [member], f"Unexpected extracted contents in {zname}")
                v.require(v.sha(dest / member) == m["artifacts"][member], f"{zname}: extracted file differs from build")
                print(f"PASS {zname}: unzipped {member} matches the verified build")

            image_dir = extracted / IMAGE_ZIP.removesuffix(".zip")
            kernel_dir = extracted / KERNEL_ZIP.removesuffix(".zip")
            # Extract the fallback kernel from the unzipped image, rather than trusting another copy.
            fallback = v.checked([v.tool("mtype"), "-i",
                                  f"{image_dir / 'flowos-pi4.img'}@@{v.image.P1_START * 512}",
                                  "::/kernel8-uncached.img"])
            (image_dir / "kernel8-uncached.img").write_bytes(fallback)
            v.require(v.sha(image_dir / "kernel8-uncached.img") == m["artifacts"]["kernel8-uncached.img"],
                      "Extracted fallback kernel differs from the verified build.")
            shutil.copy2(kernel_dir / "kernel8.img", image_dir / "kernel8.img")
            v.verify_artifacts(image_dir)

            sums = "".join(f"{v.sha(stage / zname)}  {zname}\n" for zname, _ in specs)
            (stage / "SHA256SUMS.txt").write_text(sums)
            r = subprocess.run([v.tool("sha256sum"), "-c", "SHA256SUMS.txt"], cwd=stage)
            v.require(r.returncode == 0, "Checksum verification failed.")

            # Recheck after ZIP creation in case the worktree or build changed meanwhile.
            again, _ = gate()
            v.require(again["commit"] == m["commit"] and again["artifacts"] == m["artifacts"],
                      "Verified state changed during packaging.")

            OUTPUT.mkdir(parents=True, exist_ok=True)
            # Copy into the destination filesystem first, then replace files.
            incoming = Path(tempfile.mkdtemp(prefix=".borealis-package-", dir=OUTPUT))
            try:
                names = [IMAGE_ZIP, KERNEL_ZIP, "SHA256SUMS.txt"]
                for n in names:
                    shutil.copy2(stage / n, incoming / n)
                (OUTPUT / "SHA256SUMS.txt").unlink(missing_ok=True)
                for n in names:
                    os.replace(incoming / n, OUTPUT / n)
            finally:
                shutil.rmtree(incoming, ignore_errors=True)
            r = subprocess.run([v.tool("sha256sum"), "-c", "SHA256SUMS.txt"], cwd=OUTPUT)
            v.require(r.returncode == 0, "Published package checksum verification failed.")
        print(f"PACKAGING PASSED for {m['commit']}: {OUTPUT}")
        return 0
    finally:
        lock.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"PACKAGING REFUSED OR FAILED: {e}", file=sys.stderr)
        sys.exit(1)
