#!/usr/bin/env python3
"""Official tc39/test262 runner for BorealisJS (build/bin/borealis_js_cli).

Runs deterministic, non-hand-picked slices of official test262 directories
(every Nth sorted file when a directory exceeds --max-per-area), prepending
harness/assert.js, harness/sta.js, and any frontmatter includes.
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

HARNESS_CACHE: dict[str, str] = {}

def load_harness(name: str) -> str:
    if name not in HARNESS_CACHE:
        p = TEST262 / "harness" / name
        HARNESS_CACHE[name] = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    return HARNESS_CACHE[name]

def parse_frontmatter(src: str) -> dict:
    m = re.search(r"/\*---(.*?)---\*/", src, re.S)
    if not m:
        return {}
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

def run_one(path: Path) -> tuple[bool, str]:
    src = path.read_text(encoding="utf-8", errors="replace")
    meta = parse_frontmatter(src)
    if "module" in meta["flags"] or "async" in meta["flags"]:
        return (None, "skip_module_or_async")  # type: ignore
    parts = []
    if "onlyStrict" in meta["flags"]:
        parts.append('"use strict";')
    if "raw" not in meta["flags"]:
        parts.append(load_harness("assert.js"))
        parts.append(load_harness("sta.js"))
        for inc in meta["includes"]:
            parts.append(load_harness(inc))
    parts.append(src)
    full = "\n".join(parts)
    lines = full.splitlines()
    payload = f"{len(lines)}\n" + "\n".join(lines) + "\n"
    try:
        proc = subprocess.run(
            [str(CLI)],
            input=payload.encode("utf-8", errors="replace"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        return (False, "timeout")
    if proc.returncode != 0:
        return (False, f"crash_rc_{proc.returncode}")
    out = proc.stdout.decode("utf-8", errors="replace")
    m = re.search(r"JS_EC\s+(\d+)", out)
    if not m:
        return (False, "no_ec")
    ec = int(m.group(1))
    err_txt = decode_bytes_section(out, "JS_ERR_BEGIN", "JS_ERR_END")
    neg = meta["negative"]
    if neg is None:
        if ec == 0:
            return (True, "ok")
        reason = err_txt.splitlines()[0][:80] if err_txt else f"ec={ec}"
        return (False, f"ec{ec}:{reason}")
    else:
        if neg["phase"] == "parse":
            return (ec == 1, "neg_parse_ok" if ec == 1 else f"expected_parse_err_got_ec{ec}")
        if ec in (1, 2):
            return (True, "neg_ok")
        return (False, f"expected_neg_got_ec{ec}")

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-area", type=int, default=60)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--json-out", type=str, default="")
    args = ap.parse_args()

    t0 = time.time()
    summary = []
    fail_reasons: collections.Counter[str] = collections.Counter()
    tot_pass = 0
    tot_run = 0

    for area_name, dirs in AREAS:
        files: list[Path] = []
        for d in dirs:
            dp = TEST262 / d
            if dp.exists():
                files.extend(sorted(dp.rglob("*.js")))
        # Filter out fixture files
        files = [f for f in files if not f.name.endswith("_FIXTURE.js")]
        # Deterministic even stride sampling (no hand-picking)
        if len(files) > args.max_per_area:
            step = len(files) / args.max_per_area
            files = [files[int(i * step)] for i in range(args.max_per_area)]

        passed = 0
        run_cnt = 0
        skipped = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for ok, reason in ex.map(run_one, files):
                if ok is None:
                    skipped += 1
                    continue
                run_cnt += 1
                if ok:
                    passed += 1
                else:
                    fail_reasons[reason] += 1
        pct = (100.0 * passed / run_cnt) if run_cnt else 0.0
        tot_pass += passed
        tot_run += run_cnt
        summary.append({"area": area_name, "passed": passed, "total": run_cnt, "skipped": skipped, "pct": round(pct, 1)})
        print(f"{area_name:48s} {passed:4d}/{run_cnt:<4d} ({pct:5.1f}%) [skip={skipped}]")

    ov = (100.0 * tot_pass / tot_run) if tot_run else 0.0
    print("-" * 74)
    print(f"{'OVERALL':48s} {tot_pass:4d}/{tot_run:<4d} ({ov:5.1f}%) in {time.time()-t0:.1f}s")
    print("\nTop 15 failure reasons:")
    for r, c in fail_reasons.most_common(15):
        print(f"  {c:4d}  {r}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({"overall": {"passed": tot_pass, "total": tot_run, "pct": round(ov, 1)}, "areas": summary, "top_failures": fail_reasons.most_common(25)}, indent=2) + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
