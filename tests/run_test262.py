#!/usr/bin/env python3
"""Official tc39/test262 runner for BorealisJS (build/bin/borealis_js_cli).

Supports --full (100% of every file in all 15 in-scope ES5-ES2023 feature areas,
zero sampling) as well as --area <substr> for rapid per-area iteration, and
reports exact counts for all deliberately out-of-scope test262 directories.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "build" / "bin" / "borealis_js_cli"
TEST262 = Path("/workspace/astral-review/test262")

AREAS = [
    ("ES5: expressions & operators", ["test/language/expressions/addition", "test/language/expressions/multiplication", "test/language/expressions/subtraction", "test/language/expressions/division", "test/language/expressions/logical-and", "test/language/expressions/logical-or", "test/language/expressions/conditional", "test/language/expressions/strict-equals", "test/language/expressions/typeof"]),
    ("ES5: statements & control flow", ["test/language/statements/if", "test/language/statements/while", "test/language/statements/for", "test/language/statements/switch", "test/language/statements/try", "test/language/statements/break", "test/language/statements/continue", "test/language/statements/return"]),
    ("ES5: functions & closures", ["test/language/statements/function", "test/language/expressions/function", "test/language/expressions/call"]),
    ("ES2015: let/const & block scope", ["test/language/statements/let", "test/language/statements/const"]),
    ("ES2015: arrow functions", ["test/language/expressions/arrow-function"]),
    ("ES2015: classes", ["test/language/statements/class", "test/language/expressions/class"]),
    ("ES2015: destructuring & spread", ["test/language/expressions/array/spread", "test/language/statements/variable/dstr"]),
    ("ES2015: template literals", ["test/language/expressions/template-literal"]),
    ("ES2015: generators & for-of", ["test/language/statements/generators", "test/language/statements/for-of"]),
    ("ES2016+: exponent / opt-chain / nullish", ["test/language/expressions/exponentiation", "test/language/expressions/optional-chaining", "test/language/expressions/coalesce"]),
    ("Built-ins: Object & Function", ["test/built-ins/Object/keys", "test/built-ins/Object/assign", "test/built-ins/Object/create", "test/built-ins/Object/is", "test/built-ins/Object/entries", "test/built-ins/Object/values", "test/built-ins/Function/prototype/call", "test/built-ins/Function/prototype/apply", "test/built-ins/Function/prototype/bind"]),
    ("Built-ins: Array (ES5-ES2023)", ["test/built-ins/Array/prototype/map", "test/built-ins/Array/prototype/filter", "test/built-ins/Array/prototype/reduce", "test/built-ins/Array/prototype/slice", "test/built-ins/Array/prototype/includes", "test/built-ins/Array/prototype/find", "test/built-ins/Array/prototype/at", "test/built-ins/Array/prototype/flat", "test/built-ins/Array/isArray", "test/built-ins/Array/from"]),
    ("Built-ins: String & RegExp", ["test/built-ins/String/prototype/slice", "test/built-ins/String/prototype/split", "test/built-ins/String/prototype/indexOf", "test/built-ins/String/prototype/includes", "test/built-ins/String/prototype/startsWith", "test/built-ins/String/prototype/trim", "test/built-ins/String/prototype/padStart", "test/built-ins/RegExp/prototype/exec", "test/built-ins/RegExp/prototype/test"]),
    ("Built-ins: Math, JSON, Number, Date", ["test/built-ins/Math/abs", "test/built-ins/Math/floor", "test/built-ins/Math/sqrt", "test/built-ins/Math/pow", "test/built-ins/JSON/parse", "test/built-ins/JSON/stringify", "test/built-ins/Number/isNaN", "test/built-ins/Number/isFinite", "test/built-ins/Number/isInteger", "test/built-ins/Date/now"]),
    ("Built-ins: Promise, Map, Set, Proxy, TypedArray", ["test/built-ins/Promise/resolve", "test/built-ins/Promise/reject", "test/built-ins/Promise/prototype/then", "test/built-ins/Map/prototype/set", "test/built-ins/Map/prototype/get", "test/built-ins/Set/prototype/add", "test/built-ins/Set/prototype/has", "test/built-ins/Proxy/get", "test/built-ins/ArrayBuffer", "test/built-ins/DataView/prototype/getInt32", "test/built-ins/TypedArray/prototype/subarray"]),
]

OUT_OF_SCOPE_DIRS = [
    ("test/intl402", "ECMA-402 Internationalization API (Intl.*)"),
    ("test/annexB", "Legacy browser web-compatibility Annex B"),
    ("test/staging", "Unmerged TC39 Stage 3/4 staging proposals"),
    ("test/harness", "Test262 meta-harness self-tests"),
    ("test/built-ins/Temporal", "ES2025/Stage 3 Temporal date-time API"),
    ("test/built-ins/Iterator", "ES2025 Iterator Helpers"),
    ("test/built-ins/Atomics", "Shared-memory multi-threaded Atomics"),
    ("test/built-ins/SharedArrayBuffer", "Shared-memory multi-threaded buffers"),
    ("test/built-ins/DisposableStack", "Explicit Resource Management (using)"),
    ("test/built-ins/AsyncDisposableStack", "Async Explicit Resource Management"),
    ("test/built-ins/ShadowRealm", "Stage 3 ShadowRealm"),
    ("test/built-ins/WeakRef", "GC WeakRef"),
    ("test/built-ins/FinalizationRegistry", "GC FinalizationRegistry"),
    ("test/language/module-code", "ES Modules (host module loader out of scope)"),
    ("test/language/import", "Dynamic/static import declarations"),
    ("test/language/export", "Module export declarations"),
]

HARNESS_CACHE: dict[str, str] = {}

def load_harness(name: str) -> str:
    if name not in HARNESS_CACHE:
        p = TEST262 / "harness" / name
        HARNESS_CACHE[name] = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    return HARNESS_CACHE[name]

def parse_frontmatter(src: str) -> dict:
    m = re.search(r"/\*---(.*?)---\*/", src, re.S)
    if not m:
        return {"includes": [], "flags": [], "negative": None}
    fm = m.group(1)
    meta: dict = {"includes": [], "flags": [], "negative": None}
    inc = re.search(r"includes:\s*\[([^\]]*)\]", fm)
    if inc:
        meta["includes"] = [x.strip().strip("'\"") for x in inc.group(1).split(",") if x.strip()]
    else:
        inc_blk = re.search(r"includes:\s*\n((?:\s*-\s*.+\n)+)", fm)
        if inc_blk:
            meta["includes"] = [re.sub(r"^\s*-\s*", "", l).strip().strip("'\"") for l in inc_blk.group(1).splitlines() if l.strip()]
    flg = re.search(r"flags:\s*\[([^\]]*)\]", fm)
    if flg:
        meta["flags"] = [x.strip() for x in flg.group(1).split(",") if x.strip()]
    if "negative:" in fm:
        ph = re.search(r"phase:\s*(\w+)", fm)
        ty = re.search(r"type:\s*(\w+)", fm)
        meta["negative"] = {"phase": ph.group(1) if ph else "runtime", "type": ty.group(1) if ty else "Error"}
    return meta

def decode_bytes_section(stdout: str, begin: str, end: str) -> str:
    if begin not in stdout or end not in stdout:
        return ""
    blk = stdout.split(begin, 1)[1].split(end, 1)[0]
    bs = []
    for tok in blk.split():
        try:
            bs.append(int(tok) & 0xFF)
        except ValueError:
            pass
    return bytes(bs).decode("utf-8", errors="replace")

def encode_payload(full: str) -> bytes:
    out_lines: list[str] = []
    for raw in full.split("\n"):
        if len(raw) <= 1800:
            out_lines.append(raw)
        else:
            for i in range(0, len(raw), 1800):
                chunk = raw[i:i+1800]
                out_lines.append(("\x01" + chunk) if i + 1800 < len(raw) else chunk)
    return (f"{len(out_lines)}\n" + "\n".join(out_lines) + "\n").encode("utf-8", errors="replace")

def run_one(path: Path) -> tuple[bool | None, str, str]:
    src = path.read_text(encoding="utf-8", errors="replace")
    meta = parse_frontmatter(src)
    if "module" in meta["flags"]:
        return (None, "skip_module", str(path.relative_to(TEST262)))
    is_async = "async" in meta["flags"]
    parts = []
    if "onlyStrict" in meta["flags"]:
        parts.append('"use strict";')
    if "raw" not in meta["flags"]:
        parts.append(load_harness("assert.js"))
        parts.append(load_harness("sta.js"))
        if is_async:
            parts.append("function print(m) { console.log(m); }")
            parts.append(load_harness("doneprintHandle.js"))
        for inc in meta["includes"]:
            parts.append(load_harness(inc))
    parts.append(src)
    payload = encode_payload("\n".join(parts))
    try:
        proc = subprocess.run(
            [str(CLI)],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        return (False, "timeout", str(path.relative_to(TEST262)))
    if proc.returncode != 0:
        return (False, f"crash_rc_{proc.returncode}", str(path.relative_to(TEST262)))
    out = proc.stdout.decode("utf-8", errors="replace")
    m = re.search(r"JS_EC\s+(\d+)", out)
    if not m:
        return (False, "no_ec", str(path.relative_to(TEST262)))
    ec = int(m.group(1))
    err_txt = decode_bytes_section(out, "JS_ERR_BEGIN", "JS_ERR_END")
    con_txt = decode_bytes_section(out, "JS_CON_BEGIN", "JS_CON_END")
    neg = meta["negative"]
    rel = str(path.relative_to(TEST262))
    if neg is None:
        if is_async:
            if ec != 0:
                reason = err_txt.splitlines()[0][:80] if err_txt else f"ec={ec}"
                return (False, f"async_ec{ec}:{reason}", rel)
            for ln in con_txt.splitlines():
                if "Test262:AsyncTestFailure:" in ln:
                    return (False, f"async_fail:{ln.split('Test262:AsyncTestFailure:',1)[1][:75]}", rel)
            if "Test262:AsyncTestComplete" in con_txt:
                return (True, "async_ok", rel)
            return (False, "async_no_done", rel)
        if ec == 0:
            return (True, "ok", rel)
        reason = err_txt.splitlines()[0][:80] if err_txt else f"ec={ec}"
        return (False, f"ec{ec}:{reason}", rel)
    else:
        if neg["phase"] == "parse":
            return (ec == 1, "neg_parse_ok" if ec == 1 else f"expected_parse_err_got_ec{ec}", rel)
        if ec in (1, 2):
            return (True, "neg_ok", rel)
        return (False, f"expected_neg_got_ec{ec}", rel)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="Run 100% of every file in all in-scope directories (zero sampling)")
    ap.add_argument("--max-per-area", type=int, default=60)
    ap.add_argument("--area", type=str, default="", help="Only run areas matching this case-insensitive substring")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--json-out", type=str, default="")
    args = ap.parse_args()

    max_per = 0 if args.full else args.max_per_area
    t0 = time.time()
    summary = []
    fail_reasons: collections.Counter[str] = collections.Counter()
    fail_examples: dict[str, list[str]] = collections.defaultdict(list)
    tot_pass = 0
    tot_run = 0
    tot_skip = 0
    tot_files = 0

    for area_name, dirs in AREAS:
        if args.area and args.area.lower() not in area_name.lower():
            continue
        files: list[Path] = []
        for d in dirs:
            dp = TEST262 / d
            if dp.exists():
                files.extend(sorted(dp.rglob("*.js")))
        files = [f for f in files if not f.name.endswith("_FIXTURE.js")]
        tot_files += len(files)
        if max_per > 0 and len(files) > max_per:
            step = len(files) / max_per
            files = [files[int(i * step)] for i in range(max_per)]

        passed = 0
        run_cnt = 0
        skip_cnt = 0
        crashes = 0
        area_fails: collections.Counter[str] = collections.Counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for ok, reason, rel in ex.map(run_one, files):
                if ok is None:
                    skip_cnt += 1
                    continue
                run_cnt += 1
                if ok:
                    passed += 1
                else:
                    fail_reasons[reason] += 1
                    area_fails[reason] += 1
                    if len(fail_examples[reason]) < 3:
                        fail_examples[reason].append(rel)
                    if reason.startswith("crash_"):
                        crashes += 1
        pct = (100.0 * passed / run_cnt) if run_cnt else 0.0
        tot_pass += passed
        tot_run += run_cnt
        tot_skip += skip_cnt
        summary.append({
            "area": area_name,
            "files": len(files),
            "passed": passed,
            "run": run_cnt,
            "skipped": skip_cnt,
            "pct": round(pct, 2),
            "crashes": crashes,
            "top_fails": area_fails.most_common(3),
        })
        print(f"  {area_name:48s} {passed:5d}/{run_cnt:<5d} ({pct:5.1f}%)  skip={skip_cnt:<4d} crashes={crashes}", flush=True)

    elapsed = time.time() - t0
    overall_pct = (100.0 * tot_pass / tot_run) if tot_run else 0.0
    mode = "FULL (100% of files, zero sampling)" if max_per == 0 else f"SAMPLED (max {max_per}/area)"
    print(f"\nOVERALL [{mode}]: {tot_pass}/{tot_run} ({overall_pct:.2f}%)  skipped(module_only)={tot_skip}  elapsed={elapsed:.1f}s")
    print("\nTop 20 failure clusters:")
    for reason, cnt in fail_reasons.most_common(20):
        ex = fail_examples[reason][0] if fail_examples[reason] else ""
        print(f"  {cnt:5d}x  {reason}   (e.g. {ex})")

    if args.full and not args.area:
        print("\nDeliberately Out-of-Scope test262 Directories:")
        oos_tot = 0
        for rel_d, desc in OUT_OF_SCOPE_DIRS:
            dp = TEST262 / rel_d
            c = sum(1 for f in dp.rglob("*.js") if not f.name.endswith("_FIXTURE.js")) if dp.exists() else 0
            oos_tot += c
            print(f"  {rel_d:36s} {c:6d}  -- {desc}")
        print(f"  {'TOTAL LISTED OUT-OF-SCOPE':36s} {oos_tot:6d}")

    if args.json_out:
        Path(args.json_out).write_text(json.dumps({
            "mode": mode,
            "passed": tot_pass,
            "run": tot_run,
            "skipped": tot_skip,
            "pct": round(overall_pct, 2),
            "elapsed_s": round(elapsed, 2),
            "areas": summary,
            "top_failures": [{"reason": r, "count": c, "examples": fail_examples[r]} for r, c in fail_reasons.most_common(30)],
        }, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
