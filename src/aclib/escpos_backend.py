# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ESC/POS GS v 0 backend for the labelutils raster pipeline."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from PIL import Image

from . import escpos

if TYPE_CHECKING:
    from labelutils import ImageRenderPlan


class EscposBackend:
    """labelutils ``RasterBackend`` emitting ESC/POS raster pages."""

    dpi: int = escpos.DPI
    default_post: str = "cut"
    # Set for one print_job when ``aclas print --debug`` (corner marks + serial).
    debug_marks: bool = False
    # Media-cache paper-edge calibration (mm); None → escpos defaults.
    calibrate_left_mm: Optional[float] = None
    calibrate_right_mm: Optional[float] = None
    calibrate_top_mm: Optional[float] = None
    calibrate_bottom_mm: Optional[float] = None
    calibrate_y_mm: Optional[float] = None  # legacy: sets top+bottom together
    deadzone_top_mm: Optional[float] = None  # paper top → first printable (mm)

    def mm_to_dots(self, mm: float, *, dpi: Optional[int] = None) -> int:
        return escpos.mm_to_dots(mm, dpi=dpi or self.dpi)

    def pack_1bit_rows(self, img: Image.Image) -> tuple[bytes, int, int]:
        """Pack '1' image to GS v 0 bytes (MSB left, set bit = black)."""
        return escpos.pack_1bit_rows_escpos(img)

    def build_job(
        self,
        mono: Image.Image,
        geo: escpos.PaperGeometry,
        plan: "ImageRenderPlan",
        *,
        post: escpos.PostAction = "cut",
    ) -> bytes:
        return escpos.build_raster_job(
            mono, geo, plan, post=post, debug=bool(self.debug_marks)
        )


BACKEND = EscposBackend()
