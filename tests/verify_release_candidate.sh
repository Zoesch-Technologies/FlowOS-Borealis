#!/usr/bin/env bash
# Generic candidate preflight. Never attest physical hardware here.
set -euo pipefail
cd "$(dirname "$0")/.."
for test in verify_usb_boot verify_wifi_config verify_wpa2 verify_network verify_net_services verify_hid_vectors verify_usb_fat32 verify_vault_notes verify_gfx_vectors verify_astral verify_celestial verify_viewcache verify_blit verify_pulse verify_app_vectors verify_editors verify_app_router verify_marketplace_vectors verify_app_runtime verify_audio_ui verify_prior_media verify_prior_png verify_prior_jpeg verify_wav verify_wav_storage verify_avi verify_avi_storage verify_media_runtime verify_astral_gates verify_astral_focus_wifi verify_borealis_scheduler; do
    printf '\n=== %s ===\n' "$test"
    bash "tests/$test.sh"
done
python3 tests/verify_marketplace_seed.py
python3 -m unittest discover -s tests -p test_audio_pack.py -v
# Fail if any personalized network configuration is present in the generic build.
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
mcopy -o -i 'build/flowos-pi4.img@@1048576' ::flowwifi.bin "$tmp"
python3 - "$tmp" <<'PY'
from pathlib import Path
import sys, struct
assert Path(sys.argv[1]).read_bytes() == bytes(112), "Generic image contains personalized Wi-Fi data"
print("PASS: generic image contains blank Wi-Fi configuration")
with open("build/flowos-pi4.img","rb") as disk:
    disk.seek(133120*512)
    header=disk.read(512)
    expected=b"FLOWVAULT_PI4_V1"+struct.pack("<QQQ",1,129024,512)+b"FLOWNOTES_PI4_V1"+struct.pack("<QQQQQ",1,1,5,4,1536)
    assert header[:len(expected)]==expected, "VaultFS journal marker mismatch"
    assert disk.read(8*512)==bytes(8*512), "Generic Notes slots must be empty"
print("PASS: explicit VaultFS Notes journal marker and empty reserved slots")
PY
sha256sum build/kernel8.img build/flowos-pi4.img > build/SHA256SUMS.txt
echo "PASS: generated candidate checksum manifest"
echo "Physical qualification and security gates remain independent; see PRODUCTION_READINESS.md"
