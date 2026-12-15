# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Global commands — implementations come from model plugins (SPI)."""

from __future__ import annotations

import argparse
import json
import sys
import textwrap

from . import escpos
from .device import discover_devices
from .format import format_status_report, print_tree
from .models.base import GlobalOptions, UnsupportedCommand
from .net import DEFAULT_PORT, discover_network, discover_network_escpos
from .plugin import build_status_report, pick_device_and_model

COMMANDS = (
    "status",
    "list",
    "discover",
    "media",
    "cutter",
    "feed",
    "print",
    "raw",
    "version",
)


def add_command_parsers(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("status", help="USB + model status fields (plugin SPI)")
    p.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="exit 0 if a model is available, 1 if unavailable (no output)",
    )
    p.set_defaults(command="status")

    p = sub.add_parser(
        "list",
        help="List USB usblp devices",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Default: one line per device, TAB-separated props
            (lp_path, vid_pid, manufacturer, product, serial, busnum,
            devnum, ieee1284_id, cups_uri).

            Exit 1 when no matching device is found.
            """
        ),
    )
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument(
        "-j",
        "--json",
        action="store_true",
        dest="list_json",
        help="JSON array of device objects",
    )
    fmt.add_argument(
        "-l",
        "--jsonl",
        "--ndjson",
        action="store_true",
        dest="list_jsonl",
        help="one JSON object per record (JSONL / NDJSON)",
    )
    p.add_argument(
        "-0",
        dest="nul_delim",
        action="store_true",
        help="NUL-delimit records (like find -print0)",
    )
    p.add_argument(
        "--net",
        "--lan",
        action="store_true",
        dest="list_net",
        help="also scan LAN for TCP :9100 (JetDirect / ESC/POS raw)",
    )
    p.add_argument(
        "--probe",
        action="store_true",
        help="with --net: keep hosts that answer ESC/POS paper-width query",
    )
    p.add_argument(
        "--subnet",
        action="append",
        default=None,
        help="CIDR to scan with --net (repeatable; default: local IPv4 LANs)",
    )
    p.set_defaults(command="list")

    p = sub.add_parser(
        "discover",
        help="Scan LAN for ESC/POS printers on TCP :9100",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Aclas Ethernet/Wi-Fi uses raw TCP port 9100 (same as JetDirect).
            Default: scan local LAN subnets, then ESC/POS-probe open ports.

            Examples:
              aclas discover
              aclas discover --subnet 192.168.16.0/24
              aclas discover --port 9100 --json
            """
        ),
    )
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="TCP port (default 9100)")
    p.add_argument(
        "--subnet",
        action="append",
        default=None,
        help="CIDR to scan (repeatable; default: local IPv4 LANs)",
    )
    p.add_argument(
        "--open-only",
        action="store_true",
        dest="open_only",
        help="list open :9100 without ESC/POS probe (includes non-Aclas)",
    )
    p.set_defaults(command="discover")

    p = sub.add_parser(
        "media",
        help="Query / apply paper media (live width + local cache)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Topics:
              info|geom|width|height  Media cache / defaults (LPBCCFN: no GS ( E)
              apply   Set current media in the local cache (no printer SIZE cmd).
                      Default / --continuous → infinite-length stock so
                      fit-count=min yields one content-sized page.
                      --height N → fixed segment length.

            Geometry priority for print: CLI > live width > cache.
            """
        ),
    )
    p.add_argument(
        "topic",
        nargs="?",
        default="info",
        choices=["info", "geom", "width", "height", "apply"],
        metavar="topic",
    )
    p.add_argument("--width", type=float, default=None, help="Paper width mm")
    p.add_argument(
        "--height",
        type=float,
        default=None,
        help="Fixed segment length mm (omit / use --continuous for infinite)",
    )
    p.add_argument(
        "--continuous",
        action="store_true",
        help="Infinite-length / unfixed stock (default when applying without --height)",
    )
    p.add_argument(
        "--calibrate-left",
        type=float,
        default=None,
        metavar="MM",
        help="Debug/print frame inset from left paper edge (mm)",
    )
    p.add_argument(
        "--calibrate-right",
        type=float,
        default=None,
        metavar="MM",
        help="Debug/print frame inset from right paper edge (mm)",
    )
    p.add_argument(
        "--calibrate-top",
        type=float,
        default=None,
        metavar="MM",
        help="Debug frame inset from top of printable raster (mm; usually 0)",
    )
    p.add_argument(
        "--calibrate-bottom",
        type=float,
        default=None,
        metavar="MM",
        help="Debug frame inset from bottom of printable raster (mm; usually 0)",
    )
    p.add_argument(
        "--calibrate-y",
        type=float,
        default=None,
        metavar="MM",
        help="Legacy: set both --calibrate-top and --calibrate-bottom",
    )
    p.add_argument(
        "--deadzone-top",
        type=float,
        default=None,
        metavar="MM",
        help="Measured paper-top → first printable row after cut (mm; not a frame inset)",
    )
    p.set_defaults(command="media")

    p = sub.add_parser(
        "cutter",
        help="Trigger paper cut (GS V)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Modes: full, partial, feed (GS V 65 n), feed_partial, cut.",
    )
    p.add_argument(
        "state",
        nargs="?",
        default="feed",
        choices=["full", "partial", "feed", "feed_partial", "cut", "on"],
        metavar="mode",
    )
    p.add_argument("--feed", type=int, default=0, help="dots to feed before cut (GS V 65/66)")
    p.add_argument(
        "--via",
        choices=["auto", "usblp", "cups", "net", "socket"],
        default="auto",
        help="transport (usblp / CUPS / TCP :9100)",
    )
    p.set_defaults(command="cutter")

    p = sub.add_parser("feed", help="Feed paper (ESC J / ESC d)")
    p.add_argument("--mm", type=float, default=None)
    p.add_argument("--dots", type=int, default=None)
    p.add_argument("--lines", type=int, default=None)
    p.add_argument(
        "--via",
        choices=["auto", "usblp", "cups", "net", "socket"],
        default="auto",
    )
    p.set_defaults(command="feed")

    p = sub.add_parser(
        "print",
        help="Print images / documents (GS v 0 raster) or QR / Wi-Fi QR / text / test label",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Examples:
              aclas print --test
              aclas print --qr 'https://example.com' --title Demo
              aclas print --wifi-qr 'WIFI:T:WPA;S:Home;P:secret;;' --ssid Home
              aclas print --text 'Hello' --large
              aclas print --preview --test
              aclas print photo.jpg --image-type portrait
              aclas print notes.md
              aclas print notes.md --height 60 --scale fit --font-size 10
              aclas print poster.png --height 60 --scale fit-width --fit-count 3
              aclas print report.pdf --height 100 --scale fit --fit-count normal -p
              aclas print --preview todo.md
              aclas print --preview -o /tmp/aclas-out todo.md

            Images / documents (png/jpg/gif/bmp/tiff/webp, pdf/md/txt/html/docx…)
            are rasterized at 203 dpi and sent as ESC/POS GS v 0.
            Default stock is continuous / unfixed-length: one content-sized
            strip, cut once at the end (--post cut). Pass --height N for
            fixed-length segments (paginate + cut after each page).
            Width: --width (else media cache, else 60 mm). Extensionless text
            files print like .txt. Docs need weasyprint + python3-pymupdf.

            --scale none|fit|fit-width|fit-height
                 continuous default: fit-width; fixed pages: fit (images) /
                 none (docs)
            --fit fill|cover|contain|none
                 object-fit on one page (alone ⇒ --scale fit;
                 default: cover for images, contain for documents)
            --fit-count min|normal|N   (each job = one full page / "tile")
                 min (default) → fewest pages with cross-axis fill ≥ --min-fill;
                 with continuous / infinite-length media this is one page whose
                 length follows content
                 normal → full-bleed pagination; N → hard tile budget
            --min-fill R       min cross-axis fill for fit-count=min (default 0.62)
            --min-font-size PT floor for scale-down (default 6); body CSS size
                               after scale must stay ≥ this
            --sans (default) / -T|--serif / -M|--monospace
                 which stack feeds the document body
            --font-sans / --font-serif / --font-mono
                 typeface stacks for sans / serif / code (i18n CJK by default)
            --font-family  extra fallback appended to sans/serif/mono
            --font-size / --font-weight / --line-height
                 (font-size: CSS length, default unit pt;
                  font-weight: light|regular|bold|… or 100..900)
            -m|--margin T[,R[,B[,L]]]      CSS margin (default: labelutils 1 mm)
            --preview [-o PREFIX]  PDF preview (temp+open, or prefix_N.pdf / dir/N.pdf)
            --debug            L-brackets + #serial at TL/BR of printable area
            --scale-up         allow contain / fit-width / fit-height to enlarge
            Tone: --brightness/--contrast/--exposure/--channel
            --image-type portrait|animal|food|landscape|product|scan|anime
                 picks dither+tone preset; histogram sets binarization waterline;
                 explicit --dither / tone / --threshold override the preset.
            Auto orientation matches the page's long edge (-l / -p force it);
            on a square page content keeps its native orientation.
            """
        ),
    )
    p.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help="Image or document file(s) to rasterize (extensionless text ⇒ txt)",
    )
    p.add_argument("--test", action="store_true", help="Built-in test QR label")
    p.add_argument(
        "--preview",
        action="store_true",
        help="PDF preview; do not send to printer (opens viewer if -o omitted)",
    )
    p.add_argument(
        "--debug",
        action="store_true",
        help=(
            "Raster debug: mark printable area with L-brackets and #serial "
            "at top-left and bottom-right (small font); serial also on stderr"
        ),
    )
    p.add_argument(
        "-o",
        "--output",
        default=None,
        metavar="PREFIX",
        dest="output",
        help="With --preview: write prefix_N.pdf (or dir/N.pdf if PREFIX is a directory)",
    )
    p.add_argument("--qr", default=None, help="QR payload string")
    p.add_argument("--wifi-qr", dest="wifi_qr", default=None, help="WIFI:… QR payload")
    p.add_argument("--ssid", default=None, help="SSID title/line for --wifi-qr")
    p.add_argument("--password", default=None, help="Override password line for --wifi-qr")
    p.add_argument("--title", default=None, help="Title line above QR")
    p.add_argument("--line", action="append", default=None, help="Extra footer line (repeatable)")
    p.add_argument(
        "--text",
        default=None,
        help="Plain text with printer glyphs (\\n separates lines)",
    )
    p.add_argument("--large", action="store_true", help="Larger QR + text magnification")
    p.add_argument("--width", type=float, default=None, help="Paper width mm (else live/60)")
    p.add_argument(
        "--height",
        type=float,
        default=None,
        help=(
            "Fixed page/segment length mm (paginate + cut per page). "
            "Omit for continuous unfixed-length stock (content height, one strip)"
        ),
    )
    p.add_argument(
        "-n",
        "--copies",
        type=int,
        default=1,
        metavar="NUM",
        help="Copies of each page / label",
    )
    p.add_argument(
        "--post",
        choices=list(escpos.POST_ACTIONS),
        default="cut",
        help=(
            "After each strip/page: cut (default), keep (= cut), none (no cut). "
            "Continuous jobs are a single strip so cut runs once at the end"
        ),
    )
    orient = p.add_mutually_exclusive_group()
    orient.add_argument(
        "-l",
        "--landscape",
        action="store_true",
        help="Force landscape content (rotate if needed)",
    )
    orient.add_argument(
        "-p",
        "--portrait",
        action="store_true",
        help="Force portrait content (rotate if needed)",
    )
    p.add_argument(
        "--scale",
        choices=["none", "fit", "fit-width", "fit-height"],
        default=None,
        help="Scale mode (default: fit for images, none for documents)",
    )
    p.add_argument(
        "--fit",
        nargs="?",
        const="cover",
        default=None,
        choices=["fill", "cover", "contain", "none"],
        help="Object-fit on one page (alone ⇒ --scale fit; default cover)",
    )
    p.add_argument(
        "--fit-count",
        default=None,
        metavar="C",
        dest="fit_count",
        help=(
            "min | normal | N — page budget after orientation match "
            "(default: min; continuous media → one content-sized page)"
        ),
    )
    p.add_argument(
        "--min-fill",
        type=float,
        default=None,
        metavar="R",
        dest="min_fill",
        help="Min cross-axis fill for --fit-count min (default 0.62)",
    )
    p.add_argument(
        "--min-font-size",
        default=None,
        metavar="SIZE",
        dest="min_font_size",
        help="Min effective body font after scale-down (CSS length; default unit pt, default 6)",
    )
    body_face = p.add_mutually_exclusive_group()
    body_face.add_argument(
        "--sans",
        action="store_const",
        const="sans",
        dest="font_body",
        help="Document body uses the sans stack (default)",
    )
    body_face.add_argument(
        "-T",
        "--serif",
        action="store_const",
        const="serif",
        dest="font_body",
        help="Document body uses the serif stack (霞鹜文楷 / Noto Serif CJK…)",
    )
    body_face.add_argument(
        "-M",
        "--monospace",
        action="store_const",
        const="mono",
        dest="font_body",
        help="Document body uses the monospace stack",
    )
    p.set_defaults(font_body="sans")
    p.add_argument(
        "--font-family",
        default=None,
        metavar="CSS",
        dest="font_family",
        help="Extra CSS font-family fallback appended to sans/serif/mono",
    )
    p.add_argument(
        "--font-sans",
        default=None,
        metavar="CSS",
        dest="font_sans",
        help="Sans stack (default: Noto/DejaVu/Liberation + CJK)",
    )
    p.add_argument(
        "--font-serif",
        default=None,
        metavar="CSS",
        dest="font_serif",
        help="Serif stack (default: LXGW WenKai / Noto Serif CJK…)",
    )
    p.add_argument(
        "--font-mono",
        default=None,
        metavar="CSS",
        dest="font_mono",
        help="Mono stack for code/pre (default: PT Mono / Fira Code)",
    )
    p.add_argument(
        "--font-size",
        default=None,
        metavar="SIZE",
        dest="font_size",
        help="Body font-size for md/txt (CSS length; default unit pt, default 11)",
    )
    p.add_argument(
        "--font-weight",
        default=None,
        metavar="WEIGHT",
        dest="font_weight",
        help=(
            "Body font-weight: light|regular|medium|bold|… or 100..900 "
            "(CSS; WeasyPrint/fontconfig pick the face)"
        ),
    )
    p.add_argument(
        "--line-height",
        type=float,
        default=None,
        metavar="N",
        dest="line_height",
        help="CSS line-height for md/txt (default 1.35)",
    )
    p.add_argument(
        "--scale-up",
        action="store_true",
        dest="scale_up",
        help="Allow contain / fit-width / fit-height to enlarge",
    )
    p.add_argument(
        "--image-type",
        dest="image_type",
        default=None,
        metavar="TYPE",
        choices=["portrait", "animal", "food", "landscape", "product", "scan", "anime"],
        help="Subject type → dither/tone preset: portrait|animal|food|"
        "landscape|product|scan|anime",
    )
    p.add_argument(
        "--dither",
        choices=[
            "none",
            "threshold",
            "floyd",
            "ordered",
            "bluenoise",
            "atkinson",
            "jarvis",
            "stucki",
            "ostromoukhov",
            "zhoufang",
            "structure",
        ],
        default=None,
        help="Raster dither (default: floyd, or from --image-type)",
    )
    p.add_argument(
        "--threshold",
        type=int,
        default=None,
        help="Base waterline 0–255 (default 128 or preset); locks auto histogram shift",
    )
    p.add_argument(
        "--brightness",
        type=float,
        default=None,
        metavar="VAL",
        help="Image brightness -1.0..1.0 (default 0 or image-type preset)",
    )
    p.add_argument(
        "--contrast",
        type=float,
        default=None,
        metavar="VAL",
        help="Image contrast -1.0..1.0 (default 0 or image-type preset)",
    )
    p.add_argument(
        "--exposure",
        type=float,
        default=None,
        metavar="VAL",
        help="Image exposure -1.0..1.0 EV-like (default 0 or preset)",
    )
    p.add_argument(
        "--channel",
        choices=["r", "g", "b", "c", "m", "y", "k", "h", "s", "v"],
        default=None,
        help="Image channel before dither (default: v or image-type preset)",
    )
    p.add_argument(
        "-m",
        "--margin",
        default=None,
        metavar="T[,R[,B[,L]]]",
        help=(
            "CSS margin shorthand T[,R[,B[,L]]] (units: mm/cm/in/pt/px/em/%%; "
            "default unit mm). Omit to use labelutils default (1 mm). "
            "Global -m/--model still selects the plugin when placed before "
            "the subcommand"
        ),
    )
    p.add_argument(
        "--via",
        choices=["auto", "usblp", "cups", "net", "socket"],
        default="auto",
        help="Transport: usblp / CUPS raw / TCP :9100 (LAN)",
    )
    p.set_defaults(command="print")

    p = sub.add_parser("raw", help="Send raw ESC/POS (stdin / --file / --command)")
    p.add_argument("-f", "--file", default=None)
    # dest must not be "command" — that name is the subparser selector
    # (add_subparsers(dest="command")); overwriting it makes dispatch raise
    # UnsupportedCommand with the hex payload as the "command".
    p.add_argument(
        "-c",
        "--command",
        dest="raw_command",
        default=None,
        help="hex bytes or UTF-8 text",
    )
    p.add_argument(
        "--via",
        choices=["auto", "usblp", "cups", "net", "socket"],
        default="auto",
    )
    p.set_defaults(command="raw")

    p = sub.add_parser(
        "version",
        help="Show aclas and component versions (labelutils, Pillow, …)",
    )
    p.set_defaults(command="version")


def _resolve(g: GlobalOptions, *, offline_ok: bool = False) -> tuple:
    return pick_device_and_model(g, offline_ok=offline_ok)


def run_status(g: GlobalOptions, args: argparse.Namespace) -> int:
    if getattr(args, "quiet", False):
        try:
            _resolve(g)
        except LookupError:
            return 1
        return 0

    info, plugin = _resolve(g)
    report = build_status_report(g, info, plugin)
    data = report.as_dict()
    if g.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        format_status_report(data)
    return 0


def _emit_records(records: list[str], *, nul: bool) -> None:
    if nul:
        for rec in records:
            sys.stdout.write(rec)
            sys.stdout.write("\0")
    else:
        for rec in records:
            print(rec)


def run_list(g: GlobalOptions, args: argparse.Namespace) -> int:
    devices = discover_devices(vid=g.vid, pid=g.pid)
    if g.device:
        devices = [d for d in devices if d.lp_path == g.device]
    net_rows: list[dict] = []
    if getattr(args, "list_net", False):
        port = g.port or DEFAULT_PORT
        if getattr(args, "probe", False):
            for ep, info in discover_network_escpos(port=port, subnets=args.subnet):
                row = ep.as_dict()
                row["paper_width_mm"] = info.get("paper_width_mm")
                row["kind"] = "net"
                net_rows.append(row)
        else:
            for ep in discover_network(port=port, subnets=args.subnet, probe=False):
                row = ep.as_dict()
                row["kind"] = "net"
                net_rows.append(row)

    want_json = bool(getattr(args, "list_json", False) or g.json)
    want_jsonl = bool(getattr(args, "list_jsonl", False)) and not want_json
    nul = bool(getattr(args, "nul_delim", False))

    payload: list[dict] = [d.list_props() for d in devices]
    payload.extend(net_rows)
    if want_json:
        text = json.dumps(payload, indent=2, ensure_ascii=False)
        if nul:
            sys.stdout.write(text)
            sys.stdout.write("\0")
        else:
            print(text)
    elif want_jsonl:
        _emit_records(
            [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in payload],
            nul=nul,
        )
    else:
        lines = [d.tsv_line() for d in devices]
        for row in net_rows:
            lines.append(
                f"{row.get('uri','')}\t{row.get('host','')}\t{row.get('port','')}\t"
                f"{row.get('source','')}\t{row.get('paper_width_mm','')}"
            )
        _emit_records(lines, nul=nul)

    return 0 if payload else 1


def run_discover(g: GlobalOptions, args: argparse.Namespace) -> int:
    port = int(getattr(args, "port", None) or g.port or DEFAULT_PORT)
    subnets = getattr(args, "subnet", None)
    if getattr(args, "open_only", False):
        eps = discover_network(port=port, subnets=subnets, probe=False)
        rows = [ep.as_dict() for ep in eps]
    else:
        rows = []
        for ep, info in discover_network_escpos(port=port, subnets=subnets):
            row = ep.as_dict()
            row["paper_width_mm"] = info.get("paper_width_mm")
            row["raw_hex"] = info.get("raw_hex") if g.verbose else None
            if row["raw_hex"] is None:
                row.pop("raw_hex", None)
            rows.append(row)

    if g.json or getattr(args, "list_json", False):
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        if not rows:
            print("no ESC/POS listeners on TCP :%d" % port, file=sys.stderr)
            return 1
        for row in rows:
            mm = row.get("paper_width_mm")
            extra = f"\tpaper_width_mm={mm}" if mm is not None else ""
            print(f"{row['uri']}\t{row.get('source','')}{extra}")
    return 0 if rows else 1


def run_media(g: GlobalOptions, args: argparse.Namespace) -> int:
    info, plugin = _resolve(g)
    try:
        data = plugin.media(g, args, info)
    except ValueError as e:
        print(f"media: {e}", file=sys.stderr)
        return 2
    if g.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print_tree(data)
    return 0


def run_cutter(g: GlobalOptions, args: argparse.Namespace) -> int:
    info, plugin = _resolve(g)
    return int(plugin.cutter(g, args, info))


def run_feed(g: GlobalOptions, args: argparse.Namespace) -> int:
    info, plugin = _resolve(g)
    return int(plugin.feed_cmd(g, args, info))


def run_print(g: GlobalOptions, args: argparse.Namespace) -> int:
    offline = bool(getattr(args, "preview", False))
    info, plugin = _resolve(g, offline_ok=offline)
    return int(plugin.print_job(g, args, info))


def run_raw(g: GlobalOptions, args: argparse.Namespace) -> int:
    info, plugin = _resolve(g)
    return int(plugin.raw_cmd(g, args, info))


def run_version(g: GlobalOptions, args: argparse.Namespace) -> int:
    from .versioninfo import collect_version_info, format_version_text

    info = collect_version_info()
    if g.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(format_version_text(info))
    return 0


_HANDLERS = {
    "status": run_status,
    "list": run_list,
    "discover": run_discover,
    "media": run_media,
    "cutter": run_cutter,
    "feed": run_feed,
    "print": run_print,
    "raw": run_raw,
    "version": run_version,
}


def dispatch(g: GlobalOptions, args: argparse.Namespace) -> int:
    cmd = getattr(args, "command", None)
    if cmd not in _HANDLERS:
        raise UnsupportedCommand(g.model or "?", cmd or "?")
    return int(_HANDLERS[cmd](g, args))
