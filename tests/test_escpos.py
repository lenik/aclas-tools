# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unittest

from aclib import escpos


class TestEscpos(unittest.TestCase):
    def test_mm_to_dots(self) -> None:
        self.assertEqual(escpos.mm_to_dots(25.4), 203)
        self.assertEqual(escpos.mm_to_dots(60), 480)

    def test_parse_paper_width_mm(self) -> None:
        self.assertEqual(escpos.parse_paper_width_reply(b"\x1f60"), 60)
        self.assertEqual(escpos.parse_paper_width_reply(b"\x1f600"), 60)
        self.assertEqual(escpos.parse_paper_width_reply(b"xx58yy"), 58)
        self.assertEqual(escpos.parse_paper_width_reply(b""), 60)

    def test_wifi_password(self) -> None:
        self.assertEqual(
            escpos.wifi_payload_password("WIFI:T:WPA;S:Home;P:se\\;cret;;"),
            "se;cret",
        )
        self.assertIsNone(escpos.wifi_payload_password("WIFI:T:nopass;S:Open;;"))

    def test_assert_job_blocks_epson_gs_e_and_gs_k(self) -> None:
        escpos.assert_job_commands(b"\x1b\x40\x1d\x76\x30")  # ok
        with self.assertRaises(ValueError):
            escpos.assert_job_commands(escpos.init() + escpos.query_paper_width())
        with self.assertRaises(ValueError):
            escpos.assert_job_commands(escpos.qr_model())

    def test_qr_job_uses_raster_not_gs_k(self) -> None:
        try:
            import qrcode  # noqa: F401
        except ImportError:  # pragma: no cover
            self.skipTest("python-qrcode not installed")
        job = escpos.build_wifi_qr_label(
            "Demo",
            "WIFI:T:WPA;S:Demo;P:abc123;;",
            paper_width_mm=60,
            large=True,
        )
        self.assertTrue(job.startswith(b"\x1b\x40"))
        self.assertNotIn(b"\x1d\x28\x6b", job)  # no native GS ( k
        self.assertIn(b"\x1d\x76\x30", job)  # GS v 0 raster QR
        self.assertIn(b"\x1d\x56\x41", job)  # GS V 65
        self.assertIn("Demo".encode("gb18030"), job)
        escpos.assert_job_commands(job)

    def test_check_qr_store_length(self) -> None:
        payload = b"hello"
        store = escpos.qr_store(payload)
        # header 1d 28 6b pl ph + 31 50 30 + payload
        self.assertEqual(store[0:3], b"\x1d\x28\x6b")
        plen = store[3] | (store[4] << 8)
        self.assertEqual(plen, 3 + len(payload))
        self.assertEqual(store[5:8], bytes([0x31, 0x50, 0x30]))


def _walk_raster_job(job: bytes) -> dict:
    """Tally ESC J feed units, GS v 0 rows/widths and GS V cuts in *job*."""
    i = 0
    feed = 0
    rows = 0
    widths: set[int] = set()
    cuts = 0
    blocks = 0
    while i < len(job):
        if job[i : i + 2] == b"\x1b\x40":
            i += 2
        elif job[i : i + 2] == b"\x1d\x50":
            i += 4
        elif job[i : i + 2] == b"\x1b\x61":
            i += 3
        elif job[i : i + 2] == b"\x1d\x21":
            i += 3
        elif job[i : i + 2] == b"\x1b\x4a":
            feed += job[i + 2]
            i += 3
        elif job[i : i + 3] == b"\x1d\x76\x30":
            xb = job[i + 4] | (job[i + 5] << 8)
            h = job[i + 6] | (job[i + 7] << 8)
            widths.add(xb)
            rows += h
            blocks += 1
            i += 8 + xb * h
        elif job[i : i + 3] == b"\x1d\x56\x41":
            cuts += 1
            i += 4
        elif job[i : i + 3] == b"\x1d\x56\x00":
            cuts += 1
            i += 3
        elif job[i] == 0x0A:
            # LF before GS V — required BOL after GS v 0 on LPBCCFN
            i += 1
        elif 0x20 <= job[i] <= 0x7E:
            # glyph trailer space/text before LF (pre-refactor ncs style)
            i += 1
        else:
            raise AssertionError(f"unexpected byte {job[i]:#x} at {i}")
    return {"feed": feed, "rows": rows, "widths": widths, "cuts": cuts, "blocks": blocks}


class _Plan:
    def __init__(
        self,
        x: int,
        y: int,
        copies: int = 1,
        *,
        top_mm: float = 0.0,
        bottom_mm: float = 0.0,
    ) -> None:
        self.placed_x_dots = x
        self.placed_y_dots = y
        self.copies = copies
        self.margins = type(
            "M", (), {"top": top_mm, "bottom": bottom_mm, "left": 0.0, "right": 0.0}
        )()
        self.label_h_mm = 0.0


class TestRaster(unittest.TestCase):
    def setUp(self) -> None:
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover
            self.skipTest("Pillow not installed")
        self.Image = Image

    def test_paper_geometry_default_square(self) -> None:
        geo = escpos.PaperGeometry()
        self.assertEqual(geo.width_mm, 60.0)
        self.assertEqual(geo.height_mm, geo.width_mm)
        self.assertFalse(geo.continuous)
        self.assertEqual(escpos.DPI, escpos.HEAD_DPI)

    def test_continuous_sizes_to_content_not_layout_height(self) -> None:
        geo = escpos.PaperGeometry(60, escpos.CONTINUOUS_LAYOUT_HEIGHT_MM, continuous=True)
        mono = self.Image.new("1", (100, 50), 0)
        plan = _Plan(10, 9999, top_mm=2.0, bottom_mm=2.0)
        job = escpos.build_raster_job(mono, geo, plan, post="cut")
        info = _walk_raster_job(job)
        mt = escpos.mm_to_dots(2.0)
        mb = escpos.mm_to_dots(2.0)
        # trim_whitespace may pad ±2px around the ink bbox
        self.assertGreaterEqual(info["rows"], 50)
        self.assertLess(info["rows"], 80)
        cut_feed = escpos.mm_to_dots(escpos.MARGIN_MM)
        # top margin ESC J only; bottom is GS V 65 feed
        self.assertEqual(info["feed"], mt)
        self.assertEqual(info["cuts"], 1)
        self.assertTrue(
            job.endswith(bytes([0x0A, 0x1D, 0x56, 0x41, cut_feed & 0xFF])),
            f"expected LF+GS V 65 {cut_feed}, tail={job[-5:].hex()}",
        )
        self.assertLess(plan.label_h_mm, 20.0)

    def test_continuous_trims_virtual_page_whitespace(self) -> None:
        geo = escpos.PaperGeometry(60, escpos.CONTINUOUS_LAYOUT_HEIGHT_MM, continuous=True)
        page_h = escpos.mm_to_dots(escpos.CONTINUOUS_LAYOUT_HEIGHT_MM)
        page_w = escpos.mm_to_dots(60)
        mono = self.Image.new("1", (page_w, page_h), 255)
        mono.paste(0, (40, 10, 200, 80))
        plan = _Plan(0, 0)
        job = escpos.build_raster_job(mono, geo, plan, post="none")
        info = _walk_raster_job(job)
        self.assertLess(info["rows"], 200)
        self.assertLess(plan.label_h_mm, 30.0)

    def test_raster_gs_v0_header(self) -> None:
        img = self.Image.new("1", (12, 3), 0)
        cmd = escpos.raster_gs_v0(img)
        self.assertEqual(cmd[:8], bytes([0x1D, 0x76, 0x30, 0, 2, 0, 3, 0]))
        self.assertEqual(cmd[8:], b"\xff\xf0" * 3)

    def test_job_fills_page_height_and_width(self) -> None:
        geo = escpos.PaperGeometry(60, 40)
        page_w = escpos.mm_to_dots(60)
        page_h = escpos.mm_to_dots(40)
        mono = self.Image.new("1", (100, 50), 0)
        job = escpos.build_raster_job(mono, geo, _Plan(30, 70))
        # ESC @ only — GS P / ESC a print as unsupported on LPBCCFN.
        self.assertTrue(job.startswith(b"\x1b\x40"))
        self.assertNotIn(b"\x1d\x50", job[:8])
        self.assertNotIn(b"\x1b\x61", job[:8])
        info = _walk_raster_job(job)
        self.assertEqual(info["rows"], 50)
        # post=cut: bottom blank not ESC J'd (GS V 65 n carries bottom margin)
        self.assertEqual(info["feed"], 70)
        self.assertEqual(info["widths"], {(page_w + 7) // 8})
        self.assertEqual(info["cuts"], 1)

    def test_left_offset_is_white_padding(self) -> None:
        geo = escpos.PaperGeometry(60, 10)
        mono = self.Image.new("1", (8, 1), 0)
        job = escpos.build_raster_job(mono, geo, _Plan(16, 0), post="none")
        start = job.index(b"\x1d\x76\x30")
        xb = job[start + 4]
        row = job[start + 8 : start + 8 + xb]
        self.assertEqual(row[:3], b"\x00\x00\xff")
        self.assertEqual(set(row[3:]), {0})

    def test_bands_copies_and_post(self) -> None:
        geo = escpos.PaperGeometry(60, 60)
        page_h = escpos.mm_to_dots(60)
        mono = self.Image.new("1", (480, page_h), 0)
        job = escpos.build_raster_job(mono, geo, _Plan(0, 0, copies=3), band_rows=100)
        info = _walk_raster_job(job)
        self.assertEqual(info["cuts"], 3)
        self.assertEqual(info["rows"], page_h * 3)
        self.assertEqual(info["blocks"], 3 * -(-page_h // 100))
        none = escpos.build_raster_job(mono, geo, _Plan(0, 0), post="none")
        self.assertEqual(_walk_raster_job(none)["cuts"], 0)
        with self.assertRaises(ValueError):
            escpos.build_raster_job(mono, geo, _Plan(0, 0), post="tear")  # type: ignore[arg-type]

    def test_overlay_debug_marks_corners(self) -> None:
        img = self.Image.new("1", (80, 60), 255)
        escpos.overlay_debug_marks(img, 7)
        inl, inr, intop, inbot = escpos.debug_frame_insets_dots()
        inl = min(inl, (80 - 4) // 2)
        inr = min(inr, (80 - 4) // 2)
        intop = min(intop, (60 - 4) // 2)
        inbot = min(inbot, (60 - 4) // 2)
        self.assertEqual(img.getpixel((inl, intop)), 0)
        self.assertEqual(img.getpixel((79 - inr, 59 - inbot)), 0)
        # Top inset 0 → TL corner is on the image edge (still black).
        if intop == 0 and inl == 0:
            self.assertEqual(img.getpixel((0, 0)), 0)
        else:
            self.assertEqual(img.getpixel((0, 0)), 255)
        self.assertEqual(img.getpixel((40, 30)), 255)

    def test_debug_raster_emits_full_page_frame_and_cut(self) -> None:
        geo = escpos.PaperGeometry(60, 20)
        page_h = escpos.mm_to_dots(20)
        mono = self.Image.new("1", (40, 10), 255)
        plan = _Plan(10, 5)
        job = escpos.build_raster_job(mono, geo, plan, post="cut", debug=True)
        info = _walk_raster_job(job)
        # Debug draws the page box and emits every row so the frame is visible.
        self.assertEqual(info["rows"], page_h)
        self.assertEqual(info["feed"], 0)
        self.assertEqual(info["cuts"], 1)
        self.assertIsInstance(plan.debug_serial, int)
        cut_feed = escpos.mm_to_dots(escpos.MARGIN_MM)
        self.assertTrue(
            job.endswith(bytes([0x0A, 0x1D, 0x56, 0x41, cut_feed & 0xFF])),
            job[-8:].hex(),
        )
        prev = plan.preview_mono
        assert prev is not None
        self.assertEqual(prev.size, (escpos.mm_to_dots(60), page_h))
        ink = sum(
            1
            for y in range(prev.size[1])
            for x in range(prev.size[0])
            if prev.getpixel((x, y)) == 0
        )
        self.assertGreater(ink, 20)


if __name__ == "__main__":
    unittest.main()
