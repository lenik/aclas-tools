# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""CUPS helpers for raw ESC/POS jobs."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Optional


def cups_available() -> bool:
    return bool(shutil.which("lp") or shutil.which("lpstat"))


def find_aclas_queue(*, prefer: Optional[str] = None) -> Optional[str]:
    """Return a CUPS queue name that looks like an Aclas label printer."""
    if prefer:
        return prefer
    if not shutil.which("lpstat"):
        return None
    try:
        out = subprocess.check_output(
            ["lpstat", "-v"],
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return None

    candidates: list[str] = []
    for line in out.splitlines():
        # device for NAME: uri
        if not line.startswith("device for "):
            continue
        try:
            rest = line[len("device for ") :]
            name, uri = rest.split(":", 1)
            name = name.strip()
            uri = uri.strip()
        except ValueError:
            continue
        blob = f"{name} {uri}".upper()
        if (
            name.upper().startswith("ACLAS")
            or "ACLAS" in blob
            or "0483" in uri
            or "LPBCCFN" in blob
            or "LPB3" in blob
            or uri.lower().startswith("socket://")
            and ("ACLAS" in blob or "LPB" in blob)
        ):
            candidates.append(name)
    if not candidates:
        return None
    for name in candidates:
        if name.upper() == "ACLAS_LPBCCFN" or name.upper().startswith("ACLAS"):
            return name
    return candidates[0]


def print_raw(
    data: bytes,
    *,
    queue: Optional[str] = None,
    title: str = "aclas-tools",
) -> int:
    """Submit a raw job via `lp -o raw`. Returns CUPS job id (best-effort) or 0."""
    q = queue or find_aclas_queue()
    if not q:
        raise LookupError(
            "No ACLAS label printer found in CUPS (expected ACLAS_LPBCCFN). "
            "Create a raw queue or pass --cups NAME / use usblp --device."
        )
    if not shutil.which("lp"):
        raise RuntimeError("lp not found; install cups-client")

    fd, path = tempfile.mkstemp(prefix="aclas-", suffix=".bin")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        cmd = ["lp", "-d", q, "-o", "raw", "-t", title, path]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "lp failed").strip()
            raise RuntimeError(f"CUPS print failed on {q}: {err}")
        # "request id is NAME-123 (1 file(s))"
        job_id = 0
        for tok in (proc.stdout or "").split():
            if "-" in tok and tok.rsplit("-", 1)[-1].isdigit():
                try:
                    job_id = int(tok.rsplit("-", 1)[-1])
                except ValueError:
                    pass
        return job_id
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
