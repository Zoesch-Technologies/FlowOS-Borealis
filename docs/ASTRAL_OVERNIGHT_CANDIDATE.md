# FlowOS 1 Astral – native Raspberry Pi 4 hardware-test candidate
This is a native Flow kernel and 128 MiB flash image, not Raspberry Pi OS or a Linux distribution. The dedicated Pi 4 4GB hardware has not been available for this overnight build. It is **not production-certified**.
## New visible functions
- Fullscreen Astral boot art with progressive animation, original 3.5-second low hum prepared for explicit HDMI audio testing. Autoplay is OFF until actual output is confirmed.
- Native detailed desktop, app launcher, mouse interaction and Tab/arrow/Enter keyboard focus.
- Wi-Fi scan settings with explicit SSID selection, masked local HID-only WPA2 password entry, explicit open-network confirmation (experimental), real RSSI and measured traffic counters. No hardcoded private credentials or invented radio observations. Mixed WPA2/3, WPA3 and enterprise profiles are refused/pending.
- Explicit Check sign-in test after known active IPv4 lease. A validated redirect is only a possible captive portal; HTTP 511 is a real authentication-required status. Accepted 511 static HTML may be previewed read-only. No automatic navigation or password/form submission; no general browser/JS engine. Use caution on public Wi-Fi. Work login itself remains pending.
- Files read-only FAT32 browsing, Notes crash-safe journal, image BMP/QOI/PNG/JPEG preview, PCM WAV metadata/samples and bounded MJPEG AVI preview/manual frame seek. No general video/audio playback, MP4/H.264 decode or A/V synchronization.
- FlowGuard read-only status, full SHA3/SHA256 known-answer check, FIPS205 signature verifier, TLS1.3 primitives and native peer/session foundations, strict auth response parser. No trusted public HTTPS session or account login, package install, secure boot, malware scanning or application isolation. These remain explicitly disabled.
- Strict direct-link DHCP first ACK and timer anchor, expired address denial, renewal/rebind staged but physical qualification gate OFF. No auto reconnect credentials. Relay/ACD support pending.
## Hardware acceptance required
1. Keep the prior working C12 flash device unchanged. Use a spare USB device; extract the raw .img and write it in Rufus raw/DD mode, verifying destination. This erases the selected target.
2. Test cold and warm boot, 1920x1080/720p, keyboard/mouse USB receiver, responsiveness, shutdown and no unexpected reset. Verify crisp rendering and USB storage read-only paths.
3. Open Wi-Fi Settings, Scan, choose home SSID, enter the password locally (never logged), confirm real IP/radio/signal and traffic. If scan unsupported report Wi-Fi Advanced diagnostic; do not replace a working device.
4. Verify captive detection only on a network you are authorized to access. Real login requires secure browser implementation and qualification; the read-only preview cannot authenticate.
5. Verify actual HDMI sound in Settings > HDMI & Audio > Test. Report monitor/TV input and any silence/artifacts. Autoplay must remain off until verified.
6. Verify Notes save/reboot/read from the explicitly supported VaultFS partition; no live personal data required during test.
## Security release gates
Physical entropy validation, authenticated UTC source and provisioned trust anchors, live HTTPS and general certificate chain support, safe process isolation, signed update/install path with rollback, and device-specific Wi-Fi renewal/rebind/radio qualification. Do not treat hashes or signature support alone as post-quantum encryption or secure boot.
The user requested one Git repository commit after everything is done; this is an isolated development snapshot, not a commit or public release. All new image Wi-Fi credentials are zeroed.
