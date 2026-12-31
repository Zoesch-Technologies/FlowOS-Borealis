#!/usr/bin/env python3
"""Build and fully verify a FlowOS Borealis Raspberry Pi 4 release.

Usage: python3 scripts/verify_borealis_release.py
Packaging accepts only a successful run recorded on the exact clean commit.
"""
from __future__ import annotations

import concurrent.futures
import fcntl
import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build" / "release-check"
MANIFEST = WORK / "manifest.json"
ARTIFACTS = ("kernel8.img", "kernel8-uncached.img", "flowos-pi4.img")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import build_borealis_image as image

FORBIDDEN = [
    b"BFILES_TEST_DISK_PARTS", b"TestDisk", b"BOREALIS_TEST_STORAGE_OVERVIEW",
    b"SIMULATED TEST DATA", b"TEST-ONLY SIMULATED", b"Studio-5G", b"Home-WiFi",
    b"Cafe-Guest", b"Lab-Mesh", b"Lobby-Open", b"LK_READY", b"borealis_test_disk_on", b"BOREALIS_TEST_LEGACY_USB",
]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def git(*args):
    env = dict(os.environ)
    env.pop("GIT_OBJECT_DIRECTORY", None)
    env.pop("GIT_ALTERNATE_OBJECT_DIRECTORIES", None)
    return subprocess.check_output(["git", *args], cwd=ROOT, env=env, text=True).strip()


def state():
    commit = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    status = git("status", "--porcelain=v1", "--untracked-files=all")
    hidden = []
    ls_env = dict(os.environ)
    ls_env.pop("GIT_OBJECT_DIRECTORY", None)
    ls_env.pop("GIT_ALTERNATE_OBJECT_DIRECTORIES", None)
    for line in subprocess.check_output(["git", "ls-files", "-v", "-z"], cwd=ROOT, env=ls_env).decode().split("\0"):
        if line and (line[0].islower() or line[0] == "S"):
            hidden.append(line)
    return {"commit": commit, "tree": tree, "dirty": status, "hidden": hidden}


def clean(s):
    return not s["dirty"] and not s["hidden"]


def describe(s):
    return f"commit {s['commit']}; changes:\n{s['dirty'] or '(none)'}" + (
        "\nhidden index flags:\n" + "\n".join(s["hidden"]) if s["hidden"] else ""
    )


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)


def acquire_lock():
    WORK.mkdir(parents=True, exist_ok=True)
    f = (WORK / "lock").open("a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("Another release verification or packaging run is active")
    return f


def environment():
    env = dict(os.environ)
    default = "/workspace/astral-review/flow-90cf4f2"
    env["FLOW_DIR"] = env.get("FLOW_DIR") or default
    env["QEMU_PI4"] = env.get("QEMU_PI4") or "qemu-system-aarch64"
    # Inherited test or build overrides must not change the release.
    for k in list(env):
        if k.startswith("BOREALIS_") or k in ("KERNEL_IMG", "HDMI_AUDIO_EXPECTED", "FLOW_WIFI_FIRMWARE_DIR"):
            env.pop(k)
    env["BOREALIS_ENABLE_P4_EXPAND"] = "1"
    env["FLOW_WIFI_FIRMWARE_DIR"] = "firmware/test-supplicant"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Use only objects stored in the shared Git repository.
    for k in ("GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(k, None)
    # Keep the USB lock suite away from the storage worker's scratch directory.
    env["LOCK_WORK"] = str(WORK / "usb-lock")
    env.pop("PYTHONOPTIMIZE", None)
    env["PATH"] = env.get("PATH", "") + ":/usr/local/sbin:/usr/sbin:/sbin"
    return env


def usb_lock_suites():
    # The final storage release uses this self-contained runner.
    runner = ROOT / "tests/verify_borealis_usb_lock.sh"
    require(runner.is_file(), "Required USB lock/save suite is missing: tests/verify_borealis_usb_lock.sh")
    return [("usb_lock", ["bash", "tests/verify_borealis_usb_lock.sh"], 78, "USB LOCK HARNESS: 78 passed, 0 failed")]


def shell_suite(name, script, minimum, marker):
    return (name, ["bash", "tests/" + script], minimum, marker)


def suites():
    return [
        shell_suite("docio", "verify_borealis_docio.sh", 140, "BOREALIS_DOCIO_DONE"),
        shell_suite("keycodes", "verify_borealis_keycodes.sh", 60, "BOREALIS_KEYCODES_DONE"),
        shell_suite("ota", "verify_borealis_ota.sh", 46, "BOREALIS_OTA_DONE"),
        ("native_stream", [sys.executable, "tests/verify_native_stream.py"], 8, "NATIVE_STREAM_DONE"),
        ("sha256_bulk", [sys.executable, "tests/verify_sha256_bulk.py", "--payload", "build/kernel8.img", "--icount"], 59, "SHA256_BULK_PASS"),
        ("ota_e2e", [sys.executable, "tests/verify_borealis_ota_e2e.py"], 5, "BOREALIS_OTA_E2E_DONE"),
        shell_suite("window_manager", "verify_borealis_wm.sh", 96, "BOREALIS_WM_DONE"),
        shell_suite("assets", "verify_borealis_assets.sh", 25, "BOREALIS_ASSETS_DONE"),
        shell_suite("spans", "verify_window_spans.sh", 46, "WINDOW_SPANS_DONE"),
        shell_suite("scheduler", "verify_borealis_scheduler.sh", 26, "BOREALIS_SCHEDULER_DONE"),
        shell_suite("notes", "verify_vault_notes.sh", 259, "NOTES_VECTOR_DONE"),
        shell_suite("wifi_sound", "verify_borealis_wifi_sound.sh", 38, "BOREALIS_WIFI_SOUND_DONE"),
        shell_suite("hdmi_audio", "verify_hdmi_audio.sh", 103, "HDMI_AUDIO_VECTORS_DONE"),
        shell_suite("wifi_recovery", "verify_wifi_scan_recovery.sh", 84, "WIFI_SCAN_RECOVERY_DONE"),
        shell_suite("mmu_cache", "verify_mmu_cache.sh", 38, "MMU_CACHE_VECTORS_DONE"),
        shell_suite("storage", "verify_borealis_storage.sh", 27, "ALL STAGE 1 STORAGE & CRASH TESTS PASSED"),
        shell_suite("file_operations", "verify_borealis_fileops.sh", 13, "PASS CRASH_COPY:"),
        shell_suite("partitions", "verify_borealis_partitions.sh", 21, "ALL 6 BOREALIS PARTITION STAGES PASSED"),
        shell_suite("usb_fat32", "verify_usb_fat32.sh", 19, "FAT_VECTOR_DONE"),
        shell_suite("fonts", "verify_borealis_fonts.sh", 39, "BOREALIS_FONTS_DONE"),
        shell_suite("flowword", "verify_borealis_flowword.sh", 19, "FLOWWORD_VEC_DONE"),
        ("flowword_e2e", [sys.executable, "tests/verify_borealis_flowword_e2e.py"], 14, "FLOWWORD_E2E_DONE"),
        shell_suite("js_engine", "verify_borealis_js.sh", 30, "BOREALIS_JS_DONE"),
        shell_suite("browser_crypto", "verify_browser_crypto.sh", 1, "BROWSER_CRYPTO_DONE"),
        shell_suite("browser_preview", "verify_browser_local_preview.sh", 2, "BROWSER_LOCAL_PREVIEW_DONE"),
        ("alignment", [sys.executable, "tests/verify_borealis_alignment.py"], 1, "PASS alignment regression"),
        ("legacy_usb", [sys.executable, "tests/verify_borealis_legacy_usb.py"], 9, "PASS older USB drive was not modified"),
        ("files_e2e", [sys.executable, "tests/verify_borealis_files_e2e.py"], 3, "ALL BOOTED E2E & 7 SCREENSHOTS COMPLETE!"),
        *usb_lock_suites(),
    ]


SUMMARY = re.compile(r"^PASS:?\s+\d+\s+native\s", re.I)


def skipped_lines(text):
    return [line.strip() for line in text.replace("\r", "").splitlines()
            if re.search(r"(?i)\b(?:skip|skips|skipped|skipping|xfail|xpass)\b", line)]


def counts(text):
    passed = failed = 0
    for line in text.replace("\r", "").splitlines():
        s = line.strip()
        if re.match(r"^PASS(?:\s|:|$)", s):
            if not SUMMARY.match(s) and not skipped_lines(s):
                passed += 1
        elif re.match(r"^(?:FAIL(?:ED)?(?:\s|:|$)|Traceback \(most recent call last\):)", s):
            failed += 1
    return passed, failed


def run_command(name, cmd, env, timeout=1800):
    log = WORK / "logs" / (name + ".log")
    log.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    print(f"START {name}", flush=True)
    rc = 1
    with log.open("wb") as f:
        try:
            if cmd is None:
                raise RuntimeError("USB lock test files are present, but no runnable USB lock suite was found")
            p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                rc = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                f.write(f"\nFAIL timeout after {timeout} seconds\n".encode())
                rc = 124
        except Exception as e:
            f.write(f"\nFAIL {e}\n".encode())
    return {"name": name, "exit": rc, "seconds": round(time.time() - start, 1),
            "log": str(log.relative_to(ROOT))}


def finish(result, minimum=1, marker=None, count_output=True):
    log = ROOT / result["log"]
    text = log.read_text(errors="replace")
    passed, failed = counts(text)
    errors = []
    skipped = skipped_lines(text)
    if count_output and skipped:
        errors.append(f"{len(skipped)} skipped test line(s); skipped tests are not passing")
    if result["name"] == "fonts" and passed != 39:
        errors.append(f"Font suite must report exactly 39 passing checks, got {passed}")
    if result["name"] == "usb_lock" and passed != 78:
        errors.append(f"USB lock/save suite must report exactly 78 passing checks, got {passed}")
    if result["exit"] != 0:
        errors.append(f"exit code {result['exit']}")
    if marker and marker not in text:
        errors.append(f"missing completion marker: {marker}")
    if count_output:
        if failed:
            errors.append(f"{failed} failure line(s)")
        if passed < minimum:
            errors.append(f"only {passed} passing checks; expected at least {minimum}")
    elif result["exit"] == 0 and not errors:
        passed = 1
    if errors:
        failed = max(1, failed)
    result.update(passed=passed, failed=failed, status="FAIL" if errors else "PASS",
                  errors=errors, log_sha256=sha(log))
    print(f"{result['status']} {result['name']}: {passed} passed, {failed} failed"
          + (f" ({'; '.join(errors)})" if errors else ""), flush=True)
    return result


def internal(name, function):
    start = time.time()
    log = WORK / "logs" / (name + ".log")
    log.parent.mkdir(parents=True, exist_ok=True)
    print(f"START {name}", flush=True)
    import contextlib
    import traceback
    rc = 0
    with log.open("w") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
        try:
            function()
        except Exception:
            traceback.print_exc()
            rc = 1
    return finish({"name": name, "exit": rc, "seconds": round(time.time() - start, 1),
                   "log": str(log.relative_to(ROOT))})


def tool(name):
    p = shutil.which(name, path=os.environ.get("PATH", "") + ":/usr/local/sbin:/usr/sbin:/sbin:/usr/local/bin:/usr/bin:/bin")
    require(p, f"Required tool missing: {name}")
    return p


def checked(args):
    r = subprocess.run([str(a) for a in args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(r.returncode == 0, f"Command failed ({r.returncode}): {' '.join(map(str, args))}\n"
            + r.stdout.decode(errors="replace")[-3000:] + r.stderr.decode(errors="replace")[-3000:])
    return r.stdout


def extract(src, dest, offset, size):
    with Path(src).open("rb") as f, Path(dest).open("wb") as out:
        f.seek(offset)
        remaining = size
        while remaining:
            chunk = f.read(min(1024 * 1024, remaining))
            require(chunk, f"Truncated file: {src}")
            out.write(chunk)
            remaining -= len(chunk)


def local_font_files():
    """Files that must be present on the Boot partition's fonts directory."""
    result = {f"fonts/{p.name}": p for p in sorted((ROOT / "assets" / "fonts").glob("*.BFN"))}
    for p in sorted((ROOT / "fonts" / "LICENSES").glob("*-LICENSE.txt")):
        result[f"fonts/LICENSES/{p.name}"] = p
    result["fonts/LICENSES/MANIFEST.md"] = ROOT / "fonts" / "MANIFEST.md"
    return result


def expected_files(recovery=False):
    files = {
        "start4.elf", "fixup4.dat", "bcm2711-rpi-4-b.dtb", "LICENCE.broadcom",
        "config.txt", "flowwifi.bin", "kernel8.img", "kernel8-uncached.img",
        "BOREALIS.ID", "RECOVERY.TXT", "firmware/brcm/brcmfmac43455-sdio.bin",
        "firmware/brcm/brcmfmac43455-sdio.txt", "firmware/brcm/brcmfmac43455-sdio.clm_blob",
        "firmware/brcm/LICENCE.broadcom_bcm43xx", "firmware/brcm/CY43455.BIN",
        "firmware/brcm/CY43455.TXT", "firmware/brcm/CY43455.CLM",
    }
    if not recovery:
        files.add("autoboot.txt")
        font_files = local_font_files()
        require("fonts/CATALOG.BFN" in font_files, "Compiled font catalog is missing")
        files.update(font_files)
    return files


def scan_kernel(data, label):
    for marker in FORBIDDEN:
        require(marker not in data, f"{label} contains test-only marker {marker.decode()}")
    source = (ROOT / "kernel/borealis_ota_manifest.flow").read_text()
    expected = re.search(r'Define ota current label returning text\s+Return "([^"]+)"', source)
    require(expected and expected.group(1).encode() in data, f"{label} does not contain the expected release version")


def verify_source(sources):
    release = (ROOT / "kernel/borealis_test_disk_off.flow").read_text()
    test = (ROOT / "kernel/borealis_test_disk_on.flow").read_text()
    for name, path in sources.items():
        s = Path(path).read_text()
        require(s.count(release) == 1, f"{name}: release storage stub missing")
        require(test not in s, f"{name}: test disk module is linked")
        bridge = "Define btls test bridge allowed returning whole number\n    Return 0\nEnd definition"
        require(s.count(bridge) == 1, f"{name}: test-only browser bridge must remain disabled")
        noncomment = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
        require("60751872" not in noncomment and "1111905364" not in noncomment,
                f"{name}: test disk address or magic found")
        for marker in FORBIDDEN:
            require(marker.decode() not in s, f"{name}: test-only source marker {marker.decode()}")
        csw_off = ROOT / "kernel/borealis_usb_csw_hook_off.flow"
        csw_test = ROOT / "tests/borealis_usb_csw_hook.flow"
        if csw_off.is_file():
            require(s.count(csw_off.read_text()) == 1, f"{name}: disabled USB CSW release stub missing")
        if csw_test.is_file():
            require(csw_test.read_text() not in s and "Set hk page to" not in s,
                    f"{name}: USB CSW test hook is linked")
        tick = re.findall(r"^Define pi usb test model tick with xst as whole number\n.*?^End definition$",
                          s, re.M | re.S)
        require(tick == ["Define pi usb test model tick with xst as whole number\n    Return\nEnd definition"],
                f"{name}: USB controller model tick is not the disabled release stub")
        enabled = (ROOT / "kernel/expand_mode_enabled.flow").read_text()
        disabled = (ROOT / "kernel/expand_mode_disabled.flow").read_text()
        require(enabled in s and disabled not in s, f"{name}: first-boot expansion is not enabled")
        mmu = (ROOT / "kernel/mmu_mode_cached.flow").read_text()
        if name == "uncached":
            mmu = mmu.replace("Return 1", "Return 0", 1)
        require(mmu in s, f"{name}: unexpected MMU configuration")


def verify_artifacts(directory):
    directory = Path(directory)
    kernel = directory / "kernel8.img"
    uncached = directory / "kernel8-uncached.img"
    disk = directory / "flowos-pi4.img"
    require(disk.stat().st_size == image.TOTAL_SECTORS * 512, "Unexpected disk image size")
    with disk.open("rb") as f:
        mbr = f.read(512)
        require(mbr[510:] == b"\x55\xaa", "Invalid MBR signature")
        f.seek((image.P2_START + image.BOREALIS_ID_SECTOR_OFFSET) * 512)
        ident = f.read(512)
    image.self_verify_image(disk, ident, kernel, uncached)
    print("PASS four-partition MBR layout and filesystem checks (Boot, System, Recovery, My Files)")

    kernels = {"kernel8.img": kernel.read_bytes(), "kernel8-uncached.img": uncached.read_bytes()}
    require(kernels["kernel8.img"] != kernels["kernel8-uncached.img"], "Cached and uncached kernels are identical")
    for n, data in kernels.items():
        scan_kernel(data, n)

    with tempfile.TemporaryDirectory(prefix="verify-", dir=WORK) as td:
        td = Path(td)
        for label, start, recovery in [("boot", image.P1_START, False), ("recovery", image.P3_START, True)]:
            dest = td / label
            dest.mkdir()
            target = f"{disk}@@{start * 512}"
            listing = checked([tool("mdir"), "-i", target, "-s", "-b", "-/", "::/"]).decode(errors="replace")
            entries = []
            for line in listing.splitlines():
                line = line.strip()
                if not line:
                    continue
                require(line.startswith("::/"), f"Unexpected directory listing: {line}")
                if not line.endswith("/"):
                    entries.append(line[3:])
            require(len(entries) == len(set(entries)) and set(entries) == expected_files(recovery),
                    f"{label}: unexpected or missing files: extra={sorted(set(entries)-expected_files(recovery))}, "
                    f"missing={sorted(expected_files(recovery)-set(entries))}")
            contents = {}
            font_entries = [n for n in entries if n.startswith("fonts/")]
            if font_entries:
                extracted = dest / "font-extracted"
                extracted.mkdir()
                checked([tool("mcopy"), "-s", "-i", target, "::/fonts", str(extracted)])
                for n in font_entries:
                    p = extracted / n
                    require(p.is_file(), f"{label}: could not extract ::/{n}")
                    contents[n] = p.read_bytes()
            for n in entries:
                if n not in contents:
                    contents[n] = checked([tool("mtype"), "-i", target, "::/" + n])
            if not recovery:
                expected_fonts = local_font_files()
                for n, p in expected_fonts.items():
                    require(contents[n] == p.read_bytes(), f"{label}/::/{n} differs from {p.relative_to(ROOT)}")
                print(f"PASS {label} partition fonts, licenses and manifest match all {len(expected_fonts)} local source files")
            for n, data in kernels.items():
                require(contents[n] == data, f"{label}/{n} differs from the built kernel")
            require(contents["BOREALIS.ID"] == ident, f"{label}: identity differs")
            require(contents["flowwifi.bin"] == bytes(112), f"{label}: Wi-Fi configuration is not blank")
            config = contents["config.txt"].decode()
            require([l.strip() for l in config.splitlines() if l.strip().startswith("kernel=")] == ["kernel=kernel8.img"],
                    f"{label}: config.txt does not select kernel8.img")
            for n in ("start4.elf", "fixup4.dat", "bcm2711-rpi-4-b.dtb", "LICENCE.broadcom"):
                require(contents[n] == (ROOT / "firmware/boot" / n).read_bytes(), f"{label}: {n} differs")
            for n in ("brcmfmac43455-sdio.bin", "brcmfmac43455-sdio.txt",
                      "brcmfmac43455-sdio.clm_blob", "LICENCE.broadcom_bcm43xx"):
                require(contents["firmware/brcm/" + n] == (ROOT / "firmware/test-supplicant" / n).read_bytes(),
                        f"{label}: firmware/brcm/{n} differs")
            print(f"PASS {label} partition contains the complete expected files and both matching kernels")

    # Scan the whole disk, including unused sectors, while allowing chunk boundaries.
    with disk.open("rb") as f:
        previous = b""
        overlap = max(map(len, FORBIDDEN)) - 1
        while True:
            chunk = f.read(4 * 1024 * 1024)
            if not chunk:
                break
            data = previous + chunk
            for marker in FORBIDDEN:
                require(marker not in data, f"Disk image contains test-only marker {marker.decode()}")
            previous = data[-overlap:]

    with disk.open("rb") as f:
        f.seek(image.P2_START * 512)
        p2 = f.read(image.P2_LEN * 512)
        off = image.BOREALIS_ID_SECTOR_OFFSET * 512
        require(not any(p2[512:off]) and not any(p2[off + 512:]), "System partition contains unexpected data")
        del p2
        f.seek(image.P4_START * 512)
        p4 = f.read(image.P4_INIT_LEN * 512)
    sys.path.insert(0, str(ROOT / "tests"))
    from verify_borealis_storage import read_exfat_tree
    tree = read_exfat_tree(p4)
    for name, data in tree.items():
        require(name.rstrip("/") in image.STARTER_FOLDERS and not data,
                f"My Files contains unexpected content: {name}")
    print("PASS no test disk, simulated networks, test hooks, or personal data")


def boot(name, kernel, env):
    qemu = env["QEMU_PI4"]
    p = subprocess.Popen([qemu, "-M", "raspi4b", "-kernel", str(kernel), "-display", "none",
                          "-serial", "stdio", "-monitor", "none"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            deadline = time.time() + 90
            while time.time() < deadline:
                for key, _ in sel.select(0.5):
                    data = os.read(key.fileobj.fileno(), 65536)
                    if not data:
                        break
                    log += data
                if b"INPUT_LOOP_READY" in log:
                    break
                if p.poll() is not None:
                    log += p.stdout.read()
                    break
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    print(log.decode(errors="replace"))
    for marker in (b"BOOT_START", b"DESKTOP_RENDERED_OK", b"READY_INTERACTIVE", b"INPUT_LOOP_READY"):
        require(marker in log, f"{name}: missing boot marker {marker.decode()}")
        print(f"PASS {name} {marker.decode()}")
    require(b"BFILES_TEST_DISK" not in log, f"{name}: test disk appeared during release boot")


def print_summary(results):
    lines = ["", f"{'Suite':<28} {'Result':<8} {'Passed':>7} {'Failed':>7} {'Seconds':>8}",
             "-" * 62]
    for r in results:
        lines.append(f"{r['name']:<28} {r['status']:<8} {r['passed']:>7} {r['failed']:>7} {r['seconds']:>8}")
    bad = [r for r in results if r["status"] != "PASS"]
    lines.append("-" * 62)
    lines.append(f"Total: {sum(r['passed'] for r in results)} passed, {sum(r['failed'] for r in results)} failed; "
                 f"{len(bad)} unsuccessful suite(s)")
    text = "\n".join(lines)
    print(text, flush=True)
    (WORK / "summary.txt").write_text(text + "\n")
    return bad


def main():
    lock = acquire_lock()
    results = []
    initial = state()
    manifest = {"schema": 1, "status": "running", "commit": initial["commit"],
                "tree": initial["tree"], "started": time.time(), "clean": clean(initial)}
    atomic_json(MANIFEST, manifest)
    try:
        require(clean(initial), "Release verification requires a clean committed worktree: " + describe(initial))
        shutil.rmtree(WORK / "logs", ignore_errors=True)
        shutil.rmtree(WORK / "artifacts", ignore_errors=True)
        (WORK / "artifacts").mkdir(parents=True)
        env = environment()
        env["KERNEL_IMG"] = str(ROOT / "build/pi4/kernel8-testdisk.img")
        env["BOREALIS_SHOTS"] = str(WORK / "files-screenshots")
        env["BOREALIS_LEGACY_OUT"] = str(WORK / "legacy-usb-screenshots")
        planned = suites()
        manifest["usb_lock_present"] = bool(usb_lock_suites())

        test_env = dict(env, BOREALIS_TEST_DISK_MOD="kernel/borealis_test_disk_on.flow")
        test_kernel = ROOT / "build/pi4/kernel8-testdisk.img"
        for n in ARTIFACTS:
            (ROOT / "build" / n).unlink(missing_ok=True)
        test_kernel.unlink(missing_ok=True)
        r = finish(run_command("build_test_kernel", ["bash", "scripts/build-pi4-image.sh"], test_env),
                   marker="BUILD COMPLETE:", count_output=False)
        results.append(r)
        if r["status"] == "PASS":
            shutil.copy2(ROOT / "build/kernel8.img", test_kernel)
            shutil.copy2(ROOT / "build/kernel8.img", WORK / "test-kernel8.img")
            env["KERNEL_IMG"] = str(WORK / "test-kernel8.img")

        for n in ARTIFACTS:
            (ROOT / "build" / n).unlink(missing_ok=True)
        r = finish(run_command("build_release", ["bash", "scripts/build-pi4-image.sh"], env),
                   marker="BUILD COMPLETE:", count_output=False)
        results.append(r)
        built = r["status"] == "PASS"

        expected_names = [s[0] for s in planned]
        if built:
            saved = WORK / "artifacts"
            for n in ARTIFACTS:
                shutil.copy2(ROOT / "build" / n, saved / n)
            shutil.copy2(ROOT / "build/pi4/kernel_pi4_all.flow", saved / "cached.flow")
            shutil.copy2(ROOT / "build/pi4/kernel_pi4_uncached_all.flow", saved / "uncached.flow")
            env["BOREALIS_LEGACY_SOURCE"] = str(saved / "cached.flow")
            hashes = {n: sha(saved / n) for n in (*ARTIFACTS, "cached.flow", "uncached.flow")}
            manifest["artifacts"] = hashes

            def verify_release():
                verify_source({"cached": saved / "cached.flow", "uncached": saved / "uncached.flow"})
                print("PASS release sources exclude test modules and use release settings")
                verify_artifacts(saved)

            results.append(internal("release_contents", verify_release))

            # Do not allow a stale seed to satisfy the file-operation crash test.
            (ROOT / "build/pi4/storage-work/crash_seed.img").unlink(missing_ok=True)

            def run_suite(s):
                name, cmd, minimum, marker = s
                if name == "files_e2e" and results[0]["status"] != "PASS":
                    return finish(run_command(name, ["bash", "-c", "echo 'FAIL test-disk kernel build failed'; exit 1"], env))
                return finish(run_command(name, cmd, env), minimum, marker)

            pending = list(planned)
            completed = {}
            running = {}
            # Partition expansion has a strict five-second deadline. Run it without
            # competing suites so host load does not cause a false timeout.
            # USB lock/save also exercises transfer timeouts; run it separately.
            for isolated in ("partitions", "usb_lock"):
                suite = next(s for s in pending if s[0] == isolated)
                pending.remove(suite)
                completed[isolated] = run_suite(suite)
            jobs = max(1, int(os.environ.get("BOREALIS_RELEASE_JOBS", "3")))
            # Start long storage-related suites first.
            priority = {"partitions": 0, "storage": 1, "files_e2e": 2}
            pending.sort(key=lambda s: priority.get(s[0], 3))
            with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
                while pending or running:
                    for s in list(pending):
                        if len(running) >= jobs:
                            break
                        if s[0] == "file_operations":
                            if "storage" not in completed:
                                continue
                            if completed["storage"]["status"] != "PASS":
                                pending.remove(s)
                                failed = finish(run_command(s[0], ["bash", "-c",
                                                "echo 'FAIL storage suite failed; file operations cannot use its seed'; exit 1"], env))
                                completed[s[0]] = failed
                                continue
                        pending.remove(s)
                        running[pool.submit(run_suite, s)] = s[0]
                    if running:
                        done, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
                        for future in done:
                            name = running.pop(future)
                            completed[name] = future.result()
            results.extend(completed[n] for n in expected_names)

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(internal, "boot_kernel8", lambda: boot("kernel8.img", saved / "kernel8.img", env))
                results.append(a.result())
                results.append(pool.submit(internal, "boot_kernel8_uncached",
                                           lambda: boot("kernel8-uncached.img", saved / "kernel8-uncached.img", env)).result())

            def unchanged():
                for n in ARTIFACTS:
                    require(sha(ROOT / "build" / n) == hashes[n], f"build/{n} changed during verification")
                for n, h in hashes.items():
                    require(sha(saved / n) == h, f"Saved artifact {n} changed during verification")
                final = state()
                require(clean(final) and final["commit"] == initial["commit"] and final["tree"] == initial["tree"],
                        "Worktree or commit changed during verification: " + describe(final))
                print("PASS commit, clean worktree, and build artifacts remained unchanged")

            results.append(internal("final_consistency", unchanged))
        else:
            for name in [*expected_names, "boot_kernel8", "boot_kernel8_uncached"]:
                results.append({"name": name, "status": "NOT RUN", "passed": 0, "failed": 1,
                                "seconds": 0, "errors": ["release build failed"]})

        bad = print_summary(results)
        manifest["results"] = results
        manifest["expected"] = [r["name"] for r in results]
        manifest["status"] = "failed" if bad else "passed"
        manifest["finished"] = time.time()
        atomic_json(MANIFEST, manifest)
        if bad:
            for r in bad:
                print(f"\n===== {r['name']} FAILED =====", file=sys.stderr)
                if r.get("log"):
                    print("\n".join((ROOT / r["log"]).read_text(errors="replace").splitlines()[-40:]), file=sys.stderr)
            print("\nRELEASE VERIFICATION FAILED - packaging is blocked.", file=sys.stderr, flush=True)
            return 1
        print(f"\nRELEASE VERIFICATION PASSED for {initial['commit']}", flush=True)
        return 0
    except BaseException as e:
        manifest["status"] = "failed"
        manifest["error"] = str(e)
        manifest["results"] = results
        atomic_json(MANIFEST, manifest)
        print_summary(results)
        print(f"\nRELEASE VERIFICATION FAILED - packaging is blocked: {e}", file=sys.stderr, flush=True)
        return 1
    finally:
        lock.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("terminated")))
    try:
        sys.exit(main())
    except Exception as e:
        print(f"RELEASE VERIFICATION FAILED: {e}", file=sys.stderr)
        sys.exit(1)
