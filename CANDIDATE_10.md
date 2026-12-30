# FlowOS 1 Astral — Pi 4 candidate 10

Candidate 9 was observed on a physical Pi 4 4GB booting to the native desktop.
Owner confirmed the anti-aliased graphics; hardware showed radio 6/6, join 8
(auth not confirmed), USB P1 (PCIe link down). Candidate 10 retains the same
desktop rendering, removes an inherited false active-browser indicator, and
tries a BCM2711 PCIe reset and configuration sequence only if the firmware
left the link down. Uses the Pi firmware VL805 reset tag, without overwriting
EEPROM. P6-13 are native fallback stages; X and D describe the host and device.
The older licensed vendor radio firmware is still a bring-up candidate, not a
production-certified radio release.

Wi-Fi: disable device-to-host SDPCM aggregation where supported, issue an
explicit extended join scan with defaults, fall back to legacy SET_SSID only
if unsupported, require both association and supplicant completion events,
and show valid event count E, raw receive event/data count R, glom count G,
and last event/status. Distinguish failure from an unconfirmed timeout.
Only then attempt DHCP and the DNS/TCP probe. These do not implement TLS,
a full browser, USB storage after boot, or native routing.

The primary references are Linux brcmfmac SDIO/cfg80211 and Pi Linux BCM2711
PCIe/reset drivers; new code is written in Flow. Native protocol and HID
fixtures are synthetic; emulator does not emulate physical Wi-Fi or VL805.
Never commit credentials or PMK material. Personalized images are private.
