# FlowWord document format (.fwd)

FlowWord saves documents as `.fwd` files in My Files. All multi-byte integers are little-endian. The file is a sequence of sections with no padding.

## Header (48 bytes)

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 4 | Magic `FWD1` (bytes 70, 87, 68, 49) |
| 4 | 4 | Reserved, written as 0 |
| 8 | 4 | Format version, currently 1. A reader rejects any other version. |
| 12 | 4 | Reserved, written as 0 |
| 16 | 4 | Paper size |
| 20 | 4 | Orientation |
| 24 | 4 | Margins |
| 28 | 4 | Zoom |
| 32 | 4 | Font name count |
| 36 | 4 | Paragraph count |
| 40 | 4 | Style run count |
| 44 | 4 | Table count |

A reader requires at least 52 bytes.

## Font names

Repeated once per font name count:

- 2 bytes: name length in bytes
- name bytes, UTF-8

Font id 0 in a style is the default face (Comfortaa). Other ids index this table.

## Paragraphs

Repeated once per paragraph count, 12 bytes each:

- 4 bytes: start offset in the text
- 4 bytes: end offset in the text
- 4 bytes: paragraph flags

Paragraph flags:

- bits 0..2: alignment (0 left, 1 center, 2 right, 3 justify)
- bits 3..5: paragraph style (0 Normal, 1 Title, 2 Heading 1, 3 Heading 2, 4 Heading 3, 5 Quote)
- bits 6..7: list type (0 none, 1 bullet, 2 numbered)
- bits 8..10: indent level (0..6)
- bits 11..13: line spacing (0 single, 1 1.15, 2 1.5, 3 double)

## Style runs

Repeated once per style run count, 8 bytes each:

- 4 bytes: run length in characters
- 4 bytes: packed style

Packed style:

- bits 0..3: flags (1 bold, 2 italic, 4 underline, 8 strikethrough)
- bits 4..9: size index
- bits 10..15: font id
- bits 16..21: text color index
- bits 22..27: highlight index

## Text

- 4 bytes: text length in bytes
- text bytes. Paragraphs are separated by line feed (10).

## Tables

Repeated once per table count:

- 2 bytes: rows
- 2 bytes: columns
- for each cell, row by row: 2 bytes cell length, then the cell bytes

## Footer

4 bytes `ENDF` (bytes 69, 78, 68, 70).

Plain-text export writes the document text only, as `.txt`.
