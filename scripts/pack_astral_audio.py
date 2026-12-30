#!/usr/bin/env python3
"""Faithful IEC958 framing for the approved stereo startup WAV.

Host packaging only. Runtime FlowOS uses native BCM2711 HDMI/DMA logic.
No mixing, normalization, resampling, fades or synthesized replacement.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import struct
import wave
from pathlib import Path

KERNEL_LOAD = 0x80000
AUDIO_ADDRESS = 0x8B0000
AUDIO_OFFSET = AUDIO_ADDRESS - KERNEL_LOAD
ART_ADDRESS = 0xA00000
RATE = 48000
CHANNELS = 2
FRAMES = 168000
BYTES = FRAMES * CHANNELS * 4
MAGIC = b"ASRAUD01"
# Magic, version, flags, rate, channels, frames, payload bytes, sum32,
# header sizeof and source PCM SHA256 (truncated to 24 bytes); 64 bytes.
HEADER = struct.Struct("<8s8I24s")
# IEC958 consumer PCM, copyright not asserted, 48kHz and 16-bit sample size.
# Transport pads the original 16-bit signed samples to the 24-bit field.
STATUS = bytes([0x04, 0, 0, 0x02, 0xD2])


def read_pcm(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav), "rb") as w:
        if (w.getnchannels(), w.getframerate(), w.getsampwidth(),
            w.getcomptype(), w.getnframes()) != (CHANNELS, RATE, 2, "NONE", FRAMES):
            raise ValueError("startup WAV must be exactly 3.5s 48kHz stereo S16 PCM")
        pcm = w.readframes(FRAMES)
        if len(pcm) != FRAMES * 4:
            raise ValueError("short PCM data")
    return pcm


def subframe(sample: int, frame: int) -> int:
    word = (sample & 0xffff) << 12
    f = frame % 192
    if f < len(STATUS) * 8 and (STATUS[f // 8] >> (f % 8)) & 1:
        word |= 1 << 30
    # Parity covers data/status bits only, not the hardware B preamble.
    if word.bit_count() & 1:
        word |= 1 << 31
    if f == 0:
        word |= 8
    return word


def convert(pcm: bytes) -> bytes:
    if len(pcm) != FRAMES * 4:
        raise ValueError("invalid PCM byte count")
    out = bytearray(BYTES)
    for frame, (left, right) in enumerate(struct.iter_unpack("<hh", pcm)):
        struct.pack_into("<II", out, frame * 8,
                         subframe(left, frame), subframe(right, frame))
    return bytes(out)


def unpack_pcm(framed: bytes) -> bytes:
    if len(framed) != BYTES:
        raise ValueError("invalid framed length")
    return b"".join(struct.pack("<H", (w >> 12) & 0xffff)
                    for (w,) in struct.iter_unpack("<I", framed))


def pack(kernel: bytes, wav: bytes, *, autoplay: bool = False) -> bytes:
    if len(kernel) > AUDIO_OFFSET:
        raise ValueError("startup audio overlaps Wi-Fi bundle or kernel")
    pcm = read_pcm(wav)
    framed = convert(pcm)
    if unpack_pcm(framed) != pcm:
        raise ValueError("IEC958 conversion changed PCM")
    checksum = sum(w[0] for w in struct.iter_unpack("<I", framed)) & 0xffffffff
    hdr = HEADER.pack(MAGIC, 1, int(autoplay), RATE, CHANNELS, FRAMES,
                      BYTES, checksum, HEADER.size, hashlib.sha256(pcm).digest()[:24])
    if AUDIO_ADDRESS + len(hdr) + len(framed) > ART_ADDRESS:
        raise ValueError("startup audio overlaps Astral artwork")
    return kernel + bytes(AUDIO_OFFSET - len(kernel)) + hdr + framed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    ap.add_argument("wav", type=Path)
    ap.add_argument("--autoplay", action="store_true",
                    help="Explicit experimental hardware-gated boot playback; default off")
    args = ap.parse_args()
    data = pack(args.kernel.read_bytes(), args.wav.read_bytes(), autoplay=args.autoplay)
    args.kernel.write_bytes(data)
    print(f"Astral approved audio staged at 0x{AUDIO_ADDRESS:x}; "
          f"{FRAMES} frames, {BYTES} data bytes; autoplay={args.autoplay}")


if __name__ == "__main__":
    main()
