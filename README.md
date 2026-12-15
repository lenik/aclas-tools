# aclas-tools

```text
aclas [global options] <command> [options] args...
```

CLI for **Aclas** ESC/POS linerless label printers (LPBCCFN / LPB3X class),
sibling to [xprinter-tools](https://github.com/lenik/xprinter-tools).

- Commands: `status`, `list`, `discover`, `media`, `cutter`, `feed`, `print`, `raw`
- Model via **`--model` / `-m`**, or **USB auto-detect** when omitted
- Transport: **usblp**, **TCP :9100** (LAN/Wi-Fi), or **CUPS** raw

## Examples

```bash
aclas status                 # auto-detect 0483:5840 → lpbccfn
aclas status -q              # exit 0/1: model available?
aclas list                   # TAB-separated USB devices
aclas discover               # scan LAN for TCP :9100 + ESC/POS probe
aclas list --net --probe
aclas --host 192.168.16.50 status
aclas --host 192.168.16.50 print --test --large
aclas --uri socket://192.168.16.50:9100 media width
aclas media width            # cached / default width (LPBCCFN: no live GS ( E)
aclas print --test --large
aclas print --wifi-qr 'WIFI:T:WPA;S:Home;P:secret;;' --ssid Home
aclas print --qr 'https://example.com' --via cups
aclas feed --mm 10
aclas cutter feed --feed 64
```

Env overrides: `ACLAS_HOST`, `ACLAS_PORT` (default 9100), `ACLAS_URI`.

## Images and documents

`aclas print FILE...` rasterizes images (png/jpg/gif/bmp/tiff/webp) and
documents (pdf/md/txt/html/docx) at 203 dpi and sends them as ESC/POS
**GS v 0** pages. Omit `--height` for continuous / infinite-length stock:
one content-sized strip, then auto-cut (`--post cut`, default). Pass
`--height N` for fixed-length segments (paginate + cut after each page).
Width is `--width` (else live, else 60 mm).

```bash
aclas print photo.jpg --image-type portrait
aclas print notes.md --scale fit                 # long notes paginate (--fit-count min)
aclas print notes.md --scale fit --height 100 --font-size 10
aclas print report.pdf --scale fit --fit-count normal -p
aclas print --preview todo.md                      # PDF preview (opens viewer)
aclas print --preview -o /tmp/out todo.md          # write /tmp/out_1.pdf …
```

Key options: `--fit-count min|normal|N` with `--min-fill` (default 0.62),
`--min-font-size` (default 6 pt), `-l`/`-p` orientation (auto by default),
`--sans` (default) / `-T|--serif` / `-M|--monospace` for the document body
face, `--font-sans/--font-serif/--font-mono` (CJK stacks) with `--font-family`
as an extra fallback for all three, plus `--font-size/--line-height`,
`--scale`, `--fit`, `--dither`, `--image-type`, `-m|--margin` (labelutils default 1 mm),
`-n/--copies`, `--post cut|none`. Documents need `weasyprint` and
`python3-pymupdf`; `--text` still uses the printer's built-in glyphs.

## Hardware

| Link | Notes |
|------|--------|
| USB `0483:5840` | Aclas-Printer / LPBCCFN (usblp), 203 dpi, GB18030, QR + cutter |
| Ethernet / Wi-Fi | Raw TCP **port 9100** (JetDirect / Aclas driver default) |

Paper width: `--width`, else media cache, else **60 mm**. Epson **GS ( E**
fn6 is *not* used on LPBCCFN (firmware prints “This command is not supported”).

## Build

```bash
meson setup build && ninja -C build
./build/aclas --help
meson test -C build
```

## License

AGPL-3.0-or-later (with anti-AI supplemental terms in `LICENSE`).
