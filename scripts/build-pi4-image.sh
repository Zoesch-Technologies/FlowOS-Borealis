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
BOREALIS_ENABLE_P4_EXPAND="${BOREALIS_ENABLE_P4_EXPAND:-1}"
EXPAND_MODE_FLOW="kernel/expand_mode_enabled.flow"
if [ "$BOREALIS_ENABLE_P4_EXPAND" = "0" ]; then EXPAND_MODE_FLOW="kernel/expand_mode_disabled.flow"; fi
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
    kernel/net_native_stream.flow \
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
    kernel/borealis_partitions_pi4.flow \
    "$EXPAND_MODE_FLOW" \
    kernel/borealis_expand_pi4.flow \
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
    kernel/borealis_wifi_sound_pi4.flow \
    kernel/borealis_block_pi4.flow \
    kernel/borealis_block_hw_pi4.flow \
    kernel/borealis_exfat_pi4.flow \
    kernel/borealis_fat32_lfn_pi4.flow \
    kernel/borealis_fileops_pi4.flow     kernel/borealis_docio_pi4.flow \
    kernel/crypto_sha512.flow \
    kernel/crypto_rsa_pss.flow \
    kernel/crypto_ecdsa.flow \
    kernel/borealis_ota_manifest.flow \
    kernel/borealis_ota_boot.flow \
    kernel/borealis_ota_http.flow \
    kernel/borealis_ota_ui.flow \
    kernel/borealis_files_app_pi4.flow \
    kernel/borealis_fonts_pi4.flow \
    "${BOREALIS_TEST_DISK_MOD:-kernel/borealis_test_disk_off.flow}" \
    kernel/borealis_usb_csw_hook_off.flow \
    kernel/crypto_aes_gcm.flow \
    kernel/tls13_ca_store.flow \
    kernel/tls13_ntp.flow \
    kernel/tls13_x509_browser.flow \
    kernel/tls13_browser.flow \
    kernel/borealis_browser_native.flow \
    kernel/borealis_browser_net.flow \
    kernel/js_platform_arm64.flow \
    kernel/js_mem.flow \
    kernel/js_gc.flow \
    kernel/js_lexer.flow \
    kernel/js_parser.flow \
    kernel/js_compiler.flow \
    kernel/js_vm.flow \
    kernel/js_builtins.flow \
    kernel/js_builtins2.flow \
    kernel/js_regexp.flow \
    kernel/js_embed.flow \
    kernel/borealis_browser_js.flow \
    kernel/borealis_browser_html.flow \
    kernel/borealis_browser_render.flow \
    kernel/borealis_browser_ui.flow \
    kernel/borealis_clock_pi4.flow \
    kernel/borealis_flowword_pi4.flow \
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

echo "=== [4/4] Packaging flashable Borealis 4-partition MBR image (353 MiB: Boot + System + Recovery + My Files) ==="
python3 scripts/build_borealis_image.py --wifi-fw "$WIFI_FW" --output build/flowos-pi4.img --identity-file security/borealis_ota_lineage.hex

echo "=== FAT32 Boot Partition Contents ==="
mdir -i build/flowos-pi4.img@@1048576 ::/
mdir -i build/flowos-pi4.img@@1048576 ::/firmware/brcm/

sha256sum build/kernel8.img build/kernel8-uncached.img build/flowos-pi4.img > build/SHA256SUMS.txt
cat build/SHA256SUMS.txt
echo "BUILD COMPLETE: build/flowos-pi4.img"
