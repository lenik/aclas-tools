# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Aclas LPBCCFN / LPB3X-class ESC/POS linerless label printer plugin."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional

from .. import cups as cups_mod
from .. import escpos
from ..device import DeviceInfo
from ..net import NetworkDevice, endpoint_from_env
from ..plugin import ModelPlugin, StatusItem, Transport, register
from .base import GlobalOptions

LPB_VID = 0x0483  # STMicroelectronics USB-CDC / usblp bridge used by Aclas
LPB_PID = 0x5840
DEFAULT_WIDTH_MM = escpos.DEFAULT_WIDTH_MM


@register
class LpbccfnPlugin(ModelPlugin):
    name = "lpbccfn"
    description = "Aclas LPBCCFN / LPB3X-class ESC/POS linerless label (203 dpi)"
    supported_commands = frozenset(
        {
            "status",
            "media",
            "cutter",
            "print",
            "feed",
            "raw",
        }
    )

    def match_score(self, info: DeviceInfo) -> float:
        score = 0.0
        if info.vid == LPB_VID:
            score += 10.0
        if info.pid == LPB_PID:
            score += 50.0
        prod = (info.product or "").upper()
        mfr = (info.manufacturer or "").upper()
        serial = (info.serial or "").upper()
        ieee = (info.ieee1284_id or "").upper()
        blob = f"{prod} {mfr} {serial} {ieee}"
        if "ACLAS" in blob:
            score += 20.0
        if "LPBCCFN" in blob or "LPB3" in blob or "LPB" in blob:
            score += 30.0
        return score

    def _query_width_mm(self, device: Transport) -> Optional[int]:
        with device:
            raw = device.transact(
                escpos.init() + escpos.query_paper_width(),
                wait=0.6,
            )
        if not raw:
            return None
        mm = escpos.parse_paper_width_reply(raw, fallback_mm=-1)
        return None if mm < 0 else mm

    def contribute_status(
        self,
        g: GlobalOptions,
        info: Optional[DeviceInfo],
        device: Transport,
    ) -> list[StatusItem]:
        items: list[StatusItem] = [
            StatusItem(
                key="dpi",
                value=escpos.HEAD_DPI,
                source="lpbccfn",
                note="thermal head resolution",
            ),
            StatusItem(
                key="language",
                value="ESC/POS",
                source="lpbccfn",
                note="enhanced ESC/POS (Aclas LPB3X family)",
            ),
        ]
        queue = cups_mod.find_aclas_queue(prefer=g.cups)
        items.append(
            StatusItem(
                key="queue",
                value=queue,
                source="cups",
                note="" if queue else "no ACLAS CUPS queue",
            )
        )
        try:
            mm = self._query_width_mm(device)
            items.append(
                StatusItem(
                    key="paper_width_mm",
                    value=mm if mm is not None else DEFAULT_WIDTH_MM,
                    source="lpbccfn/escpos",
                    note="" if mm is not None else "fallback; GS ( E no reply",
                )
            )
        except OSError as e:
            items.append(
                StatusItem(
                    key="paper_width_mm",
                    value=DEFAULT_WIDTH_MM,
                    source="lpbccfn/escpos",
                    note=f"I/O error: {e}",
                )
            )
        return items

    def media(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> dict[str, Any]:
        topic = getattr(args, "topic", "info") or "info"
        device = self.open_device(g, info)
        live_mm: Optional[int] = None
        try:
            live_mm = self._query_width_mm(device)
        except OSError:
            live_mm = None
        width = live_mm if live_mm is not None else DEFAULT_WIDTH_MM
        data = {
            "paper_width_mm": width,
            "live": live_mm is not None,
            "dpi": escpos.HEAD_DPI,
            "printable_max_mm": 72,
            "supported_widths_mm": [40, 58, 60, 80],
            "source": "gs_e_fn6" if live_mm is not None else "fallback",
        }
        if topic == "width":
            return {"paper_width_mm": width, "live": live_mm is not None}
        if topic == "geom":
            return {
                "width_mm": width,
                "dpi": escpos.HEAD_DPI,
                "live": live_mm is not None,
            }
        return data

    def cutter(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> int:
        mode = getattr(args, "state", "feed")
        feed = int(getattr(args, "feed", 0) or 0)
        mapping = {
            "full": "full",
            "partial": "partial",
            "feed": "feed",
            "feed_partial": "feed_partial",
            "cut": "feed",
            "on": "feed",
        }
        esc_mode = mapping.get(mode, "feed")
        job = escpos.init() + escpos.cut(mode=esc_mode, feed=feed)
        return self._send(g, info, job, title="aclas cut", via=getattr(args, "via", "auto"))

    def feed_cmd(self, g, args, info) -> int:
        mm = getattr(args, "mm", None)
        dots = getattr(args, "dots", None)
        lines = getattr(args, "lines", None)
        if mm is not None:
            n = escpos.mm_to_dots(float(mm))
            job = escpos.init() + escpos.feed_dots(n)
        elif dots is not None:
            job = escpos.init() + escpos.feed_dots(int(dots))
        elif lines is not None:
            job = escpos.init() + escpos.feed_lines(int(lines))
        else:
            job = escpos.init() + escpos.feed_dots(escpos.mm_to_dots(10))
        return self._send(g, info, job, title="aclas feed", via=getattr(args, "via", "auto"))

    def _paper_geometry(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> escpos.PaperGeometry:
        """--width (else live GS ( E, else 60 mm); --height defaults to width."""
        width = getattr(args, "width", None)
        if width is None:
            try:
                width = self._query_width_mm(self.open_device(g, info))
            except OSError:
                width = None
        width_mm = float(width or DEFAULT_WIDTH_MM)
        height = getattr(args, "height", None)
        height_mm = float(height) if height is not None else width_mm
        if width_mm <= 0 or height_mm <= 0:
            raise ValueError("--width / --height must be > 0")
        return escpos.PaperGeometry(width_mm=width_mm, height_mm=height_mm)

    def _glyph_job(self, args: argparse.Namespace, width_mm: int) -> Optional[bytes]:
        """Built-in ESC/POS glyph jobs: --test / --wifi-qr / --qr / --text."""
        large = bool(getattr(args, "large", False))
        if getattr(args, "test", False):
            return escpos.build_test_label(paper_width_mm=width_mm, large=large)
        if getattr(args, "wifi_qr", None):
            return escpos.build_wifi_qr_label(
                getattr(args, "ssid", None) or "",
                args.wifi_qr,
                password=getattr(args, "password", None),
                paper_width_mm=width_mm,
                large=True,
            )
        if getattr(args, "qr", None):
            return escpos.build_qr_label(
                args.qr,
                title=getattr(args, "title", None),
                lines=list(getattr(args, "line", None) or []),
                paper_width_mm=width_mm,
                large=True,
            )
        if getattr(args, "text", None) is not None:
            lines = args.text.split("\n")
            return escpos.build_text_label(lines, paper_width_mm=width_mm, large=large)
        return None

    def _render_files(
        self,
        files: list[str],
        geo: escpos.PaperGeometry,
        args: argparse.Namespace,
        *,
        copies: int,
        post: escpos.PostAction,
    ) -> list[tuple[bytes, Any, str]]:
        """Rasterize image/doc FILEs → [(job, plan or None, description)]."""
        from .. import docprint, imageprint

        if getattr(args, "landscape", False):
            orientation: imageprint.OrientationName = "landscape"
        elif getattr(args, "portrait", False):
            orientation = "portrait"
        else:
            orientation = "auto"

        font_size_pt = imageprint.parse_length_pt(
            getattr(args, "font_size", None),
            default_unit="pt",
            default=imageprint.DEFAULT_DOC_BODY_FONT_PT,
        )
        assert font_size_pt is not None
        min_font_pt = imageprint.parse_length_pt(
            getattr(args, "min_font_size", None),
            default_unit="pt",
            default=imageprint.DEFAULT_MIN_FONT_PT,
            font_pt=font_size_pt,
        )
        assert min_font_pt is not None
        if min_font_pt <= 0:
            raise ValueError("--min-font-size must be > 0")
        margin_text = getattr(args, "margin", None)
        margins = imageprint.MarginsMm.parse(
            margin_text,
            ref_mm=geo.width_mm,
            font_pt=font_size_pt,
        )
        scale_up = bool(getattr(args, "scale_up", False))
        img_scale, img_fit = imageprint.resolve_scale_fit(
            scale=getattr(args, "scale", None),
            fit=getattr(args, "fit", None),
            scale_up=scale_up,
            default_scale="fit",
        )
        # Docs: --scale fit without --fit ⇒ contain (whole text on the page).
        doc_fit_cli = getattr(args, "fit", None)
        doc_scale, doc_fit = imageprint.resolve_scale_fit(
            scale=getattr(args, "scale", None),
            fit=doc_fit_cli,
            scale_up=scale_up,
            default_scale="none",
        )
        if doc_fit_cli is None and doc_scale == "fit" and doc_fit == "cover":
            doc_fit = "contain"
        dither, threshold, adjust, _image_type = imageprint.resolve_image_render(
            image_type=getattr(args, "image_type", None),
            dither=getattr(args, "dither", None),
            threshold=getattr(args, "threshold", None),
            brightness=getattr(args, "brightness", None),
            contrast=getattr(args, "contrast", None),
            exposure=getattr(args, "exposure", None),
            channel=getattr(args, "channel", None),
        )
        threshold_locked = getattr(args, "threshold", None) is not None
        fit_count = imageprint.parse_fit_count(
            getattr(args, "fit_count", None), default="min"
        )
        min_fill_arg = getattr(args, "min_fill", None)
        min_fill = (
            float(min_fill_arg) if min_fill_arg is not None else imageprint.DEFAULT_MIN_FILL
        )
        if not 0.0 < min_fill <= 1.0:
            raise ValueError("--min-fill must be in (0, 1]")
        line_height = getattr(args, "line_height", None)
        fonts = docprint.DocFonts(
            family=getattr(args, "font_family", None) or "",
            sans=getattr(args, "font_sans", None) or docprint.DEFAULT_FONT_SANS,
            serif=getattr(args, "font_serif", None) or docprint.DEFAULT_FONT_SERIF,
            mono=getattr(args, "font_mono", None) or docprint.DEFAULT_FONT_MONO,
            size_pt=font_size_pt,
            line_height=float(line_height) if line_height is not None else 1.35,
        ).clamp()

        images, docs, unknown = docprint.classify_inputs(files)
        typed_docs: list[tuple[Path, Optional[str]]] = [(d, None) for d in docs]
        bad: list[str] = []
        for u in unknown:
            if docprint.looks_like_text(u):
                typed_docs.append((u, ".txt"))
            else:
                bad.append(str(u))
        if bad:
            raise ValueError("unsupported file type(s): " + ", ".join(bad))

        out: list[tuple[bytes, Any, str]] = []
        if images:
            for job, plan in imageprint.render_images(
                images,
                geo,
                orientation=orientation,
                dither=dither,
                margins=margins,
                threshold=threshold,
                dpi=escpos.DPI,
                copies=copies,
                post=post,
                scale=img_scale,
                fit=img_fit,
                scale_up=scale_up,
                fit_count=fit_count,
                min_fill=min_fill,
                adjust=adjust,
                auto_waterline=not threshold_locked,
            ):
                out.append((job, plan, plan.path))
        for doc, doc_type in typed_docs:
            try:
                rendered = docprint.render_document_pages(
                    doc,
                    geo,
                    scale=doc_scale,
                    fit=doc_fit,
                    scale_up=scale_up,
                    fit_count=fit_count,
                    min_fill=min_fill,
                    min_font_pt=min_font_pt,
                    fonts=fonts,
                    orientation=orientation,
                    dither=dither,
                    margins=margins,
                    threshold=threshold,
                    dpi=escpos.DPI,
                    copies=copies,
                    post=post,
                    adjust=adjust,
                    doc_type=doc_type,
                )
            except ImportError as e:
                is_text = (doc_type or doc.suffix.lower()) in (".txt", ".text")
                if not is_text:
                    raise RuntimeError(
                        f"{doc}: {e} (install weasyprint and python3-pymupdf)"
                    ) from e
                print(
                    f"print: {doc}: {e}; falling back to ESC/POS text glyphs",
                    file=sys.stderr,
                )
                lines = doc.read_text(encoding="utf-8", errors="replace").splitlines()
                job = escpos.build_text_label(
                    lines,
                    paper_width_mm=int(round(geo.width_mm)),
                    large=bool(getattr(args, "large", False)),
                    cut_after=post != "none",
                )
                out.append((job * copies, None, f"{doc} (text glyphs)"))
                continue
            for job, plan in rendered:
                out.append((job, plan, plan.path))
        return out

    def print_job(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> int:
        preview = bool(
            getattr(args, "preview", False) or getattr(args, "output", None)
        )
        via = getattr(args, "via", "auto")
        copies = max(1, int(getattr(args, "copies", 1) or 1))
        post: escpos.PostAction = getattr(args, "post", None) or "cut"
        files = [str(f) for f in (getattr(args, "files", None) or [])]

        try:
            geo = self._paper_geometry(g, args, info)
        except ValueError as e:
            print(f"print: {e}", file=sys.stderr)
            return 2
        width_mm = int(round(geo.width_mm))

        jobs: list[tuple[bytes, Any, str]] = []
        glyph = self._glyph_job(args, width_mm)
        if glyph is not None:
            jobs.append((glyph * copies, None, "built-in ESC/POS label"))
        if files:
            try:
                jobs.extend(
                    self._render_files(files, geo, args, copies=copies, post=post)
                )
            except (ValueError, RuntimeError, OSError) as e:
                print(f"print: {e}", file=sys.stderr)
                return 2
            except ImportError as e:
                print(
                    f"print: {e} (image/doc printing needs python3-pil; docs also "
                    "need weasyprint, python3-pymupdf, python3-markdown)",
                    file=sys.stderr,
                )
                return 2

        if not jobs:
            print(
                "error: specify --test, --qr, --wifi-qr, --text, or FILE "
                "(image/document)",
                file=sys.stderr,
            )
            return 2

        payload = b"".join(job for job, _plan, _desc in jobs)
        if preview:
            from .. import imageprint

            print("print --preview (no print)")
            print(
                f"paper: {geo.width_mm:g}x{geo.height_mm:g}mm "
                f"@{escpos.DPI}dpi post={post} copies={copies}"
            )
            plans: list[Any] = []
            for job, plan, desc in jobs:
                print("---")
                if plan is None:
                    print(f"  {desc}")
                else:
                    for line in imageprint.plan_summary(plan):
                        print(f"  {line}")
                    plans.append(plan)
                print(f"  bytes: {len(job)}")
            print(
                f"bytes={len(payload)} width_mm={width_mm} "
                f"height_mm={geo.height_mm:g} pages={len(jobs)} via={via}"
            )
            if g.verbose > 1 or (g.verbose and not files):
                print(payload.hex())
            written = imageprint.write_preview_pdfs(
                plans,
                output=getattr(args, "output", None),
                dpi=escpos.DPI,
                mm_to_dots=escpos.mm_to_dots,
                open_viewer=getattr(args, "output", None) is None,
                temp_prefix="aclas-preview-",
            )
            if not written and files:
                print(
                    "preview: no raster pages to export "
                    "(glyph-only jobs have no PDF)",
                    file=sys.stderr,
                )
            elif not written and not files:
                print(
                    "preview: built-in ESC/POS labels have no raster PDF "
                    "(pass an image/document FILE)",
                    file=sys.stderr,
                )
            return 0

        if g.verbose:
            for _job, plan, desc in jobs:
                if plan is None:
                    print(desc, file=sys.stderr)
                else:
                    print(
                        f"{plan.path} page {plan.page_index}/{plan.page_count} "
                        f"raster={plan.placed_w_dots}x{plan.placed_h_dots} "
                        f"at ({plan.placed_x_dots},{plan.placed_y_dots}) "
                        f"scale={plan.scale} fit={plan.fit} "
                        f"factor={plan.scale_factor:g} dither={plan.dither}",
                        file=sys.stderr,
                    )
        return self._send(g, info, payload, title="aclas print", via=via)

    def raw_cmd(self, g, args, info) -> int:
        data = b""
        if getattr(args, "file", None):
            data = Path(args.file).read_bytes()
        elif getattr(args, "command", None):
            # hex bytes like "1b 40" or ascii text
            cmd = args.command
            try:
                data = bytes.fromhex(cmd.replace(",", " "))
            except ValueError:
                data = cmd.encode("utf-8")
        else:
            data = sys.stdin.buffer.read()
        if not data:
            print("error: empty raw payload", file=sys.stderr)
            return 2
        return self._send(g, info, data, title="aclas raw", via=getattr(args, "via", "auto"))

    def _send(
        self,
        g: GlobalOptions,
        info: Optional[DeviceInfo],
        job: bytes,
        *,
        title: str,
        via: str = "auto",
    ) -> int:
        mode = (via or "auto").lower()
        if mode in ("socket", "tcp", "lan", "ethernet", "wifi"):
            mode = "net"
        if mode == "auto":
            if g.host or g.uri or endpoint_from_env():
                mode = "net"
            elif g.device or info:
                mode = "usblp"
            elif cups_mod.find_aclas_queue(prefer=g.cups):
                mode = "cups"
            else:
                mode = "usblp"

        if mode == "cups":
            job_id = cups_mod.print_raw(job, queue=g.cups, title=title)
            if g.verbose:
                print(f"cups job_id={job_id} bytes={len(job)}")
            return 0

        device = self.open_device(g, info)
        with device:
            device.write(job)
        kind = "net" if isinstance(device, NetworkDevice) else "usblp"
        if g.verbose:
            print(f"{kind} {device.path} bytes={len(job)}")
        return 0
