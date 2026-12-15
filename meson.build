project(
    'aclas-tools',
    version: run_command(
        'sh',
        '-c', '''
        # Prefer VERSION (synced from debian/changelog) so open stanzas
        # feed configure_file @VERSION@ / wheel dist-info before the tag exists.
        v=
        if [ -f VERSION ]; then
            v=$(head -n1 VERSION | tr -d '\r')
            v=${v#v}
        fi
        if [ -z "$v" ]; then
            v=$(command -v zfr >/dev/null 2>&1 && zfr version -c 2>/dev/null || true)
        fi
        if [ -z "$v" ]; then
            v="0.0.0" # FIXED TO 0.0.0, DO NOT MODIFY
        fi
        printf '%s' "$v"
        ''',
        check: false,
    ).stdout().strip(),
    license: 'AGPL-3.0-or-later',
)

project_author = 'Lenik'
project_email = 'aclas-tools@bodz.net'
project_year = 2026

py = import('python').find_installation('python3')
fs = import('fs')
asciidoctor = find_program('asciidoctor', required: true)

prefix = get_option('prefix')
bindir = prefix / get_option('bindir')
datadir = prefix / get_option('datadir')
localedir = prefix / get_option('localedir')
mandir = prefix / get_option('mandir')
pkgdocdir = datadir / 'doc' / meson.project_name()
udevdir = datadir / 'udev' / 'rules.d'

subdir('po')

aclas_exe = custom_target(
    'aclas',
    input: 'src/aclas.py',
    output: 'aclas',
    command: [
        py,
        '-c',
        'import os, shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2]); os.chmod(sys.argv[2], 0o755)',
        '@INPUT@',
        '@OUTPUT@',
    ],
    build_by_default: true,
    install: true,
    install_dir: bindir,
)

version_cfg = configuration_data()
version_cfg.set('VERSION', meson.project_version())

aclib_version_py = configure_file(
    input: 'src/aclib/_version.py.in',
    output: 'aclib_version.py',
    configuration: version_cfg,
)

install_subdir(
    'src/aclib',
    install_dir: py.get_install_dir(),
    exclude_directories: ['__pycache__'],
    exclude_files: ['*.pyc', '_version.py', '_version.py.in'],
)

# Meson-substituted version module.
install_data(
    aclib_version_py,
    install_dir: py.get_install_dir() / 'aclib',
    rename: '_version.py',
)

# .dist-info from a real wheel (pyproject.toml → python -m build).
meson.add_install_script(
    py.full_path(),
    meson.project_source_root() / 'packaging' / 'pypi' / 'install_dist_info.py',
    meson.project_source_root(),
    py.get_install_dir(),
    meson.project_name(),
    meson.project_version(),
)

aclib_sources = files(
    'src/aclib/__init__.py',
    'src/aclib/_version.py',
    'src/aclib/_version.py.in',
    'src/aclib/cache.py',
    'src/aclib/cli.py',
    'src/aclib/commands.py',
    'src/aclib/cups.py',
    'src/aclib/device.py',
    'src/aclib/docprint.py',
    'src/aclib/escpos.py',
    'src/aclib/escpos_backend.py',
    'src/aclib/format.py',
    'src/aclib/imageprint.py',
    'src/aclib/net.py',
    'src/aclib/plugin.py',
    'src/aclib/versioninfo.py',
    'src/aclib/models/__init__.py',
    'src/aclib/models/base.py',
    'src/aclib/models/lpbccfn.py',
)

aclib_build = custom_target(
    'aclib-builddir',
    input: [aclib_sources, aclib_version_py],
    output: 'aclib.stamp',
    command: [
        'sh',
        '-c',
        'rm -rf "$2/aclib" && cp -a "$1" "$2/aclib" && cp -f "$3" "$2/aclib/_version.py" && touch "$4"',
        'sh',
        meson.project_source_root() / 'src' / 'aclib',
        meson.project_build_root(),
        aclib_version_py,
        '@OUTPUT@',
    ],
    build_by_default: true,
)

install_data(
    'aclas.bash',
    install_dir: datadir / 'bash-completion' / 'completions',
    rename: 'aclas',
)

install_data(
    'data/udev/99-aclas-label-printer.rules',
    install_dir: udevdir,
)

install_data(
    [
        'LICENSE',
        'README.md',
        'README-zh_CN.md',
    ],
    install_dir: pkgdocdir,
)

custom_target(
    'aclas-man',
    input: 'man/aclas.adoc',
    output: 'aclas.1',
    command: [
        asciidoctor,
        '-b', 'manpage',
        '-a', 'project-version=' + meson.project_version(),
        '-a', 'project-year=@0@'.format(project_year),
        '-a', 'project-author=' + project_author,
        '-a', 'project-email=' + project_email,
        '-o', '@OUTPUT@',
        '@INPUT@',
    ],
    build_by_default: true,
    install: true,
    install_dir: mandir / 'man1',
)

custom_target(
    'aclas-docs',
    input: ['docs/guide.adoc', 'man/aclas.adoc', 'scripts/build-docs.sh'],
    output: ['guide.html', 'aclas.info'],
    command: [
        'bash',
        '-c',
        'set -euo pipefail; outdir="$1"; script="$2"; mkdir -p "$outdir"; '
        + 'env PROJECT_VERSION="$3" PROJECT_YEAR="$4" PROJECT_AUTHOR="$5" PROJECT_EMAIL="$6" '
        + 'bash "$script" "$outdir"; '
        + 'cp -f "$outdir/guide.html" "$outdir/../guide.html"; '
        + 'cp -f "$outdir/aclas.info" "$outdir/../aclas.info"',
        'bash',
        meson.project_build_root() / 'docs',
        meson.project_source_root() / 'scripts' / 'build-docs.sh',
        meson.project_version(),
        '@0@'.format(project_year),
        project_author,
        project_email,
    ],
    build_by_default: true,
    install: true,
    install_dir: pkgdocdir,
)

# build/ first so Meson-substituted aclib/_version.py wins; sibling
# labelutils/src for local builds (packaged installs use site-packages).
_test_pythonpath = (
    meson.project_build_root()
    + ':'
    + (meson.project_source_root() / 'src')
    + ':'
    + (meson.project_source_root() / '..' / 'labelutils' / 'src')
)

test(
    'python-unit',
    py,
    args: ['-m', 'unittest', 'discover', '-s', (meson.project_source_root() / 'tests'), '-p', 'test_*.py'],
    env: [
        'PYTHONPATH=' + _test_pythonpath,
        'ACLAS_TOOLS_LOCALEDIR=' + (meson.project_build_root() / 'po'),
    ],
    depends: [aclib_build],
    timeout: 120,
)

zfr = find_program('zfr', required: false)
if zfr.found()
    run_target(
        'posync',
        command: [
            zfr,
            'translate',
            '--sync',
            '-C', meson.project_source_root(),
        ],
    )

    run_target(
        'look',
        command: [
            zfr,
            'build',
            '--look',
            '-C', meson.project_source_root(),
            '-b', meson.project_build_root(),
        ],
    )
endif

run_target(
    'install-symlinks',
    command: [
        'bash',
        '-euc', '''
            prefix="@0@"
            bindir="@1@"
            datadir="@2@"
            mandir="@3@"
            mkdir -p "$bindir" "$datadir/bash-completion/completions" "$mandir/man1"
            sudo ln -sfn "@BUILD_ROOT@/aclas" "$bindir/aclas"
            sudo ln -sfn "@BUILD_ROOT@/aclas.1" "$mandir/man1/aclas.1"
            sudo ln -sfn "@SOURCE_ROOT@/aclas.bash" "$datadir/bash-completion/completions/aclas"
            printf "Symlinks installed under %s\\n" "$prefix"
        '''.format(get_option('prefix'), bindir, datadir, mandir),
    ],
)

run_target(
    'uninstall-symlinks',
    command: [
        'bash',
        '-euc', '''
            prefix="@0@"
            bindir="@1@"
            datadir="@2@"
            mandir="@3@"
            for p in "$bindir/aclas" "$mandir/man1/aclas.1" "$datadir/bash-completion/completions/aclas"
            do
                if [ -L "$p" ]; then
                    sudo rm -f "$p"
                    printf "Removed %s\\n" "$p"
                else
                    printf "Skipped (not a symlink): %s\\n" "$p"
                fi
            done
        '''.format(get_option('prefix'), bindir, datadir, mandir),
    ],
)
