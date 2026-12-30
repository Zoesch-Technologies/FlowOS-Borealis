# FlowOS-Pi read-only USB storage integration

The native xHCI module recognizes one alternate-zero USB Mass Storage class 8,
SCSI transparent subclass 6, protocol 0x50 (BOT) interface with bulk IN and
bulk OUT endpoints. It configures both endpoint contexts during ordinary xHCI
enumeration. This is separate from the existing HID interface path; no data
transfers occur until the Files app calls the open operation. Existing HID
events consumed during synchronous storage commands are retained in the
software queue. The USB boot firmware and PCIe code are unchanged.

## Source integration

Add `kernel/usb_msc_pi4.flow` and `kernel/fat32_usb_pi4.flow` immediately after
`kernel/usb_xhci_arm64_full.flow` in the kernel build concatenation. Copy the
isolated versions of that driver and both new files. The full driver patch
adds only BOT interface discovery and endpoint binding to enumeration.

Pass the initialized xHCI controller state pointer (normally 33558528).
All APIs are synchronous, one outstanding storage request at a time; do not
call them before xHCI init succeeds. Use only dedicated app output memory.

* `pi usb files open(xst)` returns 1 if LUN0 READ CAPACITY(10) reports 512-byte
  blocks and MBR partition 1 FAT32 mount succeeds. Returns 0 otherwise.
* `pi usb files scan root(xst, output, max_entries)` returns up to 64 complete
  32-byte FAT short-name directory records. Caller must allocate
  `max_entries*32` bytes. A return of zero can mean empty directory or failure.
* `pi usb files scan dir(xst, cluster, output, max_entries)` works identically
  for an explicit valid directory cluster. Dot entries, volume labels,
  deleted records, and LFN records are skipped.
* `pi usb fat dir cluster(record)` returns the combined 28-bit cluster.
* `pi usb fat le32(record+28)` returns the byte size.
* `pi usb files read(xst, cluster, file_bytes, out, max_bytes)` copies the
  specified file prefix up to 64 KiB and returns the exact copied count or 0
  on any failure. Use only after explicit file selection, never auto-read
  boot credentials or other sensitive contents. No file is written.
* `pi usb disk read sector(xst,lba,dst)` reads exactly 512 bytes after disk
  open. Intended for kernel storage APIs, not arbitrary application pointers.

Records carry name[11], attributes byte at +11, high cluster at +20, low
cluster at +26, file length at +28. Directory entries require attribute bit
0x10 to enter. Long filename support is not implemented.

## Memory / statuses

Controller storage state occupies xst+3072..3327. FAT state xst+3328..3583;
sector scratch xst+3584..4095. DCBAA starts at xst+4096 and is untouched.
Bulk rings and data page are allocated as three pages within the original
validated 32–48 MiB DMA arena, below the xHCI scratch area limit. The data
page carries a 31-byte CBW, 13-byte CSW, one data sector and a CPU-only
visited-cluster list. No shared Wi-Fi or UI workspace is used.

Key fields (absolute offsets from xst):

* +3072: mass-storage bound flag
* +3160: capacity ready flag
* +3168: last LBA
* +3176: block size
* +3184: BOT status (1=bound, 2=capacity ready, 3=sector read OK,
  10=TUR failed, 12=unsupported sector size, 20=CBW transfer,
  21=data transfer, 22=CSW transfer, 23=invalid CSW,
  24=SCSI command failed, 26=unsupported command)
* +3192: last xHCI completion code (0 if timeout)
* +3200: actual byte length of last bulk transfer
* +3240: transport blocked (if recovery cannot prove the endpoints safe)
* +3328: FAT mounted flag
* +3400: FAT status (1=mounted, 2=list OK, 3=read OK, 10=invalid MBR,
  11=invalid BPB, 12=sector I/O failure, 13=invalid or cyclic cluster chain,
  14=bounded scanning limit reached)

Transport error recovery is limited to two attempts: BOT class reset,
clear both endpoint halts, stop/reset their xHCI endpoint rings and set
their dequeue pointers. Failed recovery blocks storage rather than resetting
the whole controller or risking DMA reuse. The BOT wrapper allowlists only
TEST UNIT READY, REQUEST SENSE, INQUIRY, READ CAPACITY(10), READ(10).
It contains no WRITE(10), FORMAT, erase, or raw arbitrary-CDB API.

## Verified tests

Build the native compiler using normal FlowOS script; run:
```
FLOW_DIR=/workspace/flow-clean QEMU_PI4=qemu-system-aarch64 bash tests/verify_hid_vectors.sh
FLOW_DIR=/workspace/flow-clean QEMU_PI4=qemu-system-aarch64 bash tests/verify_usb_fat32.sh
```
Existing 36 HID/PCIe fixtures plus 26 BOT fixtures = 62 passing; 19 FAT32
sector/metadata/file-length/cycle/bounds tests pass. QEMU raspi4b does not
emulate VL805 PCIe, so BOT transfer events are synthetic DMA fixtures and
FAT sectors are sparse, in-memory synthetic sectors. No user flash drive
contents or credentials were accessed. The current code needs physical Pi4
testing for storage enumeration, capacity and FAT32 readability. It supports
only the first matched BOT interface, not multiple drives, UAS, GPT, exFAT,
4K logical sectors, LFN reconstruction, persistence or file writes.

## Optional dedicated Notes persistence

Generic Files and BOT commands remain read-only. A separate Notes-only
write path accepts only an explicit app commit after verifying the exact
FlowOS MBR partition layout and versioned, reserved Notes layout marker in
the dedicated VaultFS header. Older volumes with no marker fail closed.
The build script must append:

```python
vault_hdr += b"FLOWNOTES_PI4_V1" + struct.pack("<QQQQQ", 1, 1, 5, 4, 1536)
```

to its current 40-byte partition2 header, and correct the outdated
partition-count comments to the actual 129024 sectors. The p2 header itself
is never written by the running kernel.

Add `kernel/vault_notes_pi4.flow` after FAT32 in the kernel source list.
The Notes state is xst+2816..3071 (after deferred event queue, before BOT
state). It allocates one extra 4KiB staging page via the pre-existing
32–48MiB arena. User text is bounded to 1536 bytes.

* `pi usb notes load(xst,dst,maxbytes)` returns -1 for no valid record or
  error, 0 valid empty, positive exact saved byte count. Caller must allocate
  maxbytes (0..1536) and inspect status on -1. No writes.
* `pi usb notes commit(xst,src,nbytes)` returns 1 only after a confirmed
  SCSI write, cache synchronization and reread validation; 0 on error.
  Caller must provide dedicated app memory outside driver staging and invoke
  only from an explicit Save action. No silent truncation or automatic write.
* +2824: Notes status (1 validated,2 absent,3 loaded,4 saved,10 invalid
  MBR/capacity,11 missing/mismatched marker,12 I/O,13 corrupt or ambiguous,
  14 size,15 write/sync failure,16 readback invalid). +2832 generation;
  +2840 active slot LBA.

Two four-sector slots at VaultFS relative sectors 1..4 and 5..8 each hold a
header and three 512-byte payload sectors. Full CRC32 binds metadata and
padded payload. Newest valid generation wins; torn/CRC-failed records fall
back to the other valid record. To prevent a stale header becoming valid
again during an interrupted write, an inactive nonblank header is cleared,
synced and verified before touching its payload. The three inactive payload
sectors are written, synced and verified before committing the header last,
then synced and reread in full. The prior active slot is never written.
Equal generations and both nonblank corrupt headers fail closed. If final
flush fails after header write, the new note may have reached the device,
but commit still returns 0 because durability is unconfirmed.

The restricted WRITE(10) and SYNCHRONIZE CACHE(10) path enforces exact
reserved LBAs, verified volume and explicit transaction intent. It refuses
MBR, FAT boot volume, VaultFS marker and any unrelated LBA. No formatting,
arbitrary write API, or unattended persistence. Actual physical support for
SCSI cache sync is unverified; if USB flash firmware rejects it, a save is
reported as unconfirmed rather than silently weakening the durability rule.

Native regressions after Notes addition: 75 HID/BOT packet/event/bounds
assertions, 19 FAT32 fixture assertions, 31 RAM-backed Notes assertions
including CRC standard vector, max-length, empty, no-write loads,
interrupted sync, corrupted payload/readback, torn header, old header and
MBR mismatch rejection. Also created a clean mformat scratch disk and
verified its actual 512-byte/1-sector cluster FAT32 BPB matches native
mount expectations. No physical drive or private credentials were used.

```
FLOW_DIR=/workspace/flow-clean QEMU_PI4=qemu-system-aarch64 bash tests/verify_vault_notes.sh
```

### Notes removable-media safety gate

Notes load/commit and each write/sync require exactly one observed alternate-zero
MSC/BOT interface, directly connected to a stable root port, and a configured
xHCI slot context matching that port. Malformed or truncated configuration,
multiple BOT interfaces, any root USB connectivity change after enumeration
(including an unenumerated SuperSpeed hotplug), or disconnect/reconnect of the
bound root port blocks Notes until reboot. The root-port mask is captured after
initial enumeration, with initial connect-change bits acknowledged before
scanning. Later checks inspect current port connectivity and change bits before
each Notes write; storage invalidates capacity, FAT mount, and write intent if
the bound port becomes stale. A hub child cannot safely be tracked by this
driver, so Notes persistence requires a directly connected storage device.

Read-only Files may still show metadata from the first matching bound FAT32
volume when another BOT interface is present, but it must be labeled as such.
Notes status 17 means an ambiguous, unstable, hub-connected, or stale topology.
Additional storage offsets: +3264 observed BOT count (saturates at 2), +3272
bound root port, +3280 direct flag, +3288 sticky stale flag, +3296 topology
uncertainty, +3304 sealed boot connectivity mask, +3312 topology seal flag.
Final synthetic counts: 96 HID/BOT/safety, 19 FAT32, 35 Notes. These fixtures
specifically reject a second matching device, unseen root-port SS hotplug,
hub child, malformed config, changed/stale slot, and replug without reboot.
