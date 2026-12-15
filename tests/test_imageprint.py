# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from aclib import escpos, imageprint

GS_V0 = b"\x1d\x76\x30"
CUT_FEED = b"\x1d\x56\x41"


class ImagePrintTests(unittest.TestCase):
    def test_default_orientation_from_paper(self) -> None:
        self.assertEqual(imageprint.default_orientation(100, 63), "landscape")
        self.assertEqual(imageprint.default_orientation(50, 80), "portrait")

    def test_auto_orientation_square_keeps_native(self) -> None:
        self.assertTrue(imageprint.is_square_paper(60, 60))
        self.assertFalse(imageprint.is_square_paper(60, 40))
        self.assertEqual(imageprint.auto_orientation((40, 80), 60, 60), "portrait")
        self.assertEqual(imageprint.auto_orientation((80, 40), 60, 60), "landscape")
        self.assertEqual(imageprint.auto_orientation((40, 80), 60, 40), "landscape")

    def test_resolve_scale_fit(self) -> None:
        self.assertEqual(
            imageprint.resolve_scale_fit(scale=None, fit=None, default_scale="fit"),
            ("fit", "cover"),
        )
        self.assertEqual(
            imageprint.resolve_scale_fit(scale=None, fit="cover", default_scale="none"),
            ("fit", "cover"),
        )
        self.assertEqual(
            imageprint.resolve_scale_fit(scale="none", fit=None, default_scale="fit"),
            ("none", "none"),
        )

    def test_pack_bits_set_is_black(self) -> None:
        img = Image.new("1", (8, 2), 255)
        img.load()[0, 0] = 0
        data, width_bytes, height = imageprint.pack_1bit_rows(img)
        self.assertEqual((width_bytes, height), (1, 2))
        self.assertEqual(data, b"\x80\x00")

    def test_pack_pads_unused_bits_white(self) -> None:
        # width 10 → 2 bytes/row; bits 10–15 must stay clear (white).
        img = Image.new("1", (10, 1), 0)
        data, width_bytes, _h = imageprint.pack_1bit_rows(img)
        self.assertEqual(width_bytes, 2)
        self.assertEqual(data, b"\xff\xc0")

    def test_fit_fill_stretches_to_page(self) -> None:
        geo = escpos.PaperGeometry(width_mm=60, height_mm=40)
        # Default MarginsMm is 1 mm; fill targets the printable box.
        m = imageprint.MarginsMm()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sq.png"
            Image.new("RGB", (20, 20), (0, 0, 0)).save(path)
            mono, plan = imageprint.prepare_image(
                path, geo, scale="fit", fit="fill", dither="threshold"
            )
        print_w = escpos.mm_to_dots(60 - m.left - m.right)
        print_h = escpos.mm_to_dots(40 - m.top - m.bottom)
        self.assertEqual(plan.placed_w_dots, print_w)
        self.assertEqual(plan.placed_h_dots, print_h)
        self.assertEqual(mono.size, (plan.placed_w_dots, plan.placed_h_dots))
        self.assertEqual(
            (plan.placed_x_dots, plan.placed_y_dots),
            (escpos.mm_to_dots(m.left), escpos.mm_to_dots(m.top)),
        )

    def test_fit_contain_centers_raster(self) -> None:
        geo = escpos.PaperGeometry(width_mm=60, height_mm=40)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "tiny.png"
            Image.new("RGB", (10, 10), (0, 0, 0)).save(path)
            mono, plan = imageprint.prepare_image(
                path, geo, scale="fit", fit="contain", scale_up=False, dither="threshold"
            )
        label_w = escpos.mm_to_dots(60)
        label_h = escpos.mm_to_dots(40)
        self.assertEqual(mono.size, (10, 10))
        self.assertEqual(plan.placed_x_dots, (label_w - 10) // 2)
        self.assertEqual(plan.placed_y_dots, (label_h - 10) // 2)

    def test_auto_square_does_not_rotate(self) -> None:
        geo = escpos.PaperGeometry()  # 60×60 default
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "tall.png"
            Image.new("RGB", (40, 80), (0, 0, 0)).save(path)
            _mono, plan = imageprint.prepare_image(
                path, geo, orientation="auto", fit="contain", dither="threshold"
            )
        self.assertFalse(plan.rotated)
        self.assertEqual(plan.orientation, "portrait")

    def test_auto_rotates_portrait_onto_landscape_page(self) -> None:
        geo = escpos.PaperGeometry(width_mm=60, height_mm=40)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "tall.png"
            Image.new("RGB", (40, 80), (0, 0, 0)).save(path)
            _mono, plan = imageprint.prepare_image(
                path, geo, orientation="auto", fit="cover", dither="threshold"
            )
        self.assertTrue(plan.rotated)
        self.assertEqual(plan.orientation, "landscape")

    def test_forced_portrait_rotates_wide_image_on_square(self) -> None:
        geo = escpos.PaperGeometry()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "wide.png"
            Image.new("RGB", (80, 20), (128, 128, 128)).save(path)
            _mono, plan = imageprint.prepare_image(
                path, geo, orientation="portrait", dither="floyd"
            )
        self.assertTrue(plan.rotated)

    def test_build_job_is_escpos_raster(self) -> None:
        geo = escpos.PaperGeometry(width_mm=60, height_mm=40)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "t.png"
            Image.new("RGB", (40, 20), (0, 0, 0)).save(path)
            mono, plan = imageprint.prepare_image(
                path, geo, dither="threshold", copies=2
            )
            job = imageprint.build_bitmap_job(mono, geo, plan)
        self.assertTrue(job.startswith(b"\x1b\x40"))
        self.assertIn(GS_V0, job)
        self.assertEqual(job.count(CUT_FEED), 2)  # one cut per copy
        self.assertNotIn(b"BITMAP", job)

    def test_render_images_tall_on_square_paginates(self) -> None:
        geo = escpos.PaperGeometry()
        page = escpos.mm_to_dots(60)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "strip.png"
            Image.new("RGB", (page, page * 3), (0, 0, 0)).save(path)
            jobs = imageprint.render_images([path], geo, dither="threshold")
        self.assertGreaterEqual(len(jobs), 2)
        self.assertEqual(jobs[0][1].page_count, len(jobs))
        self.assertFalse(any(plan.rotated for _job, plan in jobs))


if __name__ == "__main__":
    unittest.main()
