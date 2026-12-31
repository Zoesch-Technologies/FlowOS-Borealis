#!/usr/bin/env python3
"""Stage 5 benchmarks, parser/VM fuzzing, and real-world library checks for BorealisJS."""
from __future__ import annotations

import json
import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "build" / "bin" / "borealis_js_cli"

def decode_sec(out: str, b: str, e: str) -> str:
    if b not in out or e not in out:
        return ""
    blk = out.split(b, 1)[1].split(e, 1)[0]
    bs = [int(t) & 0xFF for t in blk.split() if t.isdigit()]
    return bytes(bs).decode("utf-8", errors="replace")

def run_js(code: str, timeout: float = 10.0) -> dict:
    chunks = []
    for ln in code.splitlines():
        while len(ln) > 2000:
            chunks.append("\x01" + ln[:2000])
            ln = ln[2000:]
        chunks.append(ln)
    payload = f"{len(chunks)}\n" + "\n".join(chunks) + "\n"
    t0 = time.perf_counter()
    try:
        p = subprocess.run([str(CLI)], input=payload.encode("utf-8", errors="replace"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"rc": -99, "ec": -1, "ms": (time.perf_counter() - t0) * 1000, "res": "", "err": "host_timeout", "mem": 0, "steps": 0}
    ms = (time.perf_counter() - t0) * 1000
    out = p.stdout.decode("utf-8", errors="replace")
    ec_m = re.search(r"JS_EC\s+(\d+)", out)
    mem_m = re.search(r"JS_MEM\s+(\d+)", out)
    st_m = re.search(r"JS_STEPS\s+(\d+)", out)
    return {
        "rc": p.returncode,
        "ec": int(ec_m.group(1)) if ec_m else -1,
        "ms": round(ms, 2),
        "mem": int(mem_m.group(1)) if mem_m else 0,
        "steps": int(st_m.group(1)) if st_m else 0,
        "res": decode_sec(out, "JS_RES_BEGIN", "JS_RES_END"),
        "err": decode_sec(out, "JS_ERR_BEGIN", "JS_ERR_END"),
        "con": decode_sec(out, "JS_CON_BEGIN", "JS_CON_END"),
    }

print("=== [1/3] Octane / SunSpider-Style Benchmarks ===")
BENCHMARKS = [
    ("fib(22) recursive", "function fib(n){ return n < 2 ? n : fib(n-1) + fib(n-2); } fib(22);", "17711"),
    ("sieve(5000) primes", "function sieve(n){ let a = new Uint8Array(n+1); let c = 0; for (let i = 2; i <= n; i++){ if (!a[i]){ c++; for (let j = i*i; j <= n; j += i) a[j] = 1; } } return c; } sieve(5000);", "669"),
    ("array map/filter/reduce (500)", "let a = []; for (let i = 0; i < 500; i++) a.push(i); a.map(x => x * 3).filter(x => x % 2 === 0).reduce((s, x) => s + x, 0);", "186750"),
    ("JSON roundtrip (100 objs)", "let a = []; for (let i = 0; i < 100; i++) a.push({id: i, tag: 'item_' + i, ok: (i % 2) === 0}); let s = JSON.stringify(a); JSON.parse(s).length;", "100"),
    ("RegExp scan (200 iter)", "let rx = /(?<k>[a-z]+)=(\\d+)/i; let tot = 0; for (let i = 0; i < 200; i++){ let m = rx.exec('val=' + i); tot += parseInt(m[2], 10); } tot;", "19900"),
    ("DataView / TypedArray CRC", "let ab = new ArrayBuffer(2048); let dv = new DataView(ab); for (let i = 0; i < 512; i++) dv.setInt32(i*4, i * 2654435761, true); let u8 = new Uint8Array(ab); let h = 0; for (let i = 0; i < 2048; i++) h = (h * 31 + u8[i]) & 0x7fffffff; h;", None),
]
bench_out = []
for name, code, expect in BENCHMARKS:
    r = run_js(code)
    ok = (r["rc"] == 0 and r["ec"] == 0 and (expect is None or r["res"] == expect))
    bench_out.append({"name": name, "ok": ok, "ms": r["ms"], "res": r["res"], "mem": r["mem"]})
    print(f"  {name:34s} {'PASS' if ok else 'FAIL'}  {r['ms']:7.2f} ms  res={r['res']}  mem={r['mem']}")

print("\n=== [2/3] Parser & VM Fuzzing + Security / Resource Guards ===")
rng = random.Random(20261230)
bt = chr(96)
tokens = ["function", "class", "extends", "async", "await", "yield", "let", "const", "var", "if", "else", "for", "of", "in", "while", "try", "catch", "finally", "throw", "return", "new", "typeof", "delete", "=>", "(", ")", "{", "}", "[", "]", "...", "?.", "??", "**", "+", "-", "*", "/", "=", "==", "===", bt + "a" + chr(36) + "{v}" + bt, "'s'", "/a+/g", "123", "0xff", "1n", "#priv", ";", ",", ":", "."]
crashes = 0
timeouts = 0
fuzz_n = 250
for i in range(fuzz_n):
    k = rng.randint(1, 22)
    src = " ".join(rng.choice(tokens) for _ in range(k))
    r = run_js(src, timeout=2.0)
    if r["rc"] != 0:
        if r["rc"] == -99:
            timeouts += 1
        else:
            crashes += 1
            print(f"  CRASH on fuzz #{i}: rc={r['rc']} src={src[:80]}")
print(f"  Fuzz {fuzz_n} random/malformed programs: crashes={crashes}, host_timeouts={timeouts}")

r_inf = run_js("while (true) {}")
print(f"  Runaway loop guard: rc={r_inf['rc']} ec={r_inf['ec']} err={r_inf['err']!r}")
r_rec = run_js("function f(){ return f(); } f();")
print(f"  Stack overflow guard: rc={r_rec['rc']} ec={r_rec['ec']} err={r_rec['err']!r}")
r_oom = run_js("let a = []; for (let i = 0; i < 100000; i++) a.push(new ArrayBuffer(65536));")
print(f"  Memory cap guard: rc={r_oom['rc']} ec={r_oom['ec']} err={r_oom['err']!r}")

print("\n=== [3/3] Real-World Library Checks (DOM Shim) ===")
lib_dir = Path("/tmp/borealis_js_libs")
lib_dir.mkdir(exist_ok=True)
LIBS = [
    ("preact-10.25.4.umd.js", "https://unpkg.com/preact@10.25.4/dist/preact.umd.js",
     "let { h, render } = preact; let el = document.createElement('div'); document.body.appendChild(el); typeof h + ':' + typeof render;"),
    ("lodash-4.17.21.min.js", "https://unpkg.com/lodash@4.17.21/lodash.min.js",
     "_.chunk([1,2,3,4,5], 2).length + ':' + _.camelCase('hello-borealis-js');"),
    ("jquery-3.7.1.min.js", "https://unpkg.com/jquery@3.7.1/dist/jquery.min.js",
     "typeof jQuery + ':' + typeof $;"),
]
lib_out = []
for fname, url, smoke in LIBS:
    lp = lib_dir / fname
    if not lp.exists():
        try:
            subprocess.run(["curl", "-fsSL", "--max-time", "10", "-o", str(lp), url], check=True)
        except Exception as e:
            print(f"  {fname:26s} DOWNLOAD_FAILED ({e})")
            lib_out.append({"lib": fname, "status": "download_failed"})
            continue
    src = lp.read_text(encoding="utf-8", errors="replace")
    dom_shim = """(function(){if(!window.location)window.location={href:"http://localhost/",protocol:"http:",host:"localhost"};var o=document.createElement;function pe(e){if(!e.cloneNode){e.cloneNode=function(){var c=o.call(document,e.tagName||"div");c.lastChild={checked:true,defaultValue:"x"};return pe(c);};}if(!e.getElementsByTagName)e.getElementsByTagName=function(){return[];};if(!e.querySelectorAll)e.querySelectorAll=function(){return[];};return e;}document.createElement=function(t){return pe(o.call(document,t));};if(!document.createDocumentFragment)document.createDocumentFragment=function(){var f=document.createElement("div");f.nodeType=11;return f;};if(!document.getElementsByTagName)document.getElementsByTagName=function(){return[];};if(!document.implementation)document.implementation={createHTMLDocument:function(){return document;}};})();\n"""
    r = run_js(dom_shim + src + "\n" + smoke, timeout=15.0)
    ok = (r["rc"] == 0 and r["ec"] == 0)
    print(f"  {fname:26s} {'PASS' if ok else 'FAIL'}  {r['ms']:7.1f} ms  rc={r['rc']} ec={r['ec']} res={r['res']!r} err={r['err'][:80]!r}")
    lib_out.append({"lib": fname, "ok": ok, "ms": r["ms"], "rc": r["rc"], "ec": r["ec"], "res": r["res"], "err": r["err"][:120]})

Path("build/stage5_results.json").write_text(json.dumps({
    "benchmarks": bench_out,
    "fuzz": {"total": fuzz_n, "crashes": crashes, "host_timeouts": timeouts},
    "guards": {"infinite_loop": r_inf, "stack_overflow": r_rec, "oom": r_oom},
    "libraries": lib_out,
}, indent=2) + "\n")
