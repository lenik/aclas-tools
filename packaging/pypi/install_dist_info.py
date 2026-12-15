#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a wheel and install its .dist-info for Meson/Debian packages.

Usage (meson add_install_script):
  install_dist_info.py <srcdir> <python_install_dir> <dist_name> <version>

Honours DESTDIR. Writes INSTALLER=deb and omits RECORD (paths differ from
the Debian layout where modules are installed by Meson, not the wheel).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def _destdir_path(abs_install_dir: str) -> Path:
    dest = os.environ.get("DESTDIR", "")
    p = Path(abs_install_dir)
    if not dest:
        return p
    # DESTDIR + absolute path → DESTDIR/usr/...
    return Path(dest) / p.relative_to(p.anchor)


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(
            "usage: install_dist_info.py <srcdir> <py_install_dir> "
            "[dist_name] [version]",
            file=sys.stderr,
        )
        return 2
    srcdir = Path(argv[1])
    py_install = argv[2]
    # dist_name / version are optional hints; the wheel's .dist-info name wins.

    py = os.environ.get("PYTHON", "/usr/bin/python3")
    # Prefer system interpreter — venv / PYTHONPATH may shadow ``build``.
    if Path("/usr/bin/python3").is_file():
        py = "/usr/bin/python3"

    # Drop PYTHONPATH so zfr's build.py (or other trees) cannot shadow
    # the PEP 517 ``build`` package.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}
    }

    with tempfile.TemporaryDirectory(prefix="zfr-wheel-") as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        r = subprocess.run(
            [
                py,
                "-m",
                "build",
                "--wheel",
                "--outdir",
                str(out),
                "--no-isolation",
                str(srcdir),
            ],
            check=False,
            env=env,
        )
        if r.returncode != 0:
            print("install_dist_info: python -m build --wheel failed", file=sys.stderr)
            return r.returncode or 1
        wheels = sorted(out.glob("*.whl"))
        if not wheels:
            print("install_dist_info: no wheel produced", file=sys.stderr)
            return 1
        wheel = wheels[-1]
        extract = Path(tmp) / "extract"
        extract.mkdir()
        with zipfile.ZipFile(wheel) as zf:
            for name in zf.namelist():
                if ".dist-info/" in name and not name.endswith("/"):
                    zf.extract(name, extract)
        di_dirs = list(extract.glob("*.dist-info"))
        if not di_dirs:
            print("install_dist_info: wheel has no .dist-info", file=sys.stderr)
            return 1
        src_di = di_dirs[0]
        target = _destdir_path(py_install) / src_di.name
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_di, target)
        # Debian layout: modules come from Meson, not this wheel.
        for skip in ("RECORD", "RECORD.jws"):
            p = target / skip
            if p.is_file():
                p.unlink()
        (target / "INSTALLER").write_text("deb\n", encoding="utf-8")
        print(f"install_dist_info: installed {target}")
    return 0



if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
