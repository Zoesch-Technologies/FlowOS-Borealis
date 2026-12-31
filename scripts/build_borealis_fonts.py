#!/usr/bin/env python3
"""Download, license-verify, rename, and compile the FlowOS Borealis Font Library."""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import struct
import sys
import urllib.request
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RAW_CACHE = Path("/workspace/astral-review/borealis-font-sources")
OUT_BFN = ROOT / "assets" / "fonts"
OUT_LIC = ROOT / "fonts" / "LICENSES"
OUT_MANIFEST = ROOT / "fonts" / "MANIFEST.md"
OUT_JSON = ROOT / "fonts" / "catalog.json"

GF_RAW = "https://raw.githubusercontent.com/google/fonts/main"
GF_WEB = "https://github.com/google/fonts/tree/main"

SIZES = [12, 16, 22, 32, 52]

EXTRA_CPS = [
    0x2013, 0x2014, 0x2018, 0x2019, 0x201A, 0x201C, 0x201D, 0x201E,
    0x2022, 0x2026, 0x2030, 0x2039, 0x203A, 0x20AC, 0x2122,
]
CODEPOINTS = list(range(0x20, 0x7F)) + list(range(0xA0, 0x100)) + EXTRA_CPS
assert len(CODEPOINTS) == 206
CP_TO_IDX = {cp: i for i, cp in enumerate(CODEPOINTS)}

CAT_NAMES = {
    0: "Sans",
    1: "Serif (Book)",
    2: "Serif (Display)",
    3: "Monospace",
    4: "Rounded",
    5: "Condensed",
    6: "Slab Serif",
    7: "Geometric",
    8: "Humanist",
    9: "Handwriting & Script",
    10: "Display & Futuristic",
    11: "High-Legibility",
}

FAMILIES = [
    ("Aurora Sans",        "aurora-sans",        0, 0, "ofl/inter",                None),
    ("Solstice Sans",      "solstice-sans",      8, 0, "ofl/plusjakartasans",      None),
    ("Helios Sans",        "helios-sans",        8, 0, "ofl/sourcesans3",          None),
    ("Zenith Sans",        "zenith-sans",        8, 0, "ofl/opensans",             None),
    ("Vega Sans",          "vega-sans",          0, 0, "ofl/ibmplexsans",          None),
    ("Lumen Sans",         "lumen-sans",         0, 0, "ofl/worksans",             None),
    ("Cosmos Grotesk",     "cosmos-grotesk",     0, 0, "ofl/spacegrotesk",         None),
    ("Orbit Geometric",    "orbit-geometric",    7, 0, "ofl/outfit",               None),
    ("Polaris Geometric",  "polaris-geometric",  7, 0, "ofl/montserrat",           None),
    ("Lyra Geometric",     "lyra-geometric",     7, 0, "ofl/josefinsans",          None),
    ("Halo Rounded",       "halo-rounded",       4, 0, "ofl/nunito",               None),
    ("Corona Rounded",     "corona-rounded",     4, 0, "ofl/quicksand",            None),
    ("Stratos Condensed",  "stratos-condensed",  5, 0, "ofl/barlowcondensed", {
        "R": "BarlowCondensed-Regular.ttf", "B": "BarlowCondensed-Bold.ttf",
        "I": "BarlowCondensed-Italic.ttf", "BI": "BarlowCondensed-BoldItalic.ttf",
    }),
    ("Comet Condensed",    "comet-condensed",    5, 0, "ofl/oswald",               None),
    ("Nova Serif",         "nova-serif",         1, 0, "ofl/merriweather",         None),
    ("Celestia Serif",     "celestia-serif",     1, 0, "ofl/lora",                 None),
    ("Aether Serif",       "aether-serif",       1, 0, "ofl/ebgaramond",           None),
    ("Astral Serif",       "astral-serif",       1, 0, "ofl/crimsonpro",           None),
    ("Eclipse Display",    "eclipse-display",    2, 0, "ofl/playfairdisplay",      None),
    ("Solaria Display",    "solaria-display",    2, 0, "ofl/cinzel",               None),
    ("Meteor Slab",        "meteor-slab",        6, 0, "apache/robotoslab",        None),
    ("Quasar Slab",        "quasar-slab",        6, 0, "ofl/arvo", {
        "R": "Arvo-Regular.ttf", "B": "Arvo-Bold.ttf",
        "I": "Arvo-Italic.ttf", "BI": "Arvo-BoldItalic.ttf",
    }),
    ("Pulsar Mono",        "pulsar-mono",        3, 1, "ofl/jetbrainsmono",        None),
    ("Photon Mono",        "photon-mono",        3, 1, "ofl/firacode",             None),
    ("Neutron Mono",       "neutron-mono",       3, 1, "ofl/ibmplexmono", {
        "R": "IBMPlexMono-Regular.ttf", "B": "IBMPlexMono-Bold.ttf",
        "I": "IBMPlexMono-Italic.ttf", "BI": "IBMPlexMono-BoldItalic.ttf",
    }),
    ("Vector Mono",        "vector-mono",        3, 1, "ofl/spacemono", {
        "R": "SpaceMono-Regular.ttf", "B": "SpaceMono-Bold.ttf",
        "I": "SpaceMono-Italic.ttf", "BI": "SpaceMono-BoldItalic.ttf",
    }),
    ("Nebula Script",      "nebula-script",      9, 0, "ofl/dancingscript",        None),
    ("Starlight Hand",     "starlight-hand",     9, 0, "ofl/caveat",               None),
    ("Zephyr Script",      "zephyr-script",      9, 0, "ofl/pacifico",             {"R": "Pacifico-Regular.ttf"}),
    ("Hyperion Display",   "hyperion-display",  10, 0, "ofl/orbitron",             None),
    ("Ion Display",        "ion-display",       10, 0, "ofl/audiowide",            {"R": "Audiowide-Regular.ttf"}),
    ("Prism Display",      "prism-display",     10, 0, "ofl/exo2",                 None),
    ("Beacon Clarity",     "beacon-clarity",    11, 2, "ofl/atkinsonhyperlegible", {
        "R": "AtkinsonHyperlegible-Regular.ttf", "B": "AtkinsonHyperlegible-Bold.ttf",
        "I": "AtkinsonHyperlegible-Italic.ttf", "BI": "AtkinsonHyperlegible-BoldItalic.ttf",
    }),
    ("Horizon Read",       "horizon-read",      11, 2, "ofl/lexend",               None),
]

STYLE_ID = {"R": 0, "B": 1, "I": 2, "BI": 3}
STYLE_BIT = {"R": 1, "B": 2, "I": 4, "BI": 8}

KERN_CANDIDATES = list(dict.fromkeys([
    "AV","AW","AY","AT","Ac","Ae","Ao","Au","Av","Aw","Ay",
    "FA","Fa","Fe","Fo","Fu","F.","F,",
    "LT","LV","LW","LY","La","Le","Lo","Lu","Lv","Lw","Ly",
    "PA","Pa","Pe","Po","P.","P,",
    "Qu","Ra","Re","Ro","Ry",
    "TA","Ta","Te","Ti","To","Tr","Tu","Tw","Ty","T.","T,",
    "VA","Va","Ve","Vi","Vo","Vu","Vy","V.","V,",
    "WA","Wa","We","Wi","Wo","Wu","Wy","W.","W,",
    "YA","Ya","Ye","Yi","Yo","Yu","Y.","Y,",
    "av","aw","ay","ev","ew","ey","fa","fe","fo","f.","f,",
    "ke","ko","ov","ow","ox","oy","ra","re","ro","r.","r,",
    "to","tr","tu","tw","ty","va","ve","vo","v.","v,",
    "wa","we","wo","w.","w,","ya","ye","yo","y.","y,",
    "We","To","Of","In","Th","fi","fl","ff","rt","ry","rn","st","ct",
    "\u201cA","\u201cJ","\u201cT","\u201cV","\u201cW","\u201cY",
    "A\u201d","F\u201d","P\u201d","T\u201d","V\u201d","W\u201d","Y\u201d",
    "\u2018A","\u2018T","\u2018V","\u2018W","\u2018Y",
    "A\u2019","F\u2019","P\u2019","T\u2019","V\u2019","W\u2019","Y\u2019",
]))

def fetch_url(url: str, dest: Path) -> Path:
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "FlowOS-Borealis-FontBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return dest

def parse_metadata(txt: str) -> dict:
    name_m = re.search(r'^name:\s*"([^"]+)"', txt, re.M)
    designer_m = re.search(r'^designer:\s*"([^"]+)"', txt, re.M)
    lic_m = re.search(r'^license:\s*"([^"]+)"', txt, re.M)
    files = re.findall(r'filename:\s*"([^"]+)"', txt)
    return {
        "upstream_name": name_m.group(1) if name_m else "",
        "designer": designer_m.group(1) if designer_m else "",
        "license_code": lic_m.group(1) if lic_m else "",
        "files": files,
    }

def extract_reserved_names(lic_text: str) -> list[str]:
    names = []
    for m in re.finditer(r"Reserved Font Name[s]?\s+(.+?)(?:\.|\n\n)", lic_text, re.I | re.S):
        chunk = m.group(1).replace("\n", " ")
        for q in re.findall(r'"([^"]+)"|\'([^\']+)\'', chunk):
            n = (q[0] or q[1]).strip()
            if n:
                names.append(n)
    return names

def instantiate_static(var_ttf: Path, out_ttf: Path, wght: int) -> Path:
    if out_ttf.is_file() and out_ttf.stat().st_size > 0:
        return out_ttf
    tt = TTFont(str(var_ttf))
    if "fvar" in tt:
        axes = {}
        for ax in tt["fvar"].axes:
            tag = ax.axisTag
            if tag == "wght":
                axes[tag] = max(ax.minValue, min(ax.maxValue, float(wght)))
            elif tag == "wdth":
                axes[tag] = max(ax.minValue, min(ax.maxValue, 100.0))
            elif tag == "opsz":
                axes[tag] = max(ax.minValue, min(ax.maxValue, 18.0))
            else:
                axes[tag] = ax.defaultValue
        inst = instantiateVariableFont(tt, axes, inplace=False)
        out_ttf.parent.mkdir(parents=True, exist_ok=True)
        inst.save(str(out_ttf))
    else:
        out_ttf.parent.mkdir(parents=True, exist_ok=True)
        out_ttf.write_bytes(var_ttf.read_bytes())
    return out_ttf

def get_ttf_version(ttf_path: Path) -> str:
    tt = TTFont(str(ttf_path))
    for rec in tt["name"].names:
        if rec.nameID == 5:
            try:
                ver = rec.toUnicode().strip()
                if ver:
                    return ver
            except Exception:
                pass
    return "unknown"

def get_cmap(ttf_path: Path) -> set[int]:
    tt = TTFont(str(ttf_path))
    return set(tt.getBestCmap().keys())

def pack_4bit(gray_bytes: bytes) -> bytes:
    n = len(gray_bytes)
    out = bytearray((n + 1) // 2)
    for i in range(0, n, 2):
        lo = min(15, (gray_bytes[i] + 8) // 17)
        hi = min(15, (gray_bytes[i + 1] + 8) // 17) if i + 1 < n else 0
        out[i // 2] = lo | (hi << 4)
    return bytes(out)

def compile_face(ttf_path: Path, fam_id: int, style_key: str, is_mono: int) -> tuple[bytes, int, int]:
    cmap = get_cmap(ttf_path)
    present_count = sum(1 for cp in CODEPOINTS if cp in cmap)
    kern_pairs: list[tuple[int, int]] = []
    if not is_mono:
        ref_font = ImageFont.truetype(str(ttf_path), 52)
        for pair in KERN_CANDIDATES:
            a, b = ord(pair[0]), ord(pair[1])
            if a in cmap and b in cmap and a in CP_TO_IDX and b in CP_TO_IDX:
                diff_px = ref_font.getlength(pair) - (ref_font.getlength(pair[0]) + ref_font.getlength(pair[1]))
                kern_em = int(round(diff_px * 1000.0 / 52.0))
                if abs(kern_em) >= 18:
                    kern_em = max(-400, min(400, kern_em))
                    kern_pairs.append(((CP_TO_IDX[a] << 8) | CP_TO_IDX[b], kern_em))
        kern_pairs.sort(key=lambda kv: kv[0])
        if len(kern_pairs) > 128:
            kern_pairs.sort(key=lambda kv: abs(kv[1]), reverse=True)
            kern_pairs = sorted(kern_pairs[:128], key=lambda kv: kv[0])

    size_entries = []
    glyph_tables = []
    pixel_blobs = []
    for sz in SIZES:
        font = ImageFont.truetype(str(ttf_path), sz)
        ascent, descent = font.getmetrics()
        line_h = max(sz + 2, ascent + descent + 2)
        baseline = ascent
        mono_adv = int(round(font.getlength("M"))) if is_mono else 0
        space_adv = mono_adv if is_mono else max(1, int(round(font.getlength(" "))))
        g_entries = bytearray()
        p_blob = bytearray()
        for cp in CODEPOINTS:
            present = 1 if cp in cmap else 0
            ch = chr(cp) if present else " "
            if cp == 0x20 or cp == 0xA0 or not present:
                adv = mono_adv if is_mono else space_adv
                g_entries.extend(struct.pack("<IBBBBHH", 0, 0, 0, 64, 64, adv, present))
                continue
            mask, (ox, oy) = font.getmask2(ch, mode="L", anchor="ls")
            w, h = mask.size
            if w > 255 or h > 255:
                img = Image.new("L", (w, h), 0)
                img.putdata(list(mask))
                w, h = min(w, 255), min(h, 255)
                raw = img.crop((0, 0, w, h)).tobytes()
            else:
                raw = bytes(mask)
            adv = mono_adv if is_mono else max(1, int(round(font.getlength(ch))))
            y_top = baseline + oy
            x_bias = max(0, min(255, ox + 64))
            y_bias = max(0, min(255, y_top + 64))
            pix_off = len(p_blob)
            if w > 0 and h > 0:
                p_blob.extend(pack_4bit(raw))
            g_entries.extend(struct.pack("<IBBBBHH", pix_off, w, h, x_bias, y_bias, adv, present))
        size_entries.append((sz, line_h, baseline, space_adv))
        glyph_tables.append(bytes(g_entries))
        pixel_blobs.append(bytes(p_blob))

    header_sz = 64
    size_tbl_off = header_sz
    kern_tbl_off = size_tbl_off + len(SIZES) * 24
    cursor = (kern_tbl_off + len(kern_pairs) * 4 + 3) & ~3
    body_start = cursor
    size_struct = bytearray()
    body = bytearray()
    for idx, (sz, line_h, baseline, space_adv) in enumerate(size_entries):
        gt_off = body_start + len(body)
        body.extend(glyph_tables[idx])
        while len(body) % 4 != 0: body.append(0)
        pd_off = body_start + len(body)
        body.extend(pixel_blobs[idx])
        while len(body) % 4 != 0: body.append(0)
        size_struct.extend(struct.pack("<HHHHIIII", sz, line_h, baseline, space_adv, gt_off, pd_off, len(pixel_blobs[idx]), 0))
    kern_struct = bytearray()
    for key, val in kern_pairs:
        kern_struct.extend(struct.pack("<Hh", key, val))
    while (kern_tbl_off + len(kern_struct)) % 4 != 0:
        kern_struct.append(0)
    total_bytes = body_start + len(body)
    hdr = struct.pack("<8sIHBBHHIIIHBB28x", b"BFNFAC01", 1, fam_id, STYLE_ID[style_key], len(SIZES),
                      len(CODEPOINTS), len(kern_pairs), size_tbl_off, kern_tbl_off, total_bytes, 1000, is_mono, 0)
    out = hdr + bytes(size_struct) + bytes(kern_struct) + bytes(body)
    assert len(out) == total_bytes
    return out, present_count, len(kern_pairs)

def process_family(fam_id: int, spec: tuple) -> dict:
    bname, slug, cat_id, flags, gf_path, static_override = spec
    is_mono = 1 if (flags & 1) else 0
    fdir = RAW_CACHE / slug
    meta_path = fetch_url(f"{GF_RAW}/{gf_path}/METADATA.pb", fdir / "METADATA.pb")
    meta = parse_metadata(meta_path.read_text(encoding="utf-8", errors="replace"))
    lic_file = "LICENSE.txt" if gf_path.startswith("apache/") else "OFL.txt"
    lic_path = fetch_url(f"{GF_RAW}/{gf_path}/{lic_file}", fdir / lic_file)
    lic_text = lic_path.read_text(encoding="utf-8", errors="replace")
    if gf_path.startswith("ofl/"):
        assert "SIL OPEN FONT LICENSE" in lic_text.upper(), f"{slug}: unexpected OFL"
        lic_label = "SIL OFL 1.1"
    else:
        assert "APACHE LICENSE" in lic_text.upper(), f"{slug}: unexpected Apache"
        lic_label = "Apache 2.0"
    reserved = extract_reserved_names(lic_text)
    for rn in reserved:
        if rn.lower() in bname.lower():
            raise RuntimeError(f"Reserved font name {rn!r} in {bname!r}")
    OUT_LIC.mkdir(parents=True, exist_ok=True)
    (OUT_LIC / f"{slug}-LICENSE.txt").write_bytes(lic_path.read_bytes())

    face_ttfs: dict[str, Path] = {}
    if static_override:
        for st_key, fname in static_override.items():
            face_ttfs[st_key] = fetch_url(f"{GF_RAW}/{gf_path}/{fname}", fdir / fname)
    else:
        files = meta["files"]
        roman_var = [f for f in files if "[" in f and "Italic" not in f]
        italic_var = [f for f in files if "[" in f and "Italic" in f]
        if roman_var:
            vf = fetch_url(f"{GF_RAW}/{gf_path}/{roman_var[0]}", fdir / roman_var[0])
            face_ttfs["R"] = instantiate_static(vf, fdir / "inst_R.ttf", 400)
            face_ttfs["B"] = instantiate_static(vf, fdir / "inst_B.ttf", 700)
        if italic_var:
            vf = fetch_url(f"{GF_RAW}/{gf_path}/{italic_var[0]}", fdir / italic_var[0])
            face_ttfs["I"] = instantiate_static(vf, fdir / "inst_I.ttf", 400)
            face_ttfs["BI"] = instantiate_static(vf, fdir / "inst_BI.ttf", 700)

    assert "R" in face_ttfs, f"{slug}: missing Regular"
    upstream_ver = get_ttf_version(face_ttfs["R"])
    prefix = f"F{fam_id:02d}"
    face_mask = 0
    face_sizes = {"R": 0, "B": 0, "I": 0, "BI": 0}
    glyph_counts, kern_counts = {}, {}
    for st_key in ("R", "B", "I", "BI"):
        if st_key not in face_ttfs:
            continue
        bfn_bytes, gcnt, kcnt = compile_face(face_ttfs[st_key], fam_id, st_key, is_mono)
        (OUT_BFN / f"{prefix}_{st_key}.BFN").write_bytes(bfn_bytes)
        face_mask |= STYLE_BIT[st_key]
        face_sizes[st_key] = len(bfn_bytes)
        glyph_counts[st_key] = gcnt
        kern_counts[st_key] = kcnt
    return {
        "family_id": fam_id, "prefix": prefix, "borealis_name": bname, "slug": slug,
        "category_id": cat_id, "category": CAT_NAMES[cat_id], "flags": flags,
        "face_mask": face_mask, "faces": [k for k in ("R", "B", "I", "BI") if k in face_ttfs],
        "face_bytes": face_sizes, "total_bytes": sum(face_sizes.values()),
        "glyph_count": glyph_counts["R"], "glyph_counts": glyph_counts, "kern_counts": kern_counts,
        "upstream_name": meta["upstream_name"], "authors": meta["designer"],
        "upstream_version": upstream_ver, "license": lic_label,
        "license_file": f"fonts/LICENSES/{slug}-LICENSE.txt",
        "source_url": f"{GF_WEB}/{gf_path}", "reserved_names": reserved,
    }

def build_catalog(records: list[dict]) -> bytes:
    hdr = struct.pack("<8sIIIIII", b"BFNCAT01", 1, len(records), 64,
                      sum(len(r["faces"]) for r in records), 32 + len(records) * 64, 0)
    body = bytearray()
    for r in records:
        name_b = r["borealis_name"].encode("ascii")[:31]
        pref_b = r["prefix"].encode("ascii")[:3]
        body.extend(struct.pack("<HBBBBH32s4sIIIII",
            r["family_id"], r["category_id"], r["face_mask"], r["flags"], len(name_b), r["glyph_count"],
            name_b.ljust(32, b"\x00"), pref_b.ljust(4, b"\x00"),
            r["face_bytes"]["R"], r["face_bytes"]["B"], r["face_bytes"]["I"], r["face_bytes"]["BI"], 0))
    return hdr + bytes(body)

def write_manifest(records: list[dict]) -> None:
    lines = [
        "# FlowOS Borealis Font Library Manifest", "",
        "Every font in the FlowOS Borealis Font Library is adapted from an open-licensed",
        "upstream typeface downloaded from official sources (github.com/google/fonts),",
        "renamed to remove all OFL Reserved Font Names, and compiled into FlowOS Borealis",
        "BFNT v2 4-bit anti-aliased multi-size atlases (12, 16, 22, 32, 52 px) with",
        "Latin-1 + typographic punctuation coverage (206 codepoints) and kerning tables.", "",
        "None of these typefaces are claimed as original designs, and none may be sold",
        "by themselves. Full original copyright notices and license texts are shipped in",
        "fonts/LICENSES/. Comfortaa remains the built-in system UI font.", "",
        f"**Total families:** {len(records)}  ",
        f"**Total faces:** {sum(len(r['faces']) for r in records)}  ",
        f"**Total compiled size (P1 Boot ::/fonts/):** {sum(r['total_bytes'] for r in records) / (1024*1024):.2f} MiB", "",
        "| ID | Borealis Name | Category | Faces | Glyphs | Size (KiB) | License | Attribution & Upstream Source |",
        "|---:|---|---|---|---:|---:|---|---|",
    ]
    for r in records:
        attr = (f"Based on {r['upstream_name']} by {r['authors']}, renamed and modified for FlowOS Borealis. "
                f"Version: {r['upstream_version']}. [Source]({r['source_url']}) | [License]({r['license_file']})")
        lines.append(f"| {r['family_id']:02d} | **{r['borealis_name']}** | {r['category']} | {", ".join(r['faces'])} | "
                     f"{r['glyph_count']}/206 | {r['total_bytes']/1024:.1f} | {r['license']} | {attr} |")
    lines.append("")
    OUT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    OUT_MANIFEST.write_text("\n".join(lines), encoding="utf-8")

def main() -> int:
    OUT_BFN.mkdir(parents=True, exist_ok=True)
    for old in OUT_BFN.glob("*.BFN"):
        old.unlink()
    records: list[dict] = [None] * len(FAMILIES)  # type: ignore
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(process_family, idx, spec): idx for idx, spec in enumerate(FAMILIES)}
        for fut in concurrent.futures.as_completed(futs):
            idx = futs[fut]
            rec = fut.result()
            records[idx] = rec
            print(f"[{idx:02d}] {rec['borealis_name']:20s} ({rec['upstream_name']:22s}) "
                  f"faces={','.join(rec['faces']):10s} glyphs={rec['glyph_count']:3d}/206 "
                  f"size={rec['total_bytes']/1024:6.1f} KiB", flush=True)
    cat_bytes = build_catalog(records)
    (OUT_BFN / "CATALOG.BFN").write_bytes(cat_bytes)
    write_manifest(records)
    OUT_JSON.write_text(json.dumps({"sizes": SIZES, "codepoints": len(CODEPOINTS), "families": records}, indent=2) + "\n", encoding="utf-8")
    tot_bytes = sum(r["total_bytes"] for r in records) + len(cat_bytes)
    tot_faces = sum(len(r["faces"]) for r in records)
    print(f"\nDONE: {len(records)} families, {tot_faces} faces, {tot_bytes/(1024*1024):.2f} MiB total in {OUT_BFN}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
