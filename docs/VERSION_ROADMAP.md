# Proposed FlowOS generation roadmap

Names are working proposals, not externally cleared trademarks or release promises.
All major versions must meet their own release gates. Smaller bug fixes and
features remain within the same named generation (1.0.x, 1.1, 1.x).

| Generation | Working name | Main goal |
|---|---|---|
| FlowOS 1 | Astral | Reliable native boot on supported Pi and PC, essential apps, input, storage, secure networking and recovery. Current priority. |
| FlowOS 2 | Borealis | Everyday computing: app management, multitasking, accessibility, supported signed Marketplace packages. |
| FlowOS 3 | Cosmos | Coherent ecosystems across PC, Pi, mobile and server editions with documented shared APIs. |
| FlowOS 4 | Dawn | Owner-controlled automation, integrated developer tooling and opt-in intelligence. |
| FlowOS 5 | Equinox | Device collaboration, durable synchronization and distributed work with secure identity. |
| FlowOS 6 | Flux | Performance, energy management, richer graphics and additional supported hardware. |

Astral is not finished simply because a candidate boots. See
../PRODUCTION_READINESS.md. Correct foundation issues and security first.
Marketplace naming, additional app ideas and non-Pi product expansion remain
secondary until the owner considers the Pi release ready.

## Recommended release cadence (proposal)
- Patch 1.0.x: bug fixes as needed; security fixes released promptly after testing.
- Minor 1.x: meaningful feature/stability updates every 2–3 months if the gates pass.
- Named major versions: target approximately 12–18 months between stable majors,
  with no schedule-driven release when hardware, security, migration or recovery
  tests fail. Internal candidates can iterate much faster.
