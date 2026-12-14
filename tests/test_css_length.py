# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unittest

from aclib import imageprint


class CssLengthTests(unittest.TestCase):
    def test_default_unit_mm(self) -> None:
        self.assertAlmostEqual(imageprint.parse_length_mm("2"), 2.0)
        self.assertAlmostEqual(imageprint.parse_length_mm("2mm"), 2.0)

    def test_absolute_units(self) -> None:
        self.assertAlmostEqual(imageprint.parse_length_mm("1cm"), 10.0)
        self.assertAlmostEqual(imageprint.parse_length_mm("1in"), 25.4)
        self.assertAlmostEqual(imageprint.parse_length_mm("72pt"), 25.4)
        self.assertAlmostEqual(imageprint.parse_length_mm("96px"), 25.4)

    def test_em_and_percent(self) -> None:
        # 1em at 11pt → 11 * 25.4/72 mm
        self.assertAlmostEqual(
            imageprint.parse_length_mm("1em", font_pt=11.0),
            11.0 * 25.4 / 72.0,
        )
        self.assertAlmostEqual(
            imageprint.parse_length_mm("10%", ref_mm=100.0), 10.0
        )
        with self.assertRaises(ValueError):
            imageprint.parse_length_mm("10%")

    def test_font_size_default_pt(self) -> None:
        self.assertAlmostEqual(imageprint.parse_length_pt("11"), 11.0)
        self.assertAlmostEqual(imageprint.parse_length_pt("11pt"), 11.0)
        self.assertAlmostEqual(imageprint.parse_length_pt("1pc"), 12.0)
        self.assertAlmostEqual(imageprint.parse_length_pt(None, default=6.0), 6.0)

    def test_margin_css_shorthand(self) -> None:
        m = imageprint.MarginsMm.parse("2")
        self.assertEqual((m.top, m.right, m.bottom, m.left), (2, 2, 2, 2))
        m = imageprint.MarginsMm.parse("2,4")
        self.assertEqual((m.top, m.right, m.bottom, m.left), (2, 4, 2, 4))
        m = imageprint.MarginsMm.parse("1,2,3")
        self.assertEqual((m.top, m.right, m.bottom, m.left), (1, 2, 3, 2))
        m = imageprint.MarginsMm.parse("1,2,3,4")
        self.assertEqual((m.top, m.right, m.bottom, m.left), (1, 2, 3, 4))
        m = imageprint.MarginsMm.parse("2mm, 1em", font_pt=11.0)
        self.assertAlmostEqual(m.top, 2.0)
        self.assertAlmostEqual(m.left, 11.0 * 25.4 / 72.0)
        m = imageprint.MarginsMm.parse("5%", ref_mm=80.0)
        self.assertAlmostEqual(m.top, 4.0)


if __name__ == "__main__":
    unittest.main()
