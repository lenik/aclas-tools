#!/usr/bin/python3
# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""aclas — multi-model Aclas ESC/POS label printer control CLI."""

from __future__ import annotations

import sys
from pathlib import Path


def _ensure_import_path() -> None:
    """Make `aclib` (and workspace `labelutils`) importable from source/build.

    Packaged installs rely on site-packages when this tree layout is absent.
    """
    here = Path(__file__).resolve().parent
    # src/aclas.py → repo = parent; build/aclas → repo = parent.
    if (here / "aclib").is_dir():
        repo = here.parent
        aclib_root = here
    elif (here.parent / "src" / "aclib").is_dir():
        repo = here.parent
        aclib_root = repo / "src"
    else:
        return

    sys.path.insert(0, str(aclib_root))
    # Sibling checkout: <workspace>/labelutils/src next to this repo.
    labelutils_src = repo.parent / "labelutils" / "src"
    if (labelutils_src / "labelutils").is_dir():
        sys.path.insert(0, str(labelutils_src))


_ensure_import_path()

from aclib.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
