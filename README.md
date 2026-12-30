# FlowOS 2: Borealis
Native Flow operating system, next-generation development for Raspberry Pi 4 (4 GB).

Borealis branches from the exact Astral integrated source snapshot, not from the
older GitHub main. Astral remains a separate release track and its physically
verified Candidate 12 remains the rollback. This repository is **development
only**, not a production release.

## Initial goals
- Native cooperative service dispatch first; then timer-driven, isolated
  multitasking, address spaces, application ABI and capability checks.
- GPU-backed compositing and hardware media decoding, measured on the Pi 4.
  The inherited framebuffer is software-rendered; no acceleration is claimed.
- Trusted HTTPS/authentication, captive portals, network recovery.
- Durable storage and signed package installation, update and rollback.
- Borealis aurora palette and startup, keeping familiar desktop controls.
- Shared interfaces for future x86-64 desktop support.

## Initial implementation
`kernel/borealis_scheduler.flow` is a bounded native service scheduling core.
It is compiled into the development image; its API is not yet wired as a
replacement for Astral’s event loop. Independently tested with native AArch64
code in QEMU raspi4b. It is not preemptive, not an EL0 process scheduler, and
does not isolate applications.

Build instructions are inherited from Astral. Pin Flow compiler commit
`90cf4f2`. Set `FLOW_DIR` to that checkout with its native compiler and hex2bin
host helper. Install QEMU 10 with raspi4b, mtools, dosfstools, Python/Pillow.
`bash scripts/build-pi4-image.sh` and then
`bash tests/verify_borealis_scheduler.sh` (with `QEMU_PI4` if needed).
The historical Astral verification logs are reference evidence only; do not
treat them as a test result of Borealis. See docs/BOREALIS_DEVELOPMENT.md.

Keep generic images free of credentials. Third-party firmware is distributed
with its existing license notices. No underlying Linux kernel is introduced.
