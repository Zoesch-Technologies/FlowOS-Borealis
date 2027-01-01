# FlowOS Borealis Build 3123 — Complete Consolidated Kit

Everything from the full security review, verified patches, Dot's QEMU logs, and the entropy/time integration files is organized in this one folder.

## Folder Map

- **`01-patches/`**
  - `Borealis-3123-parser-crypto-review-only.patch` — **Apply this first.** Dot's verified consolidated patch against exact build 3123 (v2 OTA JSON manifest parser + ECDSA DER/curve guard + X.509 `serialNumber` check; zero fuzz, 101/101 CA root compatible).
  - `borealis_ota_manifest_patched_v2.flow` — Standalone full copy of the patched v2 manifest parser if you prefer replacing the file directly.
  - `net_id_helpers.flow` — Dot's hardened, tested (`27/27` QEMU) replacement helper for DNS/TCP random IDs.
  - `flowos_3123_drbg_net_ids.patch` — Patch wiring DRBG-backed IDs into `kernel/net_native_stream.flow` and `kernel/net_native_stream_poll.flow` (fails closed until `pi entropy generate` is enabled).

- **`02-entropy-and-time-kit/`**
  - `flowos_utc_authority_server.py` — Minimal `FLOWOS-UTC-V1` TCP server + local `--keygen` tool that generates your dedicated P-256 keypair locally (mode `0600`) and writes a public-key-only `time_authority_pin_pi4.flow` file.
  - `time_authority_pin_pi4.flow.template` — Fail-closed `utcv pin addr` stub template.
  - `utc_frame_review.py` — Pure Python wire-format reference tested by Dot (`13/13` checks).
  - `net_native_stream.flow` & `net_native_stream_poll.flow` — Full patched copies matching `flowos_3123_drbg_net_ids.patch`.

- **`03-dot-verified-evidence/`**
  - `chain-chain-final-native.log` & `chain-chain-results.json` — Dot's **50/50 PASS** native QEMU certificate-chain suite.
  - `id-time-native.log` & `id-time-result.json` — Dot's **27/27 PASS** native QEMU ID/time building-block suite.

- **`04-review-reports/`**
  - `flowos_borealis_3123_full_source_review.md` — Complete static review of all 17 build-3123 modules + `tls13_browser.flow`.
  - `flowos_borealis_3123_runtime_and_ca_addendum.md` — Complete static review of all 39 runtime/compiler helpers and the verified **101-anchor Mozilla CA store** (101/101 serial compatibility).

- **`05-native-tests/`**
  - `test_security_negative.py` — Standalone 25-check native QEMU negative test runner.

## Quick 3-Step Order When You're Ready

1. On a **new test branch** of your build-3123 checkout: `git apply 01-patches/Borealis-3123-parser-crypto-review-only.patch`
2. Check your memory map for a free 65-byte slot outside `0x07200000..0x07208000`, then run `python3 02-entropy-and-time-kit/flowos_utc_authority_server.py --keygen --pin-addr <ADDR> --out-dir ./utc_keys` locally (keep the private key off the Pi and out of git).
3. Wire `pi entropy generate` + your generated `time_authority_pin_pi4.flow` + `01-patches/net_id_helpers.flow` on your test branch and verify on your Pi 4.
