# Borealis 2.0.0-alpha.1 initial native development build
- Native AArch64 development image compiled and packed successfully.
- Final kernel passed all 31 integrated native/offline suites (including the
  26-check scheduler) and five audio pack tests; see full-regression.log.
- Following real Astral user's config-only boot correction, Borealis now pins
  kernel_address=0x80000. Exact kernel bytes unchanged, FAT32 config read-back
  and fresh USB/no-SD and with-SD QEMU boot suite passed (pinned-boot.log).
- Boot and desktop captured from actual QEMU native kernel. 3.5s 1080p MP4
  preview decodes actual packed motion maps with inherited celestial hum.
- Physical timing/HDMI autoplay remain unverified; autoplay disabled.
- Scheduler linked but does not replace existing event loop yet.
- Inherited radio scanning has an unresolved physical issue in Astral; do not
  call Borealis production-ready. Real GPU acceleration, browser, isolation,
  package execution, hardware acceptance and PC builds remain development gates.
- No credentials, Notes journal slots empty. Do not overwrite a working drive.
