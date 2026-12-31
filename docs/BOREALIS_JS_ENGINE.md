# BorealisJS — Modern JavaScript Engine for FlowOS Borealis

BorealisJS is an ECMAScript 2015–2023 bytecode interpreter written 100% in Flow for FlowOS Borealis on Raspberry Pi 4 (AArch64, 4 GB). Every module is alignment-safe for both cached (`kernel8.img`) and uncached MMU-off (`kernel8-uncached.img`) boots.

## Architecture & Modules

| Module | Role |
|---|---|
| `kernel/js_platform_arm64.flow` | Thin AArch64 `js idiv`/`js udiv` wrapper (`tests/js_platform_x64.flow` for host testing) |
| `kernel/js_mem.flow` | Byte-safe LE/BE unaligned memory helpers, NaN-boxed 64-bit `JSVal`, soft-IEEE-754 f64 arithmetic/math/format/parse |
| `kernel/js_gc.flow` | Isolated realms, 32-byte aligned handle table, free-list allocator with per-realm memory cap, precise tracing Mark-Sweep GC, execution step budget, objects/descriptors, arrays, lexical environments (TDZ), microtask queue |
| `kernel/js_lexer.flow` | ES2015–ES2023 lexer (Unicode identifiers/strings, ASI, templates, numeric separators, BigInt, RegExp literals, `#private`) |
| `kernel/js_parser.flow` | Recursive-descent + 12-level Pratt AST parser |
| `kernel/js_compiler.flow` | 64-bit aligned bytecode compiler (`K_CHUNK`, ~62 opcodes) |
| `kernel/js_regexp.flow` | Backtracking RegExp engine (`g/i/m/s/u/y`, character classes, escapes, quantifiers, lookahead, backreferences, named groups `(?<name>...)`, ReDoS step guard) |
| `kernel/js_vm.flow` | Bytecode VM, ES coercions, prototype/accessor/Proxy/TypedArray property dispatch, exceptions with stack traces, closures/classes/generators/async/microtasks |
| `kernel/js_builtins.flow` & `kernel/js_builtins2.flow` | Standard library (`Object`, `Function`, `Array`, `String`, `Number`, `Boolean`, `Symbol`, `BigInt`, `Math`, `Date` with UTC + TZ offset, `JSON`, `RegExp`, `Promise`, `Map`/`Set`/`WeakMap`/`WeakSet`, `Proxy`/`Reflect`, `ArrayBuffer`/TypedArrays/`DataView`, `Generator`, `Error` hierarchy, globals) |
| `kernel/js_embed.flow` | Browser embedding API & skeleton Web APIs |

## Security & Resource Isolation
- **One realm per page:** Each browser tab/page receives its own `vm` arena (`js realm create`). Scripts cannot access kernel memory or another page's handles.
- **Per-realm memory cap:** Every allocation checks `mem_used + size <= mem_limit`, triggers `js gc collect` on pressure, and fails cleanly with error code `4` (OOM) if still over limit.
- **Cooperative step budget:** Every bytecode instruction checks `steps < max_steps`; runaway loops abort with error code `3` and `"script took too long"` so the Borealis cooperative scheduler stays responsive.
- **Bounds-checked binary views:** All `ArrayBuffer`, `TypedArray`, and `DataView` reads/writes are bounds-checked and byte-safe.
- **No host code eval:** `eval()` compiles and executes JavaScript strictly inside the caller's realm.

## Embedding API (`kernel/js_embed.flow`)

### Lifecycle & Configuration
- `js realm create(arena, asize, mlim, budget) -> vm`: Initialize realm, standard library, and Web API skeletons inside `[arena, arena + asize)`.
- `js realm destroy(vm)`: Zero realm header and release all realm state.
- `js realm put tz(vm, tz_offset_min)`: Set local timezone offset in minutes from UTC (e.g. `-360` for CST).
- `js realm put clock(vm, now_ms)`: Update host clock (milliseconds) used by `Date.now()`, `performance.now()`, and timers.
- `js realm put budget(vm, max_steps)`: Set per-turn bytecode step cap.

### Execution & Error Inspection
- `js realm eval(vm, sptr, slen) -> JSVal`: Parse, compile, execute top-level JS, and drain microtasks.
- `js realm call(vm, fnv, thv, argv, argc) -> JSVal`: Invoke a JS function/callback from host code and drain microtasks.
- `js realm err code(vm) -> 0|1|2|3|4`: `0`=OK, `1`=Syntax/CompileError, `2`=Uncaught JS exception, `3`=Timeout (`"script took too long"`), `4`=OOM.
- `js realm err val(vm) -> JSVal` and `js realm err msg(vm) -> ptr`: Inspect thrown value or NUL-terminated error string.
- `js realm console ptr(vm)` / `js realm console len(vm)`: Read captured `console.*` output.

### Host Objects & Event-Loop Integration Contract
1. **Per frame / scheduler tick:** Call `js realm put clock(vm, now_ms)`, then `js realm tick timers(vm, now_ms)` to run due `setTimeout`, `setInterval`, and `requestAnimationFrame` callbacks (each followed by a microtask checkpoint).
2. **DOM events:** Dispatch via `EventTarget.dispatchEvent` (`js realm call`), then call `js realm drain microtasks(vm)`.
3. **Host objects & functions:** Create opaque host wrappers with `js realm new host obj(vm, proto, htag, udata)` and bind native callbacks with `js realm def host fn(vm, objh, fname, hid, arity)`.
4. **Network (`fetch` & `XMLHttpRequest`):** Calls enqueue requests in the realm's host-net queue (`js realm net pending(vm)`). The browser fetches over TLS/HTTP and finishes the slot with `js realm net complete(vm, slot, status, body_ptr, body_len)`, which resolves the `fetch` `Promise` or invokes `xhr.onload` and drains microtasks.
5. **Garbage Collection:** Call `js realm gc(vm)` between turns or when memory usage approaches `mlim`.

## Included Web API Skeletons
- `console` (`log`, `info`, `warn`, `error`, `debug`)
- `window` / `self`, `performance.now()`
- `setTimeout`, `setInterval`, `clearTimeout`, `clearInterval`, `requestAnimationFrame`, `cancelAnimationFrame`
- `document` & `Element` core (`createElement`, `createTextNode`, `getElementById`, `querySelector`, `querySelectorAll`, `appendChild`, `removeChild`, `setAttribute`, `getAttribute`, `removeAttribute`, `style`, `textContent`, `innerHTML`)
- `Event`, `CustomEvent`, `EventTarget` (`addEventListener`, `removeEventListener`, `dispatchEvent`)
- `fetch` (`Response.text/json/arrayBuffer`) & `XMLHttpRequest` (`open`, `send`, `setRequestHeader`, `onload`)
- `localStorage` & `sessionStorage`
- `TextEncoder` & `TextDecoder`
- `URL` & `URLSearchParams`
- `atob` & `btoa`
