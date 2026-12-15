# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Aclas LPBCCFN / LPB3X-class ESC/POS linerless label printer plugin."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any, Optional

from .. import cache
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
        """Live paper-width query — disabled on LPBCCFN.

        ``GS ( E`` fn6 is not implemented: the printer burns
        ``This command is not supported`` on the label instead of replying.
        Width comes from ``--width`` / media cache / :data:`DEFAULT_WIDTH_MM`.
        """
        return None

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
        cached = cache.load_media_cache(**self._cache_ids(info))
        cgeo = cache.cache_geometry(cached) if cached else {}
        mm = cgeo.get("width_mm")
        items.append(
            StatusItem(
                key="paper_width_mm",
                value=float(mm) if mm is not None else float(DEFAULT_WIDTH_MM),
                source="cache" if mm is not None else "fallback",
                note=(
                    "GS ( E unsupported on LPBCCFN (prints error on paper)"
                    if mm is None
                    else "from media cache"
                ),
            )
        )
        return items

    def _cache_ids(self, info: Optional[DeviceInfo]) -> dict[str, str]:
        return {
            "serial": (info.serial if info else "") or "",
            "vid_pid": (info.vid_pid if info else "") or "",
            "model": self.name,
        }

    def _save_cache(
        self, media: dict[str, Any], info: Optional[DeviceInfo], source: str
    ) -> Path:
        ids = self._cache_ids(info)
        path = cache.save_media_cache(media, source=source, **ids)
        cache.save_recent(model=self.name, serial=ids.get("serial") or "")
        return path

    def media(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> dict[str, Any]:
        topic = getattr(args, "topic", "info") or "info"
        if topic == "apply":
            return self._media_apply(g, args, info)

        # Do not send GS ( E — LPBCCFN prints "This command is not supported".
        cached = cache.load_media_cache(**self._cache_ids(info))
        cgeo = cache.cache_geometry(cached) if cached else {}
        width = (
            cgeo.get("width_mm")
            if cgeo.get("width_mm") is not None
            else DEFAULT_WIDTH_MM
        )
        continuous = bool(cgeo.get("continuous")) if cached else True
        height = None if continuous else cgeo.get("height_mm")
        data = {
            "paper_width_mm": width,
            "width_mm": width,
            "height_mm": height,
            "continuous": continuous,
            "live": False,
            "dpi": escpos.HEAD_DPI,
            "printable_max_mm": 72,
            "supported_widths_mm": [40, 58, 60, 80],
            "source": "cache" if cached else "fallback",
            "note": "GS ( E unsupported on LPBCCFN",
            "cache": str(cache.media_cache_path(**self._cache_ids(info)))
            if cached
            else None,
        }
        if topic == "width":
            return {"paper_width_mm": width, "live": False, "source": data["source"]}
        if topic == "height":
            return {
                "height_mm": height,
                "continuous": continuous,
                "source": data["source"],
            }
        if topic == "geom":
            return {
                "width_mm": width,
                "height_mm": height,
                "continuous": continuous,
                "dpi": escpos.HEAD_DPI,
                "live": live_mm is not None,
                "source": data["source"],
            }
        return data

    def _media_apply(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> dict[str, Any]:
        """Persist current media to ~/.cache/aclas-tools (like xprinter-tools).

        ESC/POS has no SIZE command — apply is local cache only. Omit --height
        or pass --continuous for infinite-length / unfixed stock.
        """
        cached = cache.load_media_cache(**self._cache_ids(info))
        cgeo = cache.cache_geometry(cached) if cached else {}

        width = getattr(args, "width", None)
        if width is None:
            try:
                width = self._query_width_mm(self.open_device(g, info))
            except OSError:
                width = None
        if width is None:
            width = cgeo.get("width_mm")
        if width is None:
            width = DEFAULT_WIDTH_MM
        width_f = float(width)
        if width_f <= 0:
            raise ValueError("--width must be > 0")

        want_continuous = bool(getattr(args, "continuous", False))
        height = getattr(args, "height", None)
        if height is not None and want_continuous:
            raise ValueError("media apply: use either --height or --continuous, not both")
        if height is not None:
            height_f = float(height)
            if height_f <= 0:
                raise ValueError("--height must be > 0")
            continuous = False
        else:
            # Default apply (and explicit --continuous): infinite-length stock.
            continuous = True
            height_f = None

        media = {
            "width_mm": width_f,
            "height_mm": height_f,
            "continuous": continuous,
            "usable_for_print": True,
        }
        # Preserve or set edge calibration (debug frame / printable band).
        for key, attr in (
            ("calibrate_left_mm", "calibrate_left"),
            ("calibrate_right_mm", "calibrate_right"),
            ("calibrate_top_mm", "calibrate_top"),
            ("calibrate_bottom_mm", "calibrate_bottom"),
            ("calibrate_y_mm", "calibrate_y"),
            ("deadzone_top_mm", "deadzone_top"),
        ):
            val = getattr(args, attr, None)
            if val is not None:
                media[key] = float(val)
            elif cgeo.get(key) is not None:
                media[key] = cgeo[key]
        path = self._save_cache(media, info, source="media apply")
        return {
            "applied": True,
            "width_mm": width_f,
            "height_mm": height_f,
            "continuous": continuous,
            "calibrate_left_mm": media.get("calibrate_left_mm"),
            "calibrate_right_mm": media.get("calibrate_right_mm"),
            "calibrate_top_mm": media.get("calibrate_top_mm"),
            "calibrate_bottom_mm": media.get("calibrate_bottom_mm"),
            "calibrate_y_mm": media.get("calibrate_y_mm"),
            "deadzone_top_mm": media.get("deadzone_top_mm"),
            "cache": str(path),
            "note": (
                "infinite-length / unfixed stock (fit-count=min → one content-sized page)"
                if continuous
                else "fixed segment length"
            ),
        }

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
        """CLI > local media cache > default width. Never invent height.

        Live ``GS ( E`` width is not used on LPBCCFN (firmware prints
        ``This command is not supported`` on the label).

        Continuous / infinite-length media (omit --height, or cache with
        continuous=true): tall virtual page for layout; emit path sizes to
        content. ``fit-count=min`` then resolves to a single page whose
        length follows the ink. Pass ``--height N`` (or cache a fixed height
        via ``media apply --height``) for fixed segment pagination.
        """
        width = getattr(args, "width", None)
        height = getattr(args, "height", None)
        source = "cli"

        cached = cache.load_media_cache(**self._cache_ids(info))
        cgeo = cache.cache_geometry(cached) if cached else {}

        if width is None and cgeo.get("width_mm") is not None:
            width = cgeo["width_mm"]
            source = "cache"
        if width is None:
            width = DEFAULT_WIDTH_MM
            source = "fallback"

        width_mm = float(width)
        if width_mm <= 0:
            raise ValueError("--width must be > 0")

        if height is not None:
            height_mm = float(height)
            if height_mm <= 0:
                raise ValueError("--height must be > 0")
            print(f"geometry source: {source}", file=sys.stderr)
            return escpos.PaperGeometry(
                width_mm=width_mm, height_mm=height_mm, continuous=False
            )

        # No CLI --height: cache fixed height, else continuous (linerless default).
        if cached and not cgeo.get("continuous") and cgeo.get("height_mm") is not None:
            print(f"geometry source: cache", file=sys.stderr)
            return escpos.PaperGeometry(
                width_mm=width_mm,
                height_mm=float(cgeo["height_mm"]),
                continuous=False,
            )

        # Infinite-length stock: layout uses a tall virtual page; strip length
        # follows content. fit-count=min → one page.
        if source == "cli":
            source = "continuous"
        print(f"geometry source: {source} (continuous)", file=sys.stderr)
        return escpos.PaperGeometry(
            width_mm=width_mm,
            height_mm=escpos.CONTINUOUS_LAYOUT_HEIGHT_MM,
            continuous=True,
        )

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
        import labelutils

        from ..escpos_backend import BACKEND

        if getattr(args, "landscape", False):
            orientation: labelutils.OrientationName = "landscape"
        elif getattr(args, "portrait", False):
            orientation = "portrait"
        elif bool(getattr(geo, "continuous", False)):
            # Infinite-length roll: paper long edge is the feed → portrait.
            orientation = "portrait"
        else:
            orientation = "auto"

        font_size_pt = labelutils.parse_length_pt(
            getattr(args, "font_size", None),
            default_unit="pt",
            default=labelutils.DEFAULT_DOC_BODY_FONT_PT,
        )
        assert font_size_pt is not None
        min_font_pt = labelutils.parse_length_pt(
            getattr(args, "min_font_size", None),
            default_unit="pt",
            default=labelutils.DEFAULT_MIN_FONT_PT,
            font_pt=font_size_pt,
        )
        assert min_font_pt is not None
        if min_font_pt <= 0:
            raise ValueError("--min-font-size must be > 0")
        margin_text = getattr(args, "margin", None)
        margins = labelutils.MarginsMm.parse(
            margin_text,
            ref_mm=geo.width_mm,
            font_pt=font_size_pt,
        )
        # Floor each side at media-cache calibrate (max, not sum). Keep ~1 mm
        # inside the calibrate line so --debug dashes do not paint over the
        # first glyph stem (T/F were bisected when margin==cal).
        from ..escpos_backend import BACKEND as _be

        _CLEAR_MM = 1.0

        def _floor(side: str, cal_attr: str) -> float:
            css = float(getattr(margins, side, 0) or 0)
            cal = getattr(_be, cal_attr, None)
            if cal is None:
                return css
            cal_f = float(cal)
            need = cal_f + (_CLEAR_MM if cal_f > 0 else 0.0)
            return max(css, need)

        margins = labelutils.MarginsMm(
            left=_floor("left", "calibrate_left_mm"),
            right=_floor("right", "calibrate_right_mm"),
            top=_floor("top", "calibrate_top_mm"),
            bottom=_floor("bottom", "calibrate_bottom_mm"),
        )
        scale_up = bool(getattr(args, "scale_up", False))
        continuous = bool(getattr(geo, "continuous", False))
        # Continuous roll: fit to width (height follows content). Fixed pages
        # keep image default "fit" / doc default "none".
        img_default = "fit-width" if continuous else "fit"
        doc_default = "fit-width" if continuous else "none"
        img_scale, img_fit = labelutils.resolve_scale_fit(
            scale=getattr(args, "scale", None),
            fit=getattr(args, "fit", None),
            scale_up=scale_up,
            default_scale=img_default,
        )
        # Docs: --scale fit without --fit ⇒ contain (whole text on the page).
        doc_fit_cli = getattr(args, "fit", None)
        doc_scale, doc_fit = labelutils.resolve_scale_fit(
            scale=getattr(args, "scale", None),
            fit=doc_fit_cli,
            scale_up=scale_up,
            default_scale=doc_default,
        )
        if doc_fit_cli is None and doc_scale == "fit" and doc_fit == "cover":
            doc_fit = "contain"
        dither, threshold, adjust, _image_type = labelutils.resolve_image_render(
            image_type=getattr(args, "image_type", None),
            dither=getattr(args, "dither", None),
            threshold=getattr(args, "threshold", None),
            brightness=getattr(args, "brightness", None),
            contrast=getattr(args, "contrast", None),
            exposure=getattr(args, "exposure", None),
            channel=getattr(args, "channel", None),
        )
        threshold_locked = getattr(args, "threshold", None) is not None
        # Default min: with continuous / infinite-length media the tall page
        # makes min resolve to 1 and the emit path sizes the strip to content.
        fit_count = labelutils.parse_fit_count(
            getattr(args, "fit_count", None), default="min"
        )
        min_fill_arg = getattr(args, "min_fill", None)
        min_fill = (
            float(min_fill_arg) if min_fill_arg is not None else labelutils.DEFAULT_MIN_FILL
        )
        if not 0.0 < min_fill <= 1.0:
            raise ValueError("--min-fill must be in (0, 1]")
        line_height = getattr(args, "line_height", None)
        # Empty stacks ⇒ DocFonts.clamp() fills DEFAULT_FONT_*; pass "" rather
        # than the name tuples (clamp also accepts tuples for older callers).
        try:
            font_weight = labelutils.parse_font_weight(
                getattr(args, "font_weight", None)
            )
        except ValueError as e:
            raise ValueError(f"--font-weight: {e}") from e
        fonts = labelutils.DocFonts(
            family=getattr(args, "font_family", None) or "",
            sans=getattr(args, "font_sans", None) or "",
            serif=getattr(args, "font_serif", None) or "",
            mono=getattr(args, "font_mono", None) or "",
            body=getattr(args, "font_body", None) or "sans",
            weight=font_weight,
            size_pt=font_size_pt,
            line_height=float(line_height) if line_height is not None else 1.35,
        ).clamp()

        images, docs, unknown = labelutils.classify_inputs(files)
        typed_docs: list[tuple[Path, Optional[str]]] = [(d, None) for d in docs]
        bad: list[str] = []
        for u in unknown:
            if labelutils.looks_like_text(u):
                typed_docs.append((u, ".txt"))
            else:
                bad.append(str(u))
        if bad:
            raise ValueError("unsupported file type(s): " + ", ".join(bad))

        out: list[tuple[bytes, Any, str]] = []
        if images:
            for job, plan in labelutils.render_images(
                images,
                geo,
                orientation=orientation,
                dither=dither,
                margins=margins,
                threshold=threshold,
                backend=BACKEND,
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
                rendered = labelutils.render_document_pages(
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
                    backend=BACKEND,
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
        debug = bool(getattr(args, "debug", False))

        try:
            geo = self._paper_geometry(g, args, info)
        except ValueError as e:
            print(f"print: {e}", file=sys.stderr)
            return 2
        width_mm = int(round(geo.width_mm))

        from ..escpos_backend import BACKEND

        jobs: list[tuple[bytes, Any, str]] = []
        prev_debug = bool(getattr(BACKEND, "debug_marks", False))
        prev_cal = (
            getattr(BACKEND, "calibrate_left_mm", None),
            getattr(BACKEND, "calibrate_right_mm", None),
            getattr(BACKEND, "calibrate_top_mm", None),
            getattr(BACKEND, "calibrate_bottom_mm", None),
            getattr(BACKEND, "calibrate_y_mm", None),
            getattr(BACKEND, "deadzone_top_mm", None),
        )
        BACKEND.debug_marks = debug
        cached = cache.load_media_cache(**self._cache_ids(info))
        cgeo = cache.cache_geometry(cached) if cached else {}
        BACKEND.calibrate_left_mm = cgeo.get("calibrate_left_mm")
        BACKEND.calibrate_right_mm = cgeo.get("calibrate_right_mm")
        BACKEND.calibrate_top_mm = cgeo.get("calibrate_top_mm")
        BACKEND.calibrate_bottom_mm = cgeo.get("calibrate_bottom_mm")
        BACKEND.calibrate_y_mm = cgeo.get("calibrate_y_mm")
        BACKEND.deadzone_top_mm = cgeo.get("deadzone_top_mm")
        try:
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
        finally:
            BACKEND.debug_marks = prev_debug
            (
                BACKEND.calibrate_left_mm,
                BACKEND.calibrate_right_mm,
                BACKEND.calibrate_top_mm,
                BACKEND.calibrate_bottom_mm,
                BACKEND.calibrate_y_mm,
                BACKEND.deadzone_top_mm,
            ) = prev_cal

        if not jobs:
            print(
                "error: specify --test, --qr, --wifi-qr, --text, or FILE "
                "(image/document)",
                file=sys.stderr,
            )
            return 2

        payload = b"".join(job for job, _plan, _desc in jobs)
        if preview:
            import labelutils

            from ..escpos_backend import BACKEND

            print("print --preview (no print)")
            if geo.continuous:
                paper = f"{geo.width_mm:g}mm continuous"
            else:
                paper = f"{geo.width_mm:g}x{geo.height_mm:g}mm"
            print(
                f"paper: {paper} "
                f"@{escpos.DPI}dpi post={post} copies={copies}"
            )
            plans: list[Any] = []
            for job, plan, desc in jobs:
                print("---")
                if plan is None:
                    print(f"  {desc}")
                else:
                    for line in labelutils.plan_summary(plan, size_label="paper"):
                        print(f"  {line}")
                    plans.append(plan)
                print(f"  bytes: {len(job)}")
            if geo.continuous:
                heights = [
                    getattr(plan, "label_h_mm", None)
                    for _job, plan, _d in jobs
                    if plan is not None
                ]
                height_s = (
                    f"{max(h for h in heights if h is not None):g}"
                    if any(h is not None for h in heights)
                    else "auto"
                )
            else:
                height_s = f"{geo.height_mm:g}"
            print(
                f"bytes={len(payload)} width_mm={width_mm} "
                f"height_mm={height_s} pages={len(jobs)} via={via}"
            )
            if g.verbose > 1 or (g.verbose and not files):
                print(payload.hex())
            written = labelutils.write_preview_pdfs(
                plans,
                output=getattr(args, "output", None),
                backend=BACKEND,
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
        rc = self._send(g, info, payload, title="aclas print", via=via)
        if rc == 0:
            to_cache: dict[str, Any] = {
                "width_mm": geo.width_mm,
                "continuous": bool(geo.continuous),
                "usable_for_print": True,
            }
            if geo.continuous:
                to_cache["height_mm"] = None
            else:
                to_cache["height_mm"] = geo.height_mm
            # Keep paper-edge calibration across print saves.
            if cached:
                for key in (
                    "calibrate_left_mm",
                    "calibrate_right_mm",
                    "calibrate_top_mm",
                    "calibrate_bottom_mm",
                    "calibrate_y_mm",
                    "deadzone_top_mm",
                ):
                    if cached.get(key) is not None:
                        to_cache[key] = cached[key]
            self._save_cache(to_cache, info, source="print")
        return rc

    def raw_cmd(self, g, args, info) -> int:
        data = b""
        if getattr(args, "file", None):
            data = Path(args.file).read_bytes()
        elif getattr(args, "raw_command", None):
            # hex bytes like "1b 40" or ascii text
            cmd = args.raw_command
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

        try:
            escpos.assert_job_commands(job)
        except ValueError as e:
            print(f"print: {e}", file=sys.stderr)
            return 2

        if mode == "cups":
            job_id = cups_mod.print_raw(job, queue=g.cups, title=title)
            if g.verbose:
                print(f"cups job_id={job_id} bytes={len(job)}")
            return 0

        device = self.open_device(g, info)
        with device:
            # Long GS v 0 jobs sometimes ignore a cut glued on the same write;
            # QR stickers cut reliably — flush body, then send GS V alone.
            body, cut_bytes = escpos.split_trailing_cut(job)
            device.write(body)
            if cut_bytes:
                time.sleep(0.2)
                device.write(cut_bytes)
        kind = "net" if isinstance(device, NetworkDevice) else "usblp"
        if g.verbose:
            print(
                f"{kind} {device.path} bytes={len(job)}"
                + (f" cut={len(cut_bytes)}" if cut_bytes else "")
            )
        return 0
