# LPBCCFN / LPB3X — ESC/POS command policy

Authority for what we may send on this hardware:

1. **Aclas PP7X / PP7MX Printer Command Manual** (family ESC/POS), local copy
   `Aclas_PP7MX_Command_Manual.pdf`
2. **Live LPBCCFN** behaviour (firmware may be a subset of PP7MX)

We do **not** copy Epson TM-only recipes into the print path just because they
are “ESC/POS compatible”.

## Allowed on the wire (production jobs)

| Command | Hex | Role | Manual |
|---------|-----|------|--------|
| ESC @ | `1B 40` | Initialize | PP7 |
| ESC J n | `1B 4A n` | Print/feed n motion units | PP7 |
| ESC d n | `1B 64 n` | Feed n lines | PP7 |
| ESC a n | `1B 61 n` | Align (glyph stickers) | PP7 |
| GS ! n | `1D 21 n` | Character size | PP7 |
| GS P x y | `1D 50 x y` | Basic calculated pitch | PP7 |
| GS V m [n] | `1D 56 …` | Cut (incl. m=65 feed+cut) | PP7 |
| GS v 0 … | `1D 76 30 …` | Raster bitmap | PP7 |
| GS h / w / H / k | `1D 68/77/48/6B` | 1D barcode (helpers only) | PP7 |
| LF / GB18030 text | — | Glyph lines | PP7 / LPB3X |

Document/image printing uses only **ESC @**, optional **ESC J** (margins),
**GS v 0**, **LF**, **GS V 65**.

## Forbidden on LPBCCFN (do not send)

| Sequence | Why |
|----------|-----|
| Epson **GS ( E** fn6 `a=3` (`1D 28 45 02 00 06 03`) | Epson TM “transmit paper width”. **Not** the PP7MX `GS ( E` black-mark functions. Live: prints `This command is not supported`. |
| **GS ( k** (`1D 28 6B …`) | QR setup in some PP7MX revisions; **LPBCCFN rejects** each fn with an on-paper unsupported error. Host-rasterize QR → `GS v 0` instead. |

Helpers `query_paper_width` / `qr_model` / … remain in code for experiments and
parsers only; `assert_job_commands` blocks them before usblp/net/CUPS send.

## Width / media

`--width`, media cache, or default 60 mm. No live paper-width probe.
