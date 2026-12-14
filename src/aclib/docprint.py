# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Convert documents to ESC/POS GS v 0 raster jobs (txt/md/html/docx/pdf/…)."""

from __future__ import annotations

import html
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence, Union

from PIL import Image

from . import escpos, imageprint

# Latin + CJK (+ emoji) stacks so md/txt without embedded fonts still render i18n.
DEFAULT_FONT_SANS = (
    "'Segoe UI', Tahoma, Geneva, Verdana, sans-serif, "
    "'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', "
    '"Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", '
    '"Noto Sans CJK KR", "Noto Sans CJK HK"'
)
DEFAULT_FONT_SERIF = (
    "Georgia, 'Times New Roman', Times, "
    "'Noto Serif CJK SC', 'Noto Serif CJK', 'Songti SC', SimSun, "
    "'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', serif"
)
DEFAULT_FONT_MONO = (
    "'PT Mono Regular', 'PT Mono', 'Fira Code Light', 'Fira Code', monospace"
)
# Optional global fallback appended to sans/serif/mono (--font-family).
DEFAULT_FONT_FAMILY = ""
# Back-compat alias: older callers treated "family" as the body stack.
DEFAULT_FONT_BODY = DEFAULT_FONT_SANS


def _css_font_stack(*parts: str) -> str:
    """Join CSS font-family fragments; skip empties; keep first occurrence."""
    seen: list[str] = []
    for part in parts:
        frag = (part or "").strip().rstrip(",")
        if not frag or frag in seen:
            continue
        seen.append(frag)
    return ", ".join(seen)


@dataclass
class DocFonts:
    """CSS fonts for docs that do not carry their own typeface settings.

    * ``sans`` — body / UI text (``--font-sans``)
    * ``serif`` — blockquote / ``.serif`` (``--font-serif``)
    * ``mono`` — ``pre`` / ``code`` (``--font-mono``)
    * ``family`` — optional fallback appended to all three (``--font-family``)
    """

    family: str = DEFAULT_FONT_FAMILY
    sans: str = DEFAULT_FONT_SANS
    serif: str = DEFAULT_FONT_SERIF
    mono: str = DEFAULT_FONT_MONO
    size_pt: float = imageprint.DEFAULT_DOC_BODY_FONT_PT
    mono_size_pt: float = 9.0
    line_height: float = 1.35

    def clamp(self) -> "DocFonts":
        return DocFonts(
            family=(self.family or "").strip(),
            sans=(self.sans or DEFAULT_FONT_SANS).strip() or DEFAULT_FONT_SANS,
            serif=(self.serif or DEFAULT_FONT_SERIF).strip() or DEFAULT_FONT_SERIF,
            mono=(self.mono or DEFAULT_FONT_MONO).strip() or DEFAULT_FONT_MONO,
            size_pt=max(1.0, float(self.size_pt)),
            mono_size_pt=max(1.0, float(self.mono_size_pt)),
            line_height=max(1.0, float(self.line_height)),
        )

    def body_stack(self) -> str:
        return _css_font_stack(self.sans, self.family)

    def serif_stack(self) -> str:
        return _css_font_stack(self.serif, self.family)

    def mono_stack(self) -> str:
        return _css_font_stack(self.mono, self.family)

IMAGE_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
}

DOC_EXTS = {
    ".txt",
    ".text",
    ".md",
    ".markdown",
    ".htm",
    ".html",
    ".xhtml",
    ".pdf",
    ".doc",
    ".docx",
    ".odt",
    ".rtf",
    ".csv",
}

OFFICE_EXTS = {".doc", ".docx", ".odt", ".rtf"}

# When packing a document onto one label (--scale fit, fit-count=1), use a
# fixed page width and a very tall page height so WeasyPrint never paginates.
# Pagination + stitch + rotate looks like side-by-side "tiles" inside one label.
SINGLE_PAGE_HEIGHT_MM = 5000.0


def is_image_path(path: Union[str, Path]) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def is_document_path(path: Union[str, Path]) -> bool:
    return Path(path).suffix.lower() in DOC_EXTS


def classify_inputs(paths: Sequence[Union[str, Path]]) -> tuple[list[Path], list[Path], list[Path]]:
    """Split into (images, documents, unknown)."""
    images: list[Path] = []
    docs: list[Path] = []
    unknown: list[Path] = []
    for p in paths:
        path = Path(p)
        suf = path.suffix.lower()
        if suf in IMAGE_EXTS:
            images.append(path)
        elif suf in DOC_EXTS:
            docs.append(path)
        else:
            unknown.append(path)
    return images, docs, unknown


def looks_like_text(path: Union[str, Path], *, probe: int = 8192) -> bool:
    """True for readable UTF-8 / GB18030 files without NUL bytes."""
    try:
        with open(path, "rb") as f:
            head = f.read(probe)
    except OSError:
        return False
    if b"\0" in head:
        return False
    for enc in ("utf-8", "gb18030"):
        try:
            head.decode(enc)
            return True
        except UnicodeDecodeError as e:
            # A multibyte sequence cut by the probe window is still text.
            if e.start >= len(head) - 4:
                return True
    return False


def _html_wrap(
    body: str,
    *,
    title: str = "document",
    page_w_mm: Optional[float] = None,
    page_h_mm: Optional[float] = None,
    margin_mm: float = 0.0,
    fonts: Optional[DocFonts] = None,
) -> str:
    """Wrap HTML; optional @page size (label face, or one tall roll page)."""
    fnt = (fonts or DocFonts()).clamp()
    body_pt = fnt.size_pt
    # Heading scale relative to body (same ratios as the old 11/16/13/12 stack).
    h1_pt = body_pt * (16.0 / 11.0)
    h2_pt = body_pt * (13.0 / 11.0)
    h3_pt = body_pt * (12.0 / 11.0)
    if page_w_mm and page_h_mm and page_w_mm > 0 and page_h_mm > 0:
        page_css = (
            f"@page{{size:{page_w_mm:g}mm {page_h_mm:g}mm;margin:{margin_mm:g}mm;}}"
        )
    else:
        page_css = f"@page{{margin:{margin_mm:g}mm;}}"
    # Avoid intra-element breaks when packing onto a single tall page.
    break_css = "h1,h2,h3,h4,p,pre,table,ul,ol,li{page-break-inside:avoid;}"
    # GFM task lists (pymdownx.tasklist + custom_checkbox) — thermal □ / ☑.
    todo_css = (
        "ul.task-list,ol.task-list{list-style:none;margin:0.2em 0;padding-left:0;}"
        "li.task-list-item{list-style:none;margin:0.18em 0;padding-left:1.6em;"
        "position:relative;}"
        "li.task-list-item label.task-list-control{"
        "position:absolute;left:0;top:0.05em;display:inline-block;"
        "width:1em;height:1em;}"
        "li.task-list-item .task-list-control input{position:absolute;"
        "opacity:0;width:0;height:0;}"
        "li.task-list-item .task-list-indicator{"
        "position:relative;display:block;width:1em;height:1em;}"
        "li.task-list-item .task-list-indicator::before{"
        "content:'';display:block;box-sizing:border-box;"
        "width:1em;height:1em;border:0.11em solid #000;background:#fff;}"
        # Checked: keep hollow box + draw a bold tick (reads on 203dpi thermal).
        "li.task-list-item .task-list-control input:checked + "
        ".task-list-indicator::after{"
        "content:'';position:absolute;left:0.28em;top:0.02em;"
        "width:0.28em;height:0.55em;border:solid #000;"
        "border-width:0 0.13em 0.13em 0;transform:rotate(45deg);}"
    )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
        f"<title>{html.escape(title)}</title>"
        "<style>"
        f"{page_css}"
        "html,body{margin:0;padding:0;}"
        f"body{{font-family:{fnt.body_stack()};font-size:{body_pt:g}pt;"
        f"line-height:{fnt.line_height:g};color:#000;}}"
        f"pre,code,kbd,samp{{font-family:{fnt.mono_stack()};"
        f"font-size:{fnt.mono_size_pt:g}pt;}}"
        f"blockquote,.serif{{font-family:{fnt.serif_stack()};}}"
        "img{max-width:100%;}"
        f"h1{{font-size:{h1_pt:g}pt;}}h2{{font-size:{h2_pt:g}pt;}}"
        f"h3{{font-size:{h3_pt:g}pt;}}"
        "table{border-collapse:collapse;}"
        "td,th{border:1px solid #333;padding:2px 4px;}"
        "ul,ol{margin:0.25em 0;padding-left:1.3em;}"
        f"{break_css}"
        f"{todo_css}"
        "</style></head><body>"
        f"{body}</body></html>"
    )

def _txt_to_html(
    text: str,
    title: str,
    *,
    page_w_mm: Optional[float] = None,
    page_h_mm: Optional[float] = None,
    margin_mm: float = 0.0,
    fonts: Optional[DocFonts] = None,
) -> str:
    esc = html.escape(text)
    return _html_wrap(
        f"<pre>{esc}</pre>",
        title=title,
        page_w_mm=page_w_mm,
        page_h_mm=page_h_mm,
        margin_mm=margin_mm,
        fonts=fonts,
    )


def _md_to_html(
    text: str,
    title: str,
    *,
    page_w_mm: Optional[float] = None,
    page_h_mm: Optional[float] = None,
    margin_mm: float = 0.0,
    fonts: Optional[DocFonts] = None,
) -> str:
    try:
        import markdown

        extensions = [
            "extra",
            "sane_lists",
            "tables",
            "fenced_code",
            "nl2br",
            "pymdownx.tasklist",
        ]
        extension_configs = {
            "pymdownx.tasklist": {
                "custom_checkbox": True,
                "clickable_checkbox": False,
            }
        }
        try:
            body = markdown.markdown(
                text,
                extensions=extensions,
                extension_configs=extension_configs,
            )
        except ImportError:
            # pymdownx missing — still parse lists; checkboxes stay as "[ ] text".
            body = markdown.markdown(
                text,
                extensions=["extra", "sane_lists", "tables", "fenced_code", "nl2br"],
            )
            body = _fallback_tasklist_html(body)
    except Exception:
        body = f"<pre>{html.escape(text)}</pre>"
    return _html_wrap(
        body,
        title=title,
        page_w_mm=page_w_mm,
        page_h_mm=page_h_mm,
        margin_mm=margin_mm,
        fonts=fonts,
    )


def _fallback_tasklist_html(body: str) -> str:
    """Turn literal ``[ ]`` / ``[x]`` list prefixes into checkbox HTML."""
    import re

    pattern = re.compile(r"(<li>)(\s*)\[([ xX])\](\s+)", re.MULTILINE)

    def _repl(m: re.Match[str]) -> str:
        checked = " checked" if m.group(3).lower() == "x" else ""
        return (
            f'<li class="task-list-item">'
            f'<label class="task-list-control">'
            f'<input type="checkbox" disabled{checked}/>'
            f'<span class="task-list-indicator"></span></label> '
        )

    return pattern.sub(_repl, body)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _docx_to_html(path: Path, *, fonts: Optional[DocFonts] = None) -> str:
    from docx import Document

    doc = Document(str(path))
    parts: list[str] = []
    for p in doc.paragraphs:
        style = (p.style.name or "").lower() if p.style else ""
        text = html.escape(p.text)
        if not text.strip():
            parts.append("<p>&nbsp;</p>")
            continue
        if "heading 1" in style:
            parts.append(f"<h1>{text}</h1>")
        elif "heading 2" in style:
            parts.append(f"<h2>{text}</h2>")
        elif "heading 3" in style:
            parts.append(f"<h3>{text}</h3>")
        else:
            parts.append(f"<p>{text}</p>")
    for table in doc.tables:
        parts.append("<table>")
        for row in table.rows:
            parts.append("<tr>")
            for cell in row.cells:
                parts.append(f"<td>{html.escape(cell.text)}</td>")
            parts.append("</tr>")
        parts.append("</table>")
    return _html_wrap("\n".join(parts), title=path.name, fonts=fonts)


def html_to_pdf(html_text: str, pdf_path: Path, *, base_url: Optional[str] = None) -> None:
    from weasyprint import HTML

    HTML(string=html_text, base_url=base_url).write_pdf(str(pdf_path))


def office_to_pdf(path: Path, outdir: Path) -> Path:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("LibreOffice (soffice) required for .doc/.docx/.odt/.rtf")
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [
        soffice,
        "--headless",
        "--nologo",
        "--nolockcheck",
        "--convert-to",
        "pdf",
        "--outdir",
        str(outdir),
        str(path.resolve()),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    pdf = outdir / (path.stem + ".pdf")
    if not pdf.is_file():
        pdfs = list(outdir.glob("*.pdf"))
        if not pdfs:
            raise RuntimeError(f"LibreOffice produced no PDF for {path}")
        pdf = pdfs[0]
    return pdf


def document_to_pdf(
    path: Path,
    work: Path,
    *,
    page_w_mm: Optional[float] = None,
    page_h_mm: Optional[float] = None,
    margin_mm: float = 0.0,
    fonts: Optional[DocFonts] = None,
    doc_type: Optional[str] = None,
) -> Path:
    """Convert any supported document to a PDF path inside work/.

    *fonts* apply to md/txt/html-fragments/docx HTML we generate. Full HTML
    documents that already set fonts, and native PDF/Office paths, are left
    alone (caller can still scale with ``--min-font-size``).
    *doc_type* (e.g. ``".txt"``) overrides the file suffix.
    """
    path = path.resolve()
    suf = (doc_type or path.suffix).lower()
    work.mkdir(parents=True, exist_ok=True)
    fonts = fonts or DocFonts()

    if suf == ".pdf":
        return path

    if suf in OFFICE_EXTS:
        # Prefer LibreOffice for complex .docx; simple .docx can use our HTML
        # path when we want --font-* control — keep soffice for fidelity.
        return office_to_pdf(path, work)

    if suf in {".htm", ".html", ".xhtml"}:
        html_text = _read_text(path)
        if "<html" not in html_text.lower():
            html_text = _html_wrap(
                html_text,
                title=path.name,
                page_w_mm=page_w_mm,
                page_h_mm=page_h_mm,
                margin_mm=margin_mm,
                fonts=fonts,
            )
        elif page_w_mm and page_h_mm:
            inject = (
                f"<style>@page{{size:{page_w_mm:g}mm {page_h_mm:g}mm;"
                f"margin:{margin_mm:g}mm;}}</style>"
            )
            lower = html_text.lower()
            idx = lower.find("<head>")
            if idx >= 0:
                at = idx + len("<head>")
                html_text = html_text[:at] + inject + html_text[at:]
            else:
                html_text = inject + html_text
        pdf = work / f"{path.stem}.pdf"
        html_to_pdf(html_text, pdf, base_url=str(path.parent))
        return pdf

    if suf in {".md", ".markdown"}:
        html_text = _md_to_html(
            _read_text(path),
            path.name,
            page_w_mm=page_w_mm,
            page_h_mm=page_h_mm,
            margin_mm=margin_mm,
            fonts=fonts,
        )
        pdf = work / f"{path.stem}.pdf"
        html_to_pdf(html_text, pdf, base_url=str(path.parent))
        return pdf

    if suf in {".txt", ".text", ".csv"}:
        html_text = _txt_to_html(
            _read_text(path),
            path.name,
            page_w_mm=page_w_mm,
            page_h_mm=page_h_mm,
            margin_mm=margin_mm,
            fonts=fonts,
        )
        pdf = work / f"{path.stem}.pdf"
        html_to_pdf(html_text, pdf)
        return pdf

    if suf in {".xls", ".xlsx", ".ppt", ".pptx", ".odp", ".ods"}:
        return office_to_pdf(path, work)

    raise ValueError(f"unsupported document type: {path.suffix}")


def _page_ink_rect(page: Any, *, pad_pt: float = 4.0) -> Any:
    """Return a fitz.Rect covering drawn/text ink, or the full page."""
    import fitz

    rect: Any = None
    for block in page.get_text("blocks"):
        r = fitz.Rect(block[:4])
        rect = r if rect is None else (rect | r)
    for d in page.get_drawings():
        r = d.get("rect")
        if r is None:
            continue
        r = fitz.Rect(r)
        rect = r if rect is None else (rect | r)
    for img in page.get_image_info():
        r = img.get("bbox")
        if r is None:
            continue
        r = fitz.Rect(r)
        rect = r if rect is None else (rect | r)
    if rect is None or rect.is_empty:
        return page.rect
    rect = fitz.Rect(
        rect.x0 - pad_pt,
        rect.y0 - pad_pt,
        rect.x1 + pad_pt,
        rect.y1 + pad_pt,
    )
    return rect & page.rect


def pdf_to_images(
    pdf_path: Path,
    *,
    dpi: int = 150,
    crop_ink: bool = False,
) -> list[Image.Image]:
    """Rasterize PDF pages. *crop_ink* clips each page to content (tall roll)."""
    import fitz

    doc = fitz.open(str(pdf_path))
    images: list[Image.Image] = []
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    for page in doc:
        clip = _page_ink_rect(page) if crop_ink else page.rect
        pix = page.get_pixmap(matrix=mat, alpha=False, clip=clip)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        images.append(img)
    doc.close()
    if not images:
        raise ValueError(f"PDF has no pages: {pdf_path}")
    return images


def stitch_vertical(pages: list[Image.Image], *, gap: int = 8) -> Image.Image:
    w = max(p.size[0] for p in pages)
    h = sum(p.size[1] for p in pages) + gap * (len(pages) - 1)
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    y = 0
    for p in pages:
        canvas.paste(p, ((w - p.size[0]) // 2, y))
        y += p.size[1] + gap
    return canvas


def _job_from_raster(
    content: Image.Image,
    geo: escpos.PaperGeometry,
    *,
    path: str,
    paper_orient: imageprint.OrientationName,
    dither: imageprint.DitherName,
    margins: imageprint.MarginsMm,
    threshold: int,
    dpi: int,
    copies: int,
    post: escpos.PostAction,
    scale: imageprint.ScaleName,
    fit: imageprint.FitMode,
    scale_up: bool,
    adjust: Optional[imageprint.ImageAdjust],
    page_index: int,
    page_count: int,
) -> tuple[bytes, imageprint.ImageRenderPlan]:
    """Object-fit *content* onto one full label (centered if it does not fill)."""
    mono, plan = imageprint.place_raster(
        content,
        geo,
        path=path,
        orientation=paper_orient,
        dither=dither,
        margins=margins,
        threshold=threshold,
        dpi=dpi,
        copies=copies,
        scale=scale if scale in ("none", "fit") else "fit",
        fit=fit,
        scale_up=scale_up,
        adjust=adjust,
        page_index=page_index,
        page_count=page_count,
        apply_orientation=False,
        apply_tone=True,
    )
    plan.scale = scale
    return imageprint.build_bitmap_job(mono, geo, plan, post=post), plan


def render_document_pages(
    path: Union[str, Path],
    geo: escpos.PaperGeometry,
    *,
    scale: imageprint.ScaleName = "none",
    fit: imageprint.FitMode = "cover",
    scale_up: bool = False,
    fit_count: Optional[imageprint.FitCountArg] = None,
    min_fill: float = imageprint.DEFAULT_MIN_FILL,
    min_font_pt: float = imageprint.DEFAULT_MIN_FONT_PT,
    fonts: Optional[DocFonts] = None,
    orientation: imageprint.OrientationName = "auto",
    dither: imageprint.DitherName = "floyd",
    margins: Optional[imageprint.MarginsMm] = None,
    threshold: int = 128,
    dpi: int = escpos.DPI,
    copies: int = 1,
    post: escpos.PostAction = "cut",
    render_dpi: int = 150,
    adjust: Optional[imageprint.ImageAdjust] = None,
    doc_type: Optional[str] = None,
) -> list[tuple[bytes, imageprint.ImageRenderPlan]]:
    """Rasterize a document to one or more *full-page* GS v 0 raster jobs.

    Each output job is one physical page the user can assemble (a \"tile\").
    We never draw a multi-cell grid *inside* a single page. On square paper
    (linerless default) content is never rotated.

    Orientation (auto / ``-l`` / ``-p``) matches content to the label so the
    long edge of the stock is used. ``--fit-count min`` (default) then picks
    the fewest pages whose cross-axis fill stays ≥ ``--min-fill`` — long docs
    paginate instead of becoming an unreadable hairline on one label.
    ``--min-font-size`` floors scale-down so body text stays readable.

    ``--scale fit`` + object-fit:
      one tall PDF sheet, rotate to paper, pack into ≤C labels.

    ``--scale fit-width|fit-height`` + ``--fit-count``:
      same sheet, then scale to C·page_width / C·page_height and slice.
    """
    path = Path(path)
    margins = margins or imageprint.MarginsMm()
    fonts = (fonts or DocFonts()).clamp()
    scale_n, fit_n = imageprint.resolve_scale_fit(
        scale=scale, fit=fit, scale_up=scale_up, default_scale="none"
    )
    allow_upscale = scale_up
    fc_mode = imageprint.parse_fit_count(fit_count, default="min")
    min_scale = imageprint.min_scale_for_font(
        min_font_pt, base_font_pt=fonts.size_pt
    )

    content_orient: imageprint.OrientationName = (
        orientation if orientation in ("landscape", "portrait") else "portrait"
    )
    square = imageprint.is_square_paper(geo.width_mm, geo.height_mm)
    paper_orient = (
        content_orient
        if square
        else imageprint.default_orientation(geo.width_mm, geo.height_mm)
    )

    # Content page size before rotation onto the physical label.
    if content_orient == "portrait" and paper_orient == "landscape":
        page_w, page_h = float(geo.height_mm), float(geo.width_mm)
    elif content_orient == "landscape" and paper_orient == "portrait":
        page_w, page_h = float(geo.height_mm), float(geo.width_mm)
    else:
        page_w, page_h = float(geo.width_mm), float(geo.height_mm)

    if render_dpi < dpi:
        render_dpi = dpi

    # Scaled modes: one tall PDF page (no WeasyPrint pagination / in-label tiles).
    # scale=none keeps label-sized pages (one physical label per PDF page).
    pdf_w = page_w
    pdf_h = SINGLE_PAGE_HEIGHT_MM if scale_n != "none" else page_h

    with tempfile.TemporaryDirectory(prefix="aclas-doc-") as td:
        work = Path(td)
        pdf = document_to_pdf(
            path,
            work / "conv",
            page_w_mm=pdf_w,
            page_h_mm=pdf_h,
            margin_mm=0.0,
            fonts=fonts,
            doc_type=doc_type,
        )
        src_pages = pdf_to_images(
            pdf, dpi=render_dpi, crop_ink=(scale_n != "none")
        )

    def _rotate_to_paper(img: Image.Image) -> Image.Image:
        if square:
            return img
        rotated, _ = imageprint.maybe_rotate_for_orientation(img, paper_orient)
        return rotated

    def _to_paper(pages: list[Image.Image]) -> list[Image.Image]:
        return [_rotate_to_paper(p) for p in pages]

    def _content_strip() -> Image.Image:
        if len(src_pages) == 1:
            strip = src_pages[0]
        else:
            strip = stitch_vertical(src_pages)
        return imageprint.trim_whitespace(strip)

    jobs: list[tuple[bytes, imageprint.ImageRenderPlan]] = []

    # --- fit-width / fit-height: multi-label tiles (separate jobs) ---
    if scale_n in ("fit-width", "fit-height"):
        label_w = escpos.mm_to_dots(geo.width_mm, dpi=dpi)
        label_h = escpos.mm_to_dots(geo.height_mm, dpi=dpi)
        ml = escpos.mm_to_dots(margins.left, dpi=dpi)
        mt = escpos.mm_to_dots(margins.top, dpi=dpi)
        mr = escpos.mm_to_dots(margins.right, dpi=dpi)
        mb = escpos.mm_to_dots(margins.bottom, dpi=dpi)
        box_w = max(1, label_w - ml - mr)
        box_h = max(1, label_h - mt - mb)
        paper_pages = _to_paper(src_pages)
        stitched = imageprint.trim_whitespace(stitch_vertical(paper_pages))
        c = imageprint.resolve_fit_count(
            stitched.size[0],
            stitched.size[1],
            box_w,
            box_h,
            mode=fc_mode,
            min_fill=min_fill,
            scale_up=allow_upscale,
            min_scale=min_scale,
        )
        tiles, factor, _grid = imageprint.layout_for_fit_count(
            stitched,
            box_w,
            box_h,
            scale=scale_n,
            fit_count=c,
            allow_upscale=allow_upscale,
            min_scale=min_scale,
        )
        page_count = len(tiles)
        for i, tile in enumerate(tiles, start=1):
            # Each tile is already one label box — place 1:1 (no re-fit shrink).
            job, plan = _job_from_raster(
                tile,
                geo,
                path=str(path),
                paper_orient=paper_orient,
                dither=dither,
                margins=margins,
                threshold=threshold,
                dpi=dpi,
                copies=copies,
                post=post,
                scale=scale_n,
                fit="fill",
                scale_up=True,
                adjust=adjust,
                page_index=i,
                page_count=page_count,
            )
            plan.fit = fit_n
            plan.scale_factor = round(factor, 4)
            jobs.append((job, plan))
        return jobs

    # --- scale fit: rotate to paper, pack into ≤C readable labels ---
    if scale_n == "fit":
        label_w = escpos.mm_to_dots(geo.width_mm, dpi=dpi)
        label_h = escpos.mm_to_dots(geo.height_mm, dpi=dpi)
        ml = escpos.mm_to_dots(margins.left, dpi=dpi)
        mt = escpos.mm_to_dots(margins.top, dpi=dpi)
        mr = escpos.mm_to_dots(margins.right, dpi=dpi)
        mb = escpos.mm_to_dots(margins.bottom, dpi=dpi)
        box_w = max(1, label_w - ml - mr)
        box_h = max(1, label_h - mt - mb)

        # Count pages in *content* orientation (e.g. 63×100 for portrait-on-
        # landscape), then rotate so the strip uses the label's long edge.
        content = _content_strip()
        page_w_dots = max(1, escpos.mm_to_dots(page_w, dpi=dpi) - ml - mr)
        page_h_dots = max(1, escpos.mm_to_dots(page_h, dpi=dpi) - mt - mb)
        c = imageprint.resolve_fit_count(
            content.size[0],
            content.size[1],
            page_w_dots,
            page_h_dots,
            mode=fc_mode,
            min_fill=min_fill,
            scale_up=allow_upscale,
            min_scale=min_scale,
        )

        if c == 1 and not isinstance(fc_mode, int):
            content = imageprint.trim_whitespace(_rotate_to_paper(content))
            job, plan = _job_from_raster(
                content,
                geo,
                path=str(path),
                paper_orient=paper_orient,
                dither=dither,
                margins=margins,
                threshold=threshold,
                dpi=dpi,
                copies=copies,
                post=post,
                scale="fit",
                fit=fit_n,
                scale_up=allow_upscale,
                adjust=adjust,
                page_index=1,
                page_count=1,
            )
            jobs.append((job, plan))
            return jobs

        stitched = imageprint.trim_whitespace(_rotate_to_paper(content))
        tiles, factor, _grid = imageprint.layout_for_fit_count(
            stitched,
            box_w,
            box_h,
            scale="fit",
            fit_count=c,
            allow_upscale=allow_upscale,
            min_scale=min_scale,
        )
        page_count = len(tiles)
        for i, tile in enumerate(tiles, start=1):
            ink = imageprint.trim_whitespace(tile)
            job, plan = _job_from_raster(
                ink,
                geo,
                path=str(path),
                paper_orient=paper_orient,
                dither=dither,
                margins=margins,
                threshold=threshold,
                dpi=dpi,
                copies=copies,
                post=post,
                scale="fit",
                fit=fit_n,
                scale_up=allow_upscale,
                adjust=adjust,
                page_index=i,
                page_count=page_count,
            )
            plan.scale_factor = round(factor, 4)
            jobs.append((job, plan))
        return jobs

    # --- scale none: one label per PDF page, native size (centered) ---
    paper_pages = _to_paper(src_pages)
    page_count = len(paper_pages)
    for i, page in enumerate(paper_pages, start=1):
        job, plan = _job_from_raster(
            page,
            geo,
            path=str(path),
            paper_orient=paper_orient,
            dither=dither,
            margins=margins,
            threshold=threshold,
            dpi=dpi,
            copies=copies,
            post=post,
            scale="none",
            fit="none",
            scale_up=False,
            adjust=adjust,
            page_index=i,
            page_count=page_count,
        )
        jobs.append((job, plan))
    return jobs
