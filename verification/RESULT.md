# Astral native Pi 4 hardware-test candidate – verification result
Final integrated build completed; all 30 automated regression suites exited successfully, including 1,231 PASS-prefixed evidence lines (not a count of unique independent tests). No FAIL-prefixed lines. Supplemental five audio-packing unit tests also passed. The image's credential file consists of 112 zero bytes; the VaultFS initial journal and reserved Notes slots are blank and checked. Actual complete kernel boot and full UI navigation were tested in QEMU, including the Wi-Fi screen, focus, launcher, FlowGuard, and HTTPS readiness diagnostic.
 
Kernel SHA256: c6a09e8dda3b65ed2cae557982d230c664ddd106f09e6af7850adbcf32e0e388
Raw 128 MiB image SHA256: f82955ce8c61a701c6a306eb789635ac44d5d3b54f03c9a6b1d2f8a9c4e138b0

Not production-certified: native Pi4 physical Wi-Fi radio and USB receiver, actual HDMI audio, reboot/storage durability and genuine captive portal sign-in need hardware. Public HTTPS/secure sign-in, isolation, and third-party package installs remain blocked, not falsely enabled. The real TLS1.3 OpenSSL interoperability, DHCP, portal classifier/viewer and auth-parser standalone tests are distinct component-level proofs, not live system usage.
