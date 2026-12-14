#!/usr/bin/python3
# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""aclas — multi-model Aclas ESC/POS label printer control CLI."""

from __future__ import annotations

import sys
from pathlib import Path


def _ensure_import_path() -> None:
    """Make `aclib` importable from a source/build tree; else use site-packages."""
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "src",  # build/aclas → ../src
        here,  # src/aclas.py
    ]
    for c in candidates:
        if (c / "aclib").is_dir():
            sys.path.insert(0, str(c))
            return


_ensure_import_path()

from aclib.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
