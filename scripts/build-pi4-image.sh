#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLOW_DIR="${FLOW_DIR:-/workspace/flow-clean}"
FLOWC_NATIVE="$FLOW_DIR/bootstrap/linux-x86_64/flowc_native"
HEX2BIN="$FLOW_DIR/build/hex2bin"

if [ ! -x "$FLOWC_NATIVE" ] || [ ! -x "$HEX2BIN" ]; then
    echo "ERROR: Missing flowc_native or hex2bin in $FLOW_DIR" >&2
    exit 1
fi

cd "$ROOT"
mkdir -p build/bin build/pi4 build/bootfs
# Candidate 9 uses firmware with the vendor internal supplicant enabled.
# FLOW_WIFI_FIRMWARE_DIR=firmware/brcm retains the previous radio variant.
WIFI_FW="${FLOW_WIFI_FIRMWARE_DIR:-firmware/test-supplicant}"
if [ "$WIFI_FW" = firmware/test-supplicant ]; then bash scripts/fetch_supplicant_firmware.sh; fi
printf '%s\n' "$WIFI_FW" > build/pi4/wifi-firmware-dir.txt

echo "=== [1/4] Building native Flow AArch64 compiler (flowc_pi4) ==="
cat compiler/frontend.flow compiler/checker.flow compiler/native_arm64.flow compiler/pi4_driver.flow > compiler/flowc_pi4.flow
{ printf 'native-x64\n1\n'; wc -l < compiler/flowc_pi4.flow | tr -d ' '; cat compiler/flowc_pi4.flow; } > build/pi4/flowc_pi4.in
env -i PATH="" "$FLOWC_NATIVE" < build/pi4/flowc_pi4.in > build/pi4/flowc_pi4.hex
grep -q '^FLOW_ELF_HEX_BEGIN$' build/pi4/flowc_pi4.hex || { grep -v '^$' build/pi4/flowc_pi4.hex | head -20 >&2; exit 1; }
"$HEX2BIN" FLOW_ELF_HEX_BEGIN FLOW_ELF_HEX_END < build/pi4/flowc_pi4.hex > build/bin/flowc_pi4
chmod +x build/bin/flowc_pi4

echo "=== [2/4] Compiling FlowOS 2 Borealis AArch64 kernel8.img ==="
cat \
    crypto/sha3.flow \
    crypto/sha256.flow \
    crypto/wpa2_psk.flow \
    security/slh_verify_pi4.flow \
    security/package_trust_pi4.flow \
    security/x25519.flow \
    security/chacha20_poly1305.flow \
    security/rsa_sha256_verify.flow \
    security/hmac_drbg.flow \
    security/entropy_pi4.flow \
    security/time_calendar.flow \
    security/time_clock.flow \
    security/time_authority_disabled.flow \
    security/time_pi_counter.flow \
    security/der.flow \
    security/x509_hostname.flow \
    security/x509_cert.flow \
    security/x509_path.flow \
    security/x509_trust_disabled.flow \
    security/tls13_core.flow \
    security/tls13_handshake.flow \
    security/tls13_peer_x509.flow \
    security/tls13_stream.flow \
    security/tls13_preflight.flow \
    security/tls13_ui_gate.flow \
    security/auth_session.flow \
    security/auth_http_json.flow \
    security/auth_transport_disabled.flow \
    shared/flow_font.flow \
    shared/flow_gfx_arm64.flow \
    shared/original_desktop_gfx.flow \
    kernel/bcm2711_uart.flow \
    kernel/bcm2711_fb.flow \
    kernel/boot_audio_pi4.flow \
    kernel/astral_art_pi4.flow \
    kernel/astral_celestial_pi4.flow \
    kernel/emmc2_bcm2711.flow \
    kernel/sdio_bcm2711.flow \
    kernel/net_dhcp_pi4.flow \
    kernel/net_dhcp_initial_strict.flow \
    kernel/net_dhcp_recovery.flow \
    kernel/net_recovery_sched.flow \
    kernel/net_recovery_radio.flow \
    kernel/net_dhcp_initial_radio.flow \
    kernel/net_probe_pi4.flow \
    kernel/wifi_brcmfmac.flow \
    kernel/wifi_scan_codec.flow \
    kernel/wifi_scan_radio.flow \
    kernel/wifi_open_candidate.flow \
    kernel/net_tcp_pi4.flow \
    kernel/net_services_codec.flow \
    kernel/portal_codec.flow \
    kernel/portal_json.flow \
    kernel/portal_state.flow \
    kernel/portal_forms.flow \
    kernel/portal_transport.flow \
    kernel/net_services_pi4.flow \
    kernel/pcie_bcm2711.flow \
    kernel/usb_xhci_arm64.flow \
    kernel/pcie_firmware_pi4.flow \
    kernel/usb_xhci_arm64_full.flow \
    kernel/usb_msc_pi4.flow \
    kernel/fat32_usb_pi4.flow \
    kernel/media_decode_pi4.flow \
    kernel/media_png_pi4.flow \
    kernel/media_jpeg_pi4.flow \
    kernel/media_wav_pi4.flow \
    kernel/media_avi_pi4.flow \
    kernel/media_render_pi4.flow \
    kernel/media_storage_pi4.flow \
    kernel/vault_notes_pi4.flow \
    kernel/ui_cursor_pi4.flow \
    kernel/net_genet.flow \
    kernel/original_desktop_pi4.flow \
    kernel/ui_pi4.flow \
    kernel/ui_app_router.flow \
    kernel/ui_wifi_native.flow \
    kernel/ui_portal_page.flow \
    kernel/ui_security_status.flow \
    kernel/ui_desktop_focus.flow \
    kernel/ui_apps_pi4.flow \
    kernel/ui_editors_pi4.flow \
    kernel/ui_service_apps.flow \
    kernel/ui_marketplace_pi4.flow \
    kernel/borealis_scheduler.flow \
    kernel/borealis_assets_pi4.flow \
    kernel/borealis_wm_pi4.flow \
    kernel/borealis_theme_pi4.flow kernel/borealis_components_pi4.flow kernel/borealis_overlays_pi4.flow \
    kernel/borealis_block_pi4.flow \
    kernel/borealis_block_hw_pi4.flow \
    kernel/borealis_exfat_pi4.flow \
    kernel/borealis_fat32_lfn_pi4.flow \
    kernel/borealis_fileops_pi4.flow \
    kernel/borealis_files_app_pi4.flow \
    "${BOREALIS_TEST_DISK_MOD:-kernel/borealis_test_disk_off.flow}" \
    kernel/borealis_apps_pi4.flow kernel/borealis_apps2_pi4.flow \
    kernel/mmu_mode_cached.flow \
    kernel/flow_kernel_pi4.flow \
    > build/pi4/kernel_pi4_all.flow

{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/kernel_pi4_all.flow | tr -d ' '; cat build/pi4/kernel_pi4_all.flow; } > build/pi4/kernel_pi4.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/kernel_pi4.in > build/pi4/kernel_pi4.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/kernel_pi4.hex || { grep -v '^$' build/pi4/kernel_pi4.hex | head -30 >&2; exit 1; }
"$HEX2BIN" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/kernel_pi4.hex > build/pi4/kernel8.raw
python3 scripts/pack_wifi_firmware.py build/pi4/kernel8.raw "$WIFI_FW" build/kernel8.img
python3 scripts/pack_astral_audio.py build/kernel8.img assets/audio/Astral-Celestial-Hum-3.5s.wav
python3 scripts/pack_astral_art.py build/kernel8.img assets/borealis
python3 scripts/pack_borealis_ui.py build/kernel8.img assets/borealis-ui assets/licenses

# Build matching uncached fallback kernel (one-line config.txt swap to opt out)
python3 - << 'PYUNCACHED'
from pathlib import Path
src = Path("build/pi4/kernel_pi4_all.flow").read_text()
old = "Define pi mmu boot enable returning whole number\n    Return 1\nEnd definition"
new = "Define pi mmu boot enable returning whole number\n    Return 0\nEnd definition"
assert old in src, "Missing pi mmu boot enable in combined kernel source"
Path("build/pi4/kernel_pi4_uncached_all.flow").write_text(src.replace(old, new, 1))
PYUNCACHED
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/kernel_pi4_uncached_all.flow | tr -d ' '; cat build/pi4/kernel_pi4_uncached_all.flow; } > build/pi4/kernel_pi4_uncached.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/kernel_pi4_uncached.in > build/pi4/kernel_pi4_uncached.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/kernel_pi4_uncached.hex || { grep -v '^$' build/pi4/kernel_pi4_uncached.hex | head -30 >&2; exit 1; }
"$HEX2BIN" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/kernel_pi4_uncached.hex > build/pi4/kernel8-uncached.raw
python3 scripts/pack_wifi_firmware.py build/pi4/kernel8-uncached.raw "$WIFI_FW" build/kernel8-uncached.img
python3 scripts/pack_astral_audio.py build/kernel8-uncached.img assets/audio/Astral-Celestial-Hum-3.5s.wav
python3 scripts/pack_astral_art.py build/kernel8-uncached.img assets/borealis
python3 scripts/pack_borealis_ui.py build/kernel8-uncached.img assets/borealis-ui assets/licenses
ls -lh build/kernel8.img build/kernel8-uncached.img

echo "=== [3/4] Writing Raspberry Pi 4 config.txt ==="
cat > build/bootfs/config.txt << 'EOF'
# FlowOS 2 Borealis development — Raspberry Pi 4 Model B (BCM2711 ARM64)
arm_64bit=1
kernel_address=0x80000
kernel=kernel8.img
enable_uart=1
uart_2ndstage=1
hdmi_force_hotplug=1
disable_overscan=1
gpu_mem=64
# Optional local Wi-Fi key file (blank by default), loaded independently of USB storage driver.
initramfs flowwifi.bin 0x01000000
EOF
python3 -c 'from pathlib import Path; Path("build/bootfs/flowwifi.bin").write_bytes(bytes(112))'

echo "=== [4/4] Packaging flashable microSD image (build/flowos-pi4.img, 128 MiB MBR: 64 MiB FAT32 + 63 MiB VaultFS) ==="
rm -f build/flowos-pi4.img
# 96 MiB = 196608 sectors (512 B each)
# Partition 1: LBA 2048 .. 133119 (131072 sectors = 64 MiB), Type 0x0C (FAT32 LBA), Bootable
# Partition 2: LBA 133120 .. 196607 (63488 sectors = 31 MiB), Type 0x83 (FlowOS VaultFS)
dd if=/dev/zero of=build/flowos-pi4.img bs=1M count=128 status=none
python3 - << 'PYEOF'
import struct
with open("build/flowos-pi4.img", "r+b") as f:
    mbr = bytearray(512)
    # Partition 1: Bootable (0x80), Type 0x0C (FAT32 LBA), start=2048, len=131072
    p1 = struct.pack("<BBBBBBBBII", 0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF, 2048, 131072)
    # Partition 2: Type 0x83 (FlowOS VaultFS), start=133120, len=63488
    p2 = struct.pack("<BBBBBBBBII", 0x00, 0xFE, 0xFF, 0xFF, 0x83, 0xFE, 0xFF, 0xFF, 133120, 129024)
    mbr[446:462] = p1
    mbr[462:478] = p2
    mbr[510:512] = bytes([0x55, 0xAA])
    f.seek(0)
    f.write(mbr)
    # Write FlowOS VaultFS header magic at Partition 2 LBA 133120
    f.seek(133120 * 512)
    vault_hdr = b"FLOWVAULT_PI4_V1" + struct.pack("<QQQ", 1, 129024, 512)
    # Explicitly reserved Notes journal format: two 4-sector slots in VaultFS.
    # Old images without this marker are read-only for Notes.
    vault_hdr += b"FLOWNOTES_PI4_V1" + struct.pack("<QQQQQ", 1, 1, 5, 4, 1536)
    f.write(vault_hdr)
PYEOF

# Format Partition 1 (offset 2048 * 512 = 1048576, 131072 sectors) as FAT32
mformat -i build/flowos-pi4.img@@1048576 -T 131072 -F -v FLOWOS_PI4 ::
mmd -i build/flowos-pi4.img@@1048576 ::/firmware ::/firmware/brcm

# Copy official Raspberry Pi 4 boot firmware + config.txt + kernel8.img
mcopy -i build/flowos-pi4.img@@1048576 firmware/boot/start4.elf ::/start4.elf
mcopy -i build/flowos-pi4.img@@1048576 firmware/boot/fixup4.dat ::/fixup4.dat
mcopy -i build/flowos-pi4.img@@1048576 firmware/boot/bcm2711-rpi-4-b.dtb ::/bcm2711-rpi-4-b.dtb
mcopy -i build/flowos-pi4.img@@1048576 firmware/boot/LICENCE.broadcom ::/LICENCE.broadcom
mcopy -i build/flowos-pi4.img@@1048576 build/bootfs/config.txt ::/config.txt
mcopy -i build/flowos-pi4.img@@1048576 build/bootfs/flowwifi.bin ::/flowwifi.bin
mcopy -i build/flowos-pi4.img@@1048576 build/kernel8.img ::/kernel8.img
mcopy -i build/flowos-pi4.img@@1048576 build/kernel8-uncached.img ::/kernel8-uncached.img

# Copy official Broadcom CYW43455 Wi-Fi firmware blobs (both canonical Linux names and 8.3 bare-metal aliases)
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.bin" ::/firmware/brcm/brcmfmac43455-sdio.bin
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.txt" ::/firmware/brcm/brcmfmac43455-sdio.txt
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.clm_blob" ::/firmware/brcm/brcmfmac43455-sdio.clm_blob
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/LICENCE.broadcom_bcm43xx" ::/firmware/brcm/LICENCE.broadcom_bcm43xx
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.bin" ::/firmware/brcm/CY43455.BIN
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.txt" ::/firmware/brcm/CY43455.TXT
mcopy -i build/flowos-pi4.img@@1048576 "$WIFI_FW/brcmfmac43455-sdio.clm_blob" ::/firmware/brcm/CY43455.CLM

echo "=== FAT32 Boot Partition Contents ==="
mdir -i build/flowos-pi4.img@@1048576 ::/
mdir -i build/flowos-pi4.img@@1048576 ::/firmware/brcm/

sha256sum build/kernel8.img build/flowos-pi4.img > build/SHA256SUMS.txt
cat build/SHA256SUMS.txt
echo "BUILD COMPLETE: build/flowos-pi4.img"
