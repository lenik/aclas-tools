# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Checkout / wheel stub when Meson has not put build/aclib on sys.path yet.

Installed Meson trees use the configured copy from ``_version.py.in``.
Wheel / pip installs resolve via importlib.metadata.
"""

from __future__ import annotations

from pathlib import Path

__version__ = "0.0.0"

try:
    from importlib.metadata import version as _pkg_version

    __version__ = _pkg_version("aclas-tools")
except Exception:
    _root_version = Path(__file__).resolve().parents[2] / "VERSION"
    try:
        _text = _root_version.read_text(encoding="utf-8").strip()
    except OSError:
        _text = ""
    if _text:
        __version__ = _text.splitlines()[0].strip().lstrip("v")
