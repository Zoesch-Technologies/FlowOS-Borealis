# Astral Native HDMI Audio -- experimental Pi4 HDMI0 driver

This is an isolated change set, not a flashable release. Generic autoplay is disabled. Replay is an explicit experimental hardware test, not evidence of audible output or a complete system audio driver.

## Integration
- Copy kernel/boot_audio_pi4.flow into Pi kernel tree and add after bcm2711_fb.flow in build script source list.
- Copy scripts/pack_astral_audio.py and assets/audio/Astral-Celestial-Hum-3.5s.wav. Add after pack_wifi_firmware.py, before pack_astral_art.py:
  python3 scripts/pack_astral_audio.py build/kernel8.img assets/audio/Astral-Celestial-Hum-3.5s.wav
- For explicit opt-in diagnostic ONLY, append --autoplay. Do not enable by default until tested on actual Pi4+HDMI0 display.
- Extend verify_usb_boot.sh exact reconstruction: import pack from pack_astral_audio as pack_audio; after WiFi pack, pack_audio(original, Path("assets/audio/Astral-Celestial-Hum-3.5s.wav").read_bytes()), then pack_art. Preserve existing exact WiFi comparison against original, not audio-expanded bytes.
- After first framebuffer/splash paint, call result of pi audio prepare with (arm mem, board rev). This defaults to no mailbox/MMIO audio operations, sets status 1 when asset header present. Call Run pi audio poll with arm mem during boot stages and event loop. UI explicit Replay: result of pi audio replay with (arm mem, board rev); Stop/Mute: Run pi audio mute with arm mem; status: result of pi audio status with (arm mem).
- Replay initiation checksum, property calls and one bounded packet-ack handshake are synchronous. DMA playback and drain are nonblocking. Keep poll running; poll after long boot operations correctly handles an already completed DMA. No artificial delay.
- Settings > Audio: "Experimental HDMI0 audio", "Test startup sound" (explicit), "Stop", status. OFF by default. Physical user should connect to micro-HDMI nearest USB-C power, HDMI sink supporting LPCM 48kHz/16bit stereo, and keep connected during test. No HDMI1, analog jack or USB audio support. A successfully sent DMA buffer is not audibility proof; listen to verify. After uncertain cleanup status reboot. Do not claim persistent volume or mute state.

## Fixed address map (exclusive ends)
- Audio header + framed payload: 0x8B0000..0x9F8240 (64 + 1,344,000 bytes), after Wi-Fi assets and before art 0xA00000. Packer refuses overlap.
- Runtime state 0x1100000..0x1101000; control block memory 0x1101000..0x11012C0 (22 aligned legacy DMA CBs); mailbox 0x1102000..0x1103000. Entire runtime region under 18 MiB, not BSS.
- Drivers refuse reported ARM memory below 128 MiB. The earlier requirement that the MMU and D-cache be off no longer applies: the cache-enabled kernel maps the audio state, DMA descriptors and audio mailbox (16..18 MiB) as Normal Non-Cacheable and cleans the cached PCM payload before DMA. Board type BCM2711 Pi4B. Firmware queries must list HDMI 0 (display ID 2) among the firmware displays (one or more, at most 8), and the HDMI 0 display timing must be progressive HDMI (not DVI, interlaced or double-clock) with a pixel clock from 25 to 300 MHz. The timing's own pixel clock (kHz x 1000) is the pixel rate used for CTS. Firmware clock 14 (PIXEL_BVB) is read only for diagnosis and is never compared with the timing, because on Pi 4 it is a bus clock set in 75/150/300 MHz steps. Pi 4 HDMI 0 has no firmware pixel clock (ID 9). The EDID must list compatible audio. No clock or timing changes. Packet engine must already be on with audio off. Only firmware-authorized idle and enabled low legacy DMA channel is touched; descriptors finite, destination fixed HDMI MAI FIFO, no peripheral memory writes outside that register. Restore owned audio registers and shared bits after stop; if firmware display changes or cleanup cannot complete, refuse further replay until reboot. Hot unplug during playback remains untested; do not deliberately unplug on this experimental test.
- Audio status codes: 0 missing/bad asset; 1 ready/manual; 2 sending; 3 delivered to HDMI FIFO (not audible proof); 4 muted; 10 unsupported RAM/board; 11 display/timing guard rejected; 12 EDID audio guard rejected; 13 existing audio owner/packet engine not ready; 14 no safe DMA channel; 15 packet acknowledgement timeout; 16 DMA error/time limit; 17 cleanup uncertainty, reboot before retry.
- Timing/property mailbox is serialized on single kernel thread. Exact buffer response address and tag length checked; no write after FULL timeout. A property response timeout poisons that private scratch until reboot.

## Testing (no physical hardware available)
Commands from this directory:
    python3 -m unittest discover -s tests -v
    ../flow-forge/flowforge --project . --flow-dir ../flow --pi-dir ../pi check
    LD_LIBRARY_PATH=../tools/usr/lib/x86_64-linux-gnu QEMU_PI4=../qemu-pi4 ../flow-forge/flowforge --project . --flow-dir ../flow --pi-dir ../pi test

FlowForge QEMU fixture exercises asset header, insufficient memory, manual ready/mute default, CTA EDID valid/invalid checksums and finite DMA descriptor serialization. It does NOT emulate actual HDMI audio. Python tests verify exact 168,000 frame source PCM roundtrip, parity/channel status, preambles, header, overlap and invalid WAV rejection. Original WAV SHA256 f9aa0d928f78d6a6b9ef2d3156145b0e99427e5af4f48b634e15b46dbd3a4b04. No normalization, resampling, mixing, synthesis or substituted sound.

## Primary hardware references (register facts, independent implementation)
- Circle bare-metal HDMI audio, Pi4 HDMI0 path and IEC958 framing: https://github.com/rsta2/circle/blob/master/lib/sound/hdmisoundbasedevice.cpp
- Circle BCM2711 CPU peripheral addresses: https://github.com/rsta2/circle/blob/master/include/circle/bcm2835.h
- Circle legacy DMA register layout/DREQ: https://github.com/rsta2/circle/blob/master/include/circle/dmacommon.h
- Raspberry Pi Linux vc4 HDMI reg layout: https://github.com/raspberrypi/linux/blob/rpi-6.6.y/drivers/gpu/drm/vc4/vc4_hdmi_regs.h
- Firmware display timing layout and flags: https://github.com/raspberrypi/linux/blob/rpi-6.6.y/drivers/gpu/drm/vc4/vc4_firmware_kms.c
- Firmware property tags/clock and DMA mask: https://github.com/raspberrypi/firmware/wiki/Mailbox-property-interface
- Circle's native hardware HDMI path supports Pi4 without VCHIQ. AUDS VCHIQ route needs transport and negotiated service not implemented here. No Linux runtime or Circle library imported.

## Display and timing check (HDMI sound fix, 2026-12-30)

The previous check queried firmware clock 14 (PIXEL_BVB) and required its rate in kHz to equal the HDMI 0 timing pixel clock exactly. On Pi 4, HDMI 0 uses firmware clocks 13 (HDMI state machine) and 14 (PIXEL_BVB); Linux sets PIXEL_BVB minimums of 75, 150 or 300 MHz, so the equality could fail on a working 1080p60 display (148500 kHz). It also required the firmware display count to be exactly 1, while Pi 4 firmware lists both HDMI outputs.

Now `pi audio pixel rate`:
1. Reads the display count (tag 0x00040013). 0 gives D21; above 8 gives D22.
2. Reads the display ID (tag 0x00040016) for each index and looks for ID 2 (HDMI 0). If absent, D23.
3. Reads the HDMI 0 timing (tag 0x00040017, display 2). A display byte other than 2 gives D26; a non-zero pixel clock below 25000 or above 300000 kHz gives D27; interlaced, DVI or double-clock flags give D28. On a Pi 4 using the plain firmware framebuffer with a standard EDID-negotiated HDMI monitor, firmware returns `display=2, clock=0` (tag 0x00040017 is only populated for fixed-mode displays). In that case, Astral decodes the live TMDS/pixel clock from the BCM2711 HDMI 0 PHY PLL and Rate Manager registers (`HDMI_RM_OFFSET`, `HDMI_RM_FORMAT`, `HDMI_TX_PHY_CLK_DIV`, `HDMI_TX_PHY_PLL_CFG`, `HDMI_TX_PHY_PLL_CTL_0/1`, `HDMI_TX_PHY_RESET_CTL`, `HDMI_CLOCK_STOP`) and cross-checks it against the active HDMI 0 core timing registers (`HDMI_SCHEDULER_CONTROL`, `HDMI_HORZA/B`, `HDMI_VERTA0/B0/B1`, `HDMI_MISC_CONTROL`, `HDMI_SCRAMBLER_CTL`, `HDMI_DEEP_COLOR_CONFIG_1`). Stopped/reset PHY gives D29; DVI, interlaced or pixel-repeated hardware mode gives D28; out-of-range or scrambled clock gives D27; timing-generator/refresh mismatch gives D30.
4. Returns timing kHz x 1000. That rate is stored and reused for CTS (CTS = pixel clock kHz) and for the cleanup comparison.
5. Reads clock 14 state and rate for display only.

The MAI sample-rate divider stays 0x8CA00 (N = 2250, M - 1 = 0). Its source is the Pi 4 HDMI audio clock, the DVP clock fed from the fixed 108 MHz clock, so 108000000 / 48000 = 2250. It does not depend on the pixel clock.

### Detail codes shown on Settings > HDMI & Audio after a failed test

| Code | Meaning |
|---|---|
| D21 | Firmware reports no displays |
| D22 | Firmware display count above 8 |
| D23 | HDMI 0 (display ID 2) is not listed |
| D26 | Timing reply is not for HDMI 0 |
| D27 | Timing pixel clock outside 25-300 MHz |
| D28 | Timing is interlaced, DVI or double-clock |
| D29 | HDMI 0 PHY/RM clock registers stopped, in reset, or zero |
| D30 | HDMI 0 timing generator disagrees with PHY pixel clock |
| D40 | Firmware replies stopped after an earlier timeout; reboot |
| D41 | Firmware mailbox stayed busy for 100 ms |
| D42 | No firmware reply within 100 ms; reboot |
| D43 | Firmware replied for another buffer; reboot |
| D44 | Firmware reported the query failed |
| D45 | Firmware reply length did not match |
| D50 | Display EDID block 0 unreadable or bad checksum |
| D51 | Display EDID header invalid |
| D52 | Display EDID lists no 48 kHz 16-bit stereo PCM |
| D53 | HDMI packet engine is off |
| D54 | HDMI audio packets already enabled by another owner |
| D55 | HDMI audio packet still active |
| D56 | HDMI audio output (MAI) already enabled |
| D57 | Firmware DMA channel query failed |
| D58 | No firmware-allowed, enabled and idle DMA channel |
| D60 | Cleanup: DMA channel did not stop; reboot |
| D61 | Cleanup: display timing changed or unreadable; reboot |

Under the detail line the page shows: displays reported, HDMI 0 index, last display ID read, last firmware tag, timing kHz, timing flags, timing display byte, last tag response word, clock 14 rate and state, and two later-stage values (A, B): EDID block/status, packet config/status, DMA masks, or cleanup rates depending on the stage.

### Diagnostic record (audio state 0x01100000)

Existing state uses +0..+28, saved registers +64..+136 and +144, and the drain deadline u64 +152..+159. The diagnostic record uses +160..+216 only; descriptors start at 0x01101000.

| Offset | Address | Field |
|---|---|---|
| +160 | 17825952 | detail code |
| +164 | 17825956 | firmware display count |
| +168 | 17825960 | HDMI 0 index, 0xFFFFFFFF if not found |
| +172 | 17825964 | last display ID read |
| +176 | 17825968 | timing pixel clock kHz |
| +180 | 17825972 | timing flags |
| +184 | 17825976 | timing display byte |
| +188 | 17825980 | last tag response word |
| +192 | 17825984 | last mailbox buffer status |
| +196 | 17825988 | clock 14 state (diagnostic) |
| +200 | 17825992 | clock 14 rate Hz (diagnostic) |
| +204 | 17825996 | later-stage value A |
| +208 | 17826000 | later-stage value B |
| +212 | 17826004 | last firmware tag queried |
| +216 | 17826008 | later-stage detail code |
| +220 | 17826012 | timing source (0 none, 1 FW timing, 2 HDMI0 PHY/RM HW) |
| +224 | 17826016 | raw firmware timing kHz from tag 0x40017 |
| +228 | 17826020 | HDMI0 PHY/RM decoded pixel clock kHz |
| +232 | 17826024 | HDMI0 HDMI_RM_OFFSET raw word |
| +236 | 17826028 | HDMI0 HDMI_TX_PHY_CLK_DIV raw word |
| +240 | 17826032 | HDMI0 HDMI_SCHEDULER_CONTROL raw word |
| +244 | 17826036 | HDMI0 active mode (hap << 16 | val) |
| +248 | 17826040 | HDMI0 cross-checked vertical refresh in mHz |

Regression vectors: `tests/verify_hdmi_audio.sh` (mocked firmware replies, real decision logic).
