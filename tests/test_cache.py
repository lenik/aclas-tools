# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from aclib import cache


class RecentsCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = self.enterContext(
            __import__("tempfile").TemporaryDirectory(prefix="aclas-cache-")
        )
        self.root = Path(self._tmpdir)
        self.enterContext(
            mock.patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root)})
        )

    def test_save_and_load_sorted_newest_first(self) -> None:
        cache.save_recent(model="lpbccfn", serial="AAA")
        cache.save_recent(model="lpbccfn", serial="BBB")
        recents = cache.load_recents()
        self.assertEqual(len(recents), 2)
        self.assertEqual(recents[0]["serial"], "BBB")
        self.assertEqual(recents[1]["serial"], "AAA")
        self.assertEqual(cache.load_last_model(), "lpbccfn")
        latest = cache.load_latest_recent()
        assert latest is not None
        self.assertEqual(latest["serial"], "BBB")

    def test_upsert_by_serial_moves_to_front(self) -> None:
        cache.save_recent(model="lpbccfn", serial="AAA")
        cache.save_recent(model="lpbccfn", serial="BBB")
        cache.save_recent(model="lpbccfn", serial="AAA")
        recents = cache.load_recents()
        self.assertEqual([r["serial"] for r in recents], ["AAA", "BBB"])

    def test_media_cache_via_latest_recent_serial(self) -> None:
        media = {
            "width_mm": 60.0,
            "height_mm": None,
            "continuous": True,
            "usable_for_print": True,
        }
        cache.save_media_cache(
            media, serial="ACLAS001", model="lpbccfn", source="test"
        )
        cache.save_recent(model="lpbccfn", serial="ACLAS001")
        loaded = cache.load_media_cache(model="lpbccfn")
        assert loaded is not None
        self.assertEqual(loaded["serial"], "ACLAS001")
        self.assertEqual(loaded["width_mm"], 60.0)
        self.assertTrue(loaded["continuous"])

    def test_migrates_legacy_last_model_json(self) -> None:
        d = cache.cache_dir()
        cache.save_media_cache(
            {"width_mm": 60, "continuous": True},
            serial="SER1",
            model="lpbccfn",
            source="test",
        )
        (d / "last-model.json").write_text(
            json.dumps({"saved_at": "2026-12-14T17:24:00+0800", "model": "lpbccfn"})
            + "\n",
            encoding="utf-8",
        )
        recents = cache.load_recents()
        self.assertEqual(len(recents), 1)
        self.assertEqual(recents[0]["model"], "lpbccfn")
        self.assertEqual(recents[0]["serial"], "SER1")
        self.assertFalse((d / "last-model.json").is_file())
        self.assertTrue((d / "recents.json").is_file())


if __name__ == "__main__":
    unittest.main()
