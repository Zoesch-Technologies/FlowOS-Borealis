# FlowDevNotes — FlowOS 2 Borealis

Updated: 2026-12-30. Shared development handoff for the next generation of native FlowOS. This is an alpha, not a production release. Update these notes after meaningful work, with measured evidence.

## Branches and scope
- `main`: shared Borealis alpha baseline and canonical handoff.
- `raspberry-pi-4`: native BCM2711 AArch64 development.
- `pc-x86_64`: documented PC port starting point; no bootable PC release or verified install yet.
- `raspberry-pi-4-perf-experiment`: isolated graphics/compiler performance candidate. Review and test on real hardware before merging.
- FlowOS-Astral is a separate version and the source of verified compatibility fixes. Do not merge blindly between generations or interfere with the known-working Astral drive.

## Exact alpha 1 evidence
Imported baseline commit `e9ce5662a994752f1753fbc25f7dde4c2ff79ebb`, exact source tree `c8bb0498943db826022846038681b773513aa7ba`.
- AArch64 development image compiled, QEMU Pi 4 full desktop and Settings navigation passed; all 31 integrated native/offline suites and five audio pack checks passed. Kernel address pinned permanently at `0x80000` following confirmed Astral physical boot correction. Firmware config read-back and QEMU USB/no-SD + with-SD boot suite rerun after config-only pin.
- Kernel SHA256: `49304be372d3224c96b3dfabd140acaa54ccc9b3ee43f247874bee3de14873bc`.
- Raw pinned image SHA256: `9bb9d5b81384e40a4155e86696405414a67d046d02af4284c09b01ef90be4b77`.
- Native aurora palette, full-screen boot artwork and motion maps are integrated. Approved 3.5 s celestial hum preview is staged; HDMI autoplay disabled pending actual Pi verification.
- `kernel/borealis_scheduler.flow`: bounded cooperative scheduler with eight slots, fair ready/sleep dispatch and generation handles, 26 checks passed. Linked, but not a preemptive scheduler or replacement for the full event loop; no application isolation yet.
- Borealis physical boot, radio, storage, HDMI audio, GPU acceleration, public HTTPS, secure sign-in, isolation and signed package execution are not qualified. The inherited software framebuffer is not GPU-accelerated.
- Alpha evidence: [verification](verification/borealis/RESULT.md), [development plan](docs/BOREALIS_DEVELOPMENT.md), root README.

## Window performance experiment — handoff first
Owner measured ~15–20 seconds for opening new built-in windows on Astral Pi 4. Target near-instant responsiveness; under one second is a stretch goal, not an achieved physical benchmark.
- Branch `raspberry-pi-4-perf-experiment`, commit `96ae1d1733c757790518f8e9699c64bf394f1c8b`, one commit ahead of Pi baseline. It changes bounded register-oriented fill/copy/channel conversion/alpha-blend spans in compiler and graphics code, without enabling MMU/cache/GPU or changing radio/storage.
- 46 new exact native pixel-span checks plus inherited graphics/view-cache/blit/pulse/application-navigation checks passed.
- Alternating three-run 1920×1080 QEMU medians: Settings 98→57 ms; Calculator 66→21 ms; Notes 76→28 ms; Terminal 68→10 ms; Launcher 71→18 ms; Home after Calculator 667→523 ms; Home after Terminal 769→260 ms. Host wall times are not Pi measurements.
- Read [performance handoff](https://github.com/zoeschlucas-design/FlowOS-Borealis/blob/raspberry-pi-4-perf-experiment/verification/window-performance/README.md) and benchmark logs on that branch. Full 31-suite rerun and physical Pi A/B testing remain before merge. Do not claim 15–20 s problem solved.

## Prioritized milestones
1. **Baseline and speed:** Review the isolated performance branch, measure actual Pi 4 timings (cold/warm opens, input latency, 1080p, RAM/CPU), preserve pixel equivalence and fallbacks. Do not enable blanket cache/MMU without verified mappings, barriers and fault recovery. Investigate VideoCore VI driver/compositing separately.
2. **Networking:** Review Astral's physical boot pin and latest Wi-Fi scan recovery; port only verified compatibility fixes. Native normal WPA2 scan/join, correct DHCP lifecycle, reconnect and real traffic counters; no fake status. Complete trusted time/entropy/certificates, authentic HTTPS, captive portal sign-in (webpage after association) and a real browser path. Existing preview and security foundation are not production connectivity.
3. **Kernel/application runtime:** Evolve cooperative services into real bounded multitasking, memory protection, address spaces, EL0 isolation, capabilities and crash containment; avoid destabilizing the existing desktop.
4. **Native desktop and media:** Preserve crisp responsive UI, theme, animation and familiar controls. Add hardware-backed compositing and media decoding with real proof; validate physical HDMI sound before autoplay.
5. **Durable storage and ecosystem:** Safe persistence/FS recovery, signed package install/update/rollback, genuine marketplace packages (not catalog placeholders). Preserve bundled app recovery, equal optional catalog scope where practical, creative individual app names rather than all prefixed Flow. Use FlowForge tooling.
6. **PC port:** Reuse portable services while building a distinct x86-64/UEFI boot and hardware path. Keep architectures separated, verify actual install/boot on PC.

## Build and verification discipline
Pin Flow compiler commit `90cf4f2` as documented in README; use `FLOW_DIR`, native compiler/hex2bin and QEMU raspi4b. Start with `scripts/build-pi4-image.sh`, relevant targeted checks, then `tests/verify_release_candidate.sh` before release claims. Record exact commit, hashes, command output and separate physical acceptance. Keep generic images free of real Wi-Fi credentials. No public/default production tag until physical tests, trusted transport and recovery gates are satisfied. Do not overwrite the working Astral drive. Use small reviewable changes, preserve native Flow architecture, and update these notes after each meaningful milestone.

## PERF1 OTA pilot candidate (2026-12-31)
Review branch `dot/borealis-perf1-ota-test`, based on Key2 source `8d8757a41b7cb6e4e1548e992ae563dc4e58958d`. Version 2026123103, label `borealis-full-20261231-perf1`. Native window compositor consolidates bounded overlapping damage and presents each frame once, leaving visual output unchanged. Deterministic 12-drag benchmark 161497 → 86395 virtual us (46.5% less emulated execution time), 96/96 WM checks, four pixel-identical full-screen comparisons. 46/46 smaller OTA vectors, 8 host trust/lineage checks, cached and uncached QEMU boots, and on-disk verification passed. Pinned exact Key2 disk lineage for OTA compatibility; signing key unchanged. Full-size release-kernel rehearsal did not finish within 240 seconds; **not approved to publish**. Read [PERF1 verification](verification/performance-ota/README.md) and establish a complete real-size native OTA trial before signing, followed by physical Pi acceptance. Never overwrite the original test drive; use one FlowOS drive at a time. This is an isolated Pi candidate; do not merge to Astral, PC or default branches without review.
Diagnostic follow-up: the full-size updater reaches signature/manifest handling and RAM payload copy, then spends the remaining 120-second test window in the first full SHA-256 pass. Do not disable the hash or rollback checks. Optimize/measure native hash and progress responsiveness, then repeat the exact-payload validation; the existing Key2 client must perform the hash before it can install PERF1.

## PERF2 OTA hash acceleration (2026-12-31)
Review candidate `dot/borealis-perf2-ota-test`, based on PERF1 `c3cb547fc59b7d92a7e48730d532e4dc7b1782cb`. Version 2026123104; `borealis-full-20261231-perf2`. Original stall localized to first full SHA-256 pass. Auditable base ARMv8-A scalar compression intrinsic, 1..256 blocks per call, identical padding and digest, used only for bulk OTA kernel checks; reference remains for manifest, HMAC, TLS and other uses. Deterministic 64 KiB native test 65776→3130 virtual us (21.01x), full 15,135,232-byte digest 707456 virtual us; 59 oracle digests and 6 guard checks pass. Full-size optimized-client rehearsal with disposable key and RAM-backed exact Key2 image passed: tampered kernel rejected, valid data staged exactly, active kernel intact, all other partitions unchanged, FAT32 clean, modeled rollback and commit passed. All 46 OTA / 96 WM / 46 span / 8 host key tests passed; both cached/uncached QEMU boots and four pixel-identical desktop comparisons. Read [PERF2 report](verification/sha256-bulk-ota/README.md). Key2's old installed client still hashes slowly; the optimized client test uses a test-only old-version override, not a verified upgrade through an unmodified Key2. No production signature or live OTA, no physical Pi acceptance or full release gate. Preserve current Key2 drive, spare-only physical testing, obtain actual signed-update and rollback evidence before publishing. Do not change signing key or bypass digest.
