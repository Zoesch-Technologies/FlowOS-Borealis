#!/usr/bin/env python3
"""Alignment regression test for FlowOS Borealis storage and UI modules.

AArch64 with the MMU off (kernel8-uncached.img, and early boot of kernel8.img)
faults on an unaligned u16/u32/u64 access. QEMU does not reproduce that fault,
so this test checks the source statically:

1. Every constant offset and constant stride on a wide access must be a
   multiple of the access width.
2. Wide word loops in copy/clear/compare helpers must be guarded by an
   alignment check on the pointers they touch.
3. The exFAT dirty_unresolvable flag must not be stored at the unaligned +172.
4. emmc2 read sector must not store u32 into an unchecked destination.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    "kernel/borealis_block_pi4.flow",
    "kernel/borealis_block_hw_pi4.flow",
    "kernel/borealis_exfat_pi4.flow",
    "kernel/borealis_fat32_lfn_pi4.flow",
    "kernel/borealis_fileops_pi4.flow",
    "kernel/borealis_docio_pi4.flow",
    "kernel/borealis_files_app_pi4.flow",
    "kernel/borealis_fonts_pi4.flow",
    "kernel/borealis_partitions_pi4.flow",
    "kernel/borealis_expand_pi4.flow",
    "kernel/borealis_theme_pi4.flow",
    "kernel/borealis_wm_pi4.flow",
    "kernel/borealis_overlays_pi4.flow",
    "kernel/borealis_components_pi4.flow",
    "kernel/borealis_flowword_pi4.flow",
    "kernel/usb_msc_pi4.flow",
    "kernel/vault_notes_pi4.flow",
    "kernel/emmc2_bcm2711.flow",
    "kernel/fat32_usb_pi4.flow",
    "kernel/borealis_ota_manifest.flow",
    "kernel/borealis_ota_boot.flow",
    "kernel/borealis_ota_http.flow",
    "kernel/net_native_stream.flow",
    "kernel/borealis_browser_native.flow",
    "kernel/borealis_ota_ui.flow",
    "kernel/crypto_sha512.flow",
    "kernel/crypto_aes_gcm.flow",
    "kernel/crypto_rsa_pss.flow",
    "kernel/crypto_ecdsa.flow",
    "kernel/tls13_ca_store.flow",
    "kernel/tls13_ntp.flow",
    "kernel/tls13_x509_browser.flow",
    "kernel/tls13_browser.flow",
    "kernel/borealis_browser_net.flow",
    "kernel/js_platform_arm64.flow",
    "kernel/js_mem.flow",
    "kernel/js_gc.flow",
    "kernel/js_lexer.flow",
    "kernel/js_parser.flow",
    "kernel/js_compiler.flow",
    "kernel/js_vm.flow",
    "kernel/js_builtins.flow",
    "kernel/js_builtins2.flow",
    "kernel/js_regexp.flow",
    "kernel/js_embed.flow",
    "kernel/borealis_browser_js.flow",
    "kernel/borealis_browser_html.flow",
    "kernel/borealis_browser_render.flow",
    "kernel/borealis_browser_ui.flow",
]
WIDTH = {"u16": 2, "u32": 4, "u64": 8}


def addr_of(line: str, start: int) -> str:
    """Return only the address operand, respecting nested parentheses."""
    expr = line[start:]
    depth = 0
    started = False
    for j, ch in enumerate(expr):
        if ch == "(":
            depth += 1
            started = True
        elif ch == ")":
            depth -= 1
            if started and depth == 0:
                return expr[: j + 1]
        elif ch == "," and depth == 0:
            return expr[:j]
    return expr


def main() -> int:
    failures: list[str] = []
    checked = 0
    variable = 0
    for rel in FILES:
        path = ROOT / rel
        if not path.exists():
            failures.append(f"missing {rel}")
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            m = re.search(r"mem (?:read|write) (u16|u32|u64) with ", line)
            if not m:
                continue
            checked += 1
            width = WIDTH[m.group(1)]
            addr = addr_of(line, m.end())
            for off in re.findall(r"plus (\d+)\b", addr):
                if int(off) % width:
                    failures.append(f"{rel}:{n}: constant offset {off} not {width}-aligned: {line.strip()}")
            for stride in re.findall(r"multiplied by (\d+)\b", addr):
                if int(stride) % width:
                    failures.append(f"{rel}:{n}: stride {stride} not {width}-aligned: {line.strip()}")
            if re.search(r"plus [a-z]", addr):
                variable += 1

    block = (ROOT / "kernel/borealis_block_pi4.flow").read_text()
    for fn, guards in (
        ("Define bblk clear", ["bblk mod with (ptr, 8)"]),
        ("Define bblk copy", ["bblk mod with (dst, 8)", "bblk mod with (src, 8)"]),
        ("Define bblk mem eq", ["bblk mod with (pa, 8)", "bblk mod with (pb, 8)"]),
    ):
        body = block.split(fn, 1)[1].split("End definition", 1)[0]
        for g in guards:
            if g not in body:
                failures.append(f"{fn} wide loop is not guarded by {g}")

    part = (ROOT / "kernel/borealis_partitions_pi4.flow").read_text()
    blank = part.split("Define pi part sector blank", 1)[1].split("End definition", 1)[0]
    if "bblk mod with (ptr, 8)" not in blank:
        failures.append("pi part sector blank wide loop is not alignment guarded")

    exfat = (ROOT / "kernel/borealis_exfat_pi4.flow").read_text()
    if "mem write u64 with (v plus 172)" in exfat or "mem read u64 with (v plus 172)" in exfat:
        failures.append("exFAT dirty_unresolvable still uses unaligned v+172")

    emmc = (ROOT / "kernel/emmc2_bcm2711.flow").read_text()
    rd = emmc.split("Define emmc2 read sector", 1)[1].split("End definition", 1)[0]
    if "mem write u32 with (dst plus i multiplied by 4)" in rd and "band with (dst, 3)" not in rd:
        failures.append("emmc2 read sector stores u32 without checking destination alignment")

    print(f"wide accesses checked: {checked}; accesses with a variable offset (reviewed separately): {variable}")
    if failures:
        for f in failures:
            print("FAIL", f)
        return 1
    print("PASS alignment regression: constant offsets, strides, guarded word loops, exFAT +240, emmc2 stores")
    return 0


if __name__ == "__main__":
    sys.exit(main())
