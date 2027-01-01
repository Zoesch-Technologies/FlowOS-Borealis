# FlowOS (Borealis Build 3123) — Full-Stack TLS, X.509, Entropy & OTA Source Review

**Date:** December 31, 2026  
**Target:** FlowOS Borealis **build 3123** (Raspberry Pi 4 / Cortex-A72, bare-metal Flow language)  
**Scope:** Complete static source review across all **17 build-3123 modules** (5,777 lines of `.flow`, 264,838 bytes, 17/17 SHA-256 verified), combined with earlier Round 1 review of `tls13_browser.flow` (1,592 lines) and Stage 36 X.509/DER modules.  
**Nature of Review:** Pure defensive static source review against Dot's four-item networking release gate. No credentials, keys, or secrets were included or requested.

---

## Executive Verdict

- **Critical / High vulnerabilities found:** **0** in the reviewed modules.
- **Medium vulnerabilities found:** **2** (both in `kernel/borealis_ota_manifest.flow`, already confirmed byte-identical across builds 3116 and 3123 by Dot; **fixed in our verified v2 patch**, `FlowOS-Source-Review-And-Fixes-v2.zip`, pending merge into build 3123).
- **Low / Informational hardening items:** **9** across `tls13_browser.flow`, `kernel/tls13_x509_browser.flow`, `kernel/crypto_ecdsa.flow`, `kernel/crypto_aes_gcm.flow`, `security/x25519.flow`, `kernel/crypto_rsa_pss.flow`, and `security/tls13_core.flow`.
- **Production fail-closed posture:** **Verified intact.** Every production enablement gate in build 3123 hard-returns `0` and fails closed.
- **Status vs. Dot's 4-item source review gate:** **Substantially satisfied for all reviewed Flow source modules.** Remaining items outside static source review are (1) merging the v2 manifest patch + minor Low hardening fixes if desired, (2) auditing the remaining external/low-level runtime helpers and Mozilla root CA store blob, and (3) runtime/hardware qualification (host-side fuzzing, negative TLS/X.509 test suite, Pi 4 cold-boot RNG testing, and compiler/constant-time checks).

---

## Status Against Dot's 4-Item Checklist

| Gate Item | Primary Modules Reviewed | Static Status | Key Remaining Work |
|---|---|---|---|
| **1. TLS 1.3 handshake** | `tls13_browser.flow`, `security/tls13_core.flow`, `security/tls13_platform_pi4.flow`, `kernel/borealis_browser_native.flow`, `security/x25519.flow`, `security/chacha20_poly1305.flow`, `kernel/crypto_aes_gcm.flow`, `kernel/crypto_rsa_pss.flow`, `security/rsa_sha256_verify.flow`, `kernel/crypto_ecdsa.flow`, `crypto/sha256.flow`, `kernel/crypto_sha512.flow` | **Pass (with Low notes)** — Fail-closed gates intact; AEAD tag verified before decrypt; TLS 1.3-only ClientHello. | Merge `tls13_browser.flow` stray-NUL & hostname-length patch; audit external `nstr *` / `pqc *` / `arm sha256 blocks`; run negative handshake tests. |
| **2. Certificate & hostname validation** | `kernel/tls13_x509_browser.flow` (active WebPKI verifier), `security/x509_trust_disabled.flow`, `security/time_clock.flow`, plus Stage 36 `der.flow`, `x509_cert.flow`, `x509_hostname.flow`, `x509_path.flow` | **Pass (with Low notes)** — Strict DER, no CN fallback, IPv4 literal rejection, critical/duplicate extension rejection, `pathLen` & cycle protection, monotonic authenticated UTC clock gate. | Audit external `utc authority active/read` and the 146-root CA store blob; optional Low DER/CA hardening below. |
| **3. Entropy / RNG** | `security/entropy_pi4.flow`, `security/hmac_drbg.flow` | **Pass (statically; intentionally disabled in prod)** — `pi entropy generate` wipes output and returns `0`; SP 800-90A HMAC-SHA256 DRBG is clean, byte-safe for Device memory, and caps calls at 1,024 per reseed. | Hardware cold-boot entropy characterization and statistical/health testing on physical Pi 4 hardware before enabling. |
| **4. Inbound data parsing** | `kernel/borealis_ota_manifest.flow`, `kernel/tls13_x509_browser.flow`, `kernel/crypto_ecdsa.flow`, `tls13_browser.flow` | **Action required (Medium)** — Build 3123 manifest parser still has both byte-identical defects; fixed in our v2 patch. | Merge `FlowOS-Source-Review-And-Fixes-v2.zip` (`ota json read uint` overflow guard + `ota json find key` object/array nesting & closed-root parser); run parser fuzzing. |

---

## Verified Fail-Closed Production Gates

Every production trust and enablement gate inspected in build 3123 returns `0` unconditionally:

| File & Lines | Function | Behavior |
|---|---|---|
| `security/tls13_platform_pi4.flow:26–28` | `btls native production authorized` | Returns `0` (native browser TLS production disabled). |
| `security/tls13_core.flow:161–163` | `tls13 peer trust ready` | Returns `0` (legacy peer trust disabled). |
| `security/x509_trust_disabled.flow:4–6` | `x509 provisioned pin` | Returns `0` (no provisioned pin registry active). |
| `security/entropy_pi4.flow:204–209` | `pi entropy generate` | Wipes valid output range `[out ptr, out ptr + n)` and returns `0` (diagnostic pass remains unqualified). |
| `tls13_browser.flow:61–63` | `btls test bridge allowed` | Returns `0` (UART bridge and timer DRBG disabled). |

---

## Verified Build-3123 Module Inventory (17/17 SHA-256 Verified)

| Module Path | Bytes | Lines | SHA-256 |
|---|---:|---:|---|
| `crypto/sha256.flow` | 15,964 | 330 | `08ca65b9595796d03fd79ed97e2d9039881a46e0eee3abe3a4fc4f894293d299` |
| `kernel/borealis_browser_native.flow` | 2,052 | 51 | `b31f01c1278357fb71662c9c651c672feea009dcf8792e60b0d086ccac145347` |
| `kernel/borealis_ota_manifest.flow` | 16,591 | 450 | `370db305bbceb9a184a49a835ea0e0cc68a95e4be8e86d08aa7f60effae4ad00` |
| `kernel/crypto_aes_gcm.flow` | 19,123 | 361 | `98119c29ba21e7aa55c5568ac633a740977d10cc7617a9630460b056308d94be` |
| `kernel/crypto_ecdsa.flow` | 29,419 | 726 | `db39a0fcbead20ca95d92007dab5a9aba14df35a710c8a43d35d3601e59ca10e` |
| `kernel/crypto_rsa_pss.flow` | 17,702 | 419 | `01e1caaabd20b19cdc23caa0afc45a150c7526333644d2efa5f1b8f13fb60156` |
| `kernel/crypto_sha512.flow` | 25,431 | 393 | `6c6f8878b9adb29e046efacb931ed5646d744efa2ed84788d6149764db684eaf` |
| `kernel/tls13_x509_browser.flow` | 47,872 | 992 | `0a2a88fa5776f00f28445ecccb940624526e63a39419e16e2e2c671c64607796` |
| `security/chacha20_poly1305.flow` | 19,884 | 378 | `05bf25f31f8e9099f6f5ebc19dd9fd87e68c6d8c9b049eedceb0b0f046a9705e` |
| `security/entropy_pi4.flow` | 8,956 | 215 | `8eaba24bd84e021050661c47b26ff271524536ca3a5fa3a2238ca2aa87942e9f` |
| `security/hmac_drbg.flow` | 6,464 | 161 | `f2891029c95b1d9fc6c5e4908b248b8355884d258662f49614e9f4c54bf8a366` |
| `security/rsa_sha256_verify.flow` | 11,528 | 282 | `5577feee072e01940a3a902c261652ea5ebd04310198f58ef59d3756b91f3b5e` |
| `security/time_clock.flow` | 8,859 | 191 | `78e8c7c4faa3b4499340412abb5ad6b886851c73415656474128024ea922bb40` |
| `security/tls13_core.flow` | 20,412 | 459 | `6670ab862797530c8e23f524125e0fc6040f885c922631fca933d40f9f863be7` |
| `security/tls13_platform_pi4.flow` | 3,829 | 93 | `5fd62b1dc2c59b280b7d8d23069d33d9b3b030ba573bf876465727355c08d9c2` |
| `security/x25519.flow` | 10,346 | 270 | `c82f5b04833ac1eb6d406107bdb2e5819bc9f3f8948b2e1c553eec0154b0c583` |
| `security/x509_trust_disabled.flow` | 406 | 6 | `063d4c741e34e9f7746314f436d5f98e78c160f8493f9de648603c027614fca4` |
| **Total (17 `.flow` files)** | **264,838** | **5,777** | **17/17 matched archive manifest** |

*Also reviewed in Round 1:* `tls13_browser.flow` (1,592 lines, SHA-256 `0909a1cdf130bca2126668de99518459348c078d66db7905b1b753ad9df46f87`), plus Stage 36 `security/der.flow`, `security/x509_cert.flow`, `security/x509_hostname.flow`, and `security/x509_path.flow`.

---

## Verified Architectural Strengths

1. **Active WebPKI X.509 Verifier (`kernel/tls13_x509_browser.flow`):**
   - Strict DER TLV parser (`bx509 tlv`) rejects indefinite lengths, non-canonical lengths, leading-zero length encodings, and high tags.
   - Enforces inner TBS `signatureAlgorithm` byte-equality with the outer signature algorithm (line 633).
   - Rejects unknown critical extensions, duplicate extension OIDs, and unsupported policy/constraint extensions (`NameConstraints`, `PolicyMappings`, `PolicyConstraints`, `inhibitAnyPolicy`, lines 454–457).
   - Matches hostnames strictly against SAN `dNSName` with **no CN fallback** (line 811) and rejects numeric IPv4 literals as DNS references (lines 777–788).
   - Enforces leaf `is_ca == 0`, `KeyUsage digitalSignature`, `EKU serverAuth`, intermediate `has_bc == 1 && is_ca == 1`, `KeyUsage keyCertSign`, `pathLen` limit (`depth > pathmax`, line 961), and cycle protection via `seen` bitmask.
   - Checks Root CA DN hash equality with constant-time `brsa ct eq` and enforces full UTC validity against the authenticated clock.
2. **Authenticated Monotonic Clock & Platform Isolation (`security/time_clock.flow`, `security/tls13_platform_pi4.flow`, `kernel/borealis_browser_native.flow`):**
   - `time_clock.flow` separates display vs. authenticated high-water marks, accounts for 500 ppm drift, and fails closed in `utc clock tls validity` unless `provenance == 3` and `utc authority active == 1`.
   - `tls13_platform_pi4.flow` hard-scopes the session pointer, uses a reserved staging region, enforces the 30-day trust snapshot window (`1798562398000 <= low <= high < 1801154398000`, lines 46–51), and wipes staging memory after copying.
   - `borealis_browser_native.flow` restricts the native TCP adapter to single-stream ownership (`ota radio owned == 0`, `fd == 1`).
3. **SP 800-90A HMAC-SHA256 DRBG (`security/hmac_drbg.flow`):**
   - Uses byte-safe `entropy bytecpy` to avoid unaligned 64-bit accesses in Device memory, enforces context overlap checks, caps generation at 1,024 calls per reseed, wipes scratch state, and calls `drbg core update` cleanly after generating output (line 158).
4. **Modern Cryptographic Primitives:**
   - **ChaCha20-Poly1305 (`security/chacha20_poly1305.flow`):** Clean RFC 8439 implementation using 5×26-bit limbs; verifies tag via `pqc ct eq` **before** decrypting and zeroes `pt out` on mismatch (lines 306–310).
   - **AES-128/256-GCM (`kernel/crypto_aes_gcm.flow`):** Verifies GHASH authentication tag in constant time **before** decrypting ciphertext (lines 332–342).
   - **X25519 (`security/x25519.flow`):** Clean RFC 7748 Montgomery ladder with constant-time conditional swap (`x25519 fe cswap`), proper scalar clamping (lines 215–216), and conditional swap in `fe pack` (lines 171–172).
   - **ECDSA P-256 / P-384 (`kernel/crypto_ecdsa.flow`):** Validates `1 <= r, s < ord`, `0 <= Qx, Qy < p`, verifies **Q is on the curve** ($y^2 \equiv x^3 - 3x + b \pmod p$, lines 677–687), and rejects point at infinity (line 706).
   - **RSA (`kernel/crypto_rsa_pss.flow`, `security/rsa_sha256_verify.flow`):** Validates odd modulus, `sig < m`, odd `e >= 3`, `0xBC` trailer, unused top bits, and compares final digest/PSS hash with `brsa ct eq` (line 418) / `pqc ct eq`.

---

## Findings by Severity

### Medium (Open in Build 3123 — Fixed in v2 Patch)

1. **`ota json read uint` integer overflow (`kernel/borealis_ota_manifest.flow`)**  
   Unbounded decimal accumulation can wrap 64-bit integers on crafted manifest numeric fields. **Status:** Fixed in `FlowOS-Source-Review-And-Fixes-v2.zip` with an 18-digit overflow guard.
2. **`ota json find key` shallow JSON scanning (`kernel/borealis_ota_manifest.flow`)**  
   Original scanner did not properly track nested JSON object/array boundaries, escape sequences, duplicate top-level keys, or trailing garbage after the root object. **Status:** Fixed in `FlowOS-Source-Review-And-Fixes-v2.zip` (v2 addresses Dot's Round 1 feedback by tracking both `obj depth` and `arr depth`, enforcing a single fully closed root `{...}` object, and rejecting unclosed delimiters, double commas, duplicate top-level keys, and trailing non-whitespace; 11/11 test cases passed in a Python mirror).

### Low / Informational Hardening Items

3. **Stray NUL byte & missing hostname length guard (`tls13_browser.flow`, Round 1)**  
   A stray `0x00` byte appeared in a comment at offset `55473` (line 1281), and `btls build client hello` lacked an explicit `1 <= hlen <= 253` guard. **Status:** Fixed in `tls13_browser_patched.flow` inside `FlowOS-Source-Review-And-Fixes-v2.zip`.
4. **ECDSA DER leading-zero canonicality (`kernel/crypto_ecdsa.flow:354–357`)**  
   `ecdsa parse der sig` strips a leading `0x00` byte from `r`/`s` when `sl > 1`, without verifying the following byte has its high bit set (`>= 0x80`). This permits a non-canonical redundant leading zero (though negative values remain rejected). **Status:** Patched in `FlowOS-3123-Low-Hardening-Patch.zip`.
5. **ECDSA curve ID validation (`kernel/crypto_ecdsa.flow:388–393`)**  
   `ecdsa verify` treats any `curve` value other than `1` as P-256 instead of explicitly rejecting values outside `{0, 1}`. Safe with current callers; easy defense-in-depth check. **Status:** Patched in `FlowOS-3123-Low-Hardening-Patch.zip`.
6. **X.509 `serialNumber` strictness (`kernel/tls13_x509_browser.flow:624–628`)**  
   `bx509 parse cert` checks that `serialNumber` is ASN.1 `INTEGER` (tag `2`), but does not enforce positive canonical DER or the RFC 5280 `1 <= len <= 20` octet limit. **Status:** Patched in `FlowOS-3123-Low-Hardening-Patch.zip` *(compatibility note: verify against your 146-root CA store in case any legacy root uses a non-positive or >20-byte serial; leaf certs under CA/B Forum BRs always conform)*.
7. **X.509 `BasicConstraints` criticality (`kernel/tls13_x509_browser.flow:458–504`)**  
   Accepts non-critical `BasicConstraints` on CA certificates (RFC 5280 §4.2.1.9 expects critical). The verifier still enforces `has_bc == 1 && is_ca == 1`.
8. **X.509 RSA modulus byte-length policy (`kernel/tls13_x509_browser.flow:287`, `kernel/crypto_rsa_pss.flow:164`)**  
   Allows any even RSA modulus length from 256 to 512 bytes (odd, high bit set, odd `e >= 3`) rather than restricting strictly to 2048/3072/4096-bit sizes.
9. **X.509 `bx509 extract cn` naive byte scan (`kernel/tls13_x509_browser.flow:212–224`)**  
   Scans raw Subject DER for `06 03 55 04 03` (`OID 2.5.4.3`). Because CommonName is strictly display-only and never used for hostname verification, this is not a security bypass.
10. **Non-constant-time paths in local/side-channel-exposed crypto code**  
    - `kernel/crypto_aes_gcm.flow:195, 202`: S-box table lookups and data-dependent branches (`If xbit is 1`, `If lsb is 1`) inside `gcm gf mul`.  
    - `security/x25519.flow:162`: `If diff is below 0` branch during final canonical reduction in `x25519 fe pack` (low impact; branchless mask is cleaner).  
    - `kernel/crypto_rsa_pss.flow:391–399`: Early-return loop checking PSS zero padding and `0x01` delimiter (public-key verification, low risk).
11. **Informational notes (`kernel/tls13_x509_browser.flow`, `security/tls13_core.flow`)**  
    - `bx509 dns syntax` (lines 346–382) does not reject `xn--` Punycode A-labels (unlike `security/x509_hostname.flow:46`). Acceptable for exact ASCII matching.  
    - `bx509 parse sig alg` (lines 183–184) intentionally rejects RSA-PSS *certificates* while leaving TLS `CertificateVerify` RSA-PSS supported separately.  
    - `security/tls13_core.flow:337` checks the TLS downgrade sentinel on `ServerHello`; `tls13_browser.flow` does not, which is benign because `btls build client hello` offers TLS 1.3 (`0x0304`) only.

---

## External Symbols & Static-Review Limits (Out of Scope of This Archive)

The following dependencies are **not** included in the build-3123 review zip and must be audited or verified separately before enabling production OTA updates:

- **External runtime / hardware symbols:** `nstr connect/send/recv/close`, `utc authority active/read`, `pqc memzero/memcpy/ct eq`, `arm sha256 blocks`, `arm dsb/sctlr read`, `pi timer us`.
- **Trust store data:** The 146-root Mozilla CA store binary blob.
- **What static source review cannot prove:**
  - Host-side fuzzing and malformed-input coverage (TLS records, DER/X.509 chains, OTA JSON manifests).
  - Physical Raspberry Pi 4 cold-boot entropy quality and health-test failure behavior.
  - Compiler codegen preserving zeroization (`memzero`/`entropy wipe`) and avoiding branch/cache side channels.
  - Live end-to-end negative tests (expired cert, wrong host, self-signed leaf, truncated record, bad AEAD tag, invalid signature, replay/rollback manifest).

---

## Recommended Next Steps for Build 3123 Release Gate

1. **Apply `FlowOS-Source-Review-And-Fixes-v2.zip`** to build 3123 (merges the two Medium manifest parser fixes and the `tls13_browser.flow` stray-NUL / hostname-length patch).
2. **Apply `FlowOS-3123-Low-Hardening-Patch.zip`** (merges items #4, #5, and #6: `ecdsa parse der sig` canonical leading-zero check, `ecdsa verify` explicit `curve in {0, 1}` check, and `bx509 parse cert` positive canonical `1..20`-octet `serialNumber` check — 16/16 mirror unit tests passed).
3. **Provide or audit the remaining external helpers** (`nstr *`, `utc authority *`, `pqc *`, `arm sha256 blocks`) and document how the 146-root CA store blob is pinned and updated.
4. **Run the runtime/hardware verification tests** (negative TLS/X.509 suite, JSON/DER fuzzing, Pi 4 cold-boot RNG checks) before flipping any of the five fail-closed production gates from `0`.

---

## Appendix A — Low Hardening Patch (`FlowOS-3123-Low-Hardening-Patch.zip`)

All three edits below were generated cleanly against build 3123 (`kernel/crypto_ecdsa.flow` and `kernel/tls13_x509_browser.flow`) using verified native Flow syntax and passed **16/16** Python mirror unit tests covering canonical padding, redundant leading zeros, negative integers, zero/empty/oversized serials, and invalid curve IDs.

- **Compatibility note on `serialNumber`:** RFC 5280 §4.1.2.2 and CA/B Forum Baseline Requirements mandate positive canonical `1..20`-octet serial numbers. Run a quick check against your 146-root Mozilla CA store before enabling the strict check on root certificates in case a legacy root has a non-conforming serial.

```diff
--- a/kernel/crypto_ecdsa.flow
+++ b/kernel/crypto_ecdsa.flow
@@ -352,6 +352,9 @@
         Set sptr to der plus pos
         Set sl to ilen
         If sl is greater than 1 and (result of mem read u8 with (sptr)) is 0
+            If (result of band with ((result of mem read u8 with (sptr plus 1)), 128)) is 0
+                Return 0
+            End if
             Increase sptr by 1
             Decrease sl by 1
         End if
@@ -385,6 +388,9 @@
 # ECDSA Verify: curve=0 -> P-256 (pub 65 B 04||X||Y, hash 32 B), curve=1 -> P-384 (pub 97 B 04||X||Y, hash 48 B).
 # sig/slen is ASN.1 DER encoded ECDSA-Sig-Value. Returns 1 if valid, 0 otherwise.
 Define ecdsa verify with curve as whole number and pub as whole number and publen as whole number and hash as whole number and sig as whole number and slen as whole number and scr as whole number returning whole number
+    If curve is not 0 and curve is not 1
+        Return 0
+    End if
     Set clen to 32
     Set n to 16
     If curve is 1
--- a/kernel/tls13_x509_browser.flow
+++ b/kernel/tls13_x509_browser.flow
@@ -621,8 +621,25 @@
     If pos minus version p is not 3 or (result of mem read u8 with (version p)) is not 2 or (result of mem read u8 with (version p plus 1)) is not 1 or (result of mem read u8 with (version p plus 2)) is not 2
         Return 0
     End if
-    # serialNumber INTEGER
+    # serialNumber INTEGER (RFC 5280: positive, canonical DER, 1..20 octets)
     If (result of bx509 tlv with (pos, tbs lim, meta)) is 0 or (result of mem read u64 with (meta)) is not 2
+        Return 0
+    End if
+    Set ser p to result of mem read u64 with (meta plus 8)
+    Set ser l to result of mem read u64 with (meta plus 16)
+    If ser l is below 1 or ser l is greater than 20
+        Return 0
+    End if
+    Set ser b0 to result of mem read u8 with (ser p)
+    If (result of band with (ser b0, 128)) is not 0
+        Return 0
+    End if
+    If ser l is greater than 1 and ser b0 is 0
+        If (result of band with ((result of mem read u8 with (ser p plus 1)), 128)) is 0
+            Return 0
+        End if
+    End if
+    If ser l is 1 and ser b0 is 0
         Return 0
     End if
     Set pos to result of mem read u64 with (meta plus 24)
```
