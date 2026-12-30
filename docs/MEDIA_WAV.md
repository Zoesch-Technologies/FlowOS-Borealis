# FlowOS native media increment: RIFF/WAVE integer PCM
Apply after the BMP/QOI, PNG, JPEG increments. Original pure Flow AArch64 PCM
decoder and playback-independent media metadata. Output is actual decoded
signed 16-bit little-endian PCM, interleaved in source channel order.
**No playback or audio-device invocation is implemented by this increment.**

## Supported format
- Standard little-endian RIFF WAVE, WAVE_FORMAT_PCM (format tag 1), mono/stereo,
  8, 16, 24, 32 bits per sample, sample rate 8000..48000 Hz.
- fmt chunk exactly 16 bytes or 18 with zero extension, one data chunk after
  format. Unknown chunks safely skipped. Odd-sized chunks require a present
  zero pad byte; RIFF file length exact; 256 chunk count bound.
- Validated byte rate, block alignment, exact complete frame count, input
  cap 65536, output cap 262144 bytes. A max-size 8-bit mono WAV produces
  65492 samples/130984 PCM16 bytes. No dynamic allocation.
- 8-bit unsigned samples center at 128 then scale by 256; 16-bit signed
  samples preserved, signed 24/32-bit use the high 16 bits (discard low
  precision, no dithering/rounding). No resampling, channel mixing or
  gain change. Peak absolute PCM16 level, duration milliseconds rounded
  down, decoded byte count, frame count, source sample rate/channel/depth.
- Unsupported: RF64, RIFX, WAVE_FORMAT_EXTENSIBLE, float, ADPCM/other
  compressed formats, unusual channel counts/sample rates, duplicate/missing
  chunks, incomplete frames/malformed padding. No streaming >64 KiB.
- This is an audio data foundation, **not** an audio player. PCM metadata
  is shown in FlowMedia/Files when a WAV is explicitly selected; no playback
  controls or claims. Hardware output, buffering, stop/underrun and real Pi
  physical validation are future gates.

## Integration
Copy kernel/media_wav_pi4.flow, apply patches/media-wav-increment.patch after
JPEG. Include WAV module after JPEG, before render/storage; dispatch fmt=5
on FAT short WAV. Existing input and decoded media output arenas reused
exclusively; WAV does not use pixel/QOI/PNG/JPEG scratch. No new arena.
Files metadata header fs+128..199 (entries begin fs+256): for WAV
fs+128=sample rate, +136 channels, +144 format=5, +152 media result status
(reserved for caller), +160 source bits, +168 frames, +176 duration ms,
+184 output PCM16 bytes, +192 peak absolute value. On reset all metadata
clear and status=0. All RIFF/chunk/frame validation finishes before writing
decoded PCM; result metadata committed only on success. Image UI continues
existing image path; WAV displays numeric metadata, and image renderer
rejects format 5. No sensitive reads or writes; explicit read-only FAT32
selection.

## Verification
Actual native Flow ARM64 compiler/QEMU raspi4b. 45/45 direct PCM decoder
assertions: independent Python wave-produced stereo16, exact PCM8/16/24/32
sample values, sign/precision conversion, pad/unknown chunks, metadata,
duration, peak, full 65536-byte file exact every sample, unsupported formats,
oversized/malformed/truncated and incomplete frame cases, metadata and
outer buffer canaries. 45/45 native synthetic FAT32-to-media assertions:
real WAV read/decoded samples/format/rate/channels/depth/frames/bytes/peak,
WAV not mistaken for bitmap, truncated WAV metadata clear, BMP after WAV
clears audio fields, all prior image FAT checks. Prior native JPEG 67, PNG 75,
BMP/QOI 58 assertions and full isolated C13 integration navigation/safe-halt
26 assertions are rechecked. No physical device/USB/audio playback validation.

No external source, file, package, deployment, commits, or production
certification. Native target decoder is Flow; Python wave and struct are
only test-fixture tools. Existing kernel memory map must remain compatible
when merging into active newer desktop.
