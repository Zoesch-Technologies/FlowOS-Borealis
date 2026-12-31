# Borealis OTA hardware-test candidate

Based on borealis-ota at b3ff3a146bf8c4f993281360f609c2a3c7a1759d.
This is a native FlowOS Pi 4 bootstrap, not a certified production release.

## Corrections
- Raspberry Pi SET_REBOOT_FLAGS property 0x00038064, GET 0x00030064, NOTIFY_REBOOT 0x00030048; confirm firmware ACK and read-back before reboot.
- Refuse installation when pending or boot config and state disagree. Copy to independently allocated inactive slot, verify read-back, and retain the active slot.
- Limit kernel size to the reserved loading region; clarify Wi-Fi-only OTA and reset-dependent fallback.
- Require matching production signing key, version, label, artifact hash, full release verification for live publishing; verify remote versioned artifact before publishing manifest.
- Ephemeral test signing keys, simulated mailbox, cross-platform QEMU test transport.

## Actual checks
- Native Flow compiler 90cf4f2; QEMU 10.0.13.
- 46 native OTA checks passed, including signature/tamper/downgrade, mocked firmware ACK, A/B writes and read-back, one injected write interruption, state mismatches and persistent settings. Tests use a disposable public key in test kernel only.
- 5 QEMU UI end-to-end checks passed (including settings toggle, offline error, dark/light screenshots).
- Cached and uncached release-form kernels reached INPUT_LOOP_READY in QEMU.
- Boot, System, Recovery and My Files partition and consistency checks passed.
- Production image SHA-256: ffb6345483d7a4f697dc2b7b521f93ba68efb430638db7cd25b93370a6c406c8
- Cached kernel SHA-256: a0c99f8a2440585c660e13093e3bb827f89627ff06ac807586ee3bb70837c38e
- Uncached kernel SHA-256: 4e3ce69c90af02246deaecfda89290e355658218d0415d94ac51e760f273ebe3

## Still required
Live OTA worker health responded, but /manifest.json returned 404 over HTTP and HTTPS. No production key was accessed, no release published, no physical Pi trial boot or Wi-Fi verified. HTTP payload is signed but not encrypted. Full 21-suite release gate remains pending. Rollback relies on reset after trial failure; a hung kernel is not guaranteed to reset. Power-loss tests are limited and not a guarantee for every interruption. Test on a spare USB, retain existing boot media. Publish only after full release gate, physical Wi-Fi and A/B trial/fallback verification, and signing with the original trusted P-256 key in its secure environment. If key is unavailable, rotate trust explicitly before public rollout.
