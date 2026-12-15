# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aclib.cli import main
from aclib.device import DeviceInfo
from aclib.plugin import get_plugin


def _fake_lpb_device(lp_path: str = "/dev/usb/lp0") -> DeviceInfo:
    return DeviceInfo(
        lp_path=lp_path,
        sysfs="/sys/fake",
        vid=0x0483,
        pid=0x5840,
        manufacturer="Aclas",
        product="Aclas-Printer",
        serial="TEST",
        ieee1284_id="MFG:Aclas;CMD:ESC/POS;MDL:LPBCCFN;CLS:PRINTER;",
        busnum=1,
        devnum=1,
    )


def _no_env():
    return mock.patch("aclib.plugin.endpoint_from_env", return_value=None)


class TestCli(unittest.TestCase):
    def test_version(self) -> None:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--version"]), 0)

    def test_help(self) -> None:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--help"]), 0)

    def test_print_help_lists_raster_options(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = main(["print", "-h"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        for opt in (
            "--fit-count",
            "--min-fill",
            "--min-font-size",
            "--sans",
            "--serif",
            "--monospace",
            "-M",
            "--font-family",
            "--font-sans",
            "--font-serif",
            "--font-mono",
            "--font-size",
            "--font-weight",
            "--margin",
            "-m",
            "--landscape",
            "--height",
            "--debug",
        ):
            self.assertIn(opt, text)

    def test_print_preview_no_device(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = main(["--model", "lpbccfn", "print", "--preview", "--test", "--width", "60"])
        self.assertEqual(rc, 0)
        self.assertIn("bytes=", out.getvalue())

    def test_print_help_mentions_continuous_default(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = main(["print", "-h"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("continuous", text.lower())
        self.assertIn("unfixed-length", text.lower())
        self.assertIn("fit-count", text.lower())
        self.assertIn("min", text.lower())

    def test_media_help_lists_apply(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = main(["media", "-h"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("apply", text)
        self.assertIn("--continuous", text)


class TestStatusQuiet(unittest.TestCase):
    def test_status_quiet_available(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with _no_env(), mock.patch(
            "aclib.plugin.discover_devices", return_value=[_fake_lpb_device()]
        ):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(["status", "-q"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_status_quiet_unavailable(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with _no_env(), mock.patch("aclib.plugin.discover_devices", return_value=[]):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(["status", "-q"])
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")


class TestList(unittest.TestCase):
    def _run(self, argv: list[str], devices: list[DeviceInfo]) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch("aclib.commands.discover_devices", return_value=devices):
            with redirect_stdout(out):
                rc = main(argv)
        return rc, out.getvalue()

    def test_list_tsv(self) -> None:
        rc, text = self._run(["list"], [_fake_lpb_device()])
        self.assertEqual(rc, 0)
        cols = text.rstrip("\n").split("\t")
        self.assertEqual(cols[0], "/dev/usb/lp0")
        self.assertEqual(cols[1], "0483:5840")
        self.assertEqual(cols[3], "Aclas-Printer")

    def test_list_json(self) -> None:
        rc, text = self._run(["list", "-j"], [_fake_lpb_device()])
        self.assertEqual(rc, 0)
        data = json.loads(text)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["vid_pid"], "0483:5840")

    def test_list_jsonl_and_nul(self) -> None:
        rc, text = self._run(
            ["list", "--jsonl", "-0"], [_fake_lpb_device(), _fake_lpb_device("/dev/usb/lp1")]
        )
        self.assertEqual(rc, 0)
        parts = text.split("\0")
        self.assertEqual(parts[-1], "")
        objs = [json.loads(p) for p in parts[:-1]]
        self.assertEqual([o["lp_path"] for o in objs], ["/dev/usb/lp0", "/dev/usb/lp1"])

    def test_list_json_nul(self) -> None:
        rc, text = self._run(["list", "-j", "-0"], [_fake_lpb_device()])
        self.assertEqual(rc, 0)
        self.assertTrue(text.endswith("\0"))
        self.assertEqual(len(json.loads(text[:-1])), 1)

    def test_list_unavailable_json(self) -> None:
        rc, text = self._run(["list", "-j"], [])
        self.assertEqual(rc, 1)
        self.assertEqual(text.strip(), "[]")

    def test_list_unavailable_tsv(self) -> None:
        rc, text = self._run(["list"], [])
        self.assertEqual(rc, 1)
        self.assertEqual(text, "")

    def test_list_device_filter(self) -> None:
        rc, text = self._run(
            ["--device", "/dev/usb/lp1", "list", "-j"],
            [_fake_lpb_device(), _fake_lpb_device("/dev/usb/lp1")],
        )
        self.assertEqual(rc, 0)
        self.assertEqual([d["lp_path"] for d in json.loads(text)], ["/dev/usb/lp1"])


class TestPrintRaster(unittest.TestCase):
    def _print(
        self, argv: list[str], *, cache_home: str | None = None
    ) -> tuple[int, str, str, mock.MagicMock]:
        plugin = get_plugin("lpbccfn")
        fake_dev = mock.MagicMock()
        fake_dev.__enter__ = mock.Mock(return_value=fake_dev)
        fake_dev.__exit__ = mock.Mock(return_value=False)
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            xdg = cache_home or td
            with mock.patch.dict("os.environ", {"XDG_CACHE_HOME": xdg}), mock.patch(
                "aclib.commands.pick_device_and_model",
                return_value=(_fake_lpb_device(), plugin),
            ), mock.patch.object(plugin, "open_device", return_value=fake_dev), mock.patch(
                "aclib.models.lpbccfn.cups_mod.find_aclas_queue", return_value=None
            ), _no_env(), mock.patch(
                "aclib.models.lpbccfn.endpoint_from_env", return_value=None
            ), mock.patch("aclib.models.lpbccfn.time.sleep"):
                with redirect_stdout(out), redirect_stderr(err):
                    rc = main(argv)
        return rc, out.getvalue(), err.getvalue(), fake_dev

    @staticmethod
    def _written(dev: mock.MagicMock) -> bytes:
        return b"".join(c[0][0] for c in dev.write.call_args_list)

    def test_preview_image_reports_plan_without_sending(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pic.png"
            Image.new("RGB", (120, 60), (40, 40, 40)).save(path)
            with mock.patch("labelutils.preview.open_preview_file"):
                rc, out, err, dev = self._print(
                    ["print", "--preview", "--width", "60", "--height", "40", str(path)]
                )
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("no print", out)
        self.assertIn("paper: 60x40mm", out)
        self.assertIn("raster:", out)
        self.assertIn("preview:", err)
        self.assertTrue(err.strip().endswith(".pdf") or ".pdf" in err)
        dev.write.assert_not_called()
        dev.transact.assert_not_called()

    def test_preview_output_prefix_writes_pdfs(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pic.png"
            Image.new("RGB", (80, 120), (0, 0, 0)).save(path)
            prefix = str(Path(td) / "out")
            rc, out, err, dev = self._print(
                [
                    "print",
                    "--preview",
                    "-o",
                    prefix,
                    "--width",
                    "60",
                    "--height",
                    "40",
                    str(path),
                ]
            )
            self.assertEqual(rc, 0, msg=err)
            pdfs = sorted(Path(td).glob("out_*.pdf"))
            self.assertGreaterEqual(len(pdfs), 1)
            self.assertTrue(pdfs[0].stat().st_size > 0)
            self.assertIn(str(pdfs[0]), err)
        dev.write.assert_not_called()

    def test_image_print_writes_raster_payload(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pic.png"
            Image.new("RGB", (60, 60), (0, 0, 0)).save(path)
            rc, _out, err, dev = self._print(
                ["print", "--width", "60", "-n", "2", "--dither", "threshold", str(path)]
            )
        self.assertEqual(rc, 0, msg=err)
        payload = self._written(dev)
        self.assertTrue(payload.startswith(b"\x1b\x40"))
        self.assertIn(b"\x1d\x76\x30", payload)
        self.assertEqual(payload.count(b"\x1d\x56\x41"), 2)
        # body then cut are separate usblp writes
        self.assertGreaterEqual(dev.write.call_count, 2)

    def test_unsupported_binary_file_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "blob.bin"
            path.write_bytes(b"\0\1\2\3")
            rc, _out, err, dev = self._print(["print", "--width", "60", str(path)])
        self.assertEqual(rc, 2)
        self.assertIn("unsupported file type", err)
        dev.write.assert_not_called()

    def test_text_flag_keeps_glyph_path(self) -> None:
        rc, _out, err, dev = self._print(["print", "--width", "60", "--text", "Hello"])
        self.assertEqual(rc, 0, msg=err)
        payload = self._written(dev)
        self.assertIn(b"Hello", payload)
        self.assertNotIn(b"\x1d\x76\x30", payload)

    def test_test_label_uses_raster_qr(self) -> None:
        try:
            import qrcode  # noqa: F401
        except ImportError:  # pragma: no cover
            self.skipTest("python-qrcode not installed")
        rc, _out, err, dev = self._print(["print", "--width", "60", "--test"])
        self.assertEqual(rc, 0, msg=err)
        payload = self._written(dev)
        self.assertIn(b"\x1d\x76\x30", payload)
        self.assertNotIn(b"\x1d\x28\x6b", payload)

    def test_raw_command_flag_does_not_clobber_subcommand(self) -> None:
        plugin = get_plugin("lpbccfn")
        fake_dev = mock.MagicMock()
        fake_dev.__enter__ = mock.Mock(return_value=fake_dev)
        fake_dev.__exit__ = mock.Mock(return_value=False)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch(
            "aclib.commands.pick_device_and_model",
            return_value=(_fake_lpb_device(), plugin),
        ), mock.patch.object(plugin, "open_device", return_value=fake_dev), mock.patch(
            "aclib.models.lpbccfn.cups_mod.find_aclas_queue", return_value=None
        ), _no_env(), mock.patch("aclib.models.lpbccfn.endpoint_from_env", return_value=None):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(["raw", "-c", "1b 40"])
        self.assertEqual(rc, 0, msg=err)
        self.assertNotIn("unsupported", err.getvalue())
        fake_dev.write.assert_called_once()
        self.assertEqual(fake_dev.write.call_args[0][0], b"\x1b\x40")

    def test_bad_min_fill(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pic.png"
            Image.new("RGB", (10, 10)).save(path)
            rc, _out, err, _dev = self._print(
                ["print", "--preview", "--width", "60", "--min-fill", "1.5", str(path)]
            )
        self.assertEqual(rc, 2)
        self.assertIn("--min-fill", err)

    def test_nothing_to_print(self) -> None:
        rc, _out, err, _dev = self._print(["print", "--width", "60"])
        self.assertEqual(rc, 2)
        self.assertIn("--test", err)

    def test_continuous_doc_is_single_strip(self) -> None:
        """Omit --height → continuous: one page/strip, not square pagination."""
        demo = Path(__file__).resolve().parents[1] / "demo" / "todo.md"
        if not demo.is_file():
            self.skipTest("demo/todo.md missing")
        with mock.patch("labelutils.preview.open_preview_file"):
            rc, out, err, dev = self._print(
                ["print", "--preview", "--width", "60", str(demo)]
            )
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("continuous", out)
        self.assertIn("pages=1", out)
        self.assertNotIn("x5000mm", out)
        dev.write.assert_not_called()

    def test_continuous_margin_stays_single_strip(self) -> None:
        """Margins shrink the printable box; must not spill an overflow page."""
        demo = Path(__file__).resolve().parents[1] / "demo" / "todo.md"
        if not demo.is_file():
            self.skipTest("demo/todo.md missing")
        with mock.patch("labelutils.preview.open_preview_file"):
            rc, out, err, _dev = self._print(
                ["print", "--preview", "--width", "60", "--margin", "2", str(demo)]
            )
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("pages=1", out)
        self.assertIn("margins_mm: L=2", out)
        self.assertIn("continuous", out)

    def test_fixed_height_still_reported_as_page(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pic.png"
            Image.new("RGB", (60, 60), (0, 0, 0)).save(path)
            with mock.patch("labelutils.preview.open_preview_file"):
                rc, out, err, _dev = self._print(
                    [
                        "print",
                        "--preview",
                        "--width",
                        "60",
                        "--height",
                        "40",
                        str(path),
                    ]
                )
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("paper: 60x40mm", out)
        self.assertNotIn("continuous", out)


class TestMediaCache(unittest.TestCase):
    def _run(self, argv: list[str], xdg: str) -> tuple[int, str, str]:
        plugin = get_plugin("lpbccfn")
        fake_dev = mock.MagicMock()
        fake_dev.__enter__ = mock.Mock(return_value=fake_dev)
        fake_dev.__exit__ = mock.Mock(return_value=False)
        fake_dev.transact = mock.Mock(return_value=b"")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"XDG_CACHE_HOME": xdg}), mock.patch(
            "aclib.commands.pick_device_and_model",
            return_value=(_fake_lpb_device(), plugin),
        ), mock.patch.object(plugin, "open_device", return_value=fake_dev), mock.patch.object(
            plugin, "_query_width_mm", return_value=60
        ), _no_env():
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_media_apply_continuous_writes_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rc, out, err = self._run(
                ["media", "apply", "--width", "60", "--continuous"], td
            )
            self.assertEqual(rc, 0, msg=err)
            self.assertIn("continuous", out.lower())
            cache_files = list(Path(td).joinpath("aclas-tools").glob("media-*.json"))
            self.assertEqual(len(cache_files), 1)
            data = json.loads(cache_files[0].read_text(encoding="utf-8"))
            self.assertTrue(data["continuous"])
            self.assertIsNone(data["height_mm"])
            self.assertEqual(data["width_mm"], 60)

    def test_media_apply_fixed_height(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rc, out, err = self._run(
                ["media", "apply", "--width", "58", "--height", "40"], td
            )
            self.assertEqual(rc, 0, msg=err)
            self.assertIn("40", out)
            data = json.loads(
                next(Path(td).joinpath("aclas-tools").glob("media-*.json")).read_text(
                    encoding="utf-8"
                )
            )
            self.assertFalse(data["continuous"])
            self.assertEqual(data["height_mm"], 40)

    def test_print_uses_cached_continuous_media(self) -> None:
        demo = Path(__file__).resolve().parents[1] / "demo" / "todo.md"
        if not demo.is_file():
            self.skipTest("demo/todo.md missing")
        with tempfile.TemporaryDirectory() as td:
            rc, _out, err = self._run(
                ["media", "apply", "--width", "60", "--continuous"], td
            )
            self.assertEqual(rc, 0, msg=err)
            plugin = get_plugin("lpbccfn")
            fake_dev = mock.MagicMock()
            fake_dev.__enter__ = mock.Mock(return_value=fake_dev)
            fake_dev.__exit__ = mock.Mock(return_value=False)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict("os.environ", {"XDG_CACHE_HOME": td}), mock.patch(
                "aclib.commands.pick_device_and_model",
                return_value=(_fake_lpb_device(), plugin),
            ), mock.patch.object(plugin, "open_device", return_value=fake_dev), mock.patch.object(
                plugin, "_query_width_mm", return_value=None
            ), mock.patch(
                "aclib.models.lpbccfn.cups_mod.find_aclas_queue", return_value=None
            ), _no_env(), mock.patch(
                "aclib.models.lpbccfn.endpoint_from_env", return_value=None
            ), mock.patch("labelutils.preview.open_preview_file"):
                with redirect_stdout(out), redirect_stderr(err):
                    rc = main(
                        ["print", "--preview", "--margin", "2", str(demo)]
                    )
            self.assertEqual(rc, 0, msg=err.getvalue())
            text = out.getvalue()
            self.assertIn("continuous", text)
            self.assertIn("pages=1", text)


if __name__ == "__main__":
    unittest.main()
