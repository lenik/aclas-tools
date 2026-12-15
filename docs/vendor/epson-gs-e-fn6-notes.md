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

**LPBCCFN does not implement this.** Sending the query prints the on-paper
English error ``This command is not supported`` (live probe Dec 2026) and
yields no usable reply. `aclas-tools` therefore never emits ``GS ( E`` on
this model; width comes from ``--width`` / media cache / default 60 mm.

`aclib.escpos.parse_paper_width_reply` remains for Epson-class devices that
do reply (`1F` + decimal mm, or tenths such as `600` → 60 mm).
