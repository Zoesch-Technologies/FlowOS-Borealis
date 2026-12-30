# Borealis development gates
Base source ZIP SHA-256: b8f9c03b811540852dd5e7359c3dd505db09c42eddb4f5d64a23fb16a473f17b.
Do not merge these changes into Astral or label the Borealis image a release.
Astral's exact previously delivered image is separate.

## Milestones
1. Native scheduler: bounded round-robin, service ID validation, deadline sleep,
   generation-tagged handles and stale handle denial. Native isolated QEMU
   vector suite; integrate with actual nonblocking trusted state-machine steps.
2. User processes: enforce memory maps, EL0 entry/return, fault isolation,
   capabilities, scheduler and timer/interrupt lifecycle. No arbitrary packages
   run until the boundary is demonstrated.
3. Desktop: select Aurora palette; keep accessible contrast and input focus;
   native Pi hardware GPU bring-up, CPU fallback and framebuffer regression.
4. Internet: verified entropy and clock, trust store, real TLS, DNS, TCP,
   network recovery, then captive portal and browser UI. No credential transport
   before the prerequisites pass.
5. Storage and packages: crash-safe files/folders, import/export, signed
   updates, transactional rollback and clean migration. Re-test physical disk.
6. Cross-platform: portable service interfaces and separate Pi / x86 targets;
   prove each on real hardware. Never claim Pi results certify x86.

Release requires all applicable automated and physical gates. Use a spare
drive; do not upgrade or overwrite the user's working Astral image.
