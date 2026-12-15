# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""CLI: aclas [global] <cmd> ... ; model via --model or USB auto-detect."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import models as _models  # noqa: F401  — register plugins
from .commands import COMMANDS, add_command_parsers, dispatch
from .models.base import GlobalOptions, UnsupportedCommand
from .plugin import list_models
from .versioninfo import package_version


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _run_via_docker(argv: list[str], device: Optional[str]) -> int:
    if not shutil.which("docker"):
        print("docker not found; cannot elevate device access", file=sys.stderr)
        return 2
    root = _repo_root()
    lp = device or "/dev/usb/lp0"
    if not Path(lp).exists():
        for cand in sorted(Path("/dev/usb").glob("lp*")):
            lp = str(cand)
            break
    if not Path(lp).exists():
        print(f"device {lp} not present", file=sys.stderr)
        return 2
    inner = [a for a in argv if a not in ("--docker", "--docker-auto")]
    cmd = [
        "docker",
        "run",
        "--rm",
        "-e",
        "ACLAS_IN_DOCKER=1",
        "-e",
        "PYTHONPATH=/work/src",
        f"--device={lp}",
        "-v",
        f"{root}:/work",
        "-w",
        "/work",
        "python:3.12-slim",
        "python",
        "/work/src/aclas.py",
        *inner,
    ]
    print(f"[aclas] via docker device={lp}", file=sys.stderr)
    return subprocess.call(cmd)


_GLOBAL_VALUE_OPTS = {
    "-m",
    "--model",
    "-d",
    "--device",
    "--vid",
    "--pid",
    "--cups",
    "-H",
    "--host",
    "-p",
    "--port",
    "--uri",
}
_GLOBAL_FLAG_OPTS = {
    "-v",
    "--verbose",
    "--json",
    "--docker",
    "--docker-auto",
    "--version",
}


def _split_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    global_argv: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in COMMANDS:
            break
        if a in ("-h", "--help") and not global_argv and i == 0:
            global_argv.append(a)
            i += 1
            break
        if a in _GLOBAL_VALUE_OPTS:
            global_argv.append(a)
            if i + 1 < len(argv):
                global_argv.append(argv[i + 1])
                i += 2
                continue
            i += 1
            continue
        if a in _GLOBAL_FLAG_OPTS or a.startswith("-v"):
            if a.startswith("-v") and a != "--verbose" and set(a[1:]) <= {"v"}:
                global_argv.append(a)
                i += 1
                continue
            if a in _GLOBAL_FLAG_OPTS:
                global_argv.append(a)
                i += 1
                continue
        if a.startswith("-"):
            global_argv.append(a)
            i += 1
            continue
        break
    return global_argv, argv[i:]


def _parse_global(argv: list[str]) -> GlobalOptions:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("-h", "--help", action="store_true")
    p.add_argument("--version", action="store_true")
    p.add_argument("-v", "--verbose", action="count", default=0)
    p.add_argument("--device", "-d", default=None)
    p.add_argument("--model", "-m", default=None)
    p.add_argument("--vid", default=None)
    p.add_argument("--pid", default=None)
    p.add_argument("--cups", default=None, help="CUPS queue name for --via cups")
    p.add_argument(
        "--host",
        "-H",
        default=None,
        help="LAN/Wi-Fi printer IP or hostname (TCP raw ESC/POS)",
    )
    p.add_argument(
        "--port",
        "-p",
        type=int,
        default=9100,
        help="TCP port for --host (default 9100 JetDirect)",
    )
    p.add_argument(
        "--uri",
        default=None,
        help="Network URI, e.g. socket://192.168.16.50:9100",
    )
    p.add_argument("--json", action="store_true")
    p.add_argument("--docker", action="store_true")
    p.add_argument("--docker-auto", action="store_true")
    args, unknown = p.parse_known_args(argv)
    if unknown:
        print(f"error: unrecognized global arguments: {' '.join(unknown)}", file=sys.stderr)
        raise SystemExit(2)
    return GlobalOptions(
        device=args.device,
        model=args.model,
        vid=int(args.vid, 16) if args.vid else None,
        pid=int(args.pid, 16) if args.pid else None,
        cups=args.cups,
        host=args.host,
        port=args.port,
        uri=args.uri,
        json=args.json,
        verbose=args.verbose,
        docker=args.docker,
        docker_auto=args.docker_auto,
        want_help=args.help,
        want_version=args.version,
    )


def _usage_top() -> str:
    models = ", ".join(list_models())
    cmds = ", ".join(COMMANDS)
    return (
        f"Usage: aclas [global options] <command> [options] [args...]\n"
        f"\n"
        f"Commands: {cmds}\n"
        f"Models: {models}\n"
        f"  --model / -m selects a plugin; if omitted, auto-detect from USB.\n"
        f"\n"
        f"Global options:\n"
        f"  -m, --model NAME      printer model plugin (default: USB auto-detect)\n"
        f"  -d, --device PATH     usblp device (default: auto)\n"
        f"  -H, --host ADDR       LAN/Wi-Fi IP or hostname (TCP :9100 raw)\n"
        f"  -p, --port N          TCP port (default 9100)\n"
        f"  --uri socket://H:P    network URI (alternative to --host/--port)\n"
        f"  --cups NAME           CUPS raw queue (default: ACLAS_* discovery)\n"
        f"  --vid HEX / --pid HEX USB id overrides for discovery\n"
        f"  --json                JSON output where applicable\n"
        f"  --docker / --docker-auto\n"
        f"  -v, --verbose\n"
        f"  -h, --help / --version\n"
        f"\n"
        f"Env: ACLAS_HOST / ACLAS_PORT / ACLAS_URI\n"
        f"\n"
        f"Examples:\n"
        f"  aclas status\n"
        f"  aclas status -q\n"
        f"  aclas list\n"
        f"  aclas list --net --probe\n"
        f"  aclas discover\n"
        f"  aclas --host 192.168.16.50 status\n"
        f"  aclas --host 192.168.16.50 print --test --large\n"
        f"  aclas --uri socket://192.168.16.50:9100 media width\n"
        f"  aclas media width\n"
        f"  aclas print --test --large\n"
        f"  aclas print --wifi-qr 'WIFI:T:WPA;S:Home;P:x;;' --ssid Home\n"
        f"  aclas print --qr 'https://example.com' --via cups\n"
        f"  aclas feed --mm 10\n"
        f"  aclas cutter feed --feed 64\n"
    )


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if "--docker" in argv and os.environ.get("ACLAS_IN_DOCKER") != "1":
        device = None
        for flag in ("-d", "--device"):
            if flag in argv:
                i = argv.index(flag)
                if i + 1 < len(argv):
                    device = argv[i + 1]
        return _run_via_docker(argv, device)

    global_argv, cmd_argv = _split_argv(argv)
    try:
        g = _parse_global(global_argv)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 2

    if g.want_version:
        print(f"aclas {package_version()}")
        return 0

    if g.want_help and not cmd_argv:
        sys.stdout.write(_usage_top())
        return 0

    if not cmd_argv:
        sys.stderr.write(_usage_top())
        return 2

    if cmd_argv[0] in list_models():
        print(
            f"error: model is --model / -m, not a positional argument\n"
            f"  use: aclas --model {cmd_argv[0]} {' '.join(cmd_argv[1:])}".rstrip(),
            file=sys.stderr,
        )
        return 2

    parser = argparse.ArgumentParser(
        prog="aclas",
        description=(
            "Aclas ESC/POS label printer control. Commands are global; "
            "model plugins contribute implementations (SPI). "
            "Model defaults to USB auto-detect."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    add_command_parsers(sub)

    try:
        args = parser.parse_args(cmd_argv)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 1

    try:
        return int(dispatch(g, args))
    except UnsupportedCommand as e:
        print(f"unsupported: {e}", file=sys.stderr)
        return 2
    except LookupError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except PermissionError as e:
        if g.docker_auto and os.environ.get("ACLAS_IN_DOCKER") != "1":
            print(f"permission error: {e}", file=sys.stderr)
            print("retrying via docker...", file=sys.stderr)
            return _run_via_docker(argv, g.device)
        print(f"permission error: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"not found: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"I/O error: {e}", file=sys.stderr)
        return 2
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
