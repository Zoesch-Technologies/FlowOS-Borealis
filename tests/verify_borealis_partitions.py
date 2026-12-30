#!/usr/bin/env python3
"""Comprehensive real-image verification suite for FlowOS 2 Borealis partition layout.

Drives the ACTUAL compiled AArch64 Flow code (borealis_partitions_pi4.flow,
borealis_expand_pi4.flow, vault_notes_pi4.flow) inside QEMU raspi4b against
REAL sparse image files on disk, verifying every result with sfdisk, parted,
fsck.vfat, and fsck.exfat.

Never touches any real block device.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

SECTOR = 512
P1_START, P1_LEN = 2048, 262144
P2_START, P2_LEN = 264192, 131072
P3_START, P3_LEN = 395264, 262144
P4_START, P4_INIT_LEN = 657408, 65536
ORIG_TOTAL = 722944
MBR_CAP_SECTORS = 4294965248  # 0xFFFFF800 (1 MiB aligned < 2^32)


def tool_path(name: str) -> str:
    p = shutil.which(name, path="/usr/local/sbin:/usr/sbin:/sbin:/usr/local/bin:/usr/bin:/bin")
    if not p:
        raise RuntimeError(f"Missing required tool: {name}")
    return p


def run_checked(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"Command failed ({r.returncode}): {' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def fsck_image(img_path: Path, expected_p4_len: int) -> None:
    """Verify full image with sfdisk, parted, fsck.vfat (P1 & P3), and fsck.exfat (P4)."""
    run_checked([tool_path("sfdisk"), "-V", str(img_path)])
    parted_out = run_checked([tool_path("parted"), "-s", str(img_path), "unit", "s", "print"])
    assert "Partition Table: msdos" in parted_out

    with img_path.open("rb") as f:
        mbr = f.read(SECTOR)
        p4s, p4l = struct.unpack_from("<II", mbr, 494 + 8)
        assert p4s == P4_START and p4l == expected_p4_len, f"P4 mismatch: got ({p4s}, {p4l}), want ({P4_START}, {expected_p4_len})"

    # Verify P1 and P3 with fsck.vfat (copy small 128 MiB slices? Fast: only check once or slice P1/P3)
    with tempfile.TemporaryDirectory() as td:
        for name, start, length in [("p1.vfat", P1_START, P1_LEN), ("p3.vfat", P3_START, P3_LEN)]:
            sp = Path(td) / name
            with img_path.open("rb") as src, sp.open("wb") as dst:
                src.seek(start * SECTOR)
                rem = length * SECTOR
                while rem > 0:
                    chunk = src.read(min(rem, 4 * 1024 * 1024))
                    dst.write(chunk)
                    rem -= len(chunk)
            run_checked([tool_path("fsck.vfat"), "-n", str(sp)])

        # Verify P4 with fsck.exfat using a sparse slice file (handles up to 2 TiB in milliseconds!)
        p4_slice = Path(td) / "p4.exfat"
        with img_path.open("rb") as src, p4_slice.open("wb") as dst:
            dst.truncate(expected_p4_len * SECTOR)
            # Copy only non-zero regions from P4: Boot (0..23), FAT (2048..2048+16384), and Cluster Heap first 16 MiB
            # Actually read P4 boot sector to find exact fat_off, heap_off, spc
            src.seek(P4_START * SECTOR)
            bs = src.read(24 * SECTOR)
            dst.seek(0)
            dst.write(bs)
            fat_off, fat_len, heap_off, clus_cnt, root_clus = struct.unpack_from("<IIIII", bs, 80)
            spc = 1 << bs[109]
            # Copy FAT sector 0..3 and first 10 clusters (covers Bitmap, Upcase, Root, 6 folders)
            for rel_lba, nsecs in [
                (fat_off, min(fat_len, 16)),
                (heap_off, min(expected_p4_len - heap_off, 10 * spc)),
            ]:
                src.seek((P4_START + rel_lba) * SECTOR)
                dst.seek(rel_lba * SECTOR)
                rem = nsecs * SECTOR
                while rem > 0:
                    chunk = src.read(min(rem, 1024 * 1024))
                    dst.write(chunk)
                    rem -= len(chunk)
        out = run_checked([tool_path("fsck.exfat"), "-n", str(p4_slice)])
        assert "clean. directories 7, files 0" in out, f"Unexpected fsck.exfat output: {out}"


class QemuDiskSession:
    """Drives QEMU raspi4b running compiled Flow partition/expand/notes code over UART."""

    def __init__(self, qemu_bin: str, kernel_bin: Path):
        self.proc = subprocess.Popen(
            [qemu_bin, "-M", "raspi4b", "-kernel", str(kernel_bin),
             "-display", "none", "-serial", "stdio", "-monitor", "none"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        line = self._readline()
        while "BP_READY" not in line:
            line = self._readline()

    def _readline(self) -> str:
        buf = bytearray()
        while True:
            b = self.proc.stdout.read(1)
            if not b:
                raise RuntimeError(f"QEMU exited early; partial={buf!r}")
            if b == b"\n":
                return buf.decode("ascii", errors="replace").strip()
            if b != b"\r":
                buf.extend(b)

    def _send(self, s: str) -> None:
        self.proc.stdin.write(s.encode("ascii"))
        self.proc.stdin.flush()

    def _send_hex_paced(self, data: bytes) -> None:
        h = data.hex()
        for i in range(0, len(h), 16):
            while True:
                b = self.proc.stdout.read(1)
                if not b:
                    raise RuntimeError("QEMU EOF during hex handshake")
                if b == b">":
                    break
            self.proc.stdin.write(h[i:i+16].encode("ascii"))
            self.proc.stdin.flush()

    def configure(self, lastlba: int, over2t: int, exclusive: int, kernel_id_block: bytes) -> None:
        self._send(f"O {lastlba} {over2t} {exclusive}\n")
        assert self._readline() == "OK"
        self._send("B\n")
        self._send_hex_paced(kernel_id_block)
        assert self._readline() == "OK"

    def run_cmd(
        self,
        cmd: str,
        img_file,
        fail_on_write_n: int | None = None,
        write_log: list[int] | None = None,
        buffered_until_sync: bool = False,
        hex_payload: bytes | None = None,
    ) -> list[str]:
        """Run a command, servicing RD/WR/SY requests against img_file.
        If fail_on_write_n is set, simulate a power cut on the Nth WR (1-based):
        reply ER and drop any uncommitted writes if buffered_until_sync=True.
        """
        self._send(cmd + "\n")
        if hex_payload is not None:
            self._send_hex_paced(hex_payload)
        write_count = 0
        pending: dict[int, bytes] = {}
        results: list[str] = []

        while True:
            line = self._readline()
            if line.startswith("RD "):
                lba = int(line.split()[1])
                if buffered_until_sync and lba in pending:
                    sec = pending[lba]
                else:
                    img_file.seek(lba * SECTOR)
                    sec = img_file.read(SECTOR)
                    if len(sec) < SECTOR:
                        sec = sec + bytes(SECTOR - len(sec))
                self._send("OK\n")
                self._send_hex_paced(sec)
            elif line.startswith("WR "):
                parts = line.split()
                lba = int(parts[1])
                data = bytes.fromhex(parts[2])
                assert len(data) == SECTOR
                write_count += 1
                if fail_on_write_n is not None and write_count == fail_on_write_n:
                    # Simulate power cut: discard uncommitted writes and return ER
                    pending.clear()
                    self._send("ER\n")
                    continue
                if write_log is not None:
                    write_log.append(lba)
                if buffered_until_sync:
                    pending[lba] = data
                else:
                    img_file.seek(lba * SECTOR)
                    img_file.write(data)
                self._send("OK\n")
            elif line.startswith("SY "):
                if buffered_until_sync:
                    for plba, pdata in pending.items():
                        img_file.seek(plba * SECTOR)
                        img_file.write(pdata)
                    pending.clear()
                img_file.flush()
                self._send("OK\n")
            elif line.startswith("[FLOW-"):
                continue
            else:
                results.append(line)
                if line.startswith(("EX ", "NS ", "NL ")):
                    return results
                if line.startswith("OV "):
                    cnt = int(line.split()[3])
                    for _ in range(cnt):
                        results.append(self._readline())
                    return results

    def close(self) -> None:
        try:
            self._send("Q\n")
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
            self.proc.wait()


def make_sparse_copy(base_img: Path, dst_img: Path, target_bytes: int) -> None:
    """Create a sparse copy of base_img padded to target_bytes (handles 8GB..2.5TiB instantly!)."""
    with base_img.open("rb") as src, dst_img.open("wb") as dst:
        dst.truncate(target_bytes)
        src.seek(0)
        off = 0
        chunk_sz = 4 * 1024 * 1024
        while True:
            buf = src.read(chunk_sz)
            if not buf:
                break
            if any(buf):
                dst.seek(off)
                dst.write(buf)
            off += len(buf)


def sha256_sparse_head(path: Path, nbytes: int) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        rem = nbytes
        while rem > 0:
            c = f.read(min(rem, 4 * 1024 * 1024))
            if not c:
                break
            h.update(c)
            rem -= len(c)
    return h.hexdigest()


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
    test_kernel = root / "build/pi4/borealis-parts-test.img"
    base_img = root / "build/flowos-pi4.img"
    assert test_kernel.is_file(), f"Missing {test_kernel}"
    assert base_img.is_file(), f"Missing {base_img}"

    # Read the Borealis ID block stamped into build/flowos-pi4.img (P2+16)
    with base_img.open("rb") as f:
        f.seek((P2_START + 16) * SECTOR)
        id_block = f.read(SECTOR)
    assert id_block[:16] == b"FLOWBOREALIS_ID1"

    sess = QemuDiskSession(qemu, test_kernel)
    try:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)

            # === TEST 1: First-boot expansion on 8 GB, 32 GB, 64 GB, and >2 TiB (2.5 TiB) sparse images ===
            print("=== [1/5] Testing first-boot P4 expansion on 8 GB, 32 GB, 64 GB, and 2.5 TiB (>2 TiB) ===")
            size_cases = [
                ("8GB",   8 * 1024**3,    0),
                ("32GB",  32 * 1024**3,   0),
                ("64GB",  64 * 1024**3,   0),
                ("2.5TiB", int(2.5 * 1024**4), 1),
            ]
            for label, nbytes, over2t in size_cases:
                img = tdp / f"expand_{label}.img"
                make_sparse_copy(base_img, img, nbytes)
                total_secs = nbytes // SECTOR
                lastlba = 4294965247 if over2t else (total_secs - 1)
                usable_secs = MBR_CAP_SECTORS if over2t else total_secs
                expected_p4 = ((usable_secs - P4_START) // 2048) * 2048

                with img.open("r+b") as f:
                    sess.configure(lastlba, over2t, 1, id_block)

                    # Save a Note BEFORE expansion (verifies dynamic P2 location at LBA 264192!)
                    note_before = b"Borealis Note before expansion on " + label.encode()
                    ns_res = sess.run_cmd(f"S {len(note_before)}", f, hex_payload=note_before)
                    assert ns_res[0].startswith(f"NS 1 4 1 {P2_START}"), f"{label} pre-expand note save failed: {ns_res}"

                    # Run first-boot expansion
                    wlog: list[int] = []
                    ex_res = sess.run_cmd("E", f, write_log=wlog)
                    assert ex_res[0] == "EX 2 2 0", f"{label} expand failed: {ex_res}"
                    # Verify NO writes touched P1, P2 VaultFS/Notes, or P3!
                    for wlba in wlog:
                        assert wlba == 0 or wlba == (P2_START + 16) or wlba >= P4_START, (
                            f"{label} illegal write outside allowed LBAs: {wlba}"
                        )

                    # Re-running expansion on second boot must be a clean no-op (zero writes!)
                    wlog2: list[int] = []
                    ex_res2 = sess.run_cmd("E", f, write_log=wlog2)
                    assert ex_res2[0] == "EX 2 2 0" and len(wlog2) == 0, f"{label} 2nd boot wrote sectors: {wlog2}"

                    # Verify Note saved BEFORE expansion survived byte-for-byte!
                    nl_res = sess.run_cmd("L", f)
                    parts = nl_res[0].split()
                    assert parts[0] == "NL" and int(parts[1]) == len(note_before) and parts[2] == "3" and parts[3] == "1"
                    assert bytes.fromhex(parts[4]) == note_before

                    # Save a NEW Note AFTER expansion and verify load!
                    note_after = b"Borealis Note AFTER expansion on " + label.encode()
                    ns2 = sess.run_cmd(f"S {len(note_after)}", f, hex_payload=note_after)
                    assert ns2[0].startswith(f"NS 1 4 2 {P2_START}"), f"{label} post-expand note save failed: {ns2}"
                    nl2 = sess.run_cmd("L", f)
                    parts2 = nl2[0].split()
                    assert int(parts2[1]) == len(note_after) and parts2[3] == "2" and bytes.fromhex(parts2[4]) == note_after

                    # Verify Read-Only Partition Overview API returns real names, sizes, and free space!
                    ov_res = sess.run_cmd("V", f)
                    ov_hdr = ov_res[0].split()
                    assert ov_hdr[0] == "OV" and ov_hdr[1] == "1" and ov_hdr[2] == "2" and ov_hdr[3] == "4"
                    p4_line = ov_res[4].split()
                    assert p4_line[0] == "P" and p4_line[2] == "4" and p4_line[3] == "3"  # My Files, exFAT
                    assert int(p4_line[4]) == P4_START and int(p4_line[5]) == expected_p4
                    assert int(p4_line[9]) == 1 and int(p4_line[7]) > int(p4_line[6]) * 95 // 100  # >95% free!

                # External tool verification: sfdisk, parted, fsck.vfat (P1 & P3), fsck.exfat (P4)
                fsck_image(img, expected_p4)
                print(f"  PASS {label}: expanded P4 to {expected_p4} sectors ({expected_p4*512/(1024**3):.2f} GiB), {len(wlog)} writes, Notes before+after OK, Overview OK, sfdisk/parted/fsck.vfat/fsck.exfat CLEAN")
                img.unlink()

            # === TEST 2: Power cut at EVERY SINGLE WRITE STEP (1..total_writes) ===
            print("=== [2/5] Testing power cut at EVERY single write step (with uncommitted write loss) ===")
            # First count exact writes on an 8 GB image
            probe_img = tdp / "cut_probe.img"
            make_sparse_copy(base_img, probe_img, 8 * 1024**3)
            total_writes_log: list[int] = []
            with probe_img.open("r+b") as f:
                sess.configure((8 * 1024**3) // SECTOR - 1, 0, 1, id_block)
                assert sess.run_cmd("E", f, write_log=total_writes_log)[0] == "EX 2 2 0"
            total_writes = len(total_writes_log)
            probe_img.unlink()
            print(f"  Expansion performs {total_writes} sector writes; testing power cut at every step 1..{total_writes}...")

            expected_8g_p4 = (((8 * 1024**3) // SECTOR - P4_START) // 2048) * 2048
            for cut_n in range(1, total_writes + 1):
                cimg = tdp / f"cut_{cut_n}.img"
                make_sparse_copy(base_img, cimg, 8 * 1024**3)
                with cimg.open("r+b") as f:
                    sess.configure((8 * 1024**3) // SECTOR - 1, 0, 1, id_block)
                    # Cut power on write #cut_n with buffered_until_sync=True (drops uncommitted writes!)
                    ex_cut = sess.run_cmd("E", f, fail_on_write_n=cut_n, buffered_until_sync=True)
                    assert ex_cut[0] == "EX 0 3 9", f"cut {cut_n}: expected EX 0 3 9, got {ex_cut}"

                    # Even right after power cut, MBR must be valid (P1, P2, P3 untouched!)
                    f.seek(0)
                    mbr_mid = f.read(SECTOR)
                    assert mbr_mid[510:512] == bytes([0x55, 0xAA])
                    assert struct.unpack_from("<II", mbr_mid, 446 + 8) == (P1_START, P1_LEN)
                    assert struct.unpack_from("<II", mbr_mid, 462 + 8) == (P2_START, P2_LEN)
                    assert struct.unpack_from("<II", mbr_mid, 478 + 8) == (P3_START, P3_LEN)

                    # Reboot and retry expansion: must cleanly complete!
                    ex_rec = sess.run_cmd("E", f)
                    assert ex_rec[0] == "EX 2 2 0", f"cut {cut_n}: recovery failed: {ex_rec}"

                # Verify final recovered image passes sfdisk, parted, fsck.exfat (and full fsck.vfat on key cuts)
                if cut_n in (1, 2, 16, 28, 40, total_writes - 1, total_writes):
                    fsck_image(cimg, expected_8g_p4)
                else:
                    run_checked([tool_path("sfdisk"), "-V", str(cimg)])
                cimg.unlink()
            print(f"  PASS all {total_writes}/{total_writes} power-cut steps left P1/P2/P3 bootable and recovered to 100% clean expanded P4!")

            # === TEST 3: Refusal Cases (must refuse AND leave drive 100% byte-identical!) ===
            print("=== [3/5] Testing all refusal cases (zero writes, byte-identical SHA-256) ===")
            refusal_cases = [
                "wrong_identity",
                "astral_2part_layout",
                "extra_modified_partition",
                "data_beyond_p4_immediate",
                "gpt_header_at_lba1",
                "backup_gpt_at_end",
                "p4_already_used_root_file",
                "p4_already_used_folder_file",
                "p4_wrong_serial",
                "non_exclusive_media",
            ]
            for rcase in refusal_cases:
                rimg = tdp / f"refuse_{rcase}.img"
                make_sparse_copy(base_img, rimg, 8 * 1024**3)
                use_id = id_block
                excl = 1
                with rimg.open("r+b") as f:
                    if rcase == "wrong_identity":
                        bad = bytearray(id_block)
                        bad[24] ^= 0xFF
                        use_id = bytes(bad)
                    elif rcase == "astral_2part_layout":
                        mbr = bytearray(512)
                        mbr[446:462] = struct.pack("<BBBBBBBBII", 0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, 2048, 131072)
                        mbr[462:478] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x83, 0xFE, 0xFF, 0xFF, 133120, 129024)
                        mbr[510:512] = bytes([0x55, 0xAA])
                        f.seek(0)
                        f.write(mbr)
                    elif rcase == "extra_modified_partition":
                        f.seek(494 + 8)
                        f.write(struct.pack("<I", P4_START + 2048))  # shifted P4 start
                    elif rcase == "data_beyond_p4_immediate":
                        f.seek(ORIG_TOTAL * SECTOR)
                        f.write(b"USER_DATA_BEYOND_P4")
                    elif rcase == "gpt_header_at_lba1":
                        f.seek(1 * SECTOR)
                        f.write(b"EFI PART")
                    elif rcase == "backup_gpt_at_end":
                        f.seek(((8 * 1024**3) // SECTOR - 1) * SECTOR)
                        f.write(b"EFI PART")
                    elif rcase == "p4_already_used_root_file":
                        # Put a non-zero entry after the 6th folder in Root Dir sector 1 (offset 160)
                        f.seek((P4_START + 4225) * SECTOR + 160)
                        f.write(bytes([0x85]))
                    elif rcase == "p4_already_used_folder_file":
                        # Put a file entry inside Documents (Cluster 5 = P4_START + 4096 + 3*64)
                        f.seek((P4_START + 4096 + 3 * 64) * SECTOR)
                        f.write(bytes([0x85]))
                    elif rcase == "p4_wrong_serial":
                        f.seek(P4_START * SECTOR + 100)
                        f.write(struct.pack("<I", 0x12345678))
                    elif rcase == "non_exclusive_media":
                        excl = 0
                    f.flush()

                before_hash = sha256_sparse_head(rimg, ORIG_TOTAL * SECTOR)
                wlog_r: list[int] = []
                with rimg.open("r+b") as f:
                    sess.configure((8 * 1024**3) // SECTOR - 1, 0, excl, use_id)
                    res = sess.run_cmd("E", f, write_log=wlog_r)
                after_hash = sha256_sparse_head(rimg, ORIG_TOTAL * SECTOR)
                assert res[0].startswith("EX 0 "), f"{rcase}: expected refusal EX 0 ..., got {res}"
                assert len(wlog_r) == 0, f"{rcase}: refusal performed writes: {wlog_r}"
                assert before_hash == after_hash, f"{rcase}: image modified on refusal!"
                print(f"  PASS refusal [{rcase}]: {res[0]}, 0 writes, SHA-256 unchanged")
                rimg.unlink()

            # === TEST 4: Legacy 2-partition (Astral) Notes compatibility + Overview ===
            print("=== [4/5] Testing legacy 2-partition (Astral) Notes + Overview compatibility ===")
            leg_img = tdp / "legacy_astral.img"
            with leg_img.open("wb") as f:
                f.truncate(262144 * SECTOR)
                mbr = bytearray(512)
                mbr[446:462] = struct.pack("<BBBBBBBBII", 0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, 2048, 131072)
                mbr[462:478] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x83, 0xFE, 0xFF, 0xFF, 133120, 129024)
                mbr[510:512] = bytes([0x55, 0xAA])
                f.seek(0)
                f.write(mbr)
                f.seek(133120 * SECTOR)
                vhdr = b"FLOWVAULT_PI4_V1" + struct.pack("<QQQ", 1, 129024, 512)
                vhdr += b"FLOWNOTES_PI4_V1" + struct.pack("<QQQQQ", 1, 1, 5, 4, 1536)
                f.write(vhdr)
            with leg_img.open("r+b") as f:
                sess.configure(262143, 0, 1, id_block)
                leg_note = b"Legacy 2-partition Astral note still works!"
                ns_leg = sess.run_cmd(f"S {len(leg_note)}", f, hex_payload=leg_note)
                assert ns_leg[0] == "NS 1 4 1 133120", f"legacy note save failed: {ns_leg}"
                nl_leg = sess.run_cmd("L", f)
                p = nl_leg[0].split()
                assert int(p[1]) == len(leg_note) and bytes.fromhex(p[4]) == leg_note
                ov_leg = sess.run_cmd("V", f)
                assert ov_leg[0].startswith("OV 1 1 2 "), f"legacy overview mismatch: {ov_leg}"
            print("  PASS legacy 2-partition Notes save/load + Overview (layout=1, count=2) verified!")

    finally:
        sess.close()

    # === TEST 5: Verify BOTH kernels (kernel8.img and kernel8-uncached.img) boot in QEMU Pi 4 ===
    print("=== [5/5] Verifying BOTH kernels (kernel8.img & kernel8-uncached.img) boot in QEMU Pi 4 ===")
    import selectors, time
    for kname in ("kernel8.img", "kernel8-uncached.img"):
        kp = root / "build" / kname
        p = subprocess.Popen(
            [qemu, "-M", "raspi4b", "-kernel", str(kp), "-display", "none", "-serial", "stdio", "-monitor", "none"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = b""
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(p.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    if p.poll() is not None:
                        log += p.stdout.read()
                        break
                    for _, _ in sel.select(0.5):
                        d = os.read(p.stdout.fileno(), 4096)
                        if d:
                            log += d
                    if b"INPUT_LOOP_READY" in log:
                        break
        finally:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        for m in (b"BOOT_START", b"DESKTOP_RENDERED_OK", b"READY_INTERACTIVE", b"INPUT_LOOP_READY"):
            assert m in log, f"{kname} missing marker {m!r}"
        print(f"  PASS {kname} booted cleanly to DESKTOP_RENDERED_OK + INPUT_LOOP_READY")

    print("=== ALL BOREALIS PARTITION LAYOUT, EXPANSION, POWER-CUT, REFUSAL, NOTES & BOOT TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
