# Candidate 13 integrated verification

Generic artifacts built 2026-12-30; source branch
dot/pi4-astral-hardware-candidate-13. All items below are emulator/synthetic
evidence only; no C13 physical test has been reported. C12 physical input
and internet probe are verified separately.

| Native test family | Assertions |
|---|---:|
| Existing network wire format | 59 |
| TCP/HTTP service | 142 |
| HID/BOT and topology safety | 96 |
| USB FAT32 | 19 |
| Notes journal and failure recovery | 35 |
| Graphics cursor/fill/copy | 9 |
| Exact Astral wallpaper modes | 3 |
| View cache/state invalidation | 16 |
| Exact canonical blit | 4 |
| Boot pulse | 11 |
| Native apps | 40 |
| Editors | 30 |
| App routing | 25 |
| Marketplace | 27 |
| Total | 516 |

Separately passed: exact kernel/firmware/art packing, QEMU no-SD and with-SD
boot, valid/corrupt Wi-Fi config, SHA1/PBKDF2 reference, actual complete-kernel
application navigation and explicit halt, generic zero-filled Wi-Fi config,
new VaultFS marker and empty journal slots. Physical keyboard, Wi-Fi,
performance, storage and safe shutdown must be re-tested on Pi; a QEMU
no-device path deliberately reports no radio/USB. Native HTTP deliberately
uses a fixed public diagnostic only; there is no authenticated HTTPS yet.

Generic artifact SHA256 (not the personalized image):
91fdd337429f3c28ab6387f5361a6e5cfec7b2b35c55fce7b350e6d8292d95b2  build/kernel8.img
a1322cdb0dc080489e4ff9307fc636ef2dac651f0b75cc65113c8e1e4003a808  build/flowos-pi4.img
