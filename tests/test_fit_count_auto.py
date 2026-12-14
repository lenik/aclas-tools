# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Auto --fit-count min/normal vs --min-fill (long docs stay readable)."""

from __future__ import annotations

import unittest

from PIL import Image

from aclib import escpos, imageprint


class FitCountAutoTests(unittest.TestCase):
    def test_parse_fit_count(self) -> None:
        self.assertEqual(imageprint.parse_fit_count(None), "min")
        self.assertEqual(imageprint.parse_fit_count("normal"), "normal")
        self.assertEqual(imageprint.parse_fit_count(4), 4)
        self.assertEqual(imageprint.parse_fit_count("6"), 6)
        with self.assertRaises(ValueError):
            imageprint.parse_fit_count(0)
        with self.assertRaises(ValueError):
            imageprint.parse_fit_count("nope")

    def test_user_example_aspect_1_to_9_on_100x63(self) -> None:
        # Portrait content aspect 1:9 on content page 63×100 (rotated onto
        # landscape 100×63). n_full = 9 * 63/100 = 5.67.
        page_w, page_h = 63.0, 100.0
        content_w, content_h = 63.0, 63.0 * 9.0
        self.assertEqual(
            imageprint.resolve_fit_count(
                content_w,
                content_h,
                page_w,
                page_h,
                mode="normal",
                scale_up=False,
            ),
            6,
        )
        self.assertEqual(
            imageprint.resolve_fit_count(
                content_w,
                content_h,
                page_w,
                page_h,
                mode="min",
                min_fill=0.62,
                scale_up=False,
            ),
            4,
        )

    def test_min_allows_paper_waste_but_not_hairline(self) -> None:
        page_w, page_h = 63.0, 100.0
        content_w, content_h = 63.0, 63.0 * 9.0
        n_min = imageprint.resolve_fit_count(
            content_w, content_h, page_w, page_h, mode="min", min_fill=0.62
        )
        n_full = 9.0 * 63.0 / 100.0
        fill = n_min / n_full
        self.assertGreaterEqual(fill, 0.62 - 1e-9)
        self.assertLess(n_min, 6)

    def test_short_content_stays_one_page(self) -> None:
        # Photo-like 4:3 on landscape page → one page.
        n = imageprint.resolve_fit_count(
            400, 300, 100, 63, mode="min", min_fill=0.62, scale_up=False
        )
        self.assertEqual(n, 1)

    def test_tiny_without_scale_up_cannot_invent_pages(self) -> None:
        # Same aspect as 1:9 but tiny absolute size → native fits on 1 page.
        n = imageprint.resolve_fit_count(
            10, 90, 63, 100, mode="min", min_fill=0.62, scale_up=False
        )
        self.assertEqual(n, 1)

    def test_wide_strip_layout_packs_horizontally(self) -> None:
        box_w = escpos.mm_to_dots(100)
        box_h = escpos.mm_to_dots(63)
        # Rotated long portrait ≈ 9:1 wide strip at full paper height.
        img = Image.new("RGB", (box_w * 6, box_h), (0, 0, 0))
        tiles, factor, (cols, rows) = imageprint.layout_for_fit_count(
            img, box_w, box_h, scale="fit", fit_count=4, allow_upscale=False
        )
        self.assertEqual(rows, 1)
        self.assertEqual(cols, 4)
        self.assertEqual(len(tiles), 4)
        self.assertLess(factor, 1.0)
        # Cross-axis fill ≈ 4/6 of full height.
        self.assertGreaterEqual(factor * box_h / box_h, 0.62 - 0.05)

    def test_min_font_size_raises_page_count(self) -> None:
        # 11pt → 6pt floor ⇒ min_scale = 6/11 ≈ 0.545; for n_full=5.67 that
        # needs ≥ ceil(0.545*5.67)=4 pages (same as min_fill=0.62 here).
        page_w, page_h = 63.0, 100.0
        content_w, content_h = 63.0, 63.0 * 9.0
        floor = imageprint.min_scale_for_font(6.0, base_font_pt=11.0)
        self.assertAlmostEqual(floor, 6.0 / 11.0, places=4)
        n = imageprint.resolve_fit_count(
            content_w,
            content_h,
            page_w,
            page_h,
            mode="min",
            min_fill=0.3,  # fill alone would allow fewer pages
            min_scale=floor,
            scale_up=False,
        )
        self.assertGreaterEqual(n, 4)

    def test_layout_respects_min_scale_floor(self) -> None:
        box_w = escpos.mm_to_dots(100)
        box_h = escpos.mm_to_dots(63)
        img = Image.new("RGB", (box_w * 10, box_h), (0, 0, 0))
        _tiles, factor, _grid = imageprint.layout_for_fit_count(
            img,
            box_w,
            box_h,
            scale="fit",
            fit_count=2,
            allow_upscale=False,
            min_scale=0.5,
        )
        self.assertGreaterEqual(factor, 0.5 - 1e-9)


if __name__ == "__main__":
    unittest.main()
