# FlowOS-Pi

> **Current physical baseline: FlowOS 1 Astral Candidate 12 (2026-12-30).**
> The owner verified native USB boot, the desktop, wireless keyboard and mouse,
> WPA2 authentication, DHCP, DNS and a TCP 443 connectivity probe on a real
> Raspberry Pi 4 Model B (4 GB). This is not a production certification;
> startup performance, sustained connections, secure networking, storage and
> application support remain release gates. See [Production readiness](PRODUCTION_READINESS.md).
> Descriptions of older candidates below are historical, not current results.
> A generic image contains no personal network credentials; the owner's test image is private.

FlowOS-Pi is the native Raspberry Pi 4 port of FlowOS, built for the **Raspberry Pi 4 Model B (4 GB)** with the **Broadcom BCM2711** SoC (quad Cortex-A72, ARMv8-A AArch64).

The kernel, drivers, graphics engine, and UI are written in the Flow language and compiled by a native AArch64 Flow compiler backend (`compiler/native_arm64.flow`) into a bare-metal `kernel8.img`. The release image is a flashable microSD image with an MBR partition table:

- **Partition 1**: 64 MiB FAT32 boot partition holding the Raspberry Pi 4 boot firmware (`start4.elf`, `fixup4.dat`, `bcm2711-rpi-4-b.dtb`), `config.txt`, `kernel8.img`, and the Broadcom CYW43455 Wi-Fi firmware blobs under `/firmware/brcm/`.
- **Partition 2**: FlowOS VaultFS data partition.

## What v1.0.0 includes

- AArch64 boot at EL1, exception vector table, GIC-400 interrupt controller setup, and MMU identity/device page tables.
- PL011 UART0 serial console.
- VideoCore mailbox HDMI framebuffer at 1280x720 (32-bit), with a Liquid Glass style desktop.
- Anti-aliased proportional FlowOS font rendering (13 px UI body and 18 px heading faces).
- EMMC2 microSD driver with a FAT32 reader that mounts the boot partition.
- SDIO driver and Broadcom CYW43455 (brcmfmac) firmware pipeline: loads `brcmfmac43455-sdio.bin`, `.txt` (NVRAM) and `.clm_blob` from FAT32 and packs the NVRAM.
- PCIe root complex + VL805 xHCI USB driver and GENET v5 Gigabit Ethernet driver (initial bring-up).
- PQC crypto self-test (SHA3-256 and SHA-256).
- Desktop view and Settings > Wi-Fi view, switchable over the serial console (send `1` for Desktop, `2` for Wi-Fi Settings).

## Screenshots (QEMU `raspi4b`)

| Desktop | Settings > Wi-Fi |
| --- | --- |
| ![FlowOS-Pi desktop](artifacts/flowos-pi-desktop.png) | ![FlowOS-Pi Wi-Fi settings](artifacts/flowos-pi-wifi.png) |

## Flashing to a microSD card (3 steps)

1. **Download** `flowos-pi4.img` and `SHA256SUMS.txt` from the [v1.0.0 release](https://github.com/zoeschlucas-design/FlowOS-Pi/releases/tag/v1.0.0), and optionally check the download with `sha256sum -c SHA256SUMS.txt`.
2. **Write the image** to a microSD card (8 GB or larger recommended; everything on the card is erased):
   - **Raspberry Pi Imager**: choose *Choose OS* > *Use custom*, select `flowos-pi4.img`, choose the microSD card, and click *Next* / *Write*.
   - **balenaEtcher**: click *Flash from file*, select `flowos-pi4.img`, select the microSD card, and click *Flash!*.
3. **Boot the Pi 4**: insert the microSD card, connect an HDMI display (micro-HDMI port 0) and, if available, a USB keyboard, then power the Pi 4 with its 5V 3A USB-C supply. FlowOS-Pi boots straight into the desktop. A USB-serial adapter on GPIO 14/15 (115200 8N1) shows the boot log; send `1` or `2` to switch views.

## QEMU vs. Physical Pi 4 Verification Status

| Area | QEMU 10.0.13 `-M raspi4b` | Physical Raspberry Pi 4 (4 GB) |
| --- | --- | --- |
| Boot to EL1, vectors, GIC-400, MMU | Verified (serial log) | Not yet tested on hardware |
| PQC self-test (SHA3-256 + SHA-256) | Verified | Not yet tested on hardware |
| HDMI framebuffer 1280x720 + desktop UI | Verified (screendumps, legible text) | Not yet tested on hardware |
| EMMC2 microSD + FAT32 mount | Verified (`EMMC2_OK FAT32=1`) | Not yet tested on hardware |
| CYW43455 firmware + NVRAM + CLM loaded from FAT32 | Verified (`FW_BIN=609309 NVRAM_RAW=2074 NVRAM_PACK=1748 CLM=2676`) | Not yet tested on hardware |
| CYW43455 SDIO bus bring-up / Wi-Fi association | Not possible: QEMU does not emulate the CYW43455 on SD1 (`SDIO=0`) | Not yet tested on hardware |
| PCIe + VL805 xHCI USB | Not emulated by QEMU `raspi4b` (`PCIE=0 XHCI_VL805=0`) | Not yet tested on hardware |
| GENET v5 Gigabit Ethernet | Not emulated by QEMU `raspi4b` (`GENET_V5=0`) | Not yet tested on hardware |
| USB keyboard / mouse input | Not tested (no VL805 in QEMU) | Not yet tested on hardware |

In short: v1.0.0 is verified in QEMU through desktop rendering, storage, and Wi-Fi firmware loading. It has **not** been booted on a physical Raspberry Pi 4 yet, and Wi-Fi radio operation, USB, and Ethernet still need hardware testing.

## Building from source

```bash
./scripts/build-pi4-image.sh     # produces build/kernel8.img and build/flowos-pi4.img
./tests/verify_pi4.sh            # source, image, and QEMU raspi4b verification
```

The build uses the Flow toolchain in `/workspace/flow-clean` (override with `FLOW_DIR`).

## Third-party firmware

`firmware/boot/` and `firmware/brcm/` contain official Raspberry Pi boot firmware and Broadcom CYW43455 Wi-Fi firmware, redistributed under their own Broadcom licenses (`LICENCE.broadcom`, `LICENCE.broadcom_bcm43xx`).

## License

MIT License, Copyright (c) 2026 Lucas John Zoesch. See [LICENSE](LICENSE).

## Native USB and wireless bring-up candidate (not hardware-certified)

The kernel now includes a bundled copy of the three existing licensed
Broadcom firmware blobs. Raspberry Pi boot firmware can load the kernel from
the USB FAT32 partition; the Flow kernel can stage Wi-Fi firmware without
requiring microSD. Native USB mass-storage access and USB HID enumeration
still need physical driver work.

The candidate contains native Flow implementations for:
- SDIO command/R5 checks, checked Broadcom backplane and firmware upload,
  EROM core discovery, CR4 RAM sizing and reset, firmware readback,
  protocol mailbox and CLM regulatory download, and acknowledged control
  requests.
- WPA2-Personal PMK derivation, firmware-supplicant join requests and
  authenticated event validation; no WPA3 or enterprise Wi-Fi support.
- Ethernet frame transport, DHCP discover/request and verified ACK,
  ARP, UDP DNS for a direct A record, and a single TCP SYN/ACK probe to
  example.com:443. This is not a general TCP/TLS/HTTPS or browser stack.

All radio hardware pathways remain experimental pending a physical Pi 4 run.
QEMU raspi4b does not emulate the CYW43455 or VL805; transport register access,
firmware execution, association and packet exchange cannot be proven there.
No GUI scan or USB HID functionality is claimed.

### First physical USB test

1. Flash `flowos-pi4.img` (or the compressed image ZIP) using Raspberry Pi
   Imager's **Use custom** option onto an empty USB drive. Flashing erases
   the selected drive. Keep your original Raspberry Pi OS microSD intact.
2. Open `tools/FlowOS-Pi-WiFi-Setup.html` locally in a current browser,
   enter a WPA2-Personal network SSID and password, and download
   `flowwifi.bin`. Copy it onto the image's FAT boot partition, replacing
   the blank file. It contains the 32-byte PMK (a sensitive equivalent
   network credential), never a plaintext password. The page works offline;
   do not share the resulting file. An isolated test network is preferable.
   After testing, replace it with the generated blank reset file.
3. The boot configuration uses `initramfs flowwifi.bin 0x01000000` to
   place the blob at a fixed RAM address using the Pi's own firmware.
   QEMU verification injects the same blob in RAM; actual firmware loading
   and USB EEPROM boot order must be tested on the physical Pi.
4. Safely eject the flash drive, remove the existing SD card, connect a
   micro-HDMI monitor and your normal Pi 4 power supply, and boot. Do not
   overwrite an existing disk or change firmware settings unnecessarily.
5. The desktop or Wi-Fi settings show the real radio stage. Stage 0 means
   no SDIO radio, 1 = SDIO enumeration, 2 = chip identity, 3 = clock,
   4 = firmware verified by readback, 5 = Function 2, 6 = firmware
   control and CLM acknowledged. Wi-Fi authentication is a separate event,
   DHCP is a separate ACK, and DNS/TCP probes are separate.
6. If using the optional local configuration, join is attempted automatically.
   An attached UART console also accepts `j` to enter a WPA2 SSID and
   passphrase locally; the passphrase is not echoed or saved. USB keyboard
   and mouse remain unverified. Collect a photo of the screen and, if
   available, the boot serial log without including any secrets.

### Emulation acceptance

```sh
FLOW_DIR=/path/to/Flow bash scripts/build-pi4-image.sh
FLOW_DIR=/path/to/Flow bash tests/verify_wpa2.sh
FLOW_DIR=/path/to/Flow bash tests/verify_network.sh
bash tests/verify_usb_boot.sh
bash tests/verify_wifi_config.sh
```

The SD/no-SD emulator gate uses a marker injected only for QEMU's virtual SD
controller mapping. Real Pi firmware does not inject the marker.
These checks exercise native ARM64 code, not actual radio or USB devices.
The Wi-Fi helper uses Web Crypto solely on the host preparing the flash
drive; it is not a Linux runtime inside FlowOS-Pi. The candidate must remain
a hardware-validation build until a physical boot and Internet probes pass.
There is no generic TCP streaming, HTTPS, certificate validation, USB mass
storage, GUI scanning or router/NAT support yet.

Protocol references for independent Flow implementation: Raspberry Pi firmware
mailbox/property interface and BCM2711 device tree; Broadcom brcmfmac protocol
definitions in Linux's publicly documented SDIO/BCDC and chip headers; RFC 826,
RFC 791, RFC 768, RFC 2131/2132, RFC 1035, and RFC 9293. No Linux kernel or
third-party network runtime is included in the target image.

### Candidate 4: physical USB splash diagnosed (USB-first)
A physical Pi 4 (4 GB) reached the native HDMI splash from USB; the subsequent
hardware checks stalled. The precise failing MMIO operation is not yet known.
This candidate bypasses microSD, PCIe/VL805 and GENET initialization on the
USB-first path; it retains the explicit emulator SD regression path. The
HDMI splash now shows the live numbered checkpoint (SD bypass, mailbox power,
firmware staging, SDIO enumeration substeps, chip ID, clock, EROM, upload,
readback, start, firmware control, authentication, DHCP and probe).
Replace only kernel8.img on the FAT boot partition, preserving config.txt and
flowwifi.bin. This is a diagnostic candidate, not proof of a working radio.
USB HID, Ethernet and storage access are deliberately deferred in this build.

### Candidate 5: physical radio stage 3
Candidate 4 reached the Wi-Fi settings view on a real 4 GB Pi 4, with SDIO
enumeration, CYW43455 identity and ALP clock stage completed. The boot key
was accepted; firmware verification and association were not. Candidate 5
reads EROM descriptors individually up to the end marker, bounds function-1
transfers to the configured 64-byte block size, and retains reset status checks.
The settings screen reports the last attempted radio checkpoint, not a
fabricated success. 31 = EROM pointer, 32 = descriptor read, 33 = CR4 core,
34 = SDIO core, 35 = halt/reset, 36 = TCM sizing, 37 = image bounds,
38 = upload, 39 = readback, 40 = reset vector, 41 = CPU release,
42 = high-throughput clock, 43 = function 2, 51 = UP, 52 = INFRA,
53 = regulatory provisioning. Protocol details compared with public
Broadcom brcmfmac chip documentation/source; this OS remains native Flow.

### Candidate 6: double-buffered rendering and experimental VL805 HID port
This separate HID/display integration branch retains Candidate 5's radio
diagnostics. Firmware framebuffer requests two pages, presents a completed
frame using the acknowledged virtual-offset mailbox operation, and synchronizes
the old page offscreen. If flipping is unavailable, use a bounded RAM backbuffer
and copy rather than painting each widget visibly. Cursor dirty rectangles
avoid copying the whole screen for every movement. QEMU display capture verified
visible settings rendering with double-page allocation. Actual panel refresh
latency and tear-free behavior require physical testing.

The original FlowOS native xHCI engine (controller rings, scratchpads,
hub traversal and HID) is adapted to Pi ARM64 delays, memory barriers, a
bounded 32–48 MiB DMA allocation arena and the USB-boot firmware's existing
BCM2711 PCIe window. The firmware DTB declares identity PCIe DMA into low RAM.
No BAR reprogramming or unrelated bus scan occurs. The controller must actually
acknowledge a no-op command before ready is reported. Boot-protocol keyboards
and mice only; do not guess non-boot report formats. There are 10 synthetic
native ARM64 assertions for PCIe translation, keyboard modifiers/debounce,
short report rejection, mouse clipping/buttons and ring consumption.
QEMU raspi4b cannot emulate the physical VL805; no physical keyboard/mouse
claim until verified. USB storage and Ethernet stay deferred. Keyboard 1/2
toggle desktop/settings, Esc closes settings, mouse clicks the Settings dock
or close control. The original x86 desktop UI itself remains to be ported.

### Candidate 8: FlowOS 1 Astral desktop and WPA2 alignment repair
The real Pi reached WPA2 join (step 13), so the radio had completed stage 6
firmware control. Step 13 stalled. A definite ARM64-unsafe unaligned store
was found in IOVAR serialization (name length + NUL = unaligned u32 value
address); byte-by-byte serialization fixes it and the native fixture verifies
the specific odd-offset case. The physical exception cause and eventual
authentication remain to be verified. Join substeps 13a–13f are visible.

The original FlowOS icon artwork, macOS-style menu/dock, widgets, and Tahoe
wallpaper renderer were ported from the owner's x86-64 repository to a
canonical RGB canvas at 80 MiB, with the wallpaper cache at 96 MiB.
The Astral logo supplied by the owner and generated text-free matching
background are packed as bounded RGB565 assets into kernel-load RAM at
10 MiB, below the 15 MiB emulator marker and 16 MiB Wi-Fi config. No source
credential material is included. The boot logo stays visible through actual
network/USB checkpoints. 1920x1080 is preferred, then 720p and smaller
fallbacks. Original app icons are visible but full x86-only app functionality
is not ported; real radio and HID counts are displayed rather than fake status.

Build-time Pillow is required to decode the checked-in base64 JPEG artwork
shards. No graphics or OS dependency is added at runtime. Both emulator boot
paths, config validation, 47 native network assertions (including unaligned
IOVAR), 10 native synthetic USB assertions, and actual 1920x1080 emulator
screenshot captures passed. Hardware Wi-Fi association and USB keyboard/mouse
are still unverified.

### Candidate 9: anti-aliased shell, dongle enumeration, supplicant test
Physical Candidate 8 reached the Astral home screen and reported Wi-Fi stage
6/6, join code 4 (enable internal WPA2 supplicant failed), HID K/M 0/0.
The current 7.45.265 radio firmware identifies an extSAE build without the
idsup feature in its version string. This diagnostic candidate selects the
official RPi-Distro Bullseye CYW43455 standard radio firmware 7.45.241
(FWID 01-703fd60), whose version string lists idsup/idauth. It is an older
vendor firmware solely for prototype compatibility testing, not a production
security recommendation. The binary is retrieved verbatim from the official
repo with a pinned SHA-256, licensed redistribution notice and identical CLM
held in firmware/brcm. `FLOW_WIFI_FIRMWARE_DIR=firmware/brcm` restores the
previous variant. No Linux OS components are introduced. Actual supplicant
operation remains unverified. The old event mask is sized to 18 bytes as
documented in the Linux v6.1 reference driver, and raw signed firmware and
transport codes are shown if join fails (FW / Ctrl). Join code 8 is an
authentication timeout; 9 is DHCP failure.

The shell retains the original artwork, adds 4x4 subpixel coverage for
rounded fills/strokes and triangle glyphs, and preserves efficient interior
spans. Physical display sharpness and latency still need measurement.
The HID path now explicitly powers/debounces root ports, uses a safe first
full-speed EP0 packet size then checked Evaluate Context, validates command
completion pointers, records timeout/error stages and handles boot-protocol
interfaces on composite receivers without guessing arbitrary HID reports.
HID test count: 13 native synthetic assertions. The Hardware widget shows:
P1 link, P2 VID, P3 BAR, P4 outbound/command, P5 success; X10 capabilities,
X11 ownership, X12 CNR, X13 halt, X14 reset, X15 page, X16 scratch,
X17 rings, X18 run, X19 no-op, X20 port scan, X21 controller ready;
D30 port reset, D31 slot, D32 address, D33 device descriptor, D34 config,
D35 hub, D36 HID scan, D37 config set, D38 protocol, D39 endpoint, D40 armed.
CC is the last xHCI completion code. Both QEMU boots, 47 native network
assertions, 13 HID assertions and a 1920x1080 home capture passed, but only
the physical testing can establish working radio or input.
