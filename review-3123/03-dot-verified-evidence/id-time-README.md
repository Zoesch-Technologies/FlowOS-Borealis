# Borealis entropy/time building blocks — review only

The user-supplied entropy/time kit was used as design context. These are newly isolated, review-only building blocks and evidence. No changes to the live network paths, production entropy/trust gates, time pin or release were made. No authority server, key generation utility, deployment, production credentials or signed OTA payload is included.

## Native ID helper
Fixed caller-owned 16 KiB stream arena; bounds and alignment checked, dedicated 16-byte scratch/output pair validated disjoint from entropy context, explicitly wiped on refusal. Independent DNS and TCP bit-field mapping. Real existing provider is tested to refuse and wipe output; no fallback to a timer and no fake provider inserted. The live call sites were NOT changed; this helper is not a working production entropy source. Actual platform still needs independent qualified entropy evidence and memory-map review. The proposed kit's raw arbitrary output pointer is not used in this isolated implementation.

## Signed-time framing
Pure Python request/body encoding and bounded DER-length framing. Explicit timestamp and uncertainty inputs; no wall-clock claims, server socket, private key storage or pin generation. It cannot make the time source authoritative. A detached synthetic fixture signature was verified using the actual native DER/domain and ECDSA primitives, tampered uncertainty and wrong domain rejected. Production time pin still zero. No production time source deployed or tested.

## Results
- 27/27 actual ARM64 QEMU isolated tests, network disabled.
- 13/13 host framing/bounds assertions.
- Existing pi entropy generate and production signed-time pin remain disabled, as tested. The live networking release is not ready; independent reviewed entropy and live time source and complete protected release conditions remain outstanding.
- These test-only sources are not the held TLS client or a substitute for that module.

SHA-256:
9e2f99af991519e90865bcdd7ac53256e7eb7f758a1979fcd8064b3c2056d6e8  net_id_helpers.flow
ffbd1adaec33e86c344d93ba09320d50df8aa0e404fec4409c4fe7dcc6cf48fe  utc_frame_review.py
78774e17e2af494a7196c5ccf6dc615cb1086b4ccc4633f7a3cc93ae2f4e5c8f  native.log
59fb0c7119575ab45e60d17089ce889ed87028d37aaa44ea931faafb1bbbaf28  result.json
