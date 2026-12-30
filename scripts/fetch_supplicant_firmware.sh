#!/usr/bin/env bash
# Experimental vendor-supplied internal WPA supplicant firmware.
# Original 7.45.265 remains untouched. Download only exact licensed bytes.
set -euo pipefail
cd "$(dirname "$0")/.."
target=firmware/test-supplicant
mkdir -p "$target"
fw="$target/brcmfmac43455-sdio.bin"
expected=8868b5420be1191355d62690da4d96d14d30c1b3899d02fd15e9d664596650f9
if ! printf '%s  %s\n' "$expected" "$fw" | sha256sum -c --status 2>/dev/null; then
    tmp=$(mktemp "$target/.firmware.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    curl -fLsS --max-time 60 https://raw.githubusercontent.com/RPi-Distro/firmware-nonfree/bullseye/debian/config/brcm80211/cypress/cyfmac43455-sdio-standard.bin -o "$tmp"
    printf '%s  %s\n' "$expected" "$tmp" | sha256sum -c
    mv "$tmp" "$fw"
fi
# Regulatory CLM from the Bullseye release has the exact same SHA-256 as the
# existing licensed Pi-specific blob. Board-specific NVRAM is unchanged.
printf '%s  %s\n' 9823842cae9fb9a5dd1e5fb31f595516ec7deee341354bef30bb3026eee29cc1 firmware/brcm/brcmfmac43455-sdio.clm_blob | sha256sum -c
cp firmware/brcm/brcmfmac43455-sdio.clm_blob "$target/"
cp firmware/brcm/brcmfmac43455-sdio.txt "$target/"
cp firmware/brcm/LICENCE.broadcom_bcm43xx "$target/"
