# FlowOS 1 Astral — Pi 4 readiness gates

## Known-good hardware baseline (Candidate 12)
Physical Raspberry Pi 4 Model B / 4 GB, USB flash boot, 2026-12-30:
- Booted native ARM64 Flow kernel to the Astral desktop.
- Keyboard receiver enumerated and switched Home/Settings. Mouse receiver
  enumerated and user confirmed actual cursor movement.
- WPA2 authentication, DHCP lease, DNS and a TCP 443 SYN/ACK probe succeeded
  on the owner's private network. This is not a full TCP/TLS/browser test.
- User approved graphics sharpness. First desktop preparation and screen
  switching are still slower than desired.

Candidate 12 is a rollback point, not a production release. Do not replace
the known-working PCIe/HID/radio code casually. The physical image contains
credential-equivalent material and is private; generic release images MUST
contain a zero-filled 112-byte boot configuration.

## Release gates

| Gate | Current status | Required evidence |
|---|---|---|
| USB firmware boot | Single hardware configuration works | Five cold starts and three restarts, no SD, two known-good USB drives, documented boot firmware requirements |
| User input | Wireless keyboard and mouse work | Hotplug/replug, key repeat and modifiers, mouse click/scroll, cursor bounds, alternate wired and wireless HID, no lost events over a sustained session |
| Graphics | Original Astral desktop confirmed; latency remains | 1920×1080 and 1280×720, repeatable timing from cold start and input to complete frame, no tearing, clipping or cursor artifacts; target under 1 second for view switches |
| Wi-Fi | WPA2, DHCP, DNS and TCP probe passed once | Three cold connections, reconnect after temporary AP outage, restart/rekey, lease renewal, disconnect state and retry, network without correct credentials must fail safely, WPA2 and mixed-mode coverage |
| Network beyond probe | Not implemented/certified | Stateful TCP with retransmission, DNS validation/multiple responses, TLS with certificate and hostname validation, accurate clock, browser/app integration |
| Firmware/security | Older 2021 vendor supplicant build is a bring-up dependency | Vendor-supported security-reviewed firmware path; independent host supplicant or supported offload, regional configuration chosen by user, secure credential lifecycle; no secrets in public artifacts |
| Storage | Firmware boot reads USB; native USB mass storage not implemented | Native detection and isolated scratch-disk read/write; FAT and VaultFS integrity, safe unmount/power loss, capacity expansion on supported drives |
| Ethernet | Deferred on USB-first boot | Link, DHCP, DNS, TCP, unplug/replug; document Wi-Fi-only scope if not shipped |
| Stability | Short physical session only | Long-duration workload, memory/resource limits, brownout/power recovery, watchdog/diagnostics; no data loss |
| Desktop/apps | Home and Wi-Fi diagnostics function; app icons are not full apps | App launch paths, error states, settings, persistent user files, no false active indicators; document actual supported features |
| Distribution | Private test image built | Clean generic image, pinned source/compiler and firmware, licenses, SHA256 manifest, documented Rufus/Imager recovery and supported hardware, no credentials, no premature production label |

All statuses are evidence-based. QEMU does not model the real CYW43455 and
VL805; native wire-format fixtures and emulator boot complement physical tests
but never replace them. A release must include a versioned test report and
explicitly state any features excluded from its scope.
