# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ESC/POS builders for Aclas LPBCCFN / LPB3X-class label printers.

Command references:
  - Epson ESC/POS (GS ( E fn6 paper width, GS V cut, GS v 0 raster, …)
  - Aclas PP7X / PP8X Printer Command Manuals (ESC/POS family)
  - Aclas LPB3X product docs: enhanced ESC/POS, 203 dpi, GB18030, QRCode

QR stickers are host-rasterized (python-qrcode → GS v 0). Native Epson
``GS ( k`` helpers remain for raw/experiments; LPBCCFN firmware treats
those as unsupported and prints an error glyph per command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Optional

if TYPE_CHECKING:
    from PIL import Image

# Physical head resolution for LPB3X / LPBCCFN class.
HEAD_DPI = 203
# Raster coordinates are head dots (unlike Xprinter TSPL's 300-dpi scale).
DPI = HEAD_DPI
DEFAULT_WIDTH_MM = 60
MARGIN_MM = 8
# Rows per GS v 0 command; keeps each raster block inside small receive buffers.
RASTER_BAND_ROWS = 256
# Virtual page length used only while laying out continuous (unfixed-length)
# jobs so WeasyPrint / fit-width see a tall strip; emit path sizes to content.
CONTINUOUS_LAYOUT_HEIGHT_MM = 5000.0


@dataclass
class PaperGeometry:
    width_mm: float = float(DEFAULT_WIDTH_MM)
    # Page segment length for fixed-length linerless cuts; ignored for emit
    # when continuous=True (content determines strip length).
    height_mm: float = float(DEFAULT_WIDTH_MM)
    # Unfixed-length roll: one content-sized strip, cut only after the job
    # (no mid-pagination into square segments).
    continuous: bool = False


# cut: GS V after every page; keep: same as cut (linerless pages must be
# separated); none: no cut, pages run on continuously.
PostAction = Literal["cut", "none", "keep"]
POST_ACTIONS: tuple[str, ...] = ("cut", "none", "keep")


def mm_to_dots(mm: float, *, dpi: int = HEAD_DPI) -> int:
    return int((mm * dpi * 10 + 127) // 254)


def dots_to_mm(dots: float, *, dpi: int = HEAD_DPI) -> float:
    return float(dots) * 25.4 / float(dpi)


def _trim_mode1_whitespace(img: "Image.Image", *, pad: int = 2) -> "Image.Image":
    """Crop white borders from a mode ``1`` bitmap (fallback if labelutils missing)."""
    from PIL import Image

    if img.mode != "1":
        img = img.convert("1")
    # Mode 1: 0=black ink, 255=white. getbbox on inverted finds ink.
    ink = Image.eval(img, lambda p: 0 if p else 255)
    bbox = ink.getbbox()
    if not bbox:
        return img
    l, t, r, b = bbox
    l = max(0, l - pad)
    t = max(0, t - pad)
    r = min(img.size[0], r + pad)
    b = min(img.size[1], b + pad)
    return img.crop((l, t, r, b))


def encode_text(utf8: str, *, encoding: str = "gb18030") -> bytes:
    """Encode text for the printer (GB18030 preferred; ASCII fallback)."""
    if not utf8:
        return b""
    try:
        return utf8.encode(encoding, errors="strict")
    except (UnicodeEncodeError, LookupError):
        return utf8.encode("ascii", errors="replace")


def init() -> bytes:
    return b"\x1b\x40"  # ESC @


def set_motion_units(x_dpi: int = HEAD_DPI, y_dpi: int = HEAD_DPI) -> bytes:
    """GS P x y — basic calculated pitch (dots per inch)."""
    return bytes([0x1D, 0x50, x_dpi & 0xFF, y_dpi & 0xFF])


def align(mode: int = 1) -> bytes:
    """ESC a n — 0 left, 1 center, 2 right."""
    return bytes([0x1B, 0x61, mode & 0xFF])


def feed_dots(n: int) -> bytes:
    """ESC J n — print and feed n motion units."""
    n = max(0, min(255, int(n)))
    return bytes([0x1B, 0x4A, n])


def feed_dots_long(n: int) -> bytes:
    """ESC J repeated in ≤255-unit steps for feeds longer than one command."""
    n = max(0, int(n))
    out = bytearray()
    while n > 0:
        step = min(255, n)
        out += feed_dots(step)
        n -= step
    return bytes(out)


def feed_lines(n: int) -> bytes:
    """ESC d n — print and feed n lines."""
    n = max(0, min(255, int(n)))
    return bytes([0x1B, 0x64, n])


def char_size(mag: int = 0) -> bytes:
    """GS ! n — character size (high nibble height, low nibble width)."""
    return bytes([0x1D, 0x21, mag & 0xFF])


def cut(*, mode: str = "feed", feed: int = 0) -> bytes:
    """GS V — paper cut.

    mode:
      full   — GS V 0
      partial — GS V 1
      feed   — GS V 65 n (feed n then full cut)  [default for linerless]
      feed_partial — GS V 66 n
    """
    feed = max(0, min(255, int(feed)))
    m = mode.lower()
    if m in ("full", "0"):
        return bytes([0x1D, 0x56, 0x00])
    if m in ("partial", "1"):
        return bytes([0x1D, 0x56, 0x01])
    if m in ("feed_partial", "66"):
        return bytes([0x1D, 0x56, 0x42, feed])
    # feed + full cut (GS V 65 n)
    return bytes([0x1D, 0x56, 0x41, feed])


def query_paper_width() -> bytes:
    """GS ( E fn=6 a=3 — transmit paper width (Epson-compatible).

    Send after ESC @. Reply is typically ``\\x1f`` + decimal digits (mm),
    or digits in tenths of mm (e.g. 600 → 60 mm).
    """
    return bytes([0x1D, 0x28, 0x45, 0x02, 0x00, 0x06, 0x03])


def parse_paper_width_reply(raw: bytes, *, fallback_mm: int = DEFAULT_WIDTH_MM) -> int:
    """Decode GS ( E paper-width reply into millimetres."""
    if not raw:
        return fallback_mm
    start = raw.find(b"\x1f")
    if start >= 0:
        start += 1
    else:
        start = 0
        while start < len(raw) and not (0x30 <= raw[start] <= 0x39):
            start += 1
    digits = []
    for i in range(start, len(raw)):
        if 0x30 <= raw[i] <= 0x39:
            digits.append(chr(raw[i]))
        elif digits:
            break
    if not digits:
        return fallback_mm
    mm = int("".join(digits))
    if 200 <= mm <= 1200:
        mm = (mm + 5) // 10
    if mm < 40 or mm > 90:
        return fallback_mm
    return mm


def qr_model(model: int = 2) -> bytes:
    """GS ( k — QR Code: Select the model (fn 65). model 2 → n=50 (0x32)."""
    n = 0x31 + (1 if model == 1 else 2)  # 49=model1, 50=model2
    if model == 2:
        n = 0x32
    elif model == 1:
        n = 0x31
    return bytes([0x1D, 0x28, 0x6B, 0x04, 0x00, 0x31, 0x41, n, 0x00])


def qr_module_size(size: int = 3) -> bytes:
    """GS ( k — QR Code: Set the size of module (fn 67). 1..16."""
    size = max(1, min(16, int(size)))
    return bytes([0x1D, 0x28, 0x6B, 0x03, 0x00, 0x31, 0x43, size])


def qr_ecc(level: str = "M") -> bytes:
    """GS ( k — QR Code: Select the error correction level (fn 69).

    L=48, M=49, Q=50, H=51 (ASCII '0'+n).
    """
    table = {"L": 0x30, "M": 0x31, "Q": 0x32, "H": 0x33}
    n = table.get(level.upper(), 0x31)
    return bytes([0x1D, 0x28, 0x6B, 0x03, 0x00, 0x31, 0x45, n])


def qr_store(payload: bytes | str) -> bytes:
    """GS ( k — QR Code: Store the data in the symbol storage area (fn 80)."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    body = bytes([0x31, 0x50, 0x30]) + payload
    plen = len(body)
    return bytes([0x1D, 0x28, 0x6B, plen & 0xFF, (plen >> 8) & 0xFF]) + body


def qr_print() -> bytes:
    """GS ( k — QR Code: Print the symbol data in the symbol storage area (fn 81)."""
    return bytes([0x1D, 0x28, 0x6B, 0x03, 0x00, 0x31, 0x51, 0x30])


def barcode(
    data: bytes | str,
    *,
    system: int = 73,
    height: int = 80,
    width: int = 2,
    hri: int = 2,
) -> bytes:
    """1D barcode: GS h / GS w / GS H / GS k m n d…

    Default system 73 = CODE128 (function B form).
    """
    if isinstance(data, str):
        data = data.encode("ascii", errors="replace")
    out = bytearray()
    out += bytes([0x1D, 0x68, height & 0xFF])  # GS h
    out += bytes([0x1D, 0x77, width & 0xFF])  # GS w
    out += bytes([0x1D, 0x48, hri & 0xFF])  # GS H
    if 65 <= system <= 73:
        out += bytes([0x1D, 0x6B, system & 0xFF, len(data) & 0xFF]) + data
    else:
        out += bytes([0x1D, 0x6B, system & 0xFF]) + data + b"\x00"
    return bytes(out)


def estimate_qr_modules(payload: str | bytes) -> int:
    """Rough QR module count without libqrencode (version estimate).

    Kept for callers that size layouts before rendering; prefer
    :func:`qr_matrix_size` when python-qrcode is available.
    """
    if isinstance(payload, str):
        n = len(payload.encode("utf-8"))
    else:
        n = len(payload)
    # ECC-M capacity approx for versions 1..10 (byte mode)
    caps = [14, 26, 42, 62, 84, 106, 122, 152, 180, 213]
    for ver, cap in enumerate(caps, start=1):
        if n <= cap:
            return 17 + 4 * ver  # modules = 17+4*version for model 2
    return 57  # version 10


def _qr_payload_str(payload: str | bytes) -> str:
    if isinstance(payload, str):
        return payload
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        return payload.decode("latin-1")


def qr_matrix_size(payload: str | bytes, *, border: int = 2) -> int:
    """Module count including quiet-zone border (requires python-qrcode)."""
    import qrcode

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=border,
    )
    qr.add_data(_qr_payload_str(payload))
    qr.make(fit=True)
    return int(qr.modules_count) + 2 * border


def render_qr_bitmap(
    payload: str | bytes,
    *,
    module_size: int = 3,
    border: int = 2,
) -> "Image.Image":
    """Host-side QR → mode ``1`` bitmap (black=0), scaled by *module_size*."""
    import qrcode
    from PIL import Image

    module_size = max(1, min(16, int(module_size)))
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=border,
    )
    qr.add_data(_qr_payload_str(payload))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("1")
    if module_size != 1:
        w, h = img.size
        img = img.resize((w * module_size, h * module_size), Image.NEAREST)
    return img


def center_bitmap(img: "Image.Image", paper_dots: int) -> "Image.Image":
    """Pad *img* to *paper_dots* wide (white) so GS v 0 appears centered."""
    from PIL import Image

    if img.mode != "1":
        img = img.convert("1")
    w, h = img.size
    paper_dots = max(paper_dots, w)
    canvas = Image.new("1", (paper_dots, h), 255)
    canvas.paste(img, ((paper_dots - w) // 2, 0))
    return canvas


def raster_bitmap_banded(
    img: "Image.Image",
    *,
    band_rows: int = RASTER_BAND_ROWS,
) -> bytes:
    """Emit GS v 0 bands covering the full width of *img*."""
    if img.mode != "1":
        img = img.convert("1")
    w, h = img.size
    band = max(1, int(band_rows))
    out = bytearray()
    for top in range(0, h, band):
        bottom = min(h, top + band)
        out += raster_gs_v0(img.crop((0, top, w, bottom)))
    return bytes(out)


def build_centered_text_line(text: str) -> bytes:
    return encode_text(text) + b"\n"


def build_qr_label(
    payload: str | bytes,
    *,
    title: Optional[str] = None,
    lines: Optional[list[str]] = None,
    paper_width_mm: int = DEFAULT_WIDTH_MM,
    large: bool = True,
    margin_mm: int = MARGIN_MM,
    cut_after: bool = True,
) -> bytes:
    """Build a centered QR sticker (init → title → GS v 0 QR → footer → cut).

    QR is rasterized on the host. LPBCCFN / LPB3X advertise QRCode support but
    reject Epson ``GS ( k`` with an on-paper “unsupported command” error for
    each function call — so native QR is not used here.
    """
    paper_width_mm = max(40, min(90, int(paper_width_mm or DEFAULT_WIDTH_MM)))
    margin_dots = mm_to_dots(margin_mm)
    paper_dots = mm_to_dots(paper_width_mm)
    max_qr_dots = paper_dots - 2 * margin_dots
    if max_qr_dots < 120:
        max_qr_dots = paper_dots * 3 // 4

    gap_dots = max(16, min(255, mm_to_dots(4)))
    border = 2
    try:
        modules = qr_matrix_size(payload, border=border)
    except ImportError:
        modules = estimate_qr_modules(payload) + 2 * border

    if large:
        module_size = max_qr_dots // max(1, modules)
        module_size = max(2, min(8, module_size))
        while module_size > 2 and module_size * modules > max_qr_dots:
            module_size -= 1
        text_mag = 0x22 if paper_width_mm >= 70 else 0x11
    else:
        module_size = 3
        while module_size > 2 and module_size * modules > max_qr_dots:
            module_size -= 1
        text_mag = 0x00

    qr_img = render_qr_bitmap(payload, module_size=module_size, border=border)
    qr_img = center_bitmap(qr_img, paper_dots)

    out = bytearray()
    out += init()
    out += set_motion_units()
    out += align(1)
    out += feed_dots(margin_dots)
    out += char_size(text_mag)
    if title:
        out += build_centered_text_line(title)
    out += feed_dots(gap_dots)
    # GS v 0 ignores ESC a; left padding in the bitmap centers the symbol.
    out += align(0)
    out += raster_bitmap_banded(qr_img)
    out += feed_dots(gap_dots)
    out += char_size(text_mag)
    out += align(1)
    for line in lines or []:
        if line:
            out += build_centered_text_line(line)
    if cut_after:
        bottom = min(255, margin_dots)
        out += cut(mode="feed", feed=bottom)
    return bytes(out)


def build_wifi_qr_label(
    ssid: str,
    payload: str,
    *,
    password: Optional[str] = None,
    paper_width_mm: int = DEFAULT_WIDTH_MM,
    large: bool = True,
) -> bytes:
    """Wi-Fi QR sticker layout used by nm-connection-screen."""
    lines: list[str] = []
    if ssid:
        lines.append(f"SSID: {ssid}")
    pwd = password if password is not None else wifi_payload_password(payload)
    if pwd:
        lines.append(f"Password: {pwd}")
    return build_qr_label(
        payload,
        title=ssid or "Wi-Fi",
        lines=lines,
        paper_width_mm=paper_width_mm,
        large=large,
    )


def wifi_payload_password(payload: str) -> Optional[str]:
    """Extract P: field from WIFI:… payload (handles backslash escapes)."""
    if not payload:
        return None
    idx = payload.find(";P:")
    if idx < 0:
        return None
    p = payload[idx + 3 :]
    out: list[str] = []
    i = 0
    while i < len(p):
        ch = p[i]
        if ch == "\\" and i + 1 < len(p):
            out.append(p[i + 1])
            i += 2
            continue
        if ch == ";":
            break
        out.append(ch)
        i += 1
    s = "".join(out)
    return s or None


def build_test_label(*, paper_width_mm: int = DEFAULT_WIDTH_MM, large: bool = True) -> bytes:
    payload = "https://github.com/lenik/aclas-tools"
    return build_qr_label(
        payload,
        title="Aclas test",
        lines=[f"width={paper_width_mm}mm", "aclas-tools"],
        paper_width_mm=paper_width_mm,
        large=large,
    )


def build_text_label(
    lines: list[str],
    *,
    paper_width_mm: int = DEFAULT_WIDTH_MM,
    large: bool = False,
    cut_after: bool = True,
) -> bytes:
    paper_width_mm = max(40, min(90, int(paper_width_mm or DEFAULT_WIDTH_MM)))
    margin_dots = mm_to_dots(MARGIN_MM)
    text_mag = 0x11 if large else 0x00
    out = bytearray()
    out += init()
    out += set_motion_units()
    out += align(1)
    out += feed_dots(margin_dots)
    out += char_size(text_mag)
    for line in lines:
        out += build_centered_text_line(line)
    if cut_after:
        out += cut(mode="feed", feed=min(255, margin_dots))
    return bytes(out)


# ---------------------------------------------------------------------------
# Raster images (GS v 0)
# ---------------------------------------------------------------------------


def pack_1bit_rows_escpos(img: "Image.Image") -> tuple[bytes, int, int]:
    """Pack a mode ``1`` image for GS v 0 → (data, width_bytes, height).

    Pillow mode ``1`` stores 0=black, 255=white. GS v 0 burns a dot for a
    *set* bit (1=black), MSB = leftmost pixel. Unused padding bits at the end
    of each row are cleared (white) so no streak prints at the right edge.
    """
    from PIL import ImageOps

    if img.mode != "1":
        raise ValueError("pack_1bit_rows_escpos expects mode '1'")
    w, h = img.size
    width_bytes = (w + 7) // 8
    if w == 0 or h == 0:
        return b"", width_bytes, h
    # Invert so black pixels become 255 → packed as 1 bits.
    inv = ImageOps.invert(img.convert("L")).point(
        lambda p: 255 if p >= 128 else 0, mode="1"
    )
    data = bytearray(inv.tobytes("raw", "1"))
    if len(data) != width_bytes * h:
        raise ValueError(
            f"unexpected packed size {len(data)} for {w}x{h} (want {width_bytes * h})"
        )
    rem = w & 7
    if rem:
        mask = (0xFF << (8 - rem)) & 0xFF
        last = width_bytes - 1
        for y in range(h):
            data[y * width_bytes + last] &= mask
    return bytes(data), width_bytes, h


def raster_gs_v0(mono_img: "Image.Image", *, m: int = 0) -> bytes:
    """GS v 0 m xL xH yL yH d1…dk — one raster block, full image width.

    *m*: 0 normal, 1 double width, 2 double height, 3 quadruple.
    """
    if m not in (0, 1, 2, 3, 48, 49, 50, 51):
        raise ValueError(f"GS v 0: invalid mode m={m}")
    data, width_bytes, height = pack_1bit_rows_escpos(mono_img)
    if not (0 < width_bytes <= 0xFFFF and 0 < height <= 0xFFFF):
        raise ValueError(f"GS v 0: raster {width_bytes}B x {height} rows out of range")
    head = bytes(
        [
            0x1D,
            0x76,
            0x30,
            m & 0xFF,
            width_bytes & 0xFF,
            (width_bytes >> 8) & 0xFF,
            height & 0xFF,
            (height >> 8) & 0xFF,
        ]
    )
    return head + data


def build_raster_job(
    mono: "Image.Image",
    geo: PaperGeometry,
    plan: Any,
    *,
    post: PostAction = "cut",
    band_rows: int = RASTER_BAND_ROWS,
) -> bytes:
    """One linerless page/strip per copy: ESC @ → GS P → ESC a 0 → raster → cut.

    Fixed-length (``geo.continuous`` false): *mono* is pasted at
    ``(plan.placed_x_dots, plan.placed_y_dots)`` onto a white canvas the size
    of the whole page (``geo`` at :data:`DPI`). Blank rows above/below are
    ESC J feeds so the page advances exactly ``geo.height_mm``.

    Continuous (unfixed-length roll): strip height follows content + margins;
    vertical centering inside the tall layout page is discarded so the job
    does not feed metres of blank paper.
    """
    from PIL import Image

    if geo.width_mm <= 0:
        raise ValueError("paper width must be > 0")
    if not geo.continuous and geo.height_mm <= 0:
        raise ValueError("paper height must be > 0")
    if post not in POST_ACTIONS:
        raise ValueError(f"unknown post action {post!r}")
    page_w = mm_to_dots(geo.width_mm, dpi=DPI)
    x = int(getattr(plan, "placed_x_dots", 0))
    copies = max(1, int(getattr(plan, "copies", 1) or 1))

    if mono.mode != "1":
        mono = mono.convert("1")

    if geo.continuous:
        # Layout used a tall virtual page; fit-width tiles are often that full
        # height with content at the top. Crop empty bands so the strip is
        # content-sized (no mid-pagination and no metres of blank feed).
        try:
            from labelutils import trim_whitespace

            mono = trim_whitespace(mono)
        except Exception:
            mono = _trim_mode1_whitespace(mono)
        margins = getattr(plan, "margins", None)
        mt = mm_to_dots(float(getattr(margins, "top", 0) or 0), dpi=DPI)
        mb = mm_to_dots(float(getattr(margins, "bottom", 0) or 0), dpi=DPI)
        # Horizontal placement from the plan; vertical starts at top margin.
        x = max(0, min(page_w - 1, x))
        if mono.size[0] < page_w:
            x = max(0, (page_w - mono.size[0]) // 2)
        page_h = mt + mono.size[1] + mb
        if page_h <= 0:
            raise ValueError("continuous strip height must be > 0")
        canvas = Image.new("1", (page_w, page_h), 255)
        canvas.paste(mono, (x, mt))
        y0, y1 = mt, mt + mono.size[1]
        try:
            h_mm = round(dots_to_mm(page_h, dpi=DPI), 3)
            plan.label_h_mm = h_mm
            plan.printable_h_mm = h_mm
            plan.placed_y_dots = mt
            plan.placed_h_dots = mono.size[1]
            plan.image_h_px = mono.size[1]
            plan.preview_mono = mono
        except Exception:
            pass
    else:
        page_h = mm_to_dots(geo.height_mm, dpi=DPI)
        y = int(getattr(plan, "placed_y_dots", 0))
        canvas = Image.new("1", (page_w, page_h), 255)
        canvas.paste(mono, (x, y))
        y0 = max(0, min(page_h, y))
        y1 = max(y0, min(page_h, y + mono.size[1]))

    band = max(1, int(band_rows))

    page = bytearray()
    page += feed_dots_long(y0)
    for top in range(y0, y1, band):
        bottom = min(y1, top + band)
        page += raster_gs_v0(canvas.crop((0, top, page_w, bottom)))
    page += feed_dots_long(page_h - y1)
    if post in ("cut", "keep"):
        # LPBCCFN linerless cutter ignores GS V 65 with n=0 (same as glyph
        # labels / `aclas cutter feed --feed 64`). Continuous strips often
        # have no leftover page feed, so a zero cut-feed left the roll uncut.
        page += cut(mode="feed", feed=mm_to_dots(MARGIN_MM))

    out = bytearray()
    out += init()
    out += set_motion_units()
    out += align(0)
    out += bytes(page) * copies
    return bytes(out)
