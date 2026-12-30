# FlowOS native media increment: bounded JPEG
Apply after verified BMP/QOI and PNG increments. Original pure Flow AArch64
baseline JPEG decoder. No host conversion, C library, Rust, network, or
image model used in target runtime.

## Verified supported profile
* SOF0 sequential 8-bit, one interleaved Huffman scan, grayscale or JFIF /
  Adobe-transform-1 YCbCr components in order 1,2,3.
* Grayscale 1x1, YCbCr 4:4:4 (1x1), 4:2:2 (2x1), 4:2:0 (2x2), and
  4:4:0 (1x2), chroma sampling 1x1; MCU-local nearest-neighbor upsampling.
* Checked SOI, APP/COM/DQT/DHT/SOF0/SOS/EOI markers, exact segment lengths,
  quantizer tables 8-bit nonzero, canonical Huffman tables (no all-ones
  code, no oversubscribed code, valid symbols), entropy byte stuffing, DC
  differential and AC RLE/sign extension, valid padding and exact EOI.
* Natural coefficient order and separable integer IDCT (cosine basis scaled
  16384, signed 64-bit intermediates bounded by accepted coefficient range),
  level shift/clipping and integer YCbCr to RGB conversion, opaque pixel
  output. MCU edge clipping occurs before output write.
* Input is existing read-only FAT32 short-name JPG/JPE, max 65536 bytes,
  positive dimensions <=256 each, max output 262144 bytes, 256 segment
  bound. No metadata becomes visible before full success.
* Not supported: progressive, arithmetic, extended/12-bit, multiscan,
  nonzero DRI/restart markers, CMYK/YCCK, RGB JPEG, unusual component order
  or sampling, 16-bit quantizers, ICC/gamma correction, EXIF orientation,
  thumbnails, concatenated JPEG streams, arbitrary trailing data. Strict
  unsupported files fail closed. JPEG is lossy; nearest chroma interpolation
  can differ from other decoders especially at sharp saturated edges.

References: JPEG-1 standards overview https://jpeg.org/jpeg/ ; ITU-T T.871
JFIF https://www.itu.int/ITU-T/recommendations/rec.aspx?lang=en&rec=11319 .
The integer IDCT matrix is generated from the cosine definition; test fixtures
use independently encoded and decoded Pillow/libjpeg files and hand-built
synthetic streams. Host tooling is not runtime decoding.

## Integration
Copy new kernel/media_jpeg_pi4.flow, apply patches/media-jpeg-increment.patch
after the earlier PNG patch; add JPEG module after PNG, before render/storage
in native build concatenation. JPEG shares the existing exclusive PNG
scratch arena: first 13000 bytes of 344064 reserved scratch; **no additional
memory allocation or memory region**. In isolated C13 appbase=117440512,
scratch appbase+397312. Trusted kernel caller already validates >=128 MiB.
Quant, Huffman, component, entropy, IDCT and MCU buffers are disjoint from
compressed input and decoded pixel output; no dynamic allocation. Keep image
decode synchronous and exclusive because PNG scratch is reused. No writes to
files, no external package/download. The newer active desktop and Marketplace
should be merged semantically (new JPG/JPE extension, fmt=4, image UI text).

## Verification
Real self-hosted Flow ARM64 compiler and QEMU raspi4b:
- 67/67 JPEG native test fixture executions compare every decoded pixel against
  independent Pillow/libjpeg references for grayscale, color and all four
  sampling modes, standard/optimized Huffman, differing compression
  qualities, hand-built single-symbol/entropy inputs, 256x256 max images,
  odd dimensions, chroma gradients. Color tolerances 0–3 channels for
  grayscale/444 and simple constant-chroma cases, 4–6 for nearest vs
  libjpeg fancy chroma upsampling. Those are fixture tolerances, not a
  universal error guarantee. Includes explicit malformed segment/quant/Huffman,
  no match/padding, DC overflow/AC run, incorrect marker, truncated, unsupported
  coding mode, image/file/output bounds and guard checks.
- 75/75 earlier PNG decoder checks and 58/58 BMP/QOI decoder/render checks
  pass via the updated dispatch. 28 native FAT32 checks include real decoder
  JPG/JPE and pixel/render, truncation and stale metadata clearing. 26 full
  isolated C13 QEMU navigation and safe-halt checks.
- Synthetic local inputs only. Real Pi4 USB, HDMI, timing, JPEG compatibility
  outside the declared profile and production certification remain unverified.

Image decoding is not audio/video demultiplexing or playback. JPEG/MJPEG video
would need a bounded container/frame parser and timing/resource management;
other video/audio codecs need independent implementations or supported,
verified device APIs.
