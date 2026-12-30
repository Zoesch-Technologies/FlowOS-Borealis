# FlowOS 2 Borealis — Partition Layout, First-Boot Expansion, Recovery & Flashing

## 1. Fixed 4-Partition MBR Layout (Raspberry Pi 4 USB Boot)

New FlowOS 2 Borealis USB drives use an **MBR** partition table with strict **1 MiB (2048-sector) alignment** on 512-byte sectors for maximum Raspberry Pi 4 USB-boot compatibility. Never convert or modify an existing FlowOS-Astral or Candidate 12 drive.

| Partition | Name | MBR Type | Active | Start LBA | Sectors | Initial Size | Filesystem | Purpose |
|---|---|---|---|---:|---:|---:|---|---|
| **P1** | Boot (`FLOWOS_BOOT`) | `0x0C` | Yes (`0x80`) | `2048` | `262,144` | **128 MiB** | FAT32 | Pi 4 boot firmware (`start4.elf`, `fixup4.dat`, `bcm2711-rpi-4-b.dtb`), `config.txt`, `autoboot.txt`, `kernel8.img`, `kernel8-uncached.img`, Wi-Fi firmware, `BOREALIS.ID`, `RECOVERY.TXT` |
| **P2** | System | `0x83` | No | `264,192` | `131,072` | **64 MiB** | VaultFS | `FLOWVAULT_PI4_V1` + `FLOWNOTES_PI4_V1` Notes journal (`P2+0..8`) and `FLOWBOREALIS_ID1` disk identity/expansion state block (`P2+16`) |
| **P3** | Recovery (`FLOWOS_REC`) | `0x0C` | No | `395,264` | `262,144` | **128 MiB** | FAT32 | Known-good copy of all Pi 4 boot files and both kernels |
| **P4** | My Files (`My Files`) | `0x07` | No | `657,408` | `65,536` (initial) | **32 MiB** (initial) | exFAT | User files with starter folders: `Documents`, `Pictures`, `Music`, `Videos`, `Downloads`, `Desktop`. Expands on first boot to fill the drive (up to MBR's 2 TiB limit). |

- **Total flashable image size**: `722,944` sectors = **353 MiB**.
- **Kernel growth headroom**: Both Boot (P1) and Recovery (P3) currently use ~32.6 MiB (~95 MiB free each, ~4x headroom).
- **Backward compatibility**: `kernel/vault_notes_pi4.flow` locates P2 dynamically by validated MBR partition table + VaultFS header, supporting both the Borealis 4-partition layout (P2 at LBA `264,192`) and the legacy 2-partition Astral/Alpha layout (P2 at LBA `133,120`).

## 2. First-Boot P4 ("My Files") Expansion & Safety

Implemented in Flow in `kernel/borealis_expand_pi4.flow`.

### Strict Refusal Gate (Zero-Write Fail-Closed)
Expansion runs on first start **only** when every check passes; if any check fails, FlowOS changes **nothing** and continues with the small P4:
1. Exclusive boot USB drive (single USB Mass Storage device, no SD conflict).
2. Exact expected Borealis 4-partition MBR (P1/P2/P3/P4 types, alignment, order, and P4 last).
3. Valid P2 VaultFS + Notes header.
4. Valid `FLOWBOREALIS_ID1` block at `P2+16` (CRC32 verified) whose 128-bit `image_id` and MBR disk signature match the **running kernel's own embedded Build ID** (stamped at physical `0x00EEF000`), proving this drive is the exact Borealis image that booted the Pi.
5. P4 is untouched (exact initial 32 MiB exFAT volume serial, length, bitmap, 6 empty starter folders, zero user files) — or `expansion_state == 1` (resuming an interrupted expansion).
6. Nothing exists beyond initial P4 (LBA 1 blank / no GPT header, trailing sectors after `722,944` blank, end-of-disk / backup GPT sectors blank).

### MBR 2 TiB Limit
Drives larger than 2 TiB (`READ CAPACITY(10) == 0xFFFFFFFF`) are safely capped at `4,294,965,248` sectors (`0xFFFFF800`, the largest 1 MiB-aligned sector count strictly below `2^32`), so all 32-bit MBR and SCSI `READ(10)`/`WRITE(10)` LBAs stay valid without overflow.

### Build Setting, Timeout & Boot Progress
- **Single build setting:** Controlled by `BOREALIS_ENABLE_P4_EXPAND` in `scripts/build-pi4-image.sh` (selects `kernel/expand_mode_enabled.flow` or `kernel/expand_mode_disabled.flow`; default `1` — enabled because all verification stages pass). Setting `BOREALIS_ENABLE_P4_EXPAND=0` leaves P4 at 32 MiB with zero writes (`expand_reason=11`).
- **Hard 5-second wall-clock timeout:** `pi borealis expand p4` enforces a 5-second deadline via `pi timer us`. If a drive stalls or stops answering, expansion aborts cleanly (`expand_reason=10`), clears write authorization, and lets desktop boot proceed without hanging.
- **Visible progress:** Displays `Storage: Preparing My Files partition` on the boot splash before running storage prep/expansion.

### Crash-Safe Write Order (42 Sector Writes)
1. **Journal intent**: Write `expansion_state = 1` and target P4 sector count to `P2+16` + `SYNCHRONIZE CACHE(10)`.
2. **Format P4 exFAT**: Zero stale initial 32 MiB metadata sectors, write FAT, Allocation Bitmap, Up-case Table, Root Directory + 6 empty starter folders, Backup Boot Region (`12..23`) + `SYNC`, then Main Boot Region (`0..11`) + `SYNC`.
3. **Update MBR**: Single atomic 512-byte write to LBA 0 updating only P4's sector count (preserving P1, P2, P3, disk signature, and `0x55AA`) + `SYNC`.
4. **Mark complete**: Write `expansion_state = 2` to `P2+16` + `SYNC`.

A power cut at any step leaves P1 (Boot), P2 (System + Notes), and P3 (Recovery) untouched and bootable, and the next boot either sees expansion already finished or safely repeats from Step 2.

## 3. Recovery (Verified Raspberry Pi 4 Firmware Behavior)

Checked against official Raspberry Pi documentation (`config_txt.html` and `raspberry-pi.html`):
- **What Pi 4 firmware supports**:
  - `autoboot.txt` in Partition 1 (`FLOWOS_BOOT`) natively supports `boot_partition=<N>`, `tryboot_a_b=1`, and `[all]` / `[none]` / `[tryboot]` conditional filters.
  - Both P1 (`FLOWOS_BOOT`) and P3 (`FLOWOS_REC`) are FAT32 and contain `start4.elf`, so the Pi 4 EEPROM classifies both as bootable.
  - `os_prefix` only checks file existence inside one partition; `include` pulls in extra config files.
- **What Pi 4 firmware does NOT do automatically**:
  - Pi 4 firmware does **not** automatically detect a corrupt or crashing `kernel8.img` on P1 and fail over to P3. `tryboot` is a one-shot flag for testing an update before committing.
- **Working Manual Recovery Routes (iPhone Files app + USB adapter, or any computer)**:
  1. **One-line switch**: Edit `autoboot.txt` on `FLOWOS_BOOT` and change `boot_partition=1` to `boot_partition=3`. Save, eject, and boot the Pi 4 from `FLOWOS_REC`. Notes (P2) and My Files (P4) remain intact.
  2. **Copy-back restore**: Copy `kernel8.img`, `kernel8-uncached.img`, `config.txt` (and `start4.elf`/`fixup4.dat` if damaged) from `FLOWOS_REC` onto `FLOWOS_BOOT`.
  3. **Uncached kernel fallback**: Change `kernel=kernel8.img` to `kernel=kernel8-uncached.img` in `config.txt`.

## 4. Read-Only Partition Overview API (Settings & Files)

Provided in `kernel/borealis_partitions_pi4.flow`:
- `pi part probe overview (xst, ov)` reads real MBR geometry and real filesystem free space (FAT32 FSInfo for P1 & P3, VaultFS header for P2, exFAT Allocation Bitmap for P4).
- Read-only getters: `pi part overview valid`, `layout`, `count`, `disk bytes`, `expand state`, `expand reason`, and per-partition `pi part entry name id`, `fs kind`, `total bytes`, `free bytes`, `used bytes`, `free valid`, `start lba`, `sectors`.
- Contains **zero** format or delete controls.

## 5. Flashing a New Borealis USB Drive (iPhone + Pi 4)

- **Plainly: writing a raw `.img` file to a USB drive cannot be done from an iPhone alone.** iOS Files can read and edit files on FAT32/exFAT partitions once flashed (which is why `autoboot.txt` recovery and copying files on `My Files` work on iPhone), but iOS does not allow apps to write raw partition tables / disk images to a USB stick.
- **How to flash with no personal laptop/PC**:
  - **Option A — Using your Raspberry Pi 4 with Raspberry Pi OS** (if you have a spare microSD card with Raspberry Pi OS): boot Pi OS on the Pi 4, plug in the **new** blank USB drive (not your Astral drive!), download `flowos-pi4.img`, and flash it with Raspberry Pi Imager (Use custom image) or `sudo dd if=flowos-pi4.img of=/dev/sdX bs=4M status=progress conv=fsync`.
  - **Option B — Using one of your Windows Server 2025 machines (Pixel or Glitch) or any Windows/Mac/Linux PC**: download `flowos-pi4.img`, open **Raspberry Pi Imager** (or **balenaEtcher** / **Rufus** in DD Image mode), pick the **new** USB drive (double-check it is NOT your Astral drive), flash `flowos-pi4.img`, safely eject, plug into the Pi 4, and power on. First boot will expand `My Files` automatically.

## 6. Older USB Drives and QEMU Storage Limitation

Borealis is intended to boot from USB. On an older two-partition USB drive (P1 FAT32, P2 type `0x83`, P3/P4 empty), Files shows **"This drive has no My Files space yet"** and Settings > Storage shows **"Older FlowOS drive"**. The existing partitions and data are preserved. `tests/verify_borealis_legacy_usb.py` checks this through the USB block-layer and overview paths using a separate test-only kernel.

In QEMU, the emulated SD card shares the Arasan controller, which Wi-Fi resets, so Files can lose access to that SD card. This is a known simulator limitation. Do not add SD re-initialization to work around it: on a real Raspberry Pi 4, that controller belongs to Wi-Fi, and re-initializing it could break Wi-Fi.

## 7. My Files Expansion Refusal Reasons

Settings > Storage displays the cached reason for a four-partition drive.

| Code | Source condition | Settings message |
|---|---|---|
| 0 | No refusal | No refusal notice |
| 1 | Boot USB drive is not exclusive | Connect only one FlowOS drive, then restart. |
| 2 | Drive cannot be opened or read, sector size/capacity is unsuitable, or staging memory is unavailable | The drive did not respond as expected. |
| 3 | Unexpected partition layout, including an extra partition | The drive's partition layout is not what FlowOS expected. |
| 4 | System/VaultFS header cannot be read or is invalid | FlowOS could not verify the System area. |
| 5 | Borealis identity is unreadable, does not match the running kernel, or has an invalid state | This drive does not match the running FlowOS version. |
| 6 | MBR disk signature differs from the Borealis identity | The drive's identification does not match its partition table. |
| 7 | My Files was used or differs from its initial filesystem | My Files has already been used, so its existing data was preserved. |
| 8 | Data found at checked locations outside My Files, including GPT locations | Other data exists beyond My Files and was preserved. |
| 9 | Expansion write failed | Writing to the drive failed. Keep your data backed up and check the drive. |
| 10 | Expansion timed out | The drive did not respond as expected. |
| 11 | Expansion disabled in this build | Automatic expansion is turned off in this version. |

The check after My Files samples selected sectors: LBA 1, the first 16 sectors after the initial My Files partition, the first sector at 1 MiB and 2 MiB beyond it, and four sectors near the end of the usable disk. It does not scan every sector of a previously used drive. Back up any data before writing a new image to a reused USB drive.
