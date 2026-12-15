# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Version reporting for ``aclas version`` / ``--version``."""

from __future__ import annotations

import importlib
import importlib.metadata
import sys
from pathlib import Path
from typing import Any, Optional


def _read_version_file(path: Path) -> Optional[str]:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    return text.splitlines()[0].strip().lstrip("v")


def package_version() -> str:
    """aclas-tools version: installed dist, then VERSION file, then constant."""
    for name in ("aclas-tools", "aclib"):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass

    here = Path(__file__).resolve()
    for candidate in (
        here.parents[2] / "VERSION",  # src/aclib → repo root
        here.parents[1] / "VERSION",
    ):
        ver = _read_version_file(candidate)
        if ver:
            return ver

    from . import __version__ as fallback

    return fallback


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
    """Prefer importable module / its VERSION file over stale packaged metadata."""
    try:
        mod = importlib.import_module("labelutils")
    except ImportError:
        return _dist_version("labelutils", "python3-labelutils")

    ver = getattr(mod, "__version__", None)
    # Workspace checkout: labelutils/src/labelutils → ../../VERSION
    mod_file = getattr(mod, "__file__", None)
    if mod_file:
        root_version = Path(mod_file).resolve().parents[2] / "VERSION"
        file_ver = _read_version_file(root_version)
        if file_ver:
            # Prefer VERSION when present (often ahead of __version__ constant).
            return file_ver
    if ver is not None and str(ver).strip():
        return str(ver).strip()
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
