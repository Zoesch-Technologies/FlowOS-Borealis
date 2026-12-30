#!/usr/bin/env python3
from __future__ import annotations
import hashlib, json, os, selectors, socket, struct, subprocess, time
from pathlib import Path

QEMU = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
KERNEL = Path("build/pi4/fops-test.img").resolve()
WORK = Path("build/pi4/fops-work").resolve()
CTL_ADDR = 0x039F0000
DISK_ADDR = 0x04000000

from verify_borealis_storage import make_exfat_part, read_exfat_tree, run_cmd


def run_fops(mode: int, disk_in: Path, disk_out: Path, fault_limit: int = 0) -> str:
    disk_bytes = disk_in.stat().st_size
    ctl_path = WORK / "ctl.bin"
    ctl_path.write_bytes(struct.pack("<QQQQ", mode, fault_limit, DISK_ADDR, disk_bytes // 512))
    qmp_sock = WORK / f"qmp_{os.getpid()}.sock"
    if qmp_sock.exists():
        qmp_sock.unlink()
    p = subprocess.Popen([
        QEMU, "-M", "raspi4b", "-kernel", str(KERNEL),
        "-device", f"loader,file={ctl_path},addr=0x{CTL_ADDR:x},force-raw=on",
        "-device", f"loader,file={disk_in},addr=0x{DISK_ADDR:x},force-raw=on",
        "-display", "none", "-serial", "stdio",
        "-qmp", f"unix:{qmp_sock},server,nowait",
    ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                if p.poll() is not None:
                    log += p.stdout.read()
                    break
                for key, _ in sel.select(0.2):
                    chunk = os.read(key.fileobj.fileno(), 4096)
                    if chunk:
                        log += chunk
                if b"FOPS_VECTOR_DONE" in log:
                    break
        assert b"FOPS_VECTOR_DONE" in log, f"Timeout: {log.decode(errors='replace')}"
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(str(qmp_sock))
        f = s.makefile("rwb", buffering=0)
        f.readline()
        f.write(b'{"execute":"qmp_capabilities"}\n')
        f.readline()
        f.write(json.dumps({"execute": "pmemsave", "arguments": {"val": DISK_ADDR, "size": disk_bytes, "filename": str(disk_out)}}).encode() + b"\n")
        resp = f.readline().decode()
        assert '"return": {}' in resp, resp
        f.write(b'{"execute":"quit"}\n')
        s.close()
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if qmp_sock.exists():
            qmp_sock.unlink()
    return log.decode(errors="replace")


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    disk_in = WORK / "fops_in.img"
    disk_out = WORK / "fops_out.img"
    make_exfat_part(disk_in, 4, "My Files")

    log0 = run_fops(0, disk_in, disk_out)
    print(log0.strip())
    assert "FAIL " not in log0
    assert log0.count("PASS ") == 11

    r = run_cmd(["fsck.exfat", "-n", str(disk_out)], check=False)
    assert r.returncode == 0, f"fsck.exfat failed: {r.stdout} {r.stderr}"
    tree = read_exfat_tree(disk_out.read_bytes())
    exp = bytes(33 + (i % 90) for i in range(20480))
    exp_sha = hashlib.sha256(exp).hexdigest()
    for fname in ("Report.txt", "Report (copy).txt", "Report (copy) (2).txt"):
        assert fname in tree, f"Missing {fname}: {list(tree.keys())}"
        assert hashlib.sha256(tree[fname]).hexdigest() == exp_sha, f"SHA mismatch on {fname}"
    assert "Cancelled.txt" not in tree
    print("PASS HOST_FSCK_EXFAT + SHA256_EXACT on all 3 copies (20480B each)")

    # Power-cut crash test during cooperative Copy at EVERY write step!
    seed = Path("build/pi4/storage-work/crash_seed.img").resolve()
    if seed.exists():
        full_out = WORK / "copy_full.img"
        logf = run_fops(1, seed, full_out, 0)
        total_w = int([t for t in logf.split() if t.startswith("writes=")][0].split("=")[1])
        rf = run_cmd(["fsck.exfat", "-n", str(full_out)], check=False)
        assert rf.returncode == 0, f"Copy full fsck failed: {rf.stdout}"
        seed_tree = read_exfat_tree(seed.read_bytes())
        sent_sha = hashlib.sha256(seed_tree["Sentinel Keep Me.txt"]).hexdigest()
        tgt_sha = hashlib.sha256(seed_tree["TargetFile.txt"]).hexdigest()
        for cut in range(1, total_w):
            co = WORK / f"copy_cut_{cut}.img"
            run_fops(1, seed, co, cut)
            ct = read_exfat_tree(co.read_bytes())
            assert hashlib.sha256(ct["Sentinel Keep Me.txt"]).hexdigest() == sent_sha
            assert hashlib.sha256(ct["TargetFile.txt"]).hexdigest() == tgt_sha
        print(f"PASS CRASH_COPY: clean full ({total_w} writes) + all {total_w - 1} power-cut points verified (0 data loss)")

    else:
        raise AssertionError("Missing storage crash seed; run tests/verify_borealis_storage.sh first")

if __name__ == "__main__":
    main()
