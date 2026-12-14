# Epson GS ( E Function 6 — paper width

Source: https://download4.epson.biz/sec_pubs/pos/reference_en/escpos/gs_lparen_ce_fn06.html

Format: `GS ( E pL pH fn a` → `1D 28 45 02 00 06 a`

- `fn = 6` — transmit customized setting values
- `a = 3` — **Paper width**

Reply (Header … NUL):

| Field | Hex |
|-------|-----|
| Header | `37` |
| Identifier | `27` |
| Value number (a as ASCII digits) | `30`–`39` |
| Separator | `1F` |
| Customized value (ASCII digits) | `30`–`39` |
| NUL | `00` |

Aclas LPBCCFN answers this query over usblp; `aclib.escpos.parse_paper_width_reply`
accepts a leading `1F` and decimal millimetres (or tenths such as `600` → 60 mm).
