# Borealis PERF2 — bulk SHA-256 OTA candidate (2026123104)

Based on PERF1 review commit `c3cb547fc59b7d92a7e48730d532e4dc7b1782cb`, retaining the compositor optimization, Key2 public signing anchor, canonical disk lineage, layout and A/B safety. Version label `borealis-full-20261231-perf2`.

## Bottleneck and change

The original Key2 native updater timed out on its first full-size SHA-256 verification before touching storage. PERF2 adds a 420-byte scalar AArch64 compression intrinsic, generated from the auditable `compiler/intrinsics/sha256_blocks.S`. It uses only base ARMv8-A integer instructions, consumes at most 256 complete blocks per call, accepts byte-aligned input, and uses the original SHA-256 constants, IV and padding. No optional SHA instruction support, skipped digest, changed signature or altered cryptographic algorithm. Only bulk OTA kernel verification opts into the new path; manifest signature/hash, HMAC, TLS and other consumers retain their existing reference path. The compiler byte sequence was verified against GNU AArch64 assembler output.

## Evidence

- 59 individual digest checks against an independent hashlib oracle and six bounds/guard checks (empty/abc, padding boundaries, unaligned data, 256-block boundary, whole PERF1 and whole PERF2 kernel, and a deliberately tampered kernel).
- Deterministic QEMU raspi4b instruction-count clock, the same 64 KiB workload: reference 65,776 virtual us; bulk 3,130 virtual us, **21.01x**. Full 15,135,232-byte actual PERF2 digest: 707,456 virtual us. Normal QEMU wall timer for full PERF1 was 528,936 us and tampered copy 1,021,337 us; load varied, so wall-time ratios are not offered as a reliable hardware benchmark.
- Full-size test, using exact Key2 353 MiB disk image in RAM, optimized client with test-only older current version and disposable signing key / modeled USB and tryboot: accepted and staged exact 15,135,232-byte PERF2 kernel; rejected one-byte-corrupted full payload; prior slot byte-identical; new slot byte-identical; P1 FAT32 clean; MBR, P2 System, P3 Recovery and P4 My Files unchanged bit-for-bit; modeled unsuccessful trial rolled back to Key2 and modeled successful trial committed PERF2. This is a native modeled storage/firmware test, not physical Pi or production-signed OTA.
- 46/46 existing OTA regression vectors, 96/96 WM checks, 46/46 graphics-span checks, 8/8 key management/lineage checks. Both actual release-form cached and uncached kernels booted to INPUT_LOOP_READY at 1920x1080. Four actual desktop screenshots pixel-identical to PERF1 (including drag).
- 353 MiB raw image self-verified: partition table, P1/P3 FAT32, P4 exFAT, VaultFS, canonical Key2 identity. Recorded SHA256SUMS identifies these exact artifacts; the tested PERF2 payload matches the final cached kernel byte-for-byte.

## Reproduction

Use pinned Flow bootstrap 90cf4f2 and QEMU raspi4b. Build using `scripts/build-pi4-image.sh`. The release gate now requires the extra bulk digest suite against the actual release kernel. Optional assembly/source consistency check: `python3 scripts/check_sha256_intrinsic.py` (GNU AArch64 binutils). Run `python3 tests/verify_sha256_bulk.py --payload build/kernel8.img --icount`; omit --icount for observational wall timers. For the native full-size modeled OTA rehearsal: `python3 tests/verify_real_performance_ota.py . PATH_TO_EXACT_KEY2_DISK build/kernel8.img --optimized-client-test`. It is test-only, imports the optimized client, overrides the version only for the modeled test kernel, and uses a disposable test key. The actual packaged candidate's OTA version remains 2026123104. No real disk or live endpoint is written.

## Release boundary

The tested optimized client is **PERF2**, not the original installed Key2 updater. Key2 still runs the original slow digest until it successfully boots an updated kernel. Never bypass hashing to accelerate that first update. If Key2 is already installed, the initial upgrade may take a long time; its full-size rehearsal with the old hash remains inconclusive. A separate fresh PERF2 hardware-test image can be booted from a spare drive, but do not overwrite the existing Key2 drive or connect both because the lineage is intentionally identical. Physical timing, networking, real tryboot and rollback, full release gate (now 22 suites), protected runner, production signature and publication are not complete. No live manifest has been published.
