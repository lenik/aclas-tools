# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Compatibility shim: :mod:`labelutils.docconvert` bound to ESC/POS GS v 0."""

from __future__ import annotations

from pathlib import Path
from typing import Union

from labelutils import ImageRenderPlan
from labelutils import docconvert as _docconvert
from labelutils.docconvert import (  # noqa: F401
    DOC_EXTS,
    IMAGE_EXTS,
    OFFICE_EXTS,
    SINGLE_PAGE_HEIGHT_MM,
    _docx_to_html,
    _fallback_tasklist_html,
    _html_wrap,
    _md_to_html,
    _page_ink_rect,
    _read_text,
    _txt_to_html,
    classify_inputs,
    document_to_pdf,
    html_to_pdf,
    is_document_path,
    is_image_path,
    looks_like_text,
    office_to_pdf,
    pdf_to_images,
    stitch_vertical,
)
from labelutils.docfonts import (  # noqa: F401
    DEFAULT_FONT_BODY,
    DEFAULT_FONT_FAMILY,
    DEFAULT_FONT_MONO,
    DEFAULT_FONT_SANS,
    DEFAULT_FONT_SERIF,
    DocFonts,
    _css_font_stack,
    format_font_stack,
)

from . import escpos
from .escpos_backend import BACKEND


def render_document_pages(
    path: Union[str, Path],
    geo: escpos.PaperGeometry,
    *,
    backend=BACKEND,
    **kw,
) -> list[tuple[bytes, ImageRenderPlan]]:
    return _docconvert.render_document_pages(path, geo, backend=backend, **kw)
