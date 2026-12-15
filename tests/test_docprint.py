# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aclib import docprint, escpos, imageprint

try:
    import weasyprint  # noqa: F401

    _HAS_WEASYPRINT = True
except (ImportError, OSError):
    _HAS_WEASYPRINT = False

try:
    import fitz  # noqa: F401  — PyMuPDF

    _HAS_FITZ = True
except ImportError:
    _HAS_FITZ = False

try:
    import markdown  # noqa: F401

    _HAS_MARKDOWN = True
except ImportError:
    _HAS_MARKDOWN = False

# Doc→PDF→raster needs both WeasyPrint and PyMuPDF; either may be absent in CI.
_needs_doc_render = unittest.skipUnless(
    _HAS_WEASYPRINT and _HAS_FITZ,
    "weasyprint/pymupdf not installed",
)
_needs_markdown = unittest.skipUnless(_HAS_MARKDOWN, "python-markdown not installed")

GS_V0 = b"\x1d\x76\x30"


class DocFontsTests(unittest.TestCase):
    def test_defaults_have_cjk_fallbacks(self) -> None:
        fonts = docprint.DocFonts()
        self.assertIn("Noto Sans CJK SC", fonts.sans)
        self.assertIn("Noto Serif CJK", fonts.serif)
        self.assertIn("Fira Code", fonts.mono)
        self.assertEqual(fonts.family, "")
        self.assertEqual(fonts.size_pt, imageprint.DEFAULT_DOC_BODY_FONT_PT)
        self.assertIn("Noto Sans CJK SC", fonts.body_stack())
        self.assertIn("Fira Code", fonts.mono_stack())

    def test_clamp_restores_blank_stacks_and_floors_sizes(self) -> None:
        fonts = docprint.DocFonts(
            family="  ",
            sans="",
            serif=" ",
            mono="",
            size_pt=0,
            line_height=0.2,
        ).clamp()
        self.assertEqual(fonts.family, "")
        from labelutils.docfonts import format_font_stack

        self.assertEqual(fonts.sans, format_font_stack(docprint.DEFAULT_FONT_SANS))
        self.assertEqual(fonts.serif, format_font_stack(docprint.DEFAULT_FONT_SERIF))
        self.assertEqual(fonts.mono, format_font_stack(docprint.DEFAULT_FONT_MONO))
        self.assertEqual(fonts.size_pt, 1.0)
        self.assertEqual(fonts.line_height, 1.0)

    def test_family_appended_as_fallback(self) -> None:
        fonts = docprint.DocFonts(
            family="Last Resort",
            sans="Foo Sans",
            serif="Foo Serif",
            mono="Foo Mono",
        ).clamp()
        self.assertEqual(fonts.body, "sans")
        self.assertEqual(fonts.body_stack(), "'Foo Sans', 'Last Resort'")
        self.assertEqual(fonts.serif_stack(), "'Foo Serif', 'Last Resort'")
        self.assertEqual(fonts.mono_stack(), "'Foo Mono', 'Last Resort'")

    def test_body_role_serif_and_mono(self) -> None:
        serif = docprint.DocFonts(
            sans="Foo Sans", serif="Foo Serif", mono="Foo Mono", body="serif"
        ).clamp()
        self.assertEqual(serif.body_stack(), "'Foo Serif'")
        mono = docprint.DocFonts(
            sans="Foo Sans", serif="Foo Serif", mono="Foo Mono", body="mono"
        ).clamp()
        self.assertEqual(mono.body_stack(), "'Foo Mono'")

    def test_html_wrap_uses_fonts(self) -> None:
        html = docprint._html_wrap(
            "<p>x</p>",
            page_w_mm=60,
            page_h_mm=60,
            fonts=docprint.DocFonts(
                sans="Foo Sans",
                serif="Foo Serif",
                mono="Foo Mono",
                family="Fallback",
                size_pt=8,
                line_height=1.5,
            ),
        )
        self.assertIn("font-family:'Foo Sans', 'Fallback'", html)
        self.assertIn("font-family:'Foo Mono', 'Fallback'", html)
        self.assertIn("font-family:'Foo Serif', 'Fallback'", html)
        self.assertIn("font-size:8pt", html)
        self.assertIn("line-height:1.5", html)
        self.assertIn("size:60mm 60mm", html)

    def test_min_scale_for_font(self) -> None:
        self.assertAlmostEqual(imageprint.min_scale_for_font(6.0), 6.0 / 11.0)
        self.assertEqual(imageprint.min_scale_for_font(20.0), 1.0)


class DocPrintTests(unittest.TestCase):
    def test_classify(self) -> None:
        imgs, docs, unk = docprint.classify_inputs(["a.png", "b.PDF", "c.md", "d.xyz"])
        self.assertEqual([p.suffix.lower() for p in imgs], [".png"])
        self.assertEqual(sorted(p.suffix.lower() for p in docs), [".md", ".pdf"])
        self.assertEqual([p.suffix for p in unk], [".xyz"])

    def test_looks_like_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            txt = Path(td) / "README"
            txt.write_text("hello 你好\n", encoding="utf-8")
            gbk = Path(td) / "NOTES"
            gbk.write_bytes("中文".encode("gb18030"))
            binary = Path(td) / "blob"
            binary.write_bytes(b"\x89PNG\r\n\x1a\n\0\0")
            self.assertTrue(docprint.looks_like_text(txt))
            self.assertTrue(docprint.looks_like_text(gbk))
            self.assertFalse(docprint.looks_like_text(binary))
            self.assertFalse(docprint.looks_like_text(Path(td) / "missing"))

    @_needs_markdown
    def test_markdown_tasklist_checkboxes(self) -> None:
        html = docprint._md_to_html("## T\n- [ ] open\n- [x] done\n- [X] DONE\n", "t")
        self.assertEqual(html.count('<li class="task-list-item">'), 3)
        self.assertIn("task-list-indicator", html)

    @_needs_doc_render
    def test_txt_fit_one_page(self) -> None:
        geo = escpos.PaperGeometry(width_mm=60, height_mm=40)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "note.txt"
            path.write_text("Hello aclas\nLine 2\n" * 3, encoding="utf-8")
            jobs = docprint.render_document_pages(
                path,
                geo,
                scale="fit",
                fit="contain",
                scale_up=True,
                fit_count=1,
                dither="threshold",
                margins=imageprint.MarginsMm(2, 2, 2, 2),
            )
        self.assertEqual(len(jobs), 1)
        job, plan = jobs[0]
        self.assertIn(GS_V0, job)
        # GS V 65 needs non-zero feed (MARGIN_MM) for linerless cutters.
        cut_feed = escpos.mm_to_dots(escpos.MARGIN_MM) & 0xFF
        self.assertTrue(job.endswith(bytes([0x1D, 0x56, 0x41, cut_feed])))
        self.assertEqual(plan.page_count, 1)

    @_needs_doc_render
    def test_md_fit_min_paginates_long_doc(self) -> None:
        """Default fit-count=min: long docs use several pages, not a hairline."""
        geo = escpos.PaperGeometry()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "n.md"
            path.write_text("# Hi\n\n" + ("line\n" * 40), encoding="utf-8")
            jobs = docprint.render_document_pages(
                path, geo, scale="fit", fit="contain", dither="threshold"
            )
        self.assertGreaterEqual(len(jobs), 2)
        self.assertEqual(jobs[0][1].page_count, len(jobs))

    @_needs_doc_render
    def test_square_page_not_rotated(self) -> None:
        geo = escpos.PaperGeometry()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "n.md"
            path.write_text("# Title\n\nshort note\n", encoding="utf-8")
            jobs = docprint.render_document_pages(path, geo, scale="none")
        self.assertEqual(len(jobs), 1)
        plan = jobs[0][1]
        self.assertFalse(plan.rotated)
        self.assertEqual(plan.orientation, "portrait")

    @_needs_doc_render
    def test_extensionless_text_via_doc_type(self) -> None:
        geo = escpos.PaperGeometry()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "README"
            path.write_text("plain text 中文\n", encoding="utf-8")
            jobs = docprint.render_document_pages(path, geo, doc_type=".txt")
        self.assertGreaterEqual(len(jobs), 1)
        self.assertIn(GS_V0, jobs[0][0])


if __name__ == "__main__":
    unittest.main()
