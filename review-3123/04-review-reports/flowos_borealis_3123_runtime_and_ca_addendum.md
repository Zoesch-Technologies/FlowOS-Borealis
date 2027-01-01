# FlowOS (Borealis Build 3123) — Runtime Helpers, Compiler Intrinsics & CA Trust Store Review Addendum

**Date:** January 1, 2027  
**Target:** `Borealis-3123-Runtime-and-CA-Review-Pack.zip` (40 files total; **39/39 listed SHA-256 checksums and exact byte sizes verified** against `README.md`)  
**Companion Report:** `flowos_borealis_3123_full_source_review.md`  
**Nature of Review:** Pure defensive static source review covering every external helper previously flagged as out of scope, plus the active CA trust store and generator.

---

## Executive Verdict

- **Critical / High vulnerabilities found:** **0**.
- **Important correction to Round 2:** Build 3123 does **not** use the legacy 146-root Debian CA store (`docs/BROWSER_CA_STORE.md`). It uses the restricted **101-anchor Mozilla NSS snapshot** (`2026-12-29`, commit `c5db010961ea007d5417661964fa5ed3c870bd4c`, `certdata.txt` SHA-256 `6d177e33ab54b338edfee24dc3868585833636716a320a725137ab4a15927292`, packed `root-records.bin` = **64,640 bytes** = 101 × 640 B).
- **Compatibility verified:** Every single active root anchor passed our strict `serialNumber` hardening check (**101/101** positive, `<= 20` canonical DER octets; `nonpos=0`, `over20=0`), so `FlowOS-3123-Low-Hardening-Patch.zip` is safe to apply against build 3123's CA store.
- **New Medium (pre-production) finding:** `kernel/net_native_stream.flow` (lines 278–279, 358–359) and `kernel/net_native_stream_poll.flow` (lines 32–33, 143–144) derive DNS `qid`/`sport` and TCP `iss`/`lport` from the raw monotonic counter `arm cntpct`. That is expected while `pi entropy generate` is disabled, but must be migrated to DRBG-backed randomness before enabling live production networking.
- **Fail-closed posture:** Confirmed intact. `security/time_authority_pin_disabled.flow` returns `0`, `utcv issue challenge` calls the disabled `pi entropy generate`, and `compiler/native_arm64.flow:1633` refuses `cpu rdrand64`/`cpu rdseed64` at compile time on `arm64-pi4`.

---

## Helper-by-Helper Review Results

| Symbol(s) | Defined In | Static Review Finding |
|---|---|---|
| `pqc ct eq`, `pqc memzero`, `pqc memcpy` | `crypto/sha3.flow:17–54` | **Pass.** `pqc ct eq` uses XOR/OR accumulation across the full length (no early return). `pqc memzero` writes 64-bit then 8-bit zeros. `pqc memcpy` checks 8-byte alignment on both `dst` and `src` before u64 transfers. |
| `arm sha256 blocks` | `compiler/intrinsics/sha256_blocks.S`, `compiler/native_arm64.flow:1127` | **Pass.** Standard scalar ARMv8-A FIPS 180-4 SHA-256 compression. Checks `1 <= count <= 256`, loads message words byte-by-byte (unaligned-safe), zero stack spills or optional ISA dependencies. |
| `arm dsb`, `arm sctlr read`, `cpu rdrand64`/`rdseed64` | `compiler/native_arm64.flow:1490–1511, 1633` | **Pass.** `arm dsb` emits `DSB SY` (`0xD5033F9F`); `arm sctlr read` emits `MRS X0, SCTLR_EL1` (`0xD5381000`). Both x86 RNG intrinsics are explicitly rejected at compile time (`FLOW_ERR:4002`) so a counter is never substituted for entropy. |
| `pi timer us` | `kernel/bcm2711_uart.flow:126–136` | **Pass (with note).** Reads `arm cntfrq` / `arm cntpct` (defaults to 54 MHz if `cntfrq == 0`). For authenticated TLS time bounds, the stack properly uses `security/time_pi_counter.flow` (`utc counter millis`) instead, which fails closed with `-1` rather than fabricating a frequency. |
| `utc authority active`, `utc authority read` | `security/time_bootstrap_pi4.flow:269–300` | **Pass.** Strong design: fails closed without provisioned pin, requires matching active link generation and phase `3..5`, restricts `out` strictly to `tls13 platform clock addr + 64`, wipes output first, validates one-shot proof handle (`gen + 2^31`) and exact `installed` timestamp, and consumes the handle **before** calling `utcv consume`. |
| Signed UTC verifier | `security/time_authority_signed.flow` | **Pass.** Enforces aligned valid address ranges and disjointness, canonical strict DER (`utcv der valid` rejects redundant leading zeros and oversized integers), domain separator `FLOWOS-UTC-V1\0\0\0`, 32-byte nonzero challenge nonce (never repeats previous nonce), `10,000 ms` max RTT/install delay, `500 ppm` drift bound, monotonic rollback latch, and zero-pin production stub (`security/time_authority_pin_disabled.flow`). |
| `nstr connect/send/recv/close` | `kernel/net_native_stream.flow`, `kernel/net_native_stream_poll.flow` | **Pass with 1 pre-production Medium note.** Enforces single-stream ownership, bounded deadlines, validated link generation/route epoch/IPv4 scoping on the 4-entry ARP cache (15 s expiry, learned only from validated ARP replies), and strict port (`1..65535`) / hostname (`1..253`) bounds. **Note:** DNS `qid`/`sport` and TCP `iss`/`lport` currently derive from `arm cntpct` (lines 278–279, 358–359). |
| Bare-metal TCP & codecs | `kernel/net_tcp_pi4.flow`, `kernel/net_services_codec.flow` | **Pass.** Strict IPv4/UDP/TCP header length and checksum verification; rejects `URG` and `SYN+FIN`; enforces exact `RCV.NXT` on `RST`; drops out-of-order segments; bounds DNS compression to backward-only pointers (`pointer < pos`, max 16 jumps, max 128 labels); rejects `TC=1` truncated DNS; validates CNAME chains; rejects `Transfer-Encoding` and mismatched `Content-Length` in diagnostic HTTP/1.0. |
| CA trust store (`101` anchors) | `kernel/tls13_ca_store.flow`, `qualification/root/generate_restricted_ca_store.py` | **Pass.** Pins Mozilla NSS `certdata.txt` SHA-256 and commit. Requires 1-to-1 `CKO_NSS_TRUST` match (`CKA_CERT_SHA1_HASH`, `CKA_ISSUER`, `CKA_SERIAL_NUMBER`), `CKT_NSS_TRUSTED_DELEGATOR`, `CKA_NSS_MOZILLA_CA_POLICY == CK_TRUE`, and **no** `CKA_NSS_SERVER_DISTRUST_AFTER`. Excludes roots with unrepresentable extensions (`NameConstraints`, `PolicyConstraints`, `inhibitAnyPolicy`, `PolicyMappings`, `EKU`, or unknown critical extensions). Enforces `bc.ca == True`, `path_length is None`, `key_cert_sign`, RSA `2048/3072/4096` or ECDSA P-256/P-384, unique root identities, and **101/101** positive `<= 20`-byte DER serials. |

---

## Remaining Notes & Minor Hardening Items

1. **[Medium — Pre-Production] Predictable DNS `qid`/`sport` and TCP `iss`/`lport`** (`kernel/net_native_stream.flow:278–279, 358–359`; `kernel/net_native_stream_poll.flow:32–33, 143–144`): Replace `arm cntpct` with DRBG-backed randomness once `pi entropy generate` is qualified and enabled, to prevent off-path DNS cache/response spoofing and TCP sequence prediction.
2. **[Low — Documentation]** Archive or label `docs/BROWSER_CA_STORE.md` and `scripts/generate_ca_store.py` as deprecated so future reviews don't confuse the legacy 146-root Debian list with the active 101-anchor restricted Mozilla store.
3. **[Low — Architectural]** As noted in `qualification/time-bootstrap/README.md`, the `0x07200000–0x07208000` reservation is currently software-enforced (not MMU/DMA hardware isolation). Keep full physical memory map auditing on the checklist before enabling live networking.

---

## Updated Status Against Dot's 3 Remaining Items

1. **v2 manifest parser fix:** Ready in `FlowOS-Source-Review-And-Fixes-v2.zip` (still needs to be merged into the exact release revision). `FlowOS-3123-Low-Hardening-Patch.zip` is also confirmed 100% compatible with all 101 active CA root anchors.
2. **Remaining low-level networking, clock, crypto helpers, and CA trust store:** **Now fully reviewed and verified in this addendum** (39/39 archive SHA-256s matched, 0 Critical/High issues).
3. **Actual native negative tests & Pi 4 entropy testing on the exact release revision:** Still required on the merged release build (synthetic/QEMU logs in `qualification/` are properly labeled as historical/deterministic, not physical Pi 4 qualification).
