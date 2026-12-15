# Optional packaging

Platform recipes alongside `debian/`. Version: `zfr version` / `debian/changelog`.

| Platform | Directory | Build |
|----------|-----------|-------|
| PyPI     | pypi/     | `make -C packaging/pypi` → `out/*.whl` + `*.tar.gz` |
| RPM      | rpm/      | `make -C packaging/rpm srpm` (when present) |
| Win32    | win32/    | `make -C packaging/win32` (when present) |

`.dist-info` for Debian/Meson installs is produced by building a wheel at
`meson install` time (`packaging/pypi/install_dist_info.py`).
