# Flow Marketplace application-package design v1 (not implemented yet)

The Flow language already has **Flow.pkg / Flow.lock / flowpkg**, an offline
source dependency resolver and lockfile verifier. This design is a separate,
versioned **native OS application bundle**. Do not change Flow.pkg syntax or
call an existing source checkout a downloadable Astral app. A source release,
Windows executable, x86 UEFI image, or Raspberry Pi OS Python program cannot
be assumed to run on the bare-metal ARM64 Astral ABI.

## Bundle

Use the extension `.flowpkg` for a ZIP container (no self-extracting or
executable archives). Allowed entries: one `manifest.json`, one
`manifest.sig`, and the exact payload files listed under `payload/`.
Reject duplicate or case-colliding paths, absolute paths, `..`, backslashes,
device names, symlinks, hardlinks, special files, encrypted/unsupported ZIP
entries and unlisted files. Limit manifest to 64 KiB, archive to 64 MiB,
expanded payload to 256 MiB, each file to 64 MiB, and total files to 4096;
bound expansion while reading, never trust ZIP metadata alone. No package
entrypoint, script or bytecode executes during extraction.

`manifest.json` is strict UTF-8, canonical JSON (RFC 8785 JCS; reject duplicate
keys). Manifest schema:

| Field | Required meaning |
|---|---|
| `format` | Constant `flowos-app/1`. |
| `package_id` | Stable lower-case reverse-DNS ASCII identifier (e.g. `com.zoesch.example`), 3-96 chars, dot-separated labels. |
| `name`, `version` | Human label; exact canonical major.minor.patch SemVer. |
| `publisher`, `publisher_key_id` | Publisher identifier and pinned trust-store key ID; not a self-signed key bundled as authority. |
| `target` | `os: flowos`, `arch: aarch64`, `abi: flowos-pi-app-v1`, `min_os`, optional `max_os_exclusive`; explicitly distinguish board constraints (e.g. BCM2711). |
| `runtime`, `entrypoint` | Approved sandboxed userspace runtime (initially `flow-bytecode` or `native-user-mode` when the ABI, loader and isolation exist). Entry point is an exact normalized relative payload path. |
| `source_commit` | Exact source Git commit ID for provenance, not an artifact signature. |
| `permissions` | Explicit capabilities, default none. Example: app-private data; isolated UI surface; outbound HTTPS to named hosts. Raw disk/MMIO, other apps' data, GPIO, USB DMA or kernel access are prohibited for ordinary packages. |
| `files` | Sorted list of each relative payload path, integer byte length, SHA-256 of exact file bytes. |
| `dependencies` | Exact app package IDs/versions/content hashes if needed; solve and verify before activation. Separate Flow.pkg/Flow.lock may be included as source input, not trusted runtime install authority. |
| `rollback` | Data compatibility version, supported prior-version restore policy; separate app data from binaries. |

See `marketplace/manifest.example.json` for a **non-installable** manifest
template. No signature, hashes or downloads are claimed.

## Signed catalog and package verification

- A production catalog is independently signed and contains monotonic
  generation number, valid-from/expiry, per-package exact version, URL
  (HTTPS only), length, complete archive SHA-256, target compatibility, and
  publisher/key ID. Capture the signed generation in the trusted local
  index; reject rollback to an older catalog except an explicit authorized
  recovery policy. Reject expired metadata and untrusted/revoked keys.
- Verify TLS with hostname, certificate chain, trusted roots, and reliable
  time; do not substitute a TCP connectivity probe, plaintext HTTP or
  unchecked certificate. Offline import must still independently verify
  authenticity, freshness/revocation policy and artifact integrity.
- Package signature is detached `manifest.sig`, verified over canonical
  manifest bytes with a domain separation prefix `FlowOS-App-v1\0`. Initial
  algorithm proposal: FIPS 205 SLH-DSA-SHAKE-128f (standard implementation
  and pinned publisher public key). A hash by itself provides integrity, **not
  authenticity**. Do not invent crypto; use a verified standard implementation
  and require test vectors/tamper rejection on ARM64. Trusted-key updates and
  revocation have a separate root-signed policy. This design does not declare
  that the ARM64 signature verifier exists.
- Check candidate architecture/OS ABI/version and permission policy before
  showing Install. Stream into isolated staging with hard size limits, verify
  advertised archive size/hash, then verify manifest signature and every
  listed file's bytes/size, before granting any new permissions or executing.

## Install and update transaction

1. Show only verified compatible package offers; user selects version and
   approves any scoped capabilities before installation.
2. Download to non-executable staging; no privileged extraction or scripts.
3. Verify signed index, archive, package manifest and complete payload.
4. Validate dependencies and entry point; reject missing ABI/sandbox, unsafe
   capabilities and invalid paths. Stage exact version under an app-specific
   location on the verified application storage partition, never boot firmware
   or arbitrary attached disks.
5. Flush staged files and a commit journal. Atomically switch the app registry
   pointer to the verified version. Keep user data in a distinct app-ID
   namespace with backup/migration compatibility metadata. No pre/post-install
   code execution in v1.
6. On failed verification, disk-full, interrupted download or startup failure,
   leave previous active version intact and discard/quarantine staging. Rollback
   uses only a previously verified and still permitted package; never silently
   downgrade below security policy. Recovery reads journal and checks hashes.
7. Uninstall removes verified app binaries/registry transactionally and asks
   before destroying separate app data.

## Release gate

The current offline Marketplace is an **inventory and local launcher**. For
external installs, required missing platform pieces include: secure HTTPS
client with trust/time support, signed catalog and package parser/verification,
trusted publisher/revocation policy, durable app-specific storage, crash-safe
install/rollback, and a real verified application ABI/sandbox/loader. No
external Install/Download action should appear until those gates pass. The
owner-only seed is unsigned development metadata and carries no package offers.
Private repository metadata is not publication approval.
