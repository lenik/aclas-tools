# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Version reporting for ``aclas version`` / ``--version``."""

from __future__ import annotations

import importlib
import importlib.metadata
import sys
from typing import Any, Optional

from ._version import __version__ as _ACLAS_VERSION


def package_version() -> str:
    """aclas-tools version: dist metadata, then Meson-substituted module."""
    for name in ("aclas-tools", "aclib"):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    return _ACLAS_VERSION


def _dist_version(*names: str) -> Optional[str]:
    for name in names:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return None


def _module_version(module_name: str, *, attr: str = "__version__") -> Optional[str]:
    try:
        mod = importlib.import_module(module_name)
    except ImportError:
        return None
    ver = getattr(mod, attr, None)
    if ver is not None and str(ver).strip():
        return str(ver).strip()
    return None


def _labelutils_version() -> Optional[str]:
    """labelutils ``__version__`` (Meson-substituted when installed)."""
    ver = _module_version("labelutils")
    if ver:
        return ver
    return _dist_version("labelutils", "python3-labelutils")


def _component(
    key: str,
    *,
    required: bool,
    version: Optional[str],
) -> dict[str, Any]:
    return {
        "name": key,
        "version": version,
        "required": required,
        "available": version is not None,
    }


def collect_version_info() -> dict[str, Any]:
    """Structured version payload for text / JSON output."""
    components = [
        _component("labelutils", required=True, version=_labelutils_version()),
        _component(
            "Pillow",
            required=True,
            version=_dist_version("Pillow", "pillow") or _module_version("PIL"),
        ),
        _component(
            "qrcode",
            required=True,
            version=_dist_version("qrcode") or _module_version("qrcode"),
        ),
        _component(
            "weasyprint",
            required=False,
            version=_dist_version("weasyprint") or _module_version("weasyprint"),
        ),
        _component(
            "PyMuPDF",
            required=False,
            version=_dist_version("PyMuPDF", "pymupdf")
            or _module_version("fitz")
            or _module_version("fitz", attr="VersionBind"),
        ),
        _component(
            "Markdown",
            required=False,
            version=_dist_version("Markdown", "markdown") or _module_version("markdown"),
        ),
        _component(
            "python-docx",
            required=False,
            version=_dist_version("python-docx") or _module_version("docx"),
        ),
    ]
    return {
        "aclas": package_version(),
        "python": sys.version.split()[0],
        "components": components,
    }


def format_version_text(info: dict[str, Any]) -> str:
    lines = [
        f"aclas {info['aclas']}",
        f"Python   {info['python']}",
    ]
    for c in info["components"]:
        name = c["name"]
        ver = c["version"]
        if ver:
            lines.append(f"{name:<10} {ver}")
        elif c["required"]:
            lines.append(f"{name:<10} (not installed)")
        else:
            lines.append(f"{name:<10} (optional, not installed)")
    return "\n".join(lines) + "\n"
