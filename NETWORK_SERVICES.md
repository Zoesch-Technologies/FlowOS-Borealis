# FlowOS Astral native network services (Pi 4 candidate)

This is a **new bounded diagnostic service**, not release certification. It layers
on the physically verified Candidate 12 WPA2/DHCP/DNS/TCP probe; the existing
join, firmware, DHCP and boot probe files are unchanged.

## Integration
Concatenate these Flow files into the ARM64 kernel source, after the existing
net_dhcp_pi4.flow, net_probe_pi4.flow and wifi_brcmfmac.flow:
- kernel/net_tcp_pi4.flow
- kernel/net_services_codec.flow
- kernel/net_services_pi4.flow

All mutable network-service state is in the existing 1.5 MiB Wi-Fi workspace:
reserve **wifi work + 1048576 through +1081343** inclusive (32 KiB, alignment
retained). No new global BSS address or private credential is needed.

After the existing Wi-Fi boot config/probe has returned, initialize services
with `Run brcm services init with wifi st, wifi work`. Repeat initialization
after the existing explicit console Wi-Fi rejoin returns (whether success or
failure). Do not call from inside the existing join procedure/control exchange.

Call `Run brcm services tick with wifi st, wifi work` from the cooperative
interactive main loop. No HTTP traffic is sent unless a user explicitly starts
a diagnostic. Polling is throttled to 100 ms idle, 20 ms active, and backs off
on radio/SDIO errors. Each poll reads a maximum of one pending frame and sends
at most one frame; the radio's F1 interrupt and pending-byte count guard the
F2 read. No long software wait loops/sleeps are present in the service tick;
the existing hardware command primitives have finite synchronous wait bounds.

User-triggered app hooks:
- `result of brcm services http start with (wifi st, wifi work)` returns 1
  if a new operation scheduled, 0 if busy/offline/lease-expired/no route.
- `Run brcm services cancel with wifi work` stops an active request and
  schedules best-effort RST for an established connection (no synchronous UI
  network work; pending reset prevents immediate reuse until serviced).
- `result of brcm services status with (wifi work)`:
  0 idle, 1 DNS ARP, 2 DNS query, 3 destination ARP, 4 TCP/HTTP exchange,
  5 complete, 6 failed, 7 cancelled.
- `result of brcm services error with (wifi work)`: 0 none; 1 offline/no
  address; 2 lease expired/unknown; 3 no route; 4 transmit failed; 5 timeout;
  6 TCP failed; 7 response too large; 8 malformed/unsupported HTTP; 9 repeated
  SDIO read failures.
- `result of brcm services http count with (wifi work)` raw response bytes
  buffered so far (0..8192).
- `result of brcm services http data with (wifi work)` pointer to bytes
  (not NUL-terminated). Treat all contents as untrusted; bounded printable
  preview only, don't execute HTML or escape sequences.
- `result of brcm services http code with (wifi work)`: validated HTTP
  status code after peer EOF; zero while incomplete/malformed.
- `result of brcm services lease seconds with (wifi work, now)`: known
  lease expiry relative to supplied monotonically increasing microseconds;
  zero if unknown/expired.

## Implemented and verified in synthetic native execution
- One bounded active TCP client state with serialized IPv4/TCP checksum,
  source/dest tuple validation, SYN/SYN+ACK/ACK, 440-byte advertised MSS,
  peer MSS/window respecting request segmentation, one outstanding TX,
  partial ACK trim, bounded exponential retransmission, modular sequence
  wrap, ordered data accumulation, duplicate/out-of-order cumulative ACKs,
  exact-sequence reset, FIN/last ACK and closing state, and bounded stream
  memory (8 KiB).
- ARP source/target validation and replies to requests for the configured
  local address; per-request next-hop resolution.
- DNS query strict hostname validation, UDP tuple/checksum and transaction
  validation, complete-question comparison, case-insensitive bounded pointer
  decoding, CNAME chain and owner validation (A/IN only, first valid A).
- A fixed, explicitly user-initiated plaintext HTTP/1.0 GET for
  `example.com/`; no user inputs, credentials, cookies, authorization,
  redirects or TLS downgrade. Response parser validates status, complete
  headers, EOF framing and Content-Length (if present), rejects transfer
  encoding and partial/oversized responses. Non-2xx status is the actual
  response, not a successful page-rendering claim.
- Explicit deauthentication/disassociation and existing link-down events
  invalidate stale Wi-Fi/IP/probe state. Known DHCP lease expiry invalidates
  address/probe and stops active services rather than silently using expired
  IP. No automatic reauthentication/renewal or credential retention.
- 142 native ARM64 assertions using QEMU; the integrated synthetic service
  path passes ARP/DNS/TCP/HTTP with a fragmented-by-MSS request, wraparound
  sequence, out-of-order data rejection, response EOF/FIN and completion.
  Synthetic ingress is passed via real SDPCM pack/parse; no physical Wi-Fi
  hardware or external network exercised.

## Reproduce
From the active source root (after a normal build creates build/bin/flowc_pi4):
```bash
FLOW_DIR=/path/to/flow QEMU_PI4=/path/to/qemu-system-aarch64 bash tests/verify_net_services.sh
```
Pass LD_LIBRARY_PATH as needed for the existing bundled QEMU environment.
The test compiles all three new files alongside the real unchanged Wi-Fi
code, and compares native serial output against independent host-generated
wire vectors; the test itself makes no real network requests.

## Remaining release gates
This is not general TCP/IP, a web browser, secure DNS, HTTPS or a production
Internet stack. Needs physical end-to-end diagnostic test; repeat connection
and disconnection testing; DHCP renew/rebind/reconnect; secure boot/config
and supported firmware; CSPRNG-backed transaction IDs/sequence numbers before
sensitive transport; more complete TCP flow/congestion control, general RX
ring, resumption/SACK/out-of-order reassembly/fragmentation, robust SDPCM TX
credits and real multi-client socket APIs; HTTP redirects/chunked/HTTP2,
and standards-compliant TLS with authenticated trust store, clock,
host/certificate validation and proven crypto. No sensitive data should
be sent over the diagnostic plaintext HTTP path.
