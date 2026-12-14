# Vendor programming references

Local copies / bookmarks used while implementing `aclas-tools` ESC/POS support
for Aclas LPBCCFN / LPB3X-class linerless label printers.

## Official / family manuals

| Reference | Notes |
|-----------|--------|
| Aclas PP7X Printer Command Manual | ESC/POS command set (Pinnacle / Aclas receipt family); barcode `GS k`, cut `GS V`, Chinese `FS`, … |
| Aclas PP8X Printer Command Manual | Same family as PP7X |
| Epson ESC/POS *GS ( k* | QR Code: model / module size / ECC / store / print |
| Epson ESC/POS *GS ( E* fn6 `a=3` | Transmit paper width (used live on LPBCCFN) |
| Aclas LPB3X product page | Enhanced ESC/POS, 203 dpi, GB18030/Big5, QRCode, 40–80 mm stock |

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
- https://download4.epson.biz/sec_pubs/pos/reference_en/escpos/gs_lparen_ce_fn06.html — GS ( E fn6
- https://download4.epson.biz/sec_pubs/pos/reference_en/escpos/gs_lparen_ck.html — GS ( k QR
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
