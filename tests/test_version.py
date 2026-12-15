# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from aclib.cli import main
from aclib.versioninfo import collect_version_info, format_version_text, package_version


class VersionCommandTest(unittest.TestCase):
    def test_package_version_reads_version_file(self) -> None:
        ver = package_version()
        self.assertTrue(ver)
        self.assertRegex(ver, r"^\d+")

    def test_collect_includes_labelutils_key(self) -> None:
        info = collect_version_info()
        self.assertIn("aclas", info)
        self.assertIn("python", info)
        names = [c["name"] for c in info["components"]]
        self.assertIn("labelutils", names)
        self.assertIn("Pillow", names)
        self.assertIn("qrcode", names)
        text = format_version_text(info)
        self.assertIn("aclas ", text)
        self.assertIn("labelutils", text)

    def test_cli_version_command(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(["version"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("aclas ", text)
        self.assertIn("labelutils", text)
        self.assertIn("Pillow", text)

    def test_cli_version_json(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(["--json", "version"])
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertIn("aclas", data)
        self.assertTrue(any(c["name"] == "labelutils" for c in data["components"]))

    def test_cli_short_version_flag(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(["--version"])
        self.assertEqual(rc, 0)
        self.assertRegex(out.getvalue().strip(), r"^aclas \S+")


if __name__ == "__main__":
    unittest.main()
