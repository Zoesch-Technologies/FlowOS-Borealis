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
- Drivers refuse reported ARM memory below 128 MiB and require MMU+D-cache off (current kernel configuration). Board type BCM2711 Pi4B. Firmware queries must identify one HDMI0 display, active matching pixel clock and timing, and compatible EDID audio. No clock or timing changes. Packet engine must already be on with audio off. Only firmware-authorized idle and enabled low legacy DMA channel is touched; descriptors finite, destination fixed HDMI MAI FIFO, no peripheral memory writes outside that register. Restore owned audio registers and shared bits after stop; if firmware display changes or cleanup cannot complete, refuse further replay until reboot. Hot unplug during playback remains untested; do not deliberately unplug on this experimental test.
- Audio status codes: 0 missing/bad asset; 1 ready/manual; 2 sending; 3 delivered to HDMI FIFO (not audible proof); 4 muted; 10 unsupported RAM/board/cache; 11 display/clock guard rejected; 12 EDID audio guard rejected; 13 existing audio owner/packet engine not ready; 14 no safe DMA channel; 15 packet acknowledgement timeout; 16 DMA error/time limit; 17 cleanup uncertainty, reboot before retry.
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
