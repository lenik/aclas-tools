# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Local media/settings cache (XDG). Width/height for models without live probe."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional


def cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        root = Path(xdg)
    else:
        root = Path.home() / ".cache"
    d = root / "aclas-tools"
    d.mkdir(parents=True, exist_ok=True)
    return d


def media_cache_path(*, serial: str = "", vid_pid: str = "", model: str = "") -> Path:
    key = serial or vid_pid or model or "default"
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)
    return cache_dir() / f"media-{safe}.json"


def _read_media_json(path: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def load_media_cache(
    *, serial: str = "", vid_pid: str = "", model: str = ""
) -> Optional[dict[str, Any]]:
    path = media_cache_path(serial=serial, vid_pid=vid_pid, model=model)
    data = _read_media_json(path) if path.is_file() else None
    if data is not None:
        return data
    # Offline / --preview: serial unknown — prefer latest recent's media file.
    if serial or vid_pid:
        return None
    want = (model or "").strip().lower()
    for recent in load_recents():
        if want and str(recent.get("model") or "").strip().lower() != want:
            continue
        recent_serial = str(recent.get("serial") or "").strip()
        if not recent_serial:
            continue
        row = _read_media_json(media_cache_path(serial=recent_serial))
        if row is not None:
            return row
    if not want:
        return None
    newest: Optional[dict[str, Any]] = None
    newest_at = ""
    for media_path in cache_dir().glob("media-*.json"):
        row = _read_media_json(media_path)
        if not row:
            continue
        if str(row.get("model") or "").strip().lower() != want:
            continue
        saved = str(row.get("saved_at") or "")
        mtime = f"{media_path.stat().st_mtime_ns:020d}"
        key = saved or mtime
        if key >= newest_at:
            newest_at = key
            newest = row
    return newest


def save_media_cache(
    media: dict[str, Any],
    *,
    serial: str = "",
    vid_pid: str = "",
    model: str = "",
    source: str = "",
) -> Path:
    """Persist trusted geometry for next-run defaults (not a substitute for live)."""
    continuous = bool(media.get("continuous"))
    height = media.get("height_mm")
    if continuous:
        height = None
    def _cal(key: str, default: Optional[float]) -> Optional[float]:
        v = media.get(key, default)
        if v is None or v == "":
            return default
        try:
            return float(v)
        except (TypeError, ValueError):
            return default

    payload = {
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": source,
        "serial": serial,
        "vid_pid": vid_pid,
        "model": model,
        "width_mm": media.get("width_mm"),
        "height_mm": height,
        "continuous": continuous,
        # Debug/print-area frame vs paper edge (mm), from live calibration.
        "calibrate_left_mm": _cal("calibrate_left_mm", None),
        "calibrate_right_mm": _cal("calibrate_right_mm", None),
        "calibrate_top_mm": _cal("calibrate_top_mm", None),
        "calibrate_bottom_mm": _cal("calibrate_bottom_mm", None),
        "calibrate_y_mm": _cal("calibrate_y_mm", None),
        # Unprintable lead after cut (head↔cutter); not a frame inset.
        "deadzone_top_mm": _cal("deadzone_top_mm", None),
    }
    path = media_cache_path(serial=serial, vid_pid=vid_pid, model=model)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def cache_geometry(cache: dict[str, Any]) -> dict[str, Any]:
    """Normalize cache row → width_mm / height_mm / continuous."""

    def f(key: str) -> Optional[float]:
        v = cache.get(key)
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    continuous = bool(cache.get("continuous"))
    height = f("height_mm")
    if continuous or height is None:
        continuous = True
        height = None
    return {
        "width_mm": f("width_mm"),
        "height_mm": height,
        "continuous": continuous,
        "calibrate_left_mm": f("calibrate_left_mm"),
        "calibrate_right_mm": f("calibrate_right_mm"),
        "calibrate_top_mm": f("calibrate_top_mm"),
        "calibrate_bottom_mm": f("calibrate_bottom_mm"),
        "calibrate_y_mm": f("calibrate_y_mm"),
        "deadzone_top_mm": f("deadzone_top_mm"),
    }


RECENTS_MAX = 32


def recents_path() -> Path:
    return cache_dir() / "recents.json"


def _legacy_last_model_path() -> Path:
    return cache_dir() / "last-model.json"


def _normalize_recent(entry: Any) -> Optional[dict[str, str]]:
    if not isinstance(entry, dict):
        return None
    model = str(entry.get("model") or "").strip().lower()
    if not model:
        return None
    return {
        "serial": str(entry.get("serial") or "").strip(),
        "model": model,
        "saved_at": str(entry.get("saved_at") or "").strip(),
    }


def _sort_recents(entries: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(
        entries,
        key=lambda e: e.get("saved_at") or "",
        reverse=True,
    )


def _migrate_legacy_last_model() -> list[dict[str, str]]:
    """One-shot: last-model.json → recents entry (serial from media-*.json)."""
    path = _legacy_last_model_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entry = _normalize_recent(data if isinstance(data, dict) else None)
    if entry is None:
        return []
    if not entry["serial"]:
        want = entry["model"]
        for media_path in cache_dir().glob("media-*.json"):
            row = _read_media_json(media_path)
            if not row:
                continue
            if str(row.get("model") or "").strip().lower() != want:
                continue
            serial = str(row.get("serial") or "").strip()
            if serial:
                entry["serial"] = serial
                break
    try:
        path.unlink()
    except OSError:
        pass
    return [entry]


def load_recents() -> list[dict[str, str]]:
    """Return recent printers sorted by ``saved_at`` (newest first)."""
    path = recents_path()
    entries: list[dict[str, str]] = []
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, list):
            for raw in data:
                entry = _normalize_recent(raw)
                if entry is not None:
                    entries.append(entry)
        elif isinstance(data, dict):
            entry = _normalize_recent(data)
            if entry is not None:
                entries.append(entry)
    elif _legacy_last_model_path().is_file():
        entries = _migrate_legacy_last_model()
        if entries:
            _write_recents(entries)
    return _sort_recents(entries)


def _write_recents(entries: list[dict[str, str]]) -> Path:
    path = recents_path()
    payload = _sort_recents(entries)[:RECENTS_MAX]
    path.write_text(
        json.dumps(payload, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def save_recent(*, model: str, serial: str = "") -> Path:
    """Record a successful use; newest entry drives offline model + media lookup."""
    name = (model or "").strip().lower()
    path = recents_path()
    if not name:
        return path
    serial = (serial or "").strip()
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    entries = [
        e
        for e in load_recents()
        if not (
            (serial and e.get("serial") == serial)
            or (not serial and not e.get("serial") and e.get("model") == name)
        )
    ]
    entries.insert(0, {"serial": serial, "model": name, "saved_at": now})
    return _write_recents(entries)


def save_last_model(model: str, *, serial: str = "") -> Path:
    """Backward-compatible alias for :func:`save_recent`."""
    return save_recent(model=model, serial=serial)


def load_latest_recent() -> Optional[dict[str, str]]:
    """Newest ``{serial, model, saved_at}`` from recents.json, if any."""
    recents = load_recents()
    return recents[0] if recents else None


def load_last_model() -> Optional[str]:
    """Return last used model name (from recents), or newest media-*.json model."""
    latest = load_latest_recent()
    if latest and latest.get("model"):
        return latest["model"]

    newest_model: Optional[str] = None
    newest_at = ""
    for media_path in cache_dir().glob("media-*.json"):
        row = _read_media_json(media_path)
        if not row:
            continue
        name = str(row.get("model") or "").strip().lower()
        if not name:
            continue
        saved = str(row.get("saved_at") or "")
        mtime = f"{media_path.stat().st_mtime_ns:020d}"
        key = saved or mtime
        if key >= newest_at:
            newest_at = key
            newest_model = name
    return newest_model
