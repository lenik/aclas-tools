#!/usr/bin/python3
# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""aclas — multi-model Aclas ESC/POS label printer control CLI."""

from __future__ import annotations

import sys
from pathlib import Path


def _ensure_import_path() -> None:
    """Make `aclib` (and workspace `labelutils`) importable from source/build.

    Prefer ``build/aclib`` (Meson-substituted ``_version.py``) over ``src``.
    Packaged installs rely on site-packages when this tree layout is absent.
    """
    here = Path(__file__).resolve().parent
    if here.name in ("src", "build"):
        repo = here.parent
    elif (here / "src" / "aclib").is_dir():
        repo = here
    else:
        return

    for root in (repo / "build", repo / "src"):
        if (root / "aclib").is_dir():
            sys.path.insert(0, str(root))
            break
    else:
        return

    # Sibling checkout: <workspace>/labelutils/src next to this repo.
    labelutils_src = repo.parent / "labelutils" / "src"
    if (labelutils_src / "labelutils").is_dir():
        sys.path.insert(0, str(labelutils_src))


_ensure_import_path()

from aclib.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
