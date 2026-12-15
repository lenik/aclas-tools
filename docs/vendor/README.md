# Vendor programming references

Local copies / bookmarks used while implementing `aclas-tools` ESC/POS support
for Aclas LPBCCFN / LPB3X-class linerless label printers.

**Command policy:** only Aclas-family ESC/POS (PP7X/PP7MX manual + live LPBCCFN).
See `lpbccfn-escpos-allowlist.md`. Do not paste Epson TM-only sequences into the
print path.

## Official / family manuals

| Reference | Notes |
|-----------|--------|
| `Aclas_PP7MX_Command_Manual.pdf` | PP7MX command list (allowlist source) |
| Aclas PP7X / PP8X Command Manual | Same ESC/POS family (barcode `GS k`, cut `GS V`, `GS v 0`, …) |
| `lpbccfn-escpos-allowlist.md` | What we may / must not send on LPBCCFN |
| Aclas LPB3X product page | Enhanced ESC/POS, 203 dpi, GB18030/Big5, QRCode, 40–80 mm stock |

Epson TM *GS ( E* fn6 paper-width and live *GS ( k* QR are **forbidden** on
LPBCCFN (unsupported on paper). QR is host-rasterized to `GS v 0`.

Place downloaded PDFs in this directory when available (they are excluded from
source archives via `.tarignore`).

## Network (Ethernet / Wi-Fi)

From Aclas PP7MX driver install notes (`aclas-pp7mx-printer-driver-install.pdf`):

- Connection type: **TCP**
- **Default port: 9100** (raw ESC/POS / JetDirect-compatible)

`aclas --host <ip>` and `aclas discover` use this port.

## Useful URLs

- https://www.aclas.tw/products/lpb3x-linerless-label-printer/ — LPB3X specs
- https://aclas.com.tw/products/lpb3x — LPB3X (TW)
- https://www.aclas.com/dayinji/biaoqiayingji/LPB3X.html — LPB3X (CN)
- https://daisy.bg/filemanager/files/downloads/PP7/94Printer%20Command%20Manual%20PP7.pdf — PP7MX command manual
- Historical mirrors (may 404): `Aclas_PP7_Command_Manual.pdf`, `Aclas_PP8_Command_Manual.pdf`

## USB identity (observed)

```
idVendor=0483 idProduct=5840
Manufacturer: Aclas
Product: Aclas-Printer
SerialNumber: Aclas-LPBCCFNPRN
```

## Related in-tree consumers

`nm-connection-screen` (`src/label_print.c`) prints Wi-Fi QR stickers on the
same hardware via CUPS raw + the same ESC/POS sequence.
