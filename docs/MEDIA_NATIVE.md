# FlowOS-Pi bounded native media foundation (C13 incremental)
Pure Flow AArch64 decoders and read-only image preview: Windows BITMAPINFOHEADER
(40 bytes), BI_RGB 24-bit BGR and 32-bit BGRX, padded rows, negative height
(top-down), exact file size and data span. 32-bit unused byte intentionally
opaque; no bitfields/palette/RLE. QOI v1 RGB/RGBA covers RGB, RGBA, index, diff,
luma, run, byte wrap, exact end marker and exact payload consumption. See
https://qoiformat.org/qoi-specification.pdf (format specification version 1.0).
Alpha is composited over a fixed preview background with integer rounding;
raw channel values used without color management. This includes QOI linear
colorspace header acceptance, but no color-space conversion.

## Safety contract
Existing USB BOT/FAT32 reader only, explicit file selection, **read-only**.
FAT short BMP/QOI extensions only; hidden/system/directory/volume records
refused, no automatic reads. Exact file length 1..65536, exact FAT successful
status/copy before decode, positive bounded dimensions 1..256, output at most
262144 bytes. Metadata is zero until validated complete; malformed QOI may
write a partial scratch result but never expose it. Declared spans and run
length checked before reads/writes; no dynamic allocation or network fetch.
Caller validates disjoint, aligned buffers within reported >=128MiB ARM RAM.
No raw pointer exposed to user. Files metadata fs+128..151, result fs+152.
C13 appbase=117440512; separate read arena appbase+65536..131071, decoded
bitmap appbase+131072..393215, QOI table appbase+393216..393471.
No overlap with active C13 app memory, USB DMA, framebuffer caches, firmware.
Review arena if integrating into newer layout. Source and output read/write
through trusted kernel memory APIs, not a general sandbox.

## Integration
Add media_decode_pi4.flow, media_render_pi4.flow and media_storage_pi4.flow
after fat32_usb_pi4.flow in full native build concatenation. Merge application
routing and UI diff into the selected active design; isolated C13 routes
FlowMedia view 10 (launcher or X) and Files view 6 to the same read-only
selector, FlowMedia built-in Marketplace row opens view 10. Each selected image
shows actual pixels in the right-hand detail panel, with format/size rejection
or storage failures shown explicitly. No image is displayed on partial read or
decode failure. PNG, JPEG, video and audio remain **unsupported**.

## Verification
58 actual ARM64 QEMU decoder/render fixtures including independent Pillow BMP
vector, 32-bit opaque semantics, all QOI opcode families/alpha, max 256x256
bitmap checked pixel-by-pixel, malformed sizes/truncation/capacity/end marker,
guard bytes, framebuffer RGB/BGR and clipping. Additional 16 actual native
FAT32-to-decoder synthetic-sector tests with real FAT32 mount/list/read,
exact BMP/QOI pixels, protected/oversize/unsupported no-I/O, truncated chain
rejection and stale metadata cleared. These are synthetic local data, no user
private file access. Raw complete isolated C13 kernel compilation and
packed image successful. Tests use genuine native Flow compiler, QEMU raspi4b.
No hardware USB BOT in QEMU, no physical Pi/flash/performance proof.

## Media roadmap
The next incremental milestone is bounded PNG parsing, CRC32 chunk integrity,
zlib and full stored/fixed/dynamic Deflate, Adler32 and filters for explicit
supported color/depth profiles. JPEG needs checked Huffman/quantization,
sampling and IDCT; malformed frames must fail closed. Audio needs bounded WAV
PCM first, then codecs and native sound-device timing, buffers and underrun
handling. Container demuxing and real video decoding need timing, frame buffers,
H.264 constraints and a supported hardware acceleration interface (Pi 4 VPU
firmware/API is not a drop-in decoder for a bare native kernel). MPEG-4/H.264,
HEVC, WebM/VP8/VP9, MP3/AAC/Opus and DRM not supported by this milestone.
Prioritize real codec vectors and device validation over UI labels.
