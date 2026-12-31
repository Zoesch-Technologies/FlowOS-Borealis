# Borealis PERF1 (2026123103) — OTA hardware-test candidate

Based on exact Key2 source commit `8d8757a41b7cb6e4e1548e992ae563dc4e58958d`.
The new version label is `borealis-full-20261231-perf1`. The signing anchor is unchanged.

## Engine changes
- Overlapping damage rectangles are consolidated before repaint only when the bounding-box area is no greater than their independent areas. The queue remains bounded at 32, and costly bounding boxes stay separate.
- Damage is composited before a single firmware page flip. Both pages receive the changed rectangles, and the existing bounded-copy fallback remains if firmware rejects a flip.
- A bootstrap identity mismatch was discovered while preparing the OTA payload: a newly generated disk ID would no longer match the existing Key2 disk. The canonical Key2 sector is pinned and validated during image creation and signing. The kernel and original Key2 P2 identity sector match exactly. No signing secret is stored here.
- A/B update safety is unchanged, and the signing helper rejects a mismatched lineage.

## Verified
- Full native WM test suite: **96/96** (83 existing and 13 added). Candidate and baseline harnesses ran the same 12-drag workload:
  - QEMU 10.0.13 deterministic instruction-count clock, alternating three repetitions each.
  - Baseline 161,497 virtual microseconds, candidate 86,395 virtual microseconds, each repeated exactly.
  - 46.5% less virtual execution time / 1.87x speedup. These numbers are *not* physical Pi wall times. Uncontrolled wall time varied and is not used to make a performance claim.
- Actual full cached Key2 and PERF1 kernels booted to interactive 1920x1080 double-page desktop; four exact before/after screenshots (desktop, Notes, Notes+Terminal, dragged window) contain zero different pixels. Drag screenshot differs from pre-drag, confirming the move occurred. PERF1 uncached fallback also booted.
- OTA vectors: 46/46 with disposable test key and modeled USB/tryboot (includes A/B, corrupted/downloaded signatures, low space, interruption, rollback and commit).
- Key management and lineage guards: 8/8.
- Both FAT32 partitions, exFAT, partition layout, system headers and exact Key2 lineage verified; SHA256SUMS identifies the actual locally built artifacts.

## Reproduction
Use the pinned Flow compiler 90cf4f2 and QEMU raspi4b. Compile both WM harnesses from original Key2 and PERF1 using `tests/verify_borealis_wm.sh`. For Key2 inject the identical 12-drag benchmark section from the candidate vectors (before `BOREALIS_WM_DONE`), retaining the original compositor. Run `tests/benchmark_borealis_compositor.py BASELINE_HARNESS CANDIDATE_HARNESS` to repeat the alternating deterministic measurement. This is measured instruction-proportional virtual time, not measured physical latency.
`tests/verify_real_performance_ota.py KEY2_CHECKOUT KEY2_RAW_DISK PERF1_KERNEL` runs the existing Key2 updater in a test-only native harness with a disposable signer, the full-size candidate, and a RAM-backed copy of the exact Key2 image. It never writes to physical storage or publishes a manifest.

## Release status
No live OTA manifest, production signature, full 21-suite release gate, or physical Pi acceptance claimed. The protected release workflow is still gated by its existing owner approval, release runner, Cloudflare scoped token, and hardware check. A Key2 bootstrap has to be physically tested and connected before a real OTA upgrade. Use one FlowOS boot drive at a time; the original Key2 updater selects the first recognized Boot partition. A fresh PERF1 image is for a separate spare drive only, never overwrite your Key2 installation to test the OTA. Leave recovery intact.

The full-size rehearsal did not reach its completion marker within 240 seconds. Its lineage and native harness build passed, but actual install/rollback are **inconclusive**. See `full-size-ota.txt`. This intentionally blocks a signed/live release, despite the successful small-payload tests. Observe the SHA-256, storage stages, and updater responsiveness during the next run.

A second, test-only instrumented Key2 rehearsal reached disk scan, signed-manifest verification, and complete payload RAM copy, then remained in the **initial full-payload SHA-256 verification** for the remainder of its 120-second diagnostic window. No FAT staging was reached. See `full-size-diagnostic.txt`. This localizes the observed emulator delay, not a proven hardware failure. Investigate native hashing performance and bounded progress reporting, without bypassing digest checks. Key2 itself performs this verification before installing PERF1.
