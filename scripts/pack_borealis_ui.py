#!/usr/bin/env python3
"""Pack FlowOS 2 Borealis UI assets (Borealis Sans/Mono bitmap font atlas,
pre-sized icons, and pre-blurred aurora wallpaper) at physical 0x00D00000.

Enforces strict physical memory-map overlap checks across all boot regions
and verifies SIL OFL 1.1 licence presence and Reserved Font Name compliance.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path
from PIL import Image

KERNEL_LOAD = 0x00080000
WIFI_FW_ADDR = 0x00800000
AUDIO_ADDR = 0x008B0000
ART_ADDR = 0x00A00000
UI_BUNDLE_ADDR = 0x00D00000
UI_BUNDLE_LIMIT = 0x00EE0000  # 128 KiB guard before EMULATOR_MARKER (0xF00000)
EMULATOR_MARKER = 0x00F00000
CONFIG_ADDR = 0x01000000

UI_BUNDLE_OFFSET = UI_BUNDLE_ADDR - KERNEL_LOAD
UI_BUNDLE_MAX_BYTES = UI_BUNDLE_LIMIT - UI_BUNDLE_ADDR

MAGIC_BUNDLE = b"BOREUI01"
MAGIC_FONT = b"BOREFNT1"
MAGIC_ICONS = b"BOREICO1"
MAGIC_BLUR = b"BOREBLR1"

# Converted bitmap font name (OFL Section 3: must NOT use Reserved Font Name "Comfortaa")
CONVERTED_FONT_NAME = "Borealis Sans"
FORBIDDEN_RFN = "comfortaa"

BLUR_W = 480
BLUR_H = 270

# Canonical icon ID table matching FlowOS app_id values where applicable.
ICON_TABLE = [
    (0, "flowos-logo"),
    (1, "settings"),
    (2, "calculator"),
    (3, "notes"),
    (4, "terminal"),
    (5, "browser"),
    (6, "files"),
    (7, "flowbench"),
    (8, "flowcode"),
    (9, "flowguard"),
    (10, "flowmedia"),
    (11, "flowword"),
    (12, "trash"),
    (13, "ethernet"),
    (14, "usb"),
    (15, "hdmiaudio"),
    (16, "about"),
    (17, "allapps"),
    (18, "market"),
    (19, "power"),
    (20, "wifi"),
    (21, "home"),
]



FILES_ICON_TABLE = [
    (30, "file-folder"),
    (31, "file-document"),
    (32, "file-text"),
    (33, "file-picture"),
    (34, "file-music"),
    (35, "file-video"),
    (36, "file-zip"),
    (37, "file-package"),
    (38, "file-myfilesdrive"),
    (39, "file-usbdrive"),
    (40, "file-systemdrive"),
    (41, "file-trashempty"),
    (42, "file-trashfull"),
]

def check_memory_map(regions: list[tuple[str, int, int]]) -> None:
    """Verify every (name, start, end) region is valid and strictly non-overlapping."""
    ordered = sorted(regions, key=lambda r: r[1])
    for name, start, end in ordered:
        if start < 0 or end <= start:
            raise ValueError(f"invalid region {name}: 0x{start:X}..0x{end:X}")
    for i in range(len(ordered) - 1):
        n1, s1, e1 = ordered[i]
        n2, s2, e2 = ordered[i + 1]
        if e1 > s2:
            raise ValueError(
                f"memory map overlap: {n1} (0x{s1:X}..0x{e1:X}) overlaps {n2} (0x{s2:X}..0x{e2:X})"
            )


def verify_ofl_compliance(lic_dir: Path, font_name: str = CONVERTED_FONT_NAME) -> None:
    """Enforce SIL OFL 1.1 licence inclusion and Reserved Font Name compliance."""
    if FORBIDDEN_RFN in font_name.lower():
        raise ValueError(f"OFL Reserved Font Name violation in converted font name: {font_name!r}")
    for fname in ("comfortaa-OFL.txt", "mplus1code-OFL.txt", "BOREALIS_ASSETS_NOTICE.md"):
        p = lic_dir / fname
        if not p.is_file() or p.stat().st_size < 100:
            raise ValueError(f"missing or empty licence/notice file: {p}")


def align4(n: int) -> int:
    return (n + 3) & ~3


def pack_icons(ui_dir: Path) -> bytes:
    entries: list[tuple[int, int, int, int, bytes]] = []
    for sz in (48, 20):
        sz_dir = ui_dir / "icons" / str(sz)
        for icon_id, name in ICON_TABLE:
            p = sz_dir / f"{name}.png"
            if not p.is_file():
                raise ValueError(f"missing pre-sized icon: {p}")
            im = Image.open(p).convert("RGBA")
            if im.size != (sz, sz):
                raise ValueError(f"icon {p} has size {im.size}, expected {(sz, sz)}")
            entries.append((icon_id, sz, sz, sz, im.tobytes()))

    for sz, src_sz in ((48, 48), (20, 24)):
        sz_dir = ui_dir / "icons" / str(src_sz)
        for icon_id, name in FILES_ICON_TABLE:
            p = sz_dir / f"{name}.png"
            if not p.is_file():
                raise ValueError(f"missing pre-sized Files icon: {p}")
            im = Image.open(p).convert("RGBA")
            if im.size != (sz, sz):
                im = im.resize((sz, sz), Image.Resampling.LANCZOS)
            entries.append((icon_id, sz, sz, sz, im.tobytes()))

    # Header (16B): magic(8), version(u32), count(u32)
    # Table: count * 20B: icon_id(u32), size(u32), w(u32), h(u32), data_offset(u32)
    header_size = 16
    table_size = len(entries) * 20
    data_start = align4(header_size + table_size)
    out = bytearray(data_start)
    struct.pack_into("<8sII", out, 0, MAGIC_ICONS, 1, len(entries))
    for idx, (icon_id, sz, w, h, raw) in enumerate(entries):
        off = len(out)
        struct.pack_into("<IIIII", out, header_size + idx * 20, icon_id, sz, w, h, off)
        out.extend(raw)
        while len(out) & 3:
            out.append(0)
    return bytes(out)


def pack_blur_wallpaper(ui_dir: Path) -> bytes:
    p = ui_dir / "wallpaper-dark-blur.png"
    if not p.is_file():
        raise ValueError(f"missing pre-blurred wallpaper: {p}")
    im = Image.open(p).convert("RGB").resize((BLUR_W, BLUR_H), Image.Resampling.BILINEAR)
    # Header (16B): magic(8), width(u32), height(u32)
    # Pixels: RGBX8888 (R=byte0, G=byte1, B=byte2, 0xFF=byte3) for fast u32 reads
    rgba = im.convert("RGBA").tobytes()
    assert len(rgba) == BLUR_W * BLUR_H * 4
    return struct.pack("<8sII", MAGIC_BLUR, BLUR_W, BLUR_H) + rgba


def build_bundle(ui_dir: Path, lic_dir: Path) -> bytes:
    verify_ofl_compliance(lic_dir, CONVERTED_FONT_NAME)

    font_path = ui_dir / "borealis-font-atlas.bin"
    font_bytes = font_path.read_bytes()
    if len(font_bytes) < 64 or font_bytes[:8] != MAGIC_FONT:
        raise ValueError("invalid Borealis font atlas header")

    icon_bytes = pack_icons(ui_dir)
    blur_bytes = pack_blur_wallpaper(ui_dir)

    header_size = 64
    font_off = align4(header_size)
    icon_off = align4(font_off + len(font_bytes))
    blur_off = align4(icon_off + len(icon_bytes))
    total = align4(blur_off + len(blur_bytes))

    if total > UI_BUNDLE_MAX_BYTES:
        raise ValueError(
            f"BOREUI01 bundle ({total} bytes) exceeds limit ({UI_BUNDLE_MAX_BYTES} bytes)"
        )

    buf = bytearray(total)
    buf[font_off : font_off + len(font_bytes)] = font_bytes
    buf[icon_off : icon_off + len(icon_bytes)] = icon_bytes
    buf[blur_off : blur_off + len(blur_bytes)] = blur_bytes

    payload_sum = sum(buf[header_size:]) & 0xFFFFFFFF
    name_bytes = CONVERTED_FONT_NAME.encode("ascii")[:15].ljust(16, b"\x00")
    struct.pack_into(
        "<8sIIIIIIIII16s4x",
        buf,
        0,
        MAGIC_BUNDLE,
        1,
        total,
        font_off,
        len(font_bytes),
        icon_off,
        len(icon_bytes),
        blur_off,
        len(blur_bytes),
        payload_sum,
        name_bytes,
    )
    return bytes(buf)


def pack(kernel: bytes, ui_dir: Path, lic_dir: Path) -> bytes:
    if len(kernel) > UI_BUNDLE_OFFSET:
        raise ValueError(
            f"kernel+art ends at 0x{KERNEL_LOAD + len(kernel):X}, overlapping UI bundle at 0x{UI_BUNDLE_ADDR:X}"
        )
    bundle = build_bundle(ui_dir, lic_dir)
    check_memory_map(
        [
            ("kernel_and_art", KERNEL_LOAD, KERNEL_LOAD + len(kernel)),
            ("borealis_ui_bundle", UI_BUNDLE_ADDR, UI_BUNDLE_ADDR + len(bundle)),
            ("emulator_marker", EMULATOR_MARKER, CONFIG_ADDR),
            ("boot_config", CONFIG_ADDR, CONFIG_ADDR + 0x100000),
        ]
    )
    return kernel + bytes(UI_BUNDLE_OFFSET - len(kernel)) + bundle


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: pack_borealis_ui.py <kernel.img> <assets/borealis-ui> <assets/licenses>", file=sys.stderr)
        sys.exit(2)
    kpath = Path(sys.argv[1])
    ui_dir = Path(sys.argv[2])
    lic_dir = Path(sys.argv[3])
    out = pack(kpath.read_bytes(), ui_dir, lic_dir)
    kpath.write_bytes(out)
    bundle_len = len(out) - UI_BUNDLE_OFFSET
    print(
        f"Borealis UI bundle (BOREUI01, {CONVERTED_FONT_NAME}) staged at 0x{UI_BUNDLE_ADDR:X}; "
        f"bundle={bundle_len} bytes (end 0x{UI_BUNDLE_ADDR + bundle_len:X}, "
        f"margin={UI_BUNDLE_LIMIT - (UI_BUNDLE_ADDR + bundle_len)} bytes)"
    )
