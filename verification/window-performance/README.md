# Borealis native window performance candidate

Base: exact FlowOS 2 Borealis alpha 1 local commit
`8664d43a5f7ac76a9d6b12d5c76a022ca85e859e`,
tree `c8bb0498943db826022846038681b773513aa7ba`.
Separate development experiment; not merged into either repository.

## Diagnosis and change

The native compiler emits expression-stack loads/stores for each Flow expression.
Large solid fills, copies, canonical pixel conversion and alpha blending used
nested Flow loops with repeated stack traffic and scalar channel calculations.
Physical Pi bare-metal boot does not enable data caches globally. This likely
amplifies those loops, but no physical profiling exists. Most app transitions
also paint the entire available framebuffer, and some explicit views synchronously
scan Wi-Fi or mount USB before drawing. The measured 15–20 second physical
delay has not been conclusively assigned to either category.

The patch introduces four bounded AArch64 inline **scalar** register-loop
intrinsics in the existing Flow compiler, not a new operating-system dependency.
These perform exactly the original color math and consume their arguments once.
No cache/MMU enablement, SIMD, DMA, GPU driver, network or storage changes.
Existing display protocol and fallback remain unchanged. Four-byte address
alignment and 1–4096 pixel counts are required; fill/copy use naturally aligned
64-bit stores where possible, otherwise native u32. Framebuffer geometry is
limited to 1920/1080 or smaller in the existing runtime. The old alpha formula
for OG spans, including its +128 rounding and alpha255 behavior, is preserved.
The patch retains hardware framebuffer trust/flip logic and does not claim
hardware acceleration. A separate assembly listing documents the machine
words emitted by the Flow compiler for audit; it is not linked or required
during a normal build.

Changed files:
- compiler/checker.flow; compiler/native_arm64.flow
- shared/flow_gfx_arm64.flow; shared/original_desktop_gfx.flow
- tests/window_span_vectors.flow; tests/verify_window_spans.sh
- tests/benchmark_window_transitions.py

## Verification

A clean native image built. Candidate kernel SHA-256:
`358fc15912b310dceac3daa11b0316f1f93d39b43f01f76c2482328687504b10`.
Candidate raw image SHA-256:
`9595d2ca717398cd7bb8c9fc7b8eb8a0431f734863d5a152fbda033c62ac311d`.
Native 46-vector suite passed: odd/even alignment, 1/17/33/1920/4096 pixels,
fill/copy, both pixel orders, alpha 1/128/255, canaries, invalid guards.
Existing gfx, viewcache (16 cases), blit (4 full/odd-size exact pixel checks),
pulse (11), and full app runtime navigation suites passed. No full extended
31-suite rerun and no physical Pi test; only focused tests are attested.

Alternating three-repetition A/B actual full-kernel QEMU raspi4b UART transitions
at 1920x1080 (median milliseconds; shared host load varies, no real radio/USB):
| Transition | exact alpha1 | candidate | speedup |
|---|---:|---:|---:|
| Settings | 98.1 | 56.9 | 1.72x |
| Calculator | 65.6 | 21.0 | 3.12x |
| Notes | 75.8 | 27.5 | 2.76x |
| Terminal | 67.6 | 9.9 | 6.82x |
| Launcher | 70.5 | 18.4 | 3.84x |
| Home after Calculator | 667.3 | 522.6 | 1.28x |
| Home after Terminal | 769.2 | 259.6 | 2.96x |

These wall-clock VM results are not hardware promises, do not extrapolate
ratios to the user's 15–20 second physical Pi observation. Hardware next:
test on a spare USB with the pinned kernel address and verified power,
time a repeated Calculator/Notes/Terminal open both before and after;
measure first paint and return-home separately. If still slow,
instrument display mailbox vs render vs input/USB/SDIO service timings
before changing memory attributes or introducing V3D. Target <1s is an
engineering goal, not certification.

## Apply and reproduce

On a separate checkout from exact base tree:

```sh
git apply --check Borealis-native-window-performance.patch
git apply Borealis-native-window-performance.patch
export FLOW_DIR=/path/to/Flow # pinned 90cf4f2, local hex2bin helper
export QEMU_PI4=qemu-system-aarch64 # QEMU 10, raspi4b
bash scripts/build-pi4-image.sh
bash tests/verify_window_spans.sh
bash tests/verify_gfx_vectors.sh
bash tests/verify_viewcache.sh
bash tests/verify_blit.sh
bash tests/verify_pulse.sh
bash tests/verify_app_runtime.sh
python3 tests/benchmark_window_transitions.py /path/to/exact-alpha1-kernel.img build/kernel8.img --repetitions 3
```

Package and full release regression require their own re-run before any
physical trial. No production certification and no repository writes.
