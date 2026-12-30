# FlowOS native media increment: bounded PNG
This increment applies **after** the independent BMP/QOI milestone.
Native pure Flow AArch64 code includes a PNG container reader, zlib wrapper,
Deflate decoder and reconstruction of scanline pixels. No C library, host
decoder, host conversion, network call or remote image content in runtime.

## Supported profile
- PNG signature, IHDR, consecutive IDAT sequence, IEND, exact file consumption.
- 8-bit noninterlaced grayscale (0), RGB (2), grayscale-alpha (4), RGBA (6).
- CRC32 on all chunks, including skipped ancillary chunks; zlib CMF/FLG,
  window size, no preset dictionary, exact Adler32 and decoded length.
- Stored, fixed and dynamic Huffman Deflate blocks, canonical Huffman
  tables with rejected invalid/oversubscribed trees, symbol and repeat
  bounds, output length, legal history distance, and overlapping matches.
- All five PNG scanline filters, including Paeth, byte arithmetic modulo 256.
- Canonical straight-alpha pixels shared with BMP/QOI and actual framebuffer
  RGB/BGR conversion and compositing.
- 64 KiB max input and 256×256 max decoded image, 262144 output bytes,
  explicit bounded 1024 PNG chunks and 1024 Deflate blocks.
- Unsupported: indexed palettes, PLTE even for optional truecolor palette,
  tRNS, 1/2/4/16-bit depth, Adam7 interlace, APNG, unknown critical chunks,
  color management (sample values rendered directly), malformed data.
  Ignorable ancillary chunks are integrity-checked then skipped. No JPEG,
  audio, video, animation or general image editor claimed.

References: W3C PNG 3 https://www.w3.org/TR/png/ ; ZLIB RFC1950
https://www.rfc-editor.org/rfc/rfc1950 ; Deflate RFC1951
https://www.rfc-editor.org/rfc/rfc1951 . All decoder implementation is original
Flow code; standard library zlib and Pillow are used only to generate synthetic
test fixtures independently, not runtime decoding.

## Integration and memory contract
Apply patches/media-png-increment.patch after the BMP/QOI integration; copy
new kernel/media_png_pi4.flow; build concatenation includes it after
media_decode_pi4.flow, before media_render_pi4.flow and media_storage_pi4.flow.
The trusted existing kernel media buffer arena still ends appbase+393471.
PNG scratch is aligned at appbase+397312 and reserves 344064 bytes through
appbase+741375; appbase=117440512 in C13, end exclusive 118181888, well below
the 128 MiB validated ARM-memory cap. Within arena, compressed IDAT 65536 bytes,
inflated scanline storage 262400 bytes, bounded Huffman/bit state below
332192, trailing reserved padding. No external pointers, writes to storage,
or allocations. Recheck against active desktop/audio/storage integration.
A PNG file becomes visible only after exact read, successful integrity
checks, decompression, all filters, pixel conversion and successful metadata
commit. Failure never displays partial/stale pixels.

## Tests
The genuine self-hosted Flow ARM64 compiler emitted native test kernels, run
under QEMU raspi4b. 75/75 PNG exact-output assertions passed: stored/fixed/dynamic,
all filters, four color profiles, 16 deterministic synthetic differential
cases (varying compression settings), multiblock, IDAT split, Pillow-generated
PNG, all pixels at 256×256 max size, malformed CRC/Adler, truncated blocks,
invalid header/tree/distance/filter, decompression bomb, explicit chunk and
block limits, output and scratch guard checks. 58/58 original BMP/QOI
decoder/render tests still pass. 21/21 native FAT32-to-media tests pass
including actual PNG file load, decoded pixel, both framebuffer channel orders
and alpha blend; synthetic FAT media only. Integrated full C13 raw kernel
compiled, firmware/art packed, 26/26 QEMU application navigation/safe-halt
smoke assertions passed, including FlowMedia no-device view 10 and exit.
No physical Raspberry Pi4 USB/HDMI performance or certification. No release or
production deployment made. Actual root should merge separately into newer
candidate and run full regression suite there.

Tests use FLOW_DIR, QEMU_PI4 and sibling media-native baseline; native compiler
under build/bin/flowc_pi4 can be rebuilt by the existing C13 build script.
