# FlowOS Borealis 3123 — consolidated defensive source patch and detached chain results

Source-only review candidate. No integration into a full kernel, no production entropy enablement, no internet transport, real signing key, production trust anchor modification, or OTA package. Only three separate already-reviewed, non-held source files change: stricter manifest parser, ECDSA DER/curve hardening, X509 canonical serial hardening. The existing 3123 version stamp and production gate behavior are unchanged. Patch was applied to an isolated exact three-file 3123 snapshot with zero fuzz and all output bytes checked against the tested candidates.

## New native detached certificate-chain tests

50/50 actual ARM64 QEMU checks, with networking disabled. 18 detached chain scenarios (including valid direct and intermediary chains; negative host, date, absent/untrusted anchor, unsupported clock, invalid usage, bad signatures and constraints), with associated certificate parser assertions. Explicit synthetic test-only root record passed as an argument to the verifier. No production CA store was changed or installed, no TLS handshake exercised, no actual authenticated clock or production trust gate proposed.

Initial fixture run 49/50: the invalid key-usage leaf had an empty KeyUsage bit string, and its parser rejected it earlier than our assertion. The chain appropriately refused it. Retained this original log. Corrected only the synthetic fixture to use a nonempty encipherment-only extension, so the parser could accept structure while the validator rejected missing digital-signature usage. Final 50/50; no candidate-source change between these two runs. These are new isolated checks, not an end-to-end networking or release qualification.

## Before and after source SHA-256
- kernel/borealis_ota_manifest.flow: 370db305bbceb9a184a49a835ea0e0cc68a95e4be8e86d08aa7f60effae4ad00 -> b8682070ea6deebd9fb92d67129cf9b347aac3898a14d6df89563ee4b38c3cb2
- kernel/crypto_ecdsa.flow: db39a0fcbead20ca95d92007dab5a9aba14df35a710c8a43d35d3601e59ca10e -> 6d99aa5b80ee69d62cb5a3eb0d039b44adc350b74d305611ed687deb8035eb80
- kernel/tls13_x509_browser.flow: 0a2a88fa5776f00f28445ecccb940624526e63a39419e16e2e2c671c64607796 -> 197c7ac1537b7f5e70fc4fe4a4ea45178e36706d9dc02c68b9578c1ed72306f6

## Package SHA-256s
9f4ac9aacd17978fcf749040696981314617fbe4be470789309d08b7ee1cf19b  Borealis-3123-parser-crypto-review-only.patch
e9f05ebb50622f91f090384452636da7b7ed42600e483bd70dac99cf673a7cde  evidence/chain-final-native.log
1239a8e0c2318db9a65e0de00d806494f86315da136f4172cac1f613b6378e78  evidence/chain-initial-fixture.log
741e8bf7df23f2b77058036f22828a4e308b9defbf4082f69a7ac2d9663973e5  evidence/chain-results.json
e0e8f599a67b9641066199304a6144ec78e098975ba09233f4f63ee0a072c296  evidence/chain-initial-fixture-results.json
