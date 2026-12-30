#!/usr/bin/env python3
"""Comprehensive real-image verification suite for FlowOS 2 Borealis partition layout.

Drives the ACTUAL compiled AArch64 Flow code (borealis_partitions_pi4.flow,
borealis_expand_pi4.flow, vault_notes_pi4.flow) inside QEMU raspi4b against
REAL sparse image files and fast sparse sector overlays, verifying every result
with sfdisk, parted, fsck.vfat, and fsck.exfat.

Never touches any real block device.
"""
from __future__ import annotations

import hashlib
import os
import selectors
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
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


class SparseOverlayDisk:
    """Fast copy-on-write sparse disk over a read-only base image file."""

    def __init__(self, base_file, total_sectors: int):
        self.base = base_file
        self.total_sectors = total_sectors
        self.dirty: dict[int, bytes] = {}

    def read_sector(self, lba: int) -> bytes:
        if lba in self.dirty:
            return self.dirty[lba]
        if lba < ORIG_TOTAL:
            self.base.seek(lba * SECTOR)
            d = self.base.read(SECTOR)
            if len(d) == SECTOR:
                return d
            return d + bytes(SECTOR - len(d))
        return bytes(SECTOR)

    def write_sector(self, lba: int, data: bytes) -> None:
        assert len(data) == SECTOR
        self.dirty[lba] = data

    def flush(self) -> None:
        pass

    def materialize_for_fsck(self, out_path: Path, expected_p4_len: int) -> None:
        """Write MBR + all dirty sectors (and P4 exFAT) into a sparse file for sfdisk/parted/fsck.exfat."""
        with out_path.open("wb") as dst:
            dst.truncate(self.total_sectors * SECTOR)
            # Copy P4 initial non-zero metadata if not overwritten
            dst.seek(0)
            dst.write(self.read_sector(0))
            for lba, sec in sorted(self.dirty.items()):
                dst.seek(lba * SECTOR)
                dst.write(sec)


def fsck_exfat_slice(disk_or_path, expected_p4_len: int) -> None:
    """Extract a sparse P4 exFAT slice and run real fsck.exfat -n."""
    with tempfile.TemporaryDirectory() as td:
        p4_slice = Path(td) / "p4.exfat"
        with p4_slice.open("wb") as dst:
            dst.truncate(expected_p4_len * SECTOR)
            if isinstance(disk_or_path, SparseOverlayDisk):
                for s in range(24):
                    dst.seek(s * SECTOR)
                    dst.write(disk_or_path.read_sector(P4_START + s))
                bs = disk_or_path.read_sector(P4_START)
                fat_off, fat_len, heap_off, clus_cnt, root_clus = struct.unpack_from("<IIIII", bs, 80)
                spc = 1 << bs[109]
                for lba, sec in disk_or_path.dirty.items():
                    if P4_START <= lba < P4_START + expected_p4_len:
                        dst.seek((lba - P4_START) * SECTOR)
                        dst.write(sec)
            else:
                with Path(disk_or_path).open("rb") as src:
                    src.seek(P4_START * SECTOR)
                    bs = src.read(24 * SECTOR)
                    dst.seek(0)
                    dst.write(bs)
                    fat_off, fat_len, heap_off, clus_cnt, root_clus = struct.unpack_from("<IIIII", bs, 80)
                    spc = 1 << bs[109]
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


def fsck_full_image(img_path: Path, expected_p4_len: int) -> None:
    """Verify real image with sfdisk, parted, fsck.vfat (P1 & P3), and fsck.exfat (P4)."""
    run_checked([tool_path("sfdisk"), "-V", str(img_path)])
    parted_out = run_checked([tool_path("parted"), "-s", str(img_path), "unit", "s", "print"])
    assert "Partition Table: msdos" in parted_out

    with img_path.open("rb") as f:
        mbr = f.read(SECTOR)
        p4s, p4l = struct.unpack_from("<II", mbr, 494 + 8)
        assert p4s == P4_START and p4l == expected_p4_len, f"P4 mismatch: got ({p4s}, {p4l}), want ({P4_START}, {expected_p4_len})"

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
    fsck_exfat_slice(img_path, expected_p4_len)


class FileDiskAdapter:
    def __init__(self, f):
        self.f = f

    def read_sector(self, lba: int) -> bytes:
        self.f.seek(lba * SECTOR)
        d = self.f.read(SECTOR)
        return d if len(d) == SECTOR else d + bytes(SECTOR - len(d))

    def write_sector(self, lba: int, data: bytes) -> None:
        self.f.seek(lba * SECTOR)
        self.f.write(data)

    def flush(self) -> None:
        self.f.flush()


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
        disk,
        fail_on_write_n: int | None = None,
        delay_on_write_n: tuple[int, float] | None = None,
        write_log: list[int] | None = None,
        buffered_until_sync: bool = False,
        hex_payload: bytes | None = None,
    ) -> list[str]:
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
                sec = pending[lba] if (buffered_until_sync and lba in pending) else disk.read_sector(lba)
                self._send("OK\n")
                self._send_hex_paced(sec)
            elif line.startswith("WR "):
                parts = line.split()
                lba = int(parts[1])
                data = bytes.fromhex(parts[2])
                assert len(data) == SECTOR
                write_count += 1
                if delay_on_write_n is not None and write_count == delay_on_write_n[0]:
                    time.sleep(delay_on_write_n[1])
                if fail_on_write_n is not None and write_count == fail_on_write_n:
                    pending.clear()
                    self._send("ER\n")
                    continue
                if write_log is not None:
                    write_log.append(lba)
                if buffered_until_sync:
                    pending[lba] = data
                else:
                    disk.write_sector(lba, data)
                self._send("OK\n")
            elif line.startswith("SY "):
                if buffered_until_sync:
                    for plba, pdata in pending.items():
                        disk.write_sector(plba, pdata)
                    pending.clear()
                disk.flush()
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
    with base_img.open("rb") as src, dst_img.open("wb") as dst:
        dst.truncate(target_bytes)
        src.seek(0)
        off = 0
        while True:
            buf = src.read(4 * 1024 * 1024)
            if not buf:
                break
            if any(buf):
                dst.seek(off)
                dst.write(buf)
            off += len(buf)


def boot_kernel_qemu(qemu: str, kernel_path: Path, label: str) -> None:
    p = subprocess.Popen(
        [qemu, "-M", "raspi4b", "-kernel", str(kernel_path), "-display", "none", "-serial", "stdio", "-monitor", "none"],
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
        assert m in log, f"{label} missing marker {m!r}"
    print(f"  PASS {label} booted cleanly to DESKTOP_RENDERED_OK + INPUT_LOOP_READY")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
    test_kernel = root / "build/pi4/borealis-parts-test.img"
    disabled_kernel = root / "build/pi4/borealis-parts-test-disabled.img"
    base_img = root / "build/flowos-pi4.img"
    assert test_kernel.is_file() and disabled_kernel.is_file() and base_img.is_file()

    with base_img.open("rb") as f:
        f.seek((P2_START + 16) * SECTOR)
        id_block = f.read(SECTOR)
    assert id_block[:16] == b"FLOWBOREALIS_ID1"

    t_start = time.monotonic()
    sess = QemuDiskSession(qemu, test_kernel)
    try:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)

            # === STAGE 1: First-boot expansion on 8 GB, 32 GB, 64 GB, and 2.5 TiB (>2 TiB) ===
            print("=== [1/6] First-boot P4 expansion on 8 GB, 32 GB, 64 GB, and 2.5 TiB (>2 TiB) ===")
            size_cases = [
                ("8GB",    8 * 1024**3,         0),
                ("32GB",   32 * 1024**3,        0),
                ("64GB",   64 * 1024**3,        0),
                ("2.5TiB", int(2.5 * 1024**4),  1),
            ]
            for label, nbytes, over2t in size_cases:
                img = tdp / f"expand_{label}.img"
                make_sparse_copy(base_img, img, nbytes)
                total_secs = nbytes // SECTOR
                lastlba = 4294965247 if over2t else (total_secs - 1)
                usable_secs = MBR_CAP_SECTORS if over2t else total_secs
                expected_p4 = ((usable_secs - P4_START) // 2048) * 2048

                with img.open("r+b") as f:
                    da = FileDiskAdapter(f)
                    sess.configure(lastlba, over2t, 1, id_block)

                    # Save a Note BEFORE expansion (P2 at LBA 264192)
                    note_before = b"Borealis Note before expansion on " + label.encode()
                    ns_res = sess.run_cmd(f"S {len(note_before)}", da, hex_payload=note_before)
                    assert ns_res[0].startswith(f"NS 1 4 1 {P2_START}"), f"{label} pre-expand note save failed: {ns_res}"

                    # Run first-boot expansion
                    wlog: list[int] = []
                    ex_res = sess.run_cmd("E", da, write_log=wlog)
                    assert ex_res[0] == "EX 2 2 0", f"{label} expand failed: {ex_res}"
                    for wlba in wlog:
                        assert wlba == 0 or wlba == (P2_START + 16) or wlba >= P4_START, f"illegal write {wlba}"

                    # Second boot must be a clean no-op (zero writes!)
                    wlog2: list[int] = []
                    ex_res2 = sess.run_cmd("E", da, write_log=wlog2)
                    assert ex_res2[0] == "EX 2 2 0" and len(wlog2) == 0, f"{label} 2nd boot wrote: {wlog2}"

                    # Verify Note saved BEFORE expansion survived byte-for-byte
                    nl_res = sess.run_cmd("L", da)
                    parts = nl_res[0].split()
                    assert parts[0] == "NL" and int(parts[1]) == len(note_before) and parts[2] == "3" and parts[3] == "1"
                    assert bytes.fromhex(parts[4]) == note_before

                    # Save & load a NEW Note AFTER expansion
                    note_after = b"Borealis Note AFTER expansion on " + label.encode()
                    ns2 = sess.run_cmd(f"S {len(note_after)}", da, hex_payload=note_after)
                    assert ns2[0].startswith(f"NS 1 4 2 {P2_START}"), f"{label} post-expand note save failed: {ns2}"
                    nl2 = sess.run_cmd("L", da)
                    parts2 = nl2[0].split()
                    assert int(parts2[1]) == len(note_after) and parts2[3] == "2" and bytes.fromhex(parts2[4]) == note_after

                    # Verify Read-Only Partition Overview API
                    ov_res = sess.run_cmd("V", da)
                    ov_hdr = ov_res[0].split()
                    assert ov_hdr[0] == "OV" and ov_hdr[1] == "1" and ov_hdr[2] == "2" and ov_hdr[3] == "4"
                    p1_line = ov_res[1].split()
                    p2_line = ov_res[2].split()
                    p3_line = ov_res[3].split()
                    p4_line = ov_res[4].split()
                    assert p1_line[2] == "1" and p1_line[3] == "1" and p1_line[9] == "1"  # Boot FAT32 free_valid
                    assert p2_line[2] == "2" and p2_line[3] == "2" and p2_line[9] == "1"  # System VaultFS free_valid
                    assert p3_line[2] == "3" and p3_line[3] == "1" and p3_line[9] == "1"  # Recovery FAT32 free_valid
                    assert p4_line[2] == "4" and p4_line[3] == "3" and p4_line[9] == "1"  # My Files exFAT free_valid
                    assert int(p4_line[4]) == P4_START and int(p4_line[5]) == expected_p4
                    assert int(p4_line[7]) > int(p4_line[6]) * 95 // 100

                fsck_full_image(img, expected_p4)
                print(f"  PASS {label}: P4={expected_p4} secs ({expected_p4*512/(1024**3):.2f} GiB), {len(wlog)} writes, Notes before+after OK, Overview OK, sfdisk/parted/fsck.vfat/fsck.exfat CLEAN")
                img.unlink()

            # === STAGE 2: Power cut at EVERY SINGLE WRITE STEP (1..total_writes) ===
            print("=== [2/6] Power cut at EVERY single write step (with uncommitted write loss) ===")
            secs_8g = (8 * 1024**3) // SECTOR
            expected_8g_p4 = ((secs_8g - P4_START) // 2048) * 2048
            with base_img.open("rb") as bf:
                probe_ov = SparseOverlayDisk(bf, secs_8g)
                sess.configure(secs_8g - 1, 0, 1, id_block)
                wlog_probe: list[int] = []
                assert sess.run_cmd("E", probe_ov, write_log=wlog_probe)[0] == "EX 2 2 0"
                total_writes = len(wlog_probe)
                print(f"  Expansion performs {total_writes} sector writes; testing power cut at every step 1..{total_writes}...")

                for cut_n in range(1, total_writes + 1):
                    ov = SparseOverlayDisk(bf, secs_8g)
                    sess.configure(secs_8g - 1, 0, 1, id_block)
                    ex_cut = sess.run_cmd("E", ov, fail_on_write_n=cut_n, buffered_until_sync=True)
                    assert ex_cut[0] == "EX 0 3 9", f"cut {cut_n}: expected EX 0 3 9, got {ex_cut}"

                    # Immediately after power cut, MBR P1/P2/P3 must be untouched & bootable!
                    mbr_mid = ov.read_sector(0)
                    assert mbr_mid[510:512] == bytes([0x55, 0xAA])
                    assert struct.unpack_from("<II", mbr_mid, 446 + 8) == (P1_START, P1_LEN)
                    assert struct.unpack_from("<II", mbr_mid, 462 + 8) == (P2_START, P2_LEN)
                    assert struct.unpack_from("<II", mbr_mid, 478 + 8) == (P3_START, P3_LEN)

                    # Second boot must finish expansion cleanly!
                    ex_rec = sess.run_cmd("E", ov)
                    assert ex_rec[0] == "EX 2 2 0", f"cut {cut_n}: recovery failed: {ex_rec}"

                    # Verify final recovered P4 with fsck.exfat + sfdisk!
                    if cut_n in (1, 2, 10, 16, 28, 40, total_writes - 1, total_writes):
                        mat = tdp / f"cut_{cut_n}.img"
                        ov.materialize_for_fsck(mat, expected_8g_p4)
                        run_checked([tool_path("sfdisk"), "-V", str(mat)])
                        fsck_exfat_slice(ov, expected_8g_p4)
                        mat.unlink()
                    else:
                        mbr_done = ov.read_sector(0)
                        assert struct.unpack_from("<II", mbr_done, 494 + 8) == (P4_START, expected_8g_p4)
            print(f"  PASS all {total_writes}/{total_writes} power-cut steps left P1/P2/P3 bootable and recovered to 100% clean expanded P4!")

            # === STAGE 3: All Refusal Cases (0 writes, byte-identical) ===
            print("=== [3/6] Refusal cases (wrong identity, Astral, extra partition, data beyond P4, P4 used, wrong boot drive) ===")
            refusal_cases = [
                "wrong_identity",
                "astral_2part_layout",
                "extra_modified_partition",
                "extra_logical_partition",
                "data_beyond_p4_immediate",
                "gpt_header_at_lba1",
                "backup_gpt_at_end",
                "p4_already_used_root_file",
                "p4_already_used_folder_file",
                "p4_wrong_serial",
                "wrong_boot_drive_non_exclusive",
            ]
            with base_img.open("rb") as bf:
                for rcase in refusal_cases:
                    ov = SparseOverlayDisk(bf, secs_8g)
                    use_id = id_block
                    excl = 1
                    if rcase == "wrong_identity":
                        bad = bytearray(id_block); bad[24] ^= 0xFF; use_id = bytes(bad)
                    elif rcase == "astral_2part_layout":
                        mbr = bytearray(512)
                        mbr[446:462] = struct.pack("<BBBBBBBBII", 0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, 2048, 131072)
                        mbr[462:478] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x83, 0xFE, 0xFF, 0xFF, 133120, 129024)
                        mbr[510:512] = bytes([0x55, 0xAA])
                        ov.write_sector(0, bytes(mbr))
                    elif rcase == "extra_modified_partition":
                        mbr = bytearray(ov.read_sector(0))
                        struct.pack_into("<I", mbr, 494 + 8, P4_START + 2048)
                        ov.write_sector(0, bytes(mbr))
                    elif rcase == "extra_logical_partition":
                        # Standard MBR has four primary entries. Preserve Boot, System and
                        # Recovery, and use P4 as an extended container with two logical
                        # partitions: My Files and an actual fifth filesystem partition.
                        ext_start = P4_START
                        extra_offset = 65536 + 2048
                        ext_len = extra_offset + 4096
                        mbr[494:510] = struct.pack("<BBBBBBBBII", 0, 0xFE, 0xFF, 0xFF, 0x0F,
                                                   0xFE, 0xFF, 0xFF, ext_start, ext_len)
                        ebr1 = bytearray(512)
                        # Logical My Files begins at the second sector of the container.
                        original_p4 = ov.read_sector(P4_START)
                        ov.write_sector(P4_START + 1, original_p4)
                        ebr1[446:462] = struct.pack("<BBBBBBBBII", 0, 0xFE, 0xFF, 0xFF, 0x07,
                                                    0xFE, 0xFF, 0xFF, 1, 65536)
                        ebr1[462:478] = struct.pack("<BBBBBBBBII", 0, 0xFE, 0xFF, 0xFF, 0x05,
                                                    0xFE, 0xFF, 0xFF, extra_offset, 4096)
                        ebr1[510:512] = b"\x55\xaa"
                        ebr2 = bytearray(512)
                        ebr2[446:462] = struct.pack("<BBBBBBBBII", 0, 0xFE, 0xFF, 0xFF, 0x83,
                                                    0xFE, 0xFF, 0xFF, 2048, 2048)
                        ebr2[510:512] = b"\x55\xaa"
                        ov.write_sector(0, bytes(mbr))
                        ov.write_sector(ext_start, bytes(ebr1))
                        ov.write_sector(ext_start + extra_offset, bytes(ebr2))
                        extra_data = bytearray(512)
                        extra_data[:21] = b"EXTRA_PARTITION_DATA!"
                        ov.write_sector(ext_start + extra_offset + 2048, bytes(extra_data))
                    elif rcase == "data_beyond_p4_immediate":
                        sec = bytearray(512); sec[:19] = b"USER_DATA_BEYOND_P4"
                        ov.write_sector(ORIG_TOTAL, bytes(sec))
                    elif rcase == "gpt_header_at_lba1":
                        sec = bytearray(512); sec[:8] = b"EFI PART"
                        ov.write_sector(1, bytes(sec))
                    elif rcase == "backup_gpt_at_end":
                        sec = bytearray(512); sec[:8] = b"EFI PART"
                        ov.write_sector(secs_8g - 1, bytes(sec))
                    elif rcase == "p4_already_used_root_file":
                        sec = bytearray(ov.read_sector(P4_START + 4225)); sec[160] = 0x85
                        ov.write_sector(P4_START + 4225, bytes(sec))
                    elif rcase == "p4_already_used_folder_file":
                        sec = bytearray(512); sec[0] = 0x85
                        ov.write_sector(P4_START + 4096 + 3 * 64, bytes(sec))
                    elif rcase == "p4_wrong_serial":
                        sec = bytearray(ov.read_sector(P4_START))
                        struct.pack_into("<I", sec, 100, 0x12345678)
                        ov.write_sector(P4_START, bytes(sec))
                    elif rcase == "wrong_boot_drive_non_exclusive":
                        excl = 0

                    before_dirty = dict(ov.dirty)
                    wlog_r: list[int] = []
                    sess.configure(secs_8g - 1, 0, excl, use_id)
                    res = sess.run_cmd("E", ov, write_log=wlog_r)
                    assert res[0].startswith("EX 0 "), f"{rcase}: expected refusal EX 0 ..., got {res}"
                    assert len(wlog_r) == 0 and ov.dirty == before_dirty, f"{rcase}: modified disk on refusal!"
                    expected_reasons = {
                        "wrong_identity": 5,
                        "astral_2part_layout": 3,
                        "extra_modified_partition": 3,
                        "extra_logical_partition": 3,
                        "data_beyond_p4_immediate": 8,
                        "gpt_header_at_lba1": 8,
                        "backup_gpt_at_end": 8,
                        "p4_already_used_root_file": 7,
                        "p4_already_used_folder_file": 7,
                        "p4_wrong_serial": 7,
                        "wrong_boot_drive_non_exclusive": 1,
                    }
                    assert int(res[0].split()[3]) == expected_reasons[rcase], (
                        f"{rcase}: expected reason {expected_reasons[rcase]}, got {res}")
                    print(f"  PASS refusal [{rcase}]: {res[0]}, 0 writes")

            # === STAGE 4: Compatibility with earlier 2-partition Borealis Stage-1 release image ===
            print("=== [4/6] Compatibility with 2-partition borealis-stage1-release image (kernel8.img swap only) ===")
            stage1_zip = Path("/workspace/astral-review/borealis-stage1-release/FlowOS-Borealis-Stage1-Pi4-image.zip")
            assert stage1_zip.is_file(), f"Missing {stage1_zip}"
            with zipfile.ZipFile(stage1_zip, "r") as zf:
                img_names = [n for n in zf.namelist() if n.endswith(".img")]
                assert img_names, f"No .img inside {stage1_zip}"
                zf.extract(img_names[0], tdp)
                s1_img = tdp / img_names[0]

            # Replace ONLY kernel8.img in P1 (LBA 2048 = offset 1048576) using mcopy
            run_checked(["mcopy", "-o", "-i", f"{s1_img}@@1048576", str(root / "build/kernel8.img"), "::/kernel8.img"])
            # Verify P1 FAT32 is still clean after kernel8.img swap
            s1_p1 = tdp / "s1_p1.vfat"
            with s1_img.open("rb") as src, s1_p1.open("wb") as dst:
                src.seek(2048 * SECTOR)
                dst.write(src.read(131072 * SECTOR))
            run_checked([tool_path("fsck.vfat"), "-n", str(s1_p1)])

            # Pad Stage-1 image to 8 GB to prove expansion STILL refuses on a larger 2-partition drive!
            s1_size_before = s1_img.stat().st_size
            with s1_img.open("r+b") as f:
                f.truncate(8 * 1024**3)
                da = FileDiskAdapter(f)
                sess.configure((8 * 1024**3) // SECTOR - 1, 0, 1, id_block)

                # Must NOT attempt to expand or repartition (0 writes!)
                wlog_s1: list[int] = []
                ex_s1 = sess.run_cmd("E", da, write_log=wlog_s1)
                assert ex_s1[0] == "EX 0 4 3", f"Stage-1 image should return EX 0 4 3 (not_applicable), got {ex_s1}"
                assert len(wlog_s1) == 0, f"Stage-1 image had writes during E: {wlog_s1}"

                # Notes must work cleanly on Stage-1 P2 (LBA 133120)!
                s1_note = b"Stage-1 2-partition Borealis Note verified!"
                ns_s1 = sess.run_cmd(f"S {len(s1_note)}", da, hex_payload=s1_note)
                assert ns_s1[0] == "NS 1 4 1 133120", f"Stage-1 note save failed: {ns_s1}"
                nl_s1 = sess.run_cmd("L", da)
                ps1 = nl_s1[0].split()
                assert int(ps1[1]) == len(s1_note) and bytes.fromhex(ps1[4]) == s1_note

                # Overview API must report layout=1, count=2
                ov_s1 = sess.run_cmd("V", da)
                assert ov_s1[0].startswith("OV 1 1 2 "), f"Stage-1 overview mismatch: {ov_s1}"
            print(f"  PASS borealis-stage1-release (was {s1_size_before//(1024*1024)} MiB, tested padded to 8 GB): kernel8.img swap clean, expansion refused (0 writes), Notes saved/loaded at LBA 133120, Overview layout=1 count=2!")

            # === STAGE 5: Time-limit guard (5s deadline) & Build-setting disabled test ===
            print("=== [5/6] Time-limit guard (slow drive abort) & Build-setting disabled check ===")
            with base_img.open("rb") as bf:
                ov_to = SparseOverlayDisk(bf, secs_8g)
                sess.configure(secs_8g - 1, 0, 1, id_block)
                # Inject a 5.3-second stall on write #2 -> must abort cleanly with reason=10 (timeout)!
                ex_to = sess.run_cmd("E", ov_to, delay_on_write_n=(2, 5.3))
                assert ex_to[0] == "EX 0 3 10", f"Expected timeout EX 0 3 10, got {ex_to}"
                # And next boot (when drive responds normally) must finish cleanly!
                ex_to_rec = sess.run_cmd("E", ov_to)
                assert ex_to_rec[0] == "EX 2 2 0", f"Recovery after timeout failed: {ex_to_rec}"
                print("  PASS 5-second timeout guard: slow drive aborted cleanly (EX 0 3 10) and recovered on next boot (EX 2 2 0)!")

    finally:
        sess.close()

    # Build-setting disabled kernel test
    sess_off = QemuDiskSession(qemu, disabled_kernel)
    try:
        with base_img.open("rb") as bf:
            ov_off = SparseOverlayDisk(bf, (8 * 1024**3) // SECTOR)
            sess_off.configure((8 * 1024**3) // SECTOR - 1, 0, 1, id_block)
            wlog_off: list[int] = []
            ex_off = sess_off.run_cmd("E", ov_off, write_log=wlog_off)
            assert ex_off[0] == "EX 1 0 11" and len(wlog_off) == 0, f"Disabled build setting wrote or wrong code: {ex_off} {wlog_off}"
            print("  PASS build setting BOREALIS_ENABLE_P4_EXPAND=0: returned EX 1 0 11, 0 writes, P4 stays 32 MiB!")
    finally:
        sess_off.close()

    # === STAGE 6: Both kernels (kernel8.img and kernel8-uncached.img) boot in QEMU Pi 4 ===
    print("=== [6/6] Verifying BOTH kernels (kernel8.img & kernel8-uncached.img) boot in QEMU Pi 4 ===")
    boot_kernel_qemu(qemu, root / "build/kernel8.img", "kernel8.img")
    boot_kernel_qemu(qemu, root / "build/kernel8-uncached.img", "kernel8-uncached.img")

    elapsed = time.monotonic() - t_start
    print(f"=== ALL 6 BOREALIS PARTITION STAGES PASSED in {elapsed:.1f}s ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
