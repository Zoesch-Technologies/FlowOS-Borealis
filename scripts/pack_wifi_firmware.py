#!/usr/bin/env python3
"""Append the Pi 4 firmware bundle at its reserved physical address.

The ARM kernel is loaded at 0x80000. The bundle starts at 0x800000,
leaving space for the native image and its runtime scratch/BSS region.
The firmware blobs are the existing, licensed repo inputs.
"""
import argparse
import struct
from pathlib import Path

LOAD_ADDRESS = 0x80000
BUNDLE_ADDRESS = 0x800000
OFFSET = BUNDLE_ADDRESS - LOAD_ADDRESS
RESERVED_BSS = 3 * (1 << 20)
HEADER = struct.Struct("<8sIIII8x")
MAGIC = b"FLWPI4FW"
MAX_SIZES = (786432, 16000, 16000)
NAMES = ("brcmfmac43455-sdio.bin", "brcmfmac43455-sdio.txt", "brcmfmac43455-sdio.clm_blob")

def pack(kernel, blobs):
    if not kernel or len(kernel) + RESERVED_BSS > OFFSET:
        raise ValueError("kernel and reserved scratch memory overlap the firmware bundle")
    if len(blobs) != 3 or not (4096 <= len(blobs[0]) <= MAX_SIZES[0]):
        raise ValueError("invalid binary firmware length")
    if any(not 0 < len(b) <= n for b, n in zip(blobs, MAX_SIZES)):
        raise ValueError("invalid firmware blob length")
    return kernel + bytes(OFFSET - len(kernel)) + HEADER.pack(
        MAGIC, 1, *(len(b) for b in blobs)) + b"".join(blobs)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel", type=Path)
    parser.add_argument("firmware_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    blobs = [ (args.firmware_dir / name).read_bytes() for name in NAMES ]
    out = pack(args.kernel.read_bytes(), blobs)
    args.output.write_bytes(out)
    print(f"Wi-Fi boot bundle: {len(out)} bytes; firmware at 0x{BUNDLE_ADDRESS:x}")

if __name__ == "__main__":
    main()
