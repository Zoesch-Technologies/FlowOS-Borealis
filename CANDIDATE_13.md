# FlowOS 1 Astral — Integrated Pi 4 candidate 13

Known working C12 is separate: owner physically verified native USB flash boot,
keyboard input, mouse movement, WPA2 authentication, DHCP, DNS and TCP443 probe.
This candidate preserves the successful radio initialization and native HID
path, then adds the following separately regression-tested services.

- Faster wallpaper row-run decoding (exact existing colors), aligned paired
  framebuffer conversion, view cache with exact state signatures and cursor
  restoration, and checkpoint-paced Astral splash accent. Emulator timings
  are not a physical performance guarantee.
- Clickable launcher, themed Marketplace catalog, Pi settings pages, true
  Calculator (fixed point), editable Notes, built-in diagnostic Terminal,
  and real FlowBench timing. FlowCode provides a real session source editor
  and strictly bounded Flow subset runner (not the full native compiler);
  FlowWord provides an editable session document with formatting (no Office
  formats or persistent document save). Unported apps respond with a clear blocker.
- Native USB BOT read-only FAT32 browsing/metadata and explicitly selected
  bounded text previews. This is not generalized filesystem write support.
- Notes explicit Save/Load targets only newly marked dedicated VaultFS
  partition 2, validated double-slot journal with sync/readback. Old images
  without the marker fail closed. The underlying physical drive has not
  been tested; do not store irreplaceable content until confirmed. Notes writes
  require exactly one observed directly connected storage interface and stable
  root USB topology; reconnecting devices requires reboot before persistence.
  Explicit safe-halt screen for shutdown is included.
- Native bounded TCP/HTTP diagnostic for a fixed public endpoint on explicit
  click. No credentials, arbitrary URL, script execution, or TLS claims.
  Deauth/lease expiry invalidates stale IP/probe. No automatic reconnect or
  DHCP lease renewal yet.
- Flow Marketplace lists actual built-in app access and verified project
  inventory. External package download/install remains disabled pending
  secure signed distribution, TLS, package manager and physical storage
  validation.

The generic build must have a blank Wi-Fi config and a checksum manifest.
Personalized credential-equivalent PMK is never committed or published.
Physical tests are mandatory after flash. C12 remains the rollback point.
