# FlowOS Borealis Browser Physical Memory Map

Browser physical arena: **0x0A000000 .. 0x0B000000** (`167772160` .. `184549376`, 16 MiB, Normal WB RAM).

## Disjointness Audit (checked against borealis-release and parallel branches)
- `0x00080000 .. 0x00F00000`: Kernel, BSS, Wi-Fi work, Borealis UI assets
- `0x02000000 .. 0x03000000`: VL805 xHCI USB DMA arena
- `0x03800000 .. 0x03B00000`: Block/exFAT/FAT32/FileOps + `borealis-app-save` (`docio` inside `fops`)
- `0x04000000 .. 0x047C0000`: `borealis-fonts` (7.75 MiB)
- `0x04800000 .. 0x05000000`: `borealis-flowword` (8 MiB)
- `0x05000000 .. 0x06800000`: Desktop wallpaper & viewcache buffers
- `0x07000000 .. 0x07C00000`: `appbase`, Wi-Fi/Notes/Portal, Borealis WM
- `0x08000000 .. 0x09FFFFFF`: Free headroom (reserved for future BorealisJS heap & expansion)
- `0x0A000000 .. 0x0AFFFFFF`: **FlowBrowser 16 MiB Arena** (well below 960 MiB MMU cap and framebuffer)

## Internal Browser Arena Layout (base = 0x0A000000 = 167772160)
- `+0x000000` ( 64 KiB): Browser global state, 6 tabs, bookmarks (64), history (64), cookies (64)
- `+0x010000` (128 KiB): Bundled Mozilla Root CA Store (146 roots x 640 B = 93,440 B)
- `+0x030000` (192 KiB): TLS 1.3 session state, X.509 parsed certs, crypto scratchpads, NTP, RNG
- `+0x060000` (512 KiB): HTTP/1.1 TX/RX, chunked/gzip decompression buffer (512 KiB max body)
- `+0x0E0000` (512 KiB): Inflate/DEFLATE & PNG/JPEG decode scratch
- `+0x160000` (  2 MiB): HTML DOM (2048 nodes), CSS rules (256), text pool (512 KiB), layout boxes (2048)
- `+0x360000` (  4 MiB): Decoded inline `<img>` ARGB pixel cache (up to 16 images x 256 KiB)
- `+0x760000` (  1 MiB): Scripting hook / sandboxed FlowJS state (pluggable for `origin/borealis-js`)
- `+0x860000` (7.5 MiB): Per-tab cached snapshots & future media/video range stream buffer
