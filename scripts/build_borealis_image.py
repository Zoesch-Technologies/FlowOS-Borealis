#!/usr/bin/env python3
"""Build and self-verify the FlowOS 2 Borealis 4-partition MBR USB image for Raspberry Pi 4.

Layout (512-byte sectors, 1 MiB = 2048-sector alignment):
  LBA 0..2047       : MBR + 1 MiB alignment gap
  P1 Boot           : LBA 2048..264191   (262,144 sectors = 128 MiB), 0x0C FAT32, active, label FLOWOS_BOOT
  P2 System         : LBA 264192..395263 (131,072 sectors =  64 MiB), 0x83 VaultFS (Notes journal + Borealis ID)
  P3 Recovery       : LBA 395264..657407 (262,144 sectors = 128 MiB), 0x0C FAT32, label FLOWOS_REC
  P4 My Files       : LBA 657408..722943 ( 65,536 sectors =  32 MiB), 0x07 exFAT, label "My Files" (expands on first boot)
  Total image size  : 722,944 sectors = 353 MiB
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

SECTOR_SIZE = 512
ALIGN_SECTORS = 2048  # 1 MiB

P1_START = 2048
P1_LEN = 262144       # 128 MiB
P2_START = P1_START + P1_LEN  # 264192
P2_LEN = 131072       # 64 MiB
P3_START = P2_START + P2_LEN  # 395264
P3_LEN = 262144       # 128 MiB
P4_START = P3_START + P3_LEN  # 657408
P4_INIT_LEN = 65536   # 32 MiB
TOTAL_SECTORS = P4_START + P4_INIT_LEN  # 722944 = 353 MiB

BOREALIS_ID_SECTOR_OFFSET = 16  # P2 + 16 = LBA 264208
BOREALIS_ID_MAGIC = b"FLOWBOREALIS_ID1"
BOREALIS_LAYOUT_VERSION = 1

KERNEL_LOAD_ADDR = 0x00080000
UI_BUNDLE_LIMIT = 0x00EE0000
BOREALIS_ID_ADDR = 0x00EEF000
EMULATOR_MARKER = 0x00F00000
BOREALIS_ID_KERNEL_OFFSET = BOREALIS_ID_ADDR - KERNEL_LOAD_ADDR  # 0x00E6F000

STARTER_FOLDERS = ["Documents", "Pictures", "Music", "Videos", "Downloads", "Desktop"]

AUTOBOOT_TXT = """# FlowOS 2 Borealis — Raspberry Pi 4 Boot Partition Selector
# Partition 1 (FLOWOS_BOOT) is the default boot partition.
# Partition 3 (FLOWOS_REC) holds a known-good recovery copy of the boot files.
#
# Manual recovery from an iPhone (Files app + USB adapter) or any computer:
#   Change boot_partition=1 below to boot_partition=3, save, and power on the Pi 4.
#
# Note: Raspberry Pi 4 firmware does NOT automatically fall back to Partition 3
# if Partition 1's kernel is corrupt; [tryboot] is a one-shot test-boot hook.
[all]
tryboot_a_b=0
boot_partition=1
"""

RECOVERY_TXT = """FlowOS 2 Borealis — Recovery Instructions (Raspberry Pi 4)
==========================================================

Drive layout (MBR):
  Partition 1 (FLOWOS_BOOT) : Main boot files and kernels (FAT32, 128 MiB)
  Partition 2 (System)      : FlowOS VaultFS system partition & Notes journal (64 MiB)
  Partition 3 (FLOWOS_REC)  : Known-good recovery copy of boot files (FAT32, 128 MiB)
  Partition 4 (My Files)    : Your personal files (exFAT, expands to fill the drive)

If FlowOS Borealis fails to start after a kernel or config problem:

Option 1 — Fast one-line switch (works on iPhone Files app or any computer):
  1. Plug the Borealis USB drive into your iPhone (USB-C / Lightning adapter)
     or any Windows, Mac, or Linux computer.
  2. Open the FLOWOS_BOOT drive and edit autoboot.txt.
  3. Change:
       boot_partition=1
     to:
       boot_partition=3
  4. Save the file, safely eject the drive, plug it into your Pi 4, and power on.
     Your Pi 4 will boot from FLOWOS_REC (Partition 3). Your Notes (Partition 2)
     and My Files (Partition 4) are untouched.

Option 2 — Restore the main Boot partition from Recovery:
  1. Open both FLOWOS_REC and FLOWOS_BOOT on your iPhone or computer.
  2. Copy kernel8.img, kernel8-uncached.img, config.txt (and start4.elf /
     fixup4.dat if needed) from FLOWOS_REC onto FLOWOS_BOOT, replacing the
     damaged files.
  3. Make sure autoboot.txt on FLOWOS_BOOT says boot_partition=1.
  4. Eject, plug into your Pi 4, and power on.

Option 3 — Uncached fallback kernel:
  In config.txt on FLOWOS_BOOT, change:
    kernel=kernel8.img
  to:
    kernel=kernel8-uncached.img
"""


def crc32_le(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def exfat_checksum(data: bytes) -> int:
    c = 0
    for b in data:
        c = (((c & 1) << 31) | (c >> 1)) + b
        c &= 0xFFFFFFFF
    return c


def exfat_boot_checksum(sectors_0_to_10: bytes) -> int:
    c = 0
    for i, b in enumerate(sectors_0_to_10):
        if i in (106, 107, 112):
            continue
        c = (((c & 1) << 31) | (c >> 1)) + b
        c &= 0xFFFFFFFF
    return c


def exfat_name_hash(name: str) -> int:
    up = name.upper().encode("utf-16le")
    h = 0
    for b in up:
        h = (((h & 1) << 15) | (h >> 1)) + b
        h &= 0xFFFF
    return h


def exfat_entry_set_checksum(entries: bytes) -> int:
    c = 0
    for i, b in enumerate(entries):
        if i in (2, 3):
            continue
        c = (((c & 1) << 15) | (c >> 1)) + b
        c &= 0xFFFF
    return c


def make_exfat_dir_entry_set(name: str, first_cluster: int, cluster_bytes: int) -> bytes:
    u16 = name.encode("utf-16le")
    nchars = len(name)
    assert nchars <= 15
    e_file = bytearray(32)
    e_file[0] = 0x85
    e_file[1] = 2
    struct.pack_into("<H", e_file, 4, 0x0010)  # Directory attribute
    ts = (0x5D9E << 16) | 0x6000  # 2026-12-30 12:00:00
    struct.pack_into("<III", e_file, 8, ts, ts, ts)

    e_stream = bytearray(32)
    e_stream[0] = 0xC0
    e_stream[1] = 0x03  # AllocationPossible | NoFatChain
    e_stream[3] = nchars
    struct.pack_into("<H", e_stream, 4, exfat_name_hash(name))
    struct.pack_into("<Q", e_stream, 8, cluster_bytes)
    struct.pack_into("<I", e_stream, 20, first_cluster)
    struct.pack_into("<Q", e_stream, 24, cluster_bytes)

    e_name = bytearray(32)
    e_name[0] = 0xC1
    e_name[1] = 0x00
    e_name[2 : 2 + len(u16)] = u16

    combined = bytes(e_file + e_stream + e_name)
    csum = exfat_entry_set_checksum(combined)
    e_file[2] = csum & 0xFF
    e_file[3] = (csum >> 8) & 0xFF
    return bytes(e_file + e_stream + e_name)


def build_borealis_id_block(
    id_lo: int,
    id_hi: int,
    disk_sig: int,
    p4_serial: int,
    expansion_state: int = 0,
    expanded_p4_sectors: int = 0,
) -> bytes:
    blk = bytearray(SECTOR_SIZE)
    blk[0:16] = BOREALIS_ID_MAGIC
    struct.pack_into(
        "<QQQIIIIIIIIIIQQ",
        blk,
        16,
        BOREALIS_LAYOUT_VERSION,
        id_lo,
        id_hi,
        disk_sig,
        P4_INIT_LEN,
        P1_START,
        P1_LEN,
        P2_START,
        P2_LEN,
        P3_START,
        P3_LEN,
        P4_START,
        P4_INIT_LEN,
        # wait: offset check below!
        0,
        0,
    )
    # Pack explicitly with exact offsets matching kernel/borealis_partitions_pi4.flow:
    # +0..15   : "FLOWBOREALIS_ID1"
    # +16..23  : u64 layout_version (1)
    # +24..31  : u64 image_id_lo
    # +32..39  : u64 image_id_hi
    # +40..43  : u32 mbr_disk_sig
    # +44..47  : u32 initial_p4_len (65536)
    # +48..51  : u32 p1_start (2048)
    # +52..55  : u32 p1_len (262144)
    # +56..59  : u32 p2_start (264192)
    # +60..63  : u32 p2_len (131072)
    # +64..67  : u32 p3_start (395264)
    # +68..71  : u32 p3_len (262144)
    # +72..75  : u32 p4_start (657408)
    # +76..79  : u32 p4_init_len (65536)
    # +80..83  : u32 p4_init_serial
    # +84..87  : u32 expansion_state (0=fresh, 1=in_progress, 2=done)
    # +88..95  : u64 expanded_p4_sectors
    # +96..103 : u64 original_total_sectors (722944)
    # +104..107: u32 crc32(bytes 0..103)
    # +108..511: zero
    blk = bytearray(SECTOR_SIZE)
    blk[0:16] = BOREALIS_ID_MAGIC
    struct.pack_into("<QQQ", blk, 16, BOREALIS_LAYOUT_VERSION, id_lo, id_hi)
    struct.pack_into(
        "<IIIIIIIIIIII",
        blk,
        40,
        disk_sig,
        P4_INIT_LEN,
        P1_START,
        P1_LEN,
        P2_START,
        P2_LEN,
        P3_START,
        P3_LEN,
        P4_START,
        P4_INIT_LEN,
        p4_serial,
        expansion_state,
    )
    struct.pack_into("<QQ", blk, 88, expanded_p4_sectors, TOTAL_SECTORS)
    csum = crc32_le(bytes(blk[0:104]))
    struct.pack_into("<I", blk, 104, csum)
    return bytes(blk)


def stamp_kernel_identity(kernel_path: Path, id_block: bytes) -> None:
    data = bytearray(kernel_path.read_bytes())
    max_before_id = UI_BUNDLE_LIMIT - KERNEL_LOAD_ADDR
    if len(data) > max_before_id:
        # Allow re-stamping an already-stamped kernel at exact BOREALIS_ID_KERNEL_OFFSET + 512
        if len(data) == BOREALIS_ID_KERNEL_OFFSET + SECTOR_SIZE and data[BOREALIS_ID_KERNEL_OFFSET : BOREALIS_ID_KERNEL_OFFSET + 16] == BOREALIS_ID_MAGIC:
            data[BOREALIS_ID_KERNEL_OFFSET : BOREALIS_ID_KERNEL_OFFSET + SECTOR_SIZE] = id_block
            kernel_path.write_bytes(bytes(data))
            return
        raise ValueError(
            f"{kernel_path} size {len(data)} exceeds UI_BUNDLE_LIMIT offset 0x{max_before_id:X}"
        )
    needed = BOREALIS_ID_KERNEL_OFFSET + SECTOR_SIZE
    if len(data) < needed:
        data.extend(b"\x00" * (needed - len(data)))
    data[BOREALIS_ID_KERNEL_OFFSET : BOREALIS_ID_KERNEL_OFFSET + SECTOR_SIZE] = id_block
    kernel_path.write_bytes(bytes(data))


def format_exfat_p4(f, part_start_lba: int, vol_sectors: int, serial: int) -> None:
    """Write a clean exFAT filesystem with volume label 'My Files' and 6 starter folders."""
    spc_shift = 6  # 64 sectors = 32 KiB clusters for initial 32 MiB P4
    spc = 1 << spc_shift
    fat_off = 2048
    heap_off = 4096
    fat_len = heap_off - fat_off
    clus_cnt = (vol_sectors - heap_off) >> spc_shift
    bm_bytes = (clus_cnt + 7) // 8
    clus_bytes = spc * SECTOR_SIZE
    assert bm_bytes <= clus_bytes

    # 256-byte ASCII Up-case Table (matches kernel/borealis_expand_pi4.flow)
    uc = bytearray()
    for ch in range(128):
        u = ch - 32 if (0x61 <= ch <= 0x7A) else ch
        uc += struct.pack("<H", u)
    uc_csum = exfat_checksum(bytes(uc))

    # Root Directory (Cluster 4): Volume Label + Bitmap + Upcase + 6 starter folders
    root = bytearray(SECTOR_SIZE * 2)
    off = 0
    lbl = "My Files".encode("utf-16le")
    root[off] = 0x83
    root[off + 1] = len("My Files")
    root[off + 2 : off + 2 + len(lbl)] = lbl
    off += 32

    root[off] = 0x81
    struct.pack_into("<IQ", root, off + 20, 2, bm_bytes)
    off += 32

    root[off] = 0x82
    struct.pack_into("<I", root, off + 4, uc_csum)
    struct.pack_into("<IQ", root, off + 20, 3, len(uc))
    off += 32

    for idx, fname in enumerate(STARTER_FOLDERS):
        es = make_exfat_dir_entry_set(fname, 5 + idx, clus_bytes)
        root[off : off + len(es)] = es
        off += len(es)

    # Boot region (12 sectors)
    boot = bytearray(11 * SECTOR_SIZE)
    boot[0:3] = bytes([0xEB, 0x76, 0x90])
    boot[3:11] = b"EXFAT   "
    struct.pack_into("<QQ", boot, 64, part_start_lba, vol_sectors)
    struct.pack_into("<IIIIII", boot, 80, fat_off, fat_len, heap_off, clus_cnt, 4, serial)
    struct.pack_into("<HHBBBB", boot, 104, 0x0100, 0x0000, 9, spc_shift, 1, 0x80)
    boot[112] = 0
    boot[510:512] = bytes([0x55, 0xAA])
    for s in range(1, 9):
        boot[s * SECTOR_SIZE + 510 : s * SECTOR_SIZE + 512] = bytes([0x55, 0xAA])
    bcsum = exfat_boot_checksum(bytes(boot))
    boot12 = bytes(boot) + struct.pack("<I", bcsum) * 128

    base = part_start_lba * SECTOR_SIZE
    f.seek(base)
    f.write(boot12)
    f.write(boot12)  # Backup boot at sectors 12..23
    f.seek(base + fat_off * SECTOR_SIZE)
    f.write(struct.pack("<11I", 0xFFFFFFF8, 0xFFFFFFFF, *([0xFFFFFFFF] * 9)))
    f.seek(base + (heap_off + 0 * spc) * SECTOR_SIZE)
    f.write(bytes([0xFF, 0x01]))
    f.seek(base + (heap_off + 1 * spc) * SECTOR_SIZE)
    f.write(uc)
    f.seek(base + (heap_off + 2 * spc) * SECTOR_SIZE)
    f.write(root)


def populate_fat32_partition(
    img_path: Path,
    start_lba: int,
    length_sectors: int,
    label: str,
    boot_fw_dir: Path,
    wifi_fw_dir: Path,
    config_txt: Path,
    flowwifi_bin: Path,
    kernel_img: Path,
    kernel_uncached_img: Path,
    id_file: Path,
    recovery_txt: Path,
    autoboot_txt: Path | None,
) -> None:
    off = start_lba * SECTOR_SIZE
    target = f"{img_path}@@{off}"
    subprocess.run(["mformat", "-i", target, "-T", str(length_sectors), "-F", "-v", label, "::"], check=True)
    subprocess.run(["mmd", "-i", target, "::/firmware", "::/firmware/brcm"], check=True)

    copies = [
        (boot_fw_dir / "start4.elf", "::/start4.elf"),
        (boot_fw_dir / "fixup4.dat", "::/fixup4.dat"),
        (boot_fw_dir / "bcm2711-rpi-4-b.dtb", "::/bcm2711-rpi-4-b.dtb"),
        (boot_fw_dir / "LICENCE.broadcom", "::/LICENCE.broadcom"),
        (config_txt, "::/config.txt"),
        (flowwifi_bin, "::/flowwifi.bin"),
        (kernel_img, "::/kernel8.img"),
        (kernel_uncached_img, "::/kernel8-uncached.img"),
        (id_file, "::/BOREALIS.ID"),
        (recovery_txt, "::/RECOVERY.TXT"),
        (wifi_fw_dir / "brcmfmac43455-sdio.bin", "::/firmware/brcm/brcmfmac43455-sdio.bin"),
        (wifi_fw_dir / "brcmfmac43455-sdio.txt", "::/firmware/brcm/brcmfmac43455-sdio.txt"),
        (wifi_fw_dir / "brcmfmac43455-sdio.clm_blob", "::/firmware/brcm/brcmfmac43455-sdio.clm_blob"),
        (wifi_fw_dir / "LICENCE.broadcom_bcm43xx", "::/firmware/brcm/LICENCE.broadcom_bcm43xx"),
        (wifi_fw_dir / "brcmfmac43455-sdio.bin", "::/firmware/brcm/CY43455.BIN"),
        (wifi_fw_dir / "brcmfmac43455-sdio.txt", "::/firmware/brcm/CY43455.TXT"),
        (wifi_fw_dir / "brcmfmac43455-sdio.clm_blob", "::/firmware/brcm/CY43455.CLM"),
    ]
    if autoboot_txt is not None:
        copies.append((autoboot_txt, "::/autoboot.txt"))

    for src, dst in copies:
        subprocess.run(["mcopy", "-i", target, str(src), dst], check=True)

    if autoboot_txt is not None:
        fonts_dir = Path(__file__).resolve().parents[1] / "assets" / "fonts"
        bfn_files = sorted(fonts_dir.glob("*.BFN"))
        if bfn_files:
            subprocess.run(["mmd", "-i", target, "::/fonts"], check=True)
            subprocess.run(["mcopy", "-i", target, *[str(f) for f in bfn_files], "::/fonts/"], check=True)
            # The font licenses require their copyright notices and license texts
            # to accompany every distributed copy.
            lic_root = fonts_dir.parents[1] / "fonts"
            licenses = sorted((lic_root / "LICENSES").glob("*-LICENSE.txt"))
            subprocess.run(["mmd", "-i", target, "::/fonts/LICENSES"], check=True)
            subprocess.run(["mcopy", "-i", target, *[str(f) for f in licenses],
                            str(lic_root / "MANIFEST.md"), "::/fonts/LICENSES/"], check=True)


def run_tool(name: str, args: list[str]) -> str:
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"Required verification tool missing: {name}")
    r = subprocess.run([exe, *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{name} {' '.join(args)} failed (rc={r.returncode}):\n{r.stdout}\n{r.stderr}")
    return r.stdout


def self_verify_image(img_path: Path, expected_id_block: bytes, kernel_img: Path, kernel_uncached_img: Path) -> None:
    print("=== Self-verifying Borealis 4-partition image ===")
    size = img_path.stat().st_size
    assert size == TOTAL_SECTORS * SECTOR_SIZE, f"Unexpected image size {size}"

    with img_path.open("rb") as f:
        mbr = f.read(SECTOR_SIZE)
        assert mbr[510:512] == bytes([0x55, 0xAA]), "Bad MBR signature"
        disk_sig = struct.unpack_from("<I", mbr, 440)[0]
        assert disk_sig != 0, "Zero MBR disk signature"
        expected_sig = struct.unpack_from("<I", expected_id_block, 40)[0]
        assert disk_sig == expected_sig, f"MBR sig 0x{disk_sig:08x} != ID sig 0x{expected_sig:08x}"

        expected_parts = [
            (0x80, 0x0C, P1_START, P1_LEN),
            (0x00, 0x83, P2_START, P2_LEN),
            (0x00, 0x0C, P3_START, P3_LEN),
            (0x00, 0x07, P4_START, P4_INIT_LEN),
        ]
        for idx, (boot, ptype, start, length) in enumerate(expected_parts):
            ent = mbr[446 + idx * 16 : 462 + idx * 16]
            b, p, s, l = ent[0], ent[4], struct.unpack_from("<I", ent, 8)[0], struct.unpack_from("<I", ent, 12)[0]
            assert (b, p, s, l) == (boot, ptype, start, length), f"P{idx+1} mismatch: got {(b,p,s,l)}"
            assert s % ALIGN_SECTORS == 0 and l % ALIGN_SECTORS == 0, f"P{idx+1} not 1 MiB aligned"

        # Verify P2 VaultFS + Notes header
        f.seek(P2_START * SECTOR_SIZE)
        vhdr = f.read(SECTOR_SIZE)
        assert vhdr[0:16] == b"FLOWVAULT_PI4_V1"
        assert struct.unpack_from("<QQQ", vhdr, 16) == (1, P2_LEN, 512)
        assert vhdr[40:56] == b"FLOWNOTES_PI4_V1"
        assert struct.unpack_from("<QQQQQ", vhdr, 56) == (1, 1, 5, 4, 1536)
        assert vhdr[96:512] == bytes(416)

        # Verify P2+16 Borealis ID block
        f.seek((P2_START + BOREALIS_ID_SECTOR_OFFSET) * SECTOR_SIZE)
        on_disk_id = f.read(SECTOR_SIZE)
        assert on_disk_id == expected_id_block, "P2+16 Borealis ID mismatch"

    # Verify kernel8.img and kernel8-uncached.img carry matching ID block
    for kp in (kernel_img, kernel_uncached_img):
        kd = kp.read_bytes()
        assert kd[BOREALIS_ID_KERNEL_OFFSET : BOREALIS_ID_KERNEL_OFFSET + SECTOR_SIZE] == expected_id_block, (
            f"Kernel {kp} missing matching Borealis ID block"
        )

    # Verify with sfdisk and parted
    sfdisk_out = run_tool("sfdisk", ["-V", str(img_path)])
    sfdisk_dump = run_tool("sfdisk", ["-d", str(img_path)])
    parted_out = run_tool("parted", ["-s", str(img_path), "unit", "s", "print"])
    print(sfdisk_out.strip())
    assert "type=c, bootable" in sfdisk_dump or "type=c," in sfdisk_dump
    assert "type=83" in sfdisk_dump
    assert "type=7" in sfdisk_dump
    assert "Partition Table: msdos" in parted_out

    # Verify P1 (FAT32), P3 (FAT32), and P4 (exFAT) with fsck.vfat / fsck.exfat
    with tempfile.TemporaryDirectory() as td:
        for name, start, length, tool, extra in [
            ("p1_boot.fat32", P1_START, P1_LEN, "fsck.vfat", ["-n"]),
            ("p3_rec.fat32", P3_START, P3_LEN, "fsck.vfat", ["-n"]),
            ("p4_files.exfat", P4_START, P4_INIT_LEN, "fsck.exfat", ["-n"]),
        ]:
            slice_path = Path(td) / name
            with img_path.open("rb") as src, slice_path.open("wb") as dst:
                src.seek(start * SECTOR_SIZE)
                remaining = length * SECTOR_SIZE
                while remaining > 0:
                    chunk = src.read(min(remaining, 1024 * 1024))
                    dst.write(chunk)
                    remaining -= len(chunk)
            out = run_tool(tool, [*extra, str(slice_path)])
            print(f"  {tool} ({name}): OK — {out.strip().splitlines()[-1]}")

    print("=== Self-verification PASSED (sfdisk, parted, fsck.vfat x2, fsck.exfat, VaultFS, Borealis ID) ===")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build FlowOS 2 Borealis 4-partition MBR image")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--wifi-fw", type=Path, default=None)
    ap.add_argument("--output", type=Path, default=None)
    ident = ap.add_mutually_exclusive_group()
    ident.add_argument("--seed", type=str, default=None, help="Optional deterministic seed for image ID")
    ident.add_argument("--identity-file", type=Path, help="Canonical bootstrap ID hex for compatible OTA releases")
    args = ap.parse_args()

    root = args.root.resolve()
    wifi_fw = args.wifi_fw if args.wifi_fw else root / os.environ.get("FLOW_WIFI_FIRMWARE_DIR", "firmware/test-supplicant")
    if not wifi_fw.is_absolute():
        wifi_fw = root / wifi_fw
    out_img = args.output if args.output else root / "build/flowos-pi4.img"
    if not out_img.is_absolute():
        out_img = root / out_img

    kernel_img = root / "build/kernel8.img"
    kernel_uncached = root / "build/kernel8-uncached.img"
    config_txt = root / "build/bootfs/config.txt"
    flowwifi_bin = root / "build/bootfs/flowwifi.bin"
    boot_fw_dir = root / "firmware/boot"

    # Production OTA successors inherit the exact bootstrap image lineage.
    # A fresh random ID would break the existing drive identity checks.
    if args.identity_file is not None:
        id_block = bytes.fromhex(args.identity_file.read_text())
        if len(id_block) != SECTOR_SIZE:
            raise ValueError("OTA identity must be exactly one sector")
        id_lo, id_hi, disk_sig = struct.unpack_from("<QQI", id_block, 24)
        p4_serial = struct.unpack_from("<I", id_block, 80)[0]
        if id_block != build_borealis_id_block(id_lo, id_hi, disk_sig, p4_serial):
            raise ValueError("OTA identity is not a canonical fresh bootstrap ID")
        if not id_lo or not id_hi or not disk_sig or not p4_serial:
            raise ValueError("OTA identity contains an invalid zero identifier")
    else:
        if args.seed is not None:
            digest = hashlib.sha256(f"borealis-id:{args.seed}".encode()).digest()
        else:
            digest = os.urandom(32)
        id_lo, id_hi = struct.unpack_from("<QQ", digest, 0)
        id_lo |= 1
        id_hi |= 1
        disk_sig = (struct.unpack_from("<I", digest, 16)[0] & 0xFFFFFFFF) or 0xB0EA1151
        p4_serial = (struct.unpack_from("<I", digest, 20)[0] & 0xFFFFFFFF) or 0xB0EA4444
        id_block = build_borealis_id_block(id_lo, id_hi, disk_sig, p4_serial)

    # Stamp Borealis Build ID into both kernels so running kernel proves boot-drive identity
    stamp_kernel_identity(kernel_img, id_block)
    stamp_kernel_identity(kernel_uncached, id_block)

    # Write helper boot files
    bootfs_dir = root / "build/bootfs"
    bootfs_dir.mkdir(parents=True, exist_ok=True)
    autoboot_path = bootfs_dir / "autoboot.txt"
    recovery_path = bootfs_dir / "RECOVERY.TXT"
    id_file_path = bootfs_dir / "BOREALIS.ID"
    autoboot_path.write_text(AUTOBOOT_TXT)
    recovery_path.write_text(RECOVERY_TXT)
    id_file_path.write_bytes(id_block)

    # Create 353 MiB image
    out_img.parent.mkdir(parents=True, exist_ok=True)
    if out_img.exists():
        out_img.unlink()
    with out_img.open("wb") as f:
        f.truncate(TOTAL_SECTORS * SECTOR_SIZE)

        # Write MBR
        mbr = bytearray(SECTOR_SIZE)
        struct.pack_into("<I", mbr, 440, disk_sig)
        mbr[446:462] = struct.pack("<BBBBBBBBII", 0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, P1_START, P1_LEN)
        mbr[462:478] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x83, 0xFE, 0xFF, 0xFF, P2_START, P2_LEN)
        mbr[478:494] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, P3_START, P3_LEN)
        mbr[494:510] = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x07, 0xFE, 0xFF, 0xFF, P4_START, P4_INIT_LEN)
        mbr[510:512] = bytes([0x55, 0xAA])
        f.seek(0)
        f.write(mbr)

        # Write P2 System (VaultFS + Notes journal header at P2+0, Borealis ID at P2+16)
        f.seek(P2_START * SECTOR_SIZE)
        vault_hdr = b"FLOWVAULT_PI4_V1" + struct.pack("<QQQ", 1, P2_LEN, 512)
        vault_hdr += b"FLOWNOTES_PI4_V1" + struct.pack("<QQQQQ", 1, 1, 5, 4, 1536)
        f.write(vault_hdr)

        f.seek((P2_START + BOREALIS_ID_SECTOR_OFFSET) * SECTOR_SIZE)
        f.write(id_block)

        # Write P4 My Files (initial 32 MiB exFAT with 6 starter folders)
        format_exfat_p4(f, P4_START, P4_INIT_LEN, p4_serial)

    # Populate P1 Boot (FAT32, 128 MiB) and P3 Recovery (FAT32, 128 MiB)
    populate_fat32_partition(
        out_img, P1_START, P1_LEN, "FLOWOS_BOOT",
        boot_fw_dir, wifi_fw, config_txt, flowwifi_bin,
        kernel_img, kernel_uncached, id_file_path, recovery_path, autoboot_path,
    )
    populate_fat32_partition(
        out_img, P3_START, P3_LEN, "FLOWOS_REC",
        boot_fw_dir, wifi_fw, config_txt, flowwifi_bin,
        kernel_img, kernel_uncached, id_file_path, recovery_path, None,
    )

    self_verify_image(out_img, id_block, kernel_img, kernel_uncached)
    print(f"Borealis Image ID : {id_hi:016x}{id_lo:016x}  DiskSig=0x{disk_sig:08x}  P4Serial=0x{p4_serial:08x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
