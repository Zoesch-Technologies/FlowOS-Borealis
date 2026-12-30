# FlowOS 1 Astral — next Pi4 development candidate

This isolated development tree preserves the released private Candidate 13 image and hardware-confirmed Candidate 12 as rollback. Do not install or market it as a production release without user creative approval, release regressions and Raspberry Pi 4 physical verification. No live credentials or private Wi-Fi configuration are embedded in generic images.

## Integration scope
- Fullscreen original Astral HD boot art: device checkpoint-driven animated ribbon motion, user-facing startup stages, no artificial animation delays. UART continues to record exact hardware milestone text.
- Native experimental HDMI0 audio: exact approved stereo 48 kHz PCM, 3.5 seconds. Default boot autoplay *off*. Settings → HDMI & Audio (H), Test Startup Sound (T), Stop (S). On supported Pi4 and HDMI0 TV one must physically hear sound; QEMU fails closed. Enable autoplay only in a later qualified configuration after true audible playback, with safe opt-out.
- Actual apps and dock positioned in left grid/bottom, right glanceable cards derive real device/application state. Session-only density and refresh actions; recent app is not a background process. Clean wallpaper center. 720p and 1080p screenshots captured from executing native code.
- Fix Notes Load temporary buffer overlap with desktop state: 112 MiB app base +4224 through +5759, separated from desktop +4096..4159; app scratch guarded by ARM RAM minimum. Existing on-disk V1 Notes journal untouched. No arbitrary FAT writes.
- Preserve Candidate 13 native Wi-Fi, USB controller and HID, storage topology guard, real HTTP diagnostic, Marketplace catalog, app routes and fallback.

## Boundaries
- Verified C12 physical boot, Wi-Fi and real mouse/keyboard; C13 and subsequent builds require new physical tests.
- Full authenticated HTTPS, sign-in, media decoding, robust storage extensions are separate development tasks. No credential UI or live backend integration before authenticated TLS and secure session isolation. No production-ready claim from emulator tests alone.
- No public Marketplace downloads or external app installations before signed-package validation/runtime and safe filesystem support.
- No unsolicited changes to the user's PC main branch, KinkVault backend, or current booted image.

## Physical acceptance tests
1. Retain known-working C12/C13 flash image and spare drive; use only chosen test medium. Five USB cold starts, three restarts and verify crisp 1080p/720p modes.
2. Confirm USB receiver in black USB2 port and boot flash blue USB3; mouse/keyboard navigation and click responsiveness, Settings and Home round trips.
3. Wi-Fi connection, DHCP/DNS/TCP and read-only HTTP probe; do not enter any member credentials. Record reconnect/lease behavior.
4. Notes Save and Load with harmless test content on the newly marked journal, reboot and verify exact bytes. Confirm no surprise writes or data loss.
5. HDMI0 nearest USB-C power, TV not muted, keep cable connected. Open HDMI & Audio and Test sound; listen for exact celestial hum and verify Stop, then navigate and halt. Report if status refuses or no audible sound. No claim of autoplay until confirmed.
6. Measure boot responsiveness and verify safe poweroff. Maintain separate physical and emulated results.

Design research: docs/ASTRAL_UI_DESIGN_NOTES.md. Audio reference/limits: docs/HDMI-AUDIO.md. Detailed desktop implementation: docs/ASTRAL_DESKTOP_IMPLEMENTATION.md.
