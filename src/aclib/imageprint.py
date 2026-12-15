# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Compatibility shim: :mod:`labelutils` raster pipeline bound to ESC/POS GS v 0.

New code should call :mod:`labelutils` with ``backend=EscposBackend()``; this module
keeps ``from aclib import imageprint`` working with the ESC/POS GS v 0 default.
"""

from __future__ import annotations

import os
from typing import Optional, Sequence, Union

from PIL import Image

from labelutils import *  # noqa: F401,F403
from labelutils import ImageRenderPlan
from labelutils import layout as _layout
from labelutils import preview as _preview
from labelutils import raster as _raster
from labelutils.dither import _dither, _dither_gray  # noqa: F401
from labelutils.layout import _maybe_rotate_for_orientation  # noqa: F401
from labelutils.tone import extract_channel, adjust_gray  # noqa: F401

from . import escpos
from .escpos_backend import BACKEND, EscposBackend  # noqa: F401


def pack_1bit_rows(img: Image.Image) -> tuple[bytes, int, int]:
    return BACKEND.pack_1bit_rows(img)


def build_bitmap_job(
    mono: Image.Image,
    geo: escpos.PaperGeometry,
    plan: ImageRenderPlan,
    *,
    post: escpos.PostAction = "cut",
) -> bytes:
    return BACKEND.build_job(mono, geo, plan, post=post)


def place_raster(img: Image.Image, geo: escpos.PaperGeometry, *, backend=BACKEND, **kw):
    return _raster.place_raster(img, geo, backend=backend, **kw)


def prepare_image(
    path: Union[str, "os.PathLike[str]"], geo: escpos.PaperGeometry, *, backend=BACKEND, **kw
):
    return _raster.prepare_image(path, geo, backend=backend, **kw)


def render_images(
    paths: Sequence[Union[str, "os.PathLike[str]"]],
    geo: escpos.PaperGeometry,
    *,
    backend=BACKEND,
    **kw,
) -> list[tuple[bytes, ImageRenderPlan]]:
    return _raster.render_images(paths, geo, backend=backend, **kw)


def plan_summary(plan: ImageRenderPlan, **kw) -> list[str]:
    kw.setdefault("size_label", "paper")
    return _layout.plan_summary(plan, **kw)


def compose_page_preview(plan: ImageRenderPlan, **kw) -> Image.Image:
    if "mm_to_dots" not in kw:
        kw.setdefault("backend", BACKEND)
    return _preview.compose_page_preview(plan, **kw)


def write_preview_pdfs(
    plans: Sequence[ImageRenderPlan], *, output: Optional[str], **kw
):
    if "mm_to_dots" not in kw:
        kw.setdefault("backend", BACKEND)
    return _preview.write_preview_pdfs(plans, output=output, **kw)
