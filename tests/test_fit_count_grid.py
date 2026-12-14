# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Expected vs actual (cols, rows) for --scale + --fit-count layouts.

Table columns (printed by the test):
  src_mm | scale | fit | C | scale_up | rotated | scaled_mm | expect | actual | ok

* ``fit`` is the object-fit flag (cover/contain/…); tile *grid* math does not
  use it — each tile is later placed 1:1 — but we record it for the matrix.
* ``scale_up`` false ⇒ never enlarge (factor ≤ 1). A 40×30 mm doc with
  ``fit-width C=2`` must stay **1×1**, not 2×3.
* ``scale_up`` true + landscape src on landscape paper ⇒ no rotate; width
  forced to C·label_w (e.g. 120 mm on 60 mm stock), height follows aspect → rows.
"""

from __future__ import annotations

import math
import unittest
from dataclasses import dataclass

from PIL import Image

from aclib import escpos, imageprint


# Linerless page used for tiling: 60 mm roll, 40 mm segment (landscape).
LABEL_W_MM = 60.0
LABEL_H_MM = 40.0
DPI = escpos.DPI


def _dots_to_mm(dots: int, dpi: int = DPI) -> float:
    return round(dots * 25.4 / dpi, 3)


def expected_layout(
    sw: int,
    sh: int,
    box_w: int,
    box_h: int,
    *,
    scale: str,
    fit_count: int,
    allow_upscale: bool,
) -> tuple[int, int, float, int, int]:
    """Documented intent → (cols, rows, factor, scaled_w, scaled_h)."""
    c = max(1, int(fit_count))
    if scale == "fit":
        tall = sh * box_w >= sw * box_h
        if tall:
            target_h = box_h * c
            factor = min(box_w / sw, target_h / sh)
            if not allow_upscale:
                factor = min(factor, 1.0)
            dw = max(1, int(round(sw * factor)))
            dh = max(1, int(round(sh * factor)))
            rows = min(c, max(1, math.ceil(dh / box_h)))
            return 1, rows, factor, dw, dh
        target_w = box_w * c
        factor = min(target_w / sw, box_h / sh)
        if not allow_upscale:
            factor = min(factor, 1.0)
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        cols = min(c, max(1, math.ceil(dw / box_w)))
        rows = max(1, math.ceil(dh / box_h))
        return cols, rows, factor, dw, dh
    if scale == "fit-width":
        target_w = c * box_w
        factor = target_w / sw
        if not allow_upscale:
            factor = min(factor, 1.0)
            dw = max(1, int(round(sw * factor)))
            dh = max(1, int(round(sh * factor)))
            cols = min(c, max(1, math.ceil(dw / box_w)))
            rows = max(1, math.ceil(dh / box_h))
            return cols, rows, factor, dw, dh
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        rows = max(1, math.ceil(dh / box_h))
        return c, rows, factor, dw, dh
    if scale == "fit-height":
        target_h = c * box_h
        factor = target_h / sh
        if not allow_upscale:
            factor = min(factor, 1.0)
            dw = max(1, int(round(sw * factor)))
            dh = max(1, int(round(sh * factor)))
            rows = min(c, max(1, math.ceil(dh / box_h)))
            cols = max(1, math.ceil(dw / box_w))
            return cols, rows, factor, dw, dh
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        cols = max(1, math.ceil(dw / box_w))
        return cols, c, factor, dw, dh
    raise ValueError(scale)


@dataclass(frozen=True)
class Case:
    name: str
    w_mm: float
    h_mm: float
    scale: str
    fit: str  # object-fit (recorded; grid ignores)
    fit_count: int
    scale_up: bool


def _cases() -> list[Case]:
    """Original render sizes (mm) × scale × fit-count × scale_up."""
    docs = [
        ("tiny", 40.0, 30.0),  # landscape, smaller than one label
        ("tinyP", 30.0, 40.0),  # portrait twin → rotates on landscape paper
        ("label", LABEL_W_MM, LABEL_H_MM),
        ("tall2", LABEL_W_MM, LABEL_H_MM * 2.2),
        ("wide2", LABEL_W_MM * 2.2, LABEL_H_MM),
        ("poster", LABEL_W_MM * 3.1, LABEL_H_MM * 2.4),
        ("strip", LABEL_W_MM * 0.5, LABEL_H_MM * 4.5),
    ]
    fits = ("cover",)  # grid independent of object-fit; still listed
    out: list[Case] = []
    for name, w, h in docs:
        for scale in ("fit", "fit-width", "fit-height"):
            for c in (1, 2, 3):
                for fit in fits:
                    out.append(
                        Case(
                            f"{name}/{scale}/c{c}/up",
                            w,
                            h,
                            scale,
                            fit,
                            c,
                            True,
                        )
                    )
                    out.append(
                        Case(
                            f"{name}/{scale}/c{c}/noup",
                            w,
                            h,
                            scale,
                            fit,
                            c,
                            False,
                        )
                    )
    return out


def _header() -> str:
    return (
        f"{'ok':3s} {'src_mm':14s} {'scale':10s} {'fit':8s} {'C':>2s} "
        f"{'up':3s} {'rot':3s} {'scaled_mm':16s} {'expect':7s} {'actual':7s}"
    )


class FitCountGridTests(unittest.TestCase):
    def test_tiny_fit_width_c2_scale_up_matrix(self) -> None:
        """User example: 40×30 fit-width C=2 — noup→1×1, up→2×3, no rotate."""
        box_w = escpos.mm_to_dots(LABEL_W_MM, dpi=DPI)
        box_h = escpos.mm_to_dots(LABEL_H_MM, dpi=DPI)
        sw = escpos.mm_to_dots(40.0, dpi=DPI)
        sh = escpos.mm_to_dots(30.0, dpi=DPI)
        paper = imageprint.default_orientation(LABEL_W_MM, LABEL_H_MM)
        self.assertEqual(paper, "landscape")
        img = Image.new("RGB", (sw, sh), (0, 0, 0))
        img2, rotated = imageprint.maybe_rotate_for_orientation(img, paper)
        self.assertFalse(rotated)
        self.assertEqual(img2.size, (sw, sh))

        # no scale-up → native size fits in one label → 1×1
        tiles, factor, grid = imageprint.layout_for_fit_count(
            img2,
            box_w,
            box_h,
            scale="fit-width",
            fit_count=2,
            allow_upscale=False,
        )
        self.assertEqual(grid, (1, 1))
        self.assertEqual(len(tiles), 1)
        self.assertLessEqual(factor, 1.0)

        # scale-up → width = 2·page = 120 mm, h = 120/40*30 = 90 mm → rows 3
        tiles_u, factor_u, grid_u = imageprint.layout_for_fit_count(
            img2,
            box_w,
            box_h,
            scale="fit-width",
            fit_count=2,
            allow_upscale=True,
        )
        self.assertEqual(grid_u, (2, 3))
        self.assertEqual(len(tiles_u), 6)
        scaled_w_mm = _dots_to_mm(int(round(sw * factor_u)))
        scaled_h_mm = _dots_to_mm(int(round(sh * factor_u)))
        self.assertAlmostEqual(scaled_w_mm, 2 * LABEL_W_MM, delta=0.5)
        self.assertAlmostEqual(
            scaled_h_mm, scaled_w_mm / 40.0 * 30.0, delta=0.5
        )
        self.assertGreaterEqual(scaled_h_mm / LABEL_H_MM, 2.0)
        self.assertLess(scaled_h_mm / LABEL_H_MM, 3.0)

    def test_matrix_expected_vs_actual(self) -> None:
        box_w = escpos.mm_to_dots(LABEL_W_MM, dpi=DPI)
        box_h = escpos.mm_to_dots(LABEL_H_MM, dpi=DPI)
        paper = imageprint.default_orientation(LABEL_W_MM, LABEL_H_MM)
        rows_out: list[str] = [_header()]
        mismatches = 0
        for case in _cases():
            sw0 = max(1, escpos.mm_to_dots(case.w_mm, dpi=DPI))
            sh0 = max(1, escpos.mm_to_dots(case.h_mm, dpi=DPI))
            img = Image.new("RGB", (sw0, sh0), (0, 0, 0))
            img, rotated = imageprint.maybe_rotate_for_orientation(img, paper)
            sw, sh = img.size

            tiles, factor, (cols, rows) = imageprint.layout_for_fit_count(
                img,
                box_w,
                box_h,
                scale=case.scale,  # type: ignore[arg-type]
                fit_count=case.fit_count,
                allow_upscale=case.scale_up,
            )
            exp_c, exp_r, exp_f, dw, dh = expected_layout(
                sw,
                sh,
                box_w,
                box_h,
                scale=case.scale,
                fit_count=case.fit_count,
                allow_upscale=case.scale_up,
            )
            ok = (
                (cols, rows) == (exp_c, exp_r)
                and len(tiles) == exp_c * exp_r
                and abs(factor - exp_f) < 1e-6
            )
            if not ok:
                mismatches += 1
            scaled_mm = f"{_dots_to_mm(dw):g}x{_dots_to_mm(dh):g}"
            src_mm = f"{case.w_mm:g}x{case.h_mm:g}"
            line = (
                f"{'OK' if ok else 'NG':3s} {src_mm:14s} {case.scale:10s} "
                f"{case.fit:8s} {case.fit_count:2d} "
                f"{'Y' if case.scale_up else 'N':3s} "
                f"{'Y' if rotated else 'N':3s} "
                f"{scaled_mm:16s} {exp_c}x{exp_r:<4d} {cols}x{rows:<4d}"
            )
            rows_out.append(line)
            self.assertEqual(
                (cols, rows),
                (exp_c, exp_r),
                msg=line,
            )
            self.assertEqual(len(tiles), exp_c * exp_r, msg=line)

        print("\n".join(rows_out))
        print(
            f"paper={paper} label={LABEL_W_MM:g}x{LABEL_H_MM:g}mm "
            f"cases={len(rows_out) - 1} mismatches={mismatches}"
        )
        self.assertEqual(mismatches, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
