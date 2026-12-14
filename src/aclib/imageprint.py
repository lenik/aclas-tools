# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rasterize images to ESC/POS GS v 0 jobs (dither, margins, orientation)."""

from __future__ import annotations

import math
import re
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal, Optional, Sequence, Union

from PIL import Image, ImageEnhance, ImageOps

from . import escpos

# Auto --fit-count: content fill on the paper cross-axis must be ≥ this
# (unless --scale-up is off and native size cannot reach it).
DEFAULT_MIN_FILL = 0.62
# Document CSS body size (see docprint._html_wrap); scale-down must keep
# effective body text ≥ DEFAULT_MIN_FONT_PT.
DEFAULT_DOC_BODY_FONT_PT = 11.0
DEFAULT_MIN_FONT_PT = 6.0

FitCountMode = Literal["min", "normal"]
FitCountArg = Union[int, FitCountMode]


def min_scale_for_font(
    min_font_pt: float,
    *,
    base_font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
) -> float:
    """Smallest uniform scale that keeps *base_font_pt* ≥ *min_font_pt*."""
    base = float(base_font_pt)
    need = float(min_font_pt)
    if base <= 0 or need <= 0:
        return 0.0
    return min(1.0, need / base)

# Pillow < 9.1 (e.g. Ubuntu 22.04) lacks Image.Resampling / Transpose / Dither.
_RESAMPLE_LANCZOS = getattr(
    getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS
)
_RESAMPLE_BILINEAR = getattr(
    getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR
)
_TRANSPOSE_ROTATE_90 = getattr(
    getattr(Image, "Transpose", Image), "ROTATE_90", Image.ROTATE_90
)
_DITHER_FLOYD = getattr(
    getattr(Image, "Dither", Image), "FLOYDSTEINBERG", Image.FLOYDSTEINBERG
)

DitherName = Literal[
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
]
OrientationName = Literal["auto", "landscape", "portrait"]
ScaleName = Literal["none", "fit", "fit-width", "fit-height"]
FitMode = Literal["fill", "cover", "contain", "none"]
ChannelName = Literal["r", "g", "b", "c", "m", "y", "k", "h", "s", "v"]
ImageType = Literal[
    "portrait",
    "animal",
    "food",
    "landscape",
    "product",
    "scan",
    "anime",
]
Tonality = Literal["high-key", "low-key", "mid-key", "high-contrast"]

SCALE_NAMES: tuple[ScaleName, ...] = ("none", "fit", "fit-width", "fit-height")
FIT_MODES: tuple[FitMode, ...] = ("fill", "cover", "contain", "none")
DITHER_NAMES: tuple[DitherName, ...] = (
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
)
CHANNEL_NAMES: tuple[ChannelName, ...] = (
    "r",
    "g",
    "b",
    "c",
    "m",
    "y",
    "k",
    "h",
    "s",
    "v",
)
IMAGE_TYPE_NAMES: tuple[ImageType, ...] = (
    "portrait",
    "animal",
    "food",
    "landscape",
    "product",
    "scan",
    "anime",
)

# English aliases → canonical ImageType.
IMAGE_TYPE_ALIASES: dict[str, ImageType] = {
    "portrait": "portrait",
    "animal": "animal",
    "pet": "animal",
    "food": "food",
    "landscape": "landscape",
    "scenery": "landscape",
    "product": "product",
    "scan": "scan",
    "document": "scan",
    "anime": "anime",
    "illustration": "anime",
}


# CSS-like lengths: number + optional unit (default depends on caller).
_LENGTH_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"([a-zA-Z%]+)?\s*$"
)

# Absolute / font-relative units → millimetres (px = CSS reference pixel @ 96dpi).
_MM_PER_UNIT = {
    "mm": 1.0,
    "cm": 10.0,
    "q": 0.25,  # CSS Q = 1/4 mm
    "in": 25.4,
    "pc": 25.4 / 6.0,
    "pt": 25.4 / 72.0,
    "px": 25.4 / 96.0,
}


def parse_length_token(
    text: str,
    *,
    default_unit: str = "mm",
) -> tuple[float, str]:
    """Parse ``12``, ``12mm``, ``0.5in``, ``11pt``, ``10%``, ``1.2em`` → (value, unit)."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty length")
    m = _LENGTH_RE.match(raw)
    if not m:
        raise ValueError(f"invalid length {text!r}")
    value = float(m.group(1))
    unit = (m.group(2) or default_unit).lower()
    if unit in ("", "mm", "cm", "q", "in", "pc", "pt", "px", "em", "rem", "%"):
        return value, unit if unit else default_unit
    raise ValueError(
        f"unknown unit {unit!r} in {text!r} "
        "(use mm/cm/q/in/pc/pt/px/em/rem/%)"
    )


def length_to_mm(
    value: float,
    unit: str,
    *,
    ref_mm: Optional[float] = None,
    font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
) -> float:
    """Convert a parsed length to millimetres."""
    u = (unit or "mm").lower()
    if u == "%":
        if ref_mm is None or ref_mm <= 0:
            raise ValueError("% length needs a reference size (label width)")
        return float(value) * float(ref_mm) / 100.0
    if u in ("em", "rem"):
        # 1em = current body font size (pt) → mm
        return float(value) * float(font_pt) * (25.4 / 72.0)
    if u not in _MM_PER_UNIT:
        raise ValueError(f"unknown unit {unit!r}")
    return float(value) * _MM_PER_UNIT[u]


def length_to_pt(
    value: float,
    unit: str,
    *,
    font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
) -> float:
    """Convert a parsed length to typographic points (for ``--font-size``)."""
    u = (unit or "pt").lower()
    if u == "%":
        return float(value) * float(font_pt) / 100.0
    if u in ("em", "rem"):
        return float(value) * float(font_pt)
    if u == "pt":
        return float(value)
    if u == "pc":
        return float(value) * 12.0
    if u == "px":
        return float(value) * 72.0 / 96.0
    if u in _MM_PER_UNIT:
        return length_to_mm(value, u) * 72.0 / 25.4
    raise ValueError(f"unknown unit {unit!r}")


def parse_length_mm(
    text: str,
    *,
    default_unit: str = "mm",
    ref_mm: Optional[float] = None,
    font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
) -> float:
    value, unit = parse_length_token(text, default_unit=default_unit)
    return length_to_mm(value, unit, ref_mm=ref_mm, font_pt=font_pt)


def parse_length_pt(
    text: Union[str, float, int, None],
    *,
    default_unit: str = "pt",
    default: Optional[float] = None,
    font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
) -> Optional[float]:
    """Parse a font-size-like CLI value to points; ``None`` → *default*."""
    if text is None:
        return default
    if isinstance(text, (int, float)):
        return length_to_pt(float(text), default_unit, font_pt=font_pt)
    raw = str(text).strip()
    if not raw:
        return default
    value, unit = parse_length_token(raw, default_unit=default_unit)
    return length_to_pt(value, unit, font_pt=font_pt)


@dataclass
class MarginsMm:
    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0

    @classmethod
    def parse(
        cls,
        text: Optional[str],
        *,
        uniform: Optional[float] = None,
        ref_mm: Optional[float] = None,
        font_pt: float = DEFAULT_DOC_BODY_FONT_PT,
        default_unit: str = "mm",
    ) -> "MarginsMm":
        """Parse CSS margin shorthand ``T[,R[,B[,L]]]`` (default unit mm).

        1 value → all sides; 2 → T/B, L/R; 3 → T, L/R, B; 4 → T, R, B, L.
        *uniform* is a deprecated alias for a single bare millimetre value.
        """
        if uniform is not None and text:
            raise ValueError("use either --margin or --margins, not both")
        if uniform is not None:
            u = float(uniform)
            return cls(left=u, top=u, right=u, bottom=u)
        if not text or not str(text).strip():
            return cls()
        # Allow spaces around commas: "2mm, 1em, 4, 8px"
        raw_parts = [p.strip() for p in str(text).split(",")]
        if any(p == "" for p in raw_parts):
            raise ValueError(
                "--margin needs CSS shorthand T[,R[,B[,L]]] "
                f"(got {text!r})"
            )
        parts = raw_parts
        if len(parts) not in (1, 2, 3, 4):
            raise ValueError(
                "--margin needs CSS shorthand T[,R[,B[,L]]] "
                "(1–4 lengths; default unit mm)"
            )

        def _mm(tok: str) -> float:
            return parse_length_mm(
                tok, default_unit=default_unit, ref_mm=ref_mm, font_pt=font_pt
            )

        if len(parts) == 1:
            v = _mm(parts[0])
            return cls(left=v, top=v, right=v, bottom=v)
        if len(parts) == 2:
            tb, lr = _mm(parts[0]), _mm(parts[1])
            return cls(left=lr, top=tb, right=lr, bottom=tb)
        if len(parts) == 3:
            t, lr, b = _mm(parts[0]), _mm(parts[1]), _mm(parts[2])
            return cls(left=lr, top=t, right=lr, bottom=b)
        t, r, b, left = (_mm(parts[0]), _mm(parts[1]), _mm(parts[2]), _mm(parts[3]))
        return cls(left=left, top=t, right=r, bottom=b)


@dataclass
class ImageAdjust:
    """Tone / channel controls applied before dither (images)."""

    brightness: float = 0.0  # -1 .. 1
    contrast: float = 0.0  # -1 .. 1
    exposure: float = 0.0  # -1 .. 1 (EV-like, ×2^exposure)
    channel: ChannelName = "v"

    def clamp(self) -> "ImageAdjust":
        def _c(v: float) -> float:
            return max(-1.0, min(1.0, float(v)))

        ch = self.channel.lower()  # type: ignore[assignment]
        if ch not in CHANNEL_NAMES:
            raise ValueError(f"channel must be one of {', '.join(CHANNEL_NAMES)}")
        return ImageAdjust(
            brightness=_c(self.brightness),
            contrast=_c(self.contrast),
            exposure=_c(self.exposure),
            channel=ch,  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class ImagePreset:
    """Dither + tone defaults for a subject type (thermal 1-bit)."""

    dither: DitherName
    brightness: float = 0.0
    contrast: float = 0.0
    exposure: float = 0.0
    channel: ChannelName = "v"
    threshold: int = 128
    note: str = ""


# Tuned for 203 dpi thermal dot-gain. Presets prefer modern kernels where they
# beat classic FS/Atkinson on the subject class (see docs dither gallery).
IMAGE_PRESETS: dict[ImageType, ImagePreset] = {
    "portrait": ImagePreset(
        dither="zhoufang",
        brightness=0.05,
        contrast=0.08,
        note="skin/faces: Zhou–Fang threshold modulation → clean tone, few worms",
    ),
    "animal": ImagePreset(
        dither="zhoufang",
        brightness=0.10,
        contrast=0.12,
        note="fur/eyes: Zhou–Fang keeps midtone texture without muddy FS worms",
    ),
    "food": ImagePreset(
        dither="ostromoukhov",
        brightness=0.10,
        contrast=0.08,
        note="gloss/texture: Ostromoukhov variable weights reduce worming vs FS",
    ),
    "landscape": ImagePreset(
        dither="ostromoukhov",
        brightness=0.12,
        contrast=0.05,
        note="skies/gradients: Ostromoukhov smooths continuous tone without worms",
    ),
    "product": ImagePreset(
        dither="structure",
        brightness=0.12,
        contrast=0.10,
        note="product edges on light bg: structure-aware keeps outlines sharp",
    ),
    "scan": ImagePreset(
        dither="structure",
        brightness=0.0,
        contrast=0.18,
        threshold=140,
        note="text/diagrams: structure-aware preserves strokes; threshold for pure B/W",
    ),
    "anime": ImagePreset(
        dither="structure",
        brightness=0.04,
        contrast=0.10,
        note="line art + soft shade: structure-aware; bluenoise for cel/screentone",
    ),
}

# Back-compat aliases
PhotoPreset = ImagePreset
PHOTO_PRESETS = IMAGE_PRESETS
PHOTO_TYPE_NAMES = IMAGE_TYPE_NAMES


@dataclass(frozen=True)
class HistogramTone:
    """Luminance histogram summary used to set the binarization waterline."""

    tonality: Tonality
    mean: float
    median: float
    p10: float
    p90: float
    stdev: float
    waterline: int  # effective threshold after tonality shift


def analyze_histogram(gray: Image.Image) -> HistogramTone:
    """Classify high-key / low-key / mid-key / high-contrast from an ``L`` image."""
    if gray.mode != "L":
        gray = gray.convert("L")
    # Downsample for speed on large photos.
    sample = gray
    w, h = gray.size
    if w * h > 400_000:
        scale = (400_000 / (w * h)) ** 0.5
        sample = gray.resize(
            (max(1, int(w * scale)), max(1, int(h * scale))),
            _RESAMPLE_BILINEAR,
        )
    hist = sample.histogram()[:256]
    total = sum(hist) or 1
    # Cumulative for percentiles.
    cum = 0
    p10 = p50 = p90 = 0
    mean_acc = 0.0
    for i, c in enumerate(hist):
        mean_acc += i * c
        cum += c
        if cum >= total * 0.10 and p10 == 0 and i > 0:
            p10 = i
        if cum >= total * 0.50 and p50 == 0:
            p50 = i
        if cum >= total * 0.90 and p90 == 0:
            p90 = i
    mean = mean_acc / total
    # Population stdev.
    var = sum(((i - mean) ** 2) * c for i, c in enumerate(hist)) / total
    stdev = var**0.5
    spread = p90 - p10

    if stdev >= 72 and spread >= 160:
        tonality: Tonality = "high-contrast"
    elif mean >= 168 or p50 >= 175:
        tonality = "high-key"
    elif mean <= 88 or p50 <= 80:
        tonality = "low-key"
    else:
        tonality = "mid-key"

    return HistogramTone(
        tonality=tonality,
        mean=round(mean, 2),
        median=float(p50),
        p10=float(p10),
        p90=float(p90),
        stdev=round(stdev, 2),
        waterline=128,  # filled by waterline_from_tone
    )


def waterline_from_tone(
    tone: HistogramTone,
    *,
    base_threshold: int = 128,
) -> HistogramTone:
    """Shift the binarization waterline from histogram tonality.

    High-key (bright): raise waterline so only darker structure burns.
    Low-key (dark): lower waterline so midtones are not crushed to black.
    High-contrast: nudge toward Otsu-like mid between p10/p90.
    """
    base = max(0, min(255, int(base_threshold)))
    if tone.tonality == "high-key":
        # Bias toward keeping whites; print the darker features.
        wl = int(round(base + 0.35 * (tone.mean - 128) + 8))
    elif tone.tonality == "low-key":
        wl = int(round(base + 0.35 * (tone.mean - 128) - 8))
    elif tone.tonality == "high-contrast":
        mid = 0.5 * (tone.p10 + tone.p90)
        wl = int(round(0.5 * base + 0.5 * mid))
    else:
        wl = int(round(base + 0.20 * (tone.median - 128)))
    wl = max(48, min(208, wl))
    return HistogramTone(
        tonality=tone.tonality,
        mean=tone.mean,
        median=tone.median,
        p10=tone.p10,
        p90=tone.p90,
        stdev=tone.stdev,
        waterline=wl,
    )


def normalize_image_type(value: Optional[str]) -> Optional[ImageType]:
    if value is None or value == "":
        return None
    key = str(value).strip().lower()
    hit = IMAGE_TYPE_ALIASES.get(key)
    if hit is None:
        raise ValueError(
            f"unknown --image-type {value!r}; use one of: "
            + ", ".join(IMAGE_TYPE_NAMES)
        )
    return hit


# Back-compat
normalize_photo_type = normalize_image_type


def resolve_image_render(
    *,
    image_type: Optional[str] = None,
    dither: Optional[str] = None,
    threshold: Optional[int] = None,
    brightness: Optional[float] = None,
    contrast: Optional[float] = None,
    exposure: Optional[float] = None,
    channel: Optional[str] = None,
) -> tuple[DitherName, int, ImageAdjust, Optional[ImageType]]:
    """Merge --image-type preset with explicit CLI overrides.

    Explicit ``--dither`` / tone flags win over the preset. Without a type,
    dither defaults to floyd and tone to 0. ``threshold`` here is a *base*
    waterline; ``place_raster`` refines it from the image histogram unless
    the caller locked the threshold.
    """
    itype = normalize_image_type(image_type)
    preset = IMAGE_PRESETS[itype] if itype else None

    if dither is not None and dither != "":
        dname: DitherName = dither  # type: ignore[assignment]
    elif preset is not None:
        dname = preset.dither
    else:
        dname = "floyd"
    if dname not in DITHER_NAMES:
        raise ValueError(f"unknown --dither {dither!r}")

    thr = (
        int(threshold)
        if threshold is not None
        else (preset.threshold if preset else 128)
    )
    thr = max(0, min(255, thr))

    def _tone(cli: Optional[float], preset_v: float) -> float:
        return float(preset_v if cli is None else cli)

    adj = ImageAdjust(
        brightness=_tone(brightness, preset.brightness if preset else 0.0),
        contrast=_tone(contrast, preset.contrast if preset else 0.0),
        exposure=_tone(exposure, preset.exposure if preset else 0.0),
        channel=(  # type: ignore[arg-type]
            channel
            if channel is not None
            else (preset.channel if preset else "v")
        ),
    ).clamp()
    return dname, thr, adj, itype


def resolve_photo_render(
    *,
    photo_type: Optional[str] = None,
    image_type: Optional[str] = None,
    dither: Optional[str] = None,
    threshold: Optional[int] = None,
    brightness: Optional[float] = None,
    contrast: Optional[float] = None,
    exposure: Optional[float] = None,
    channel: Optional[str] = None,
) -> tuple[DitherName, int, ImageAdjust, Optional[ImageType]]:
    """Deprecated alias for :func:`resolve_image_render`."""
    return resolve_image_render(
        image_type=image_type or photo_type,
        dither=dither,
        threshold=threshold,
        brightness=brightness,
        contrast=contrast,
        exposure=exposure,
        channel=channel,
    )


@dataclass
class ImageRenderPlan:
    path: str
    orientation: OrientationName
    rotated: bool
    dither: DitherName
    margins: MarginsMm
    label_w_mm: float
    label_h_mm: float
    printable_w_mm: float
    printable_h_mm: float
    image_w_px: int
    image_h_px: int
    placed_x_dots: int
    placed_y_dots: int
    placed_w_dots: int
    placed_h_dots: int
    copies: int
    scale: ScaleName = "fit"
    fit: FitMode = "cover"
    scale_factor: float = 1.0
    page_index: int = 1
    page_count: int = 1
    brightness: float = 0.0
    contrast: float = 0.0
    exposure: float = 0.0
    channel: ChannelName = "v"
    threshold: int = 128
    tonality: Optional[Tonality] = None
    histo_mean: float = 0.0
    histo_median: float = 0.0
    waterline: int = 128
    # 1-bit content bitmap for --preview PDF (not part of equality/repr).
    preview_mono: Optional[Image.Image] = field(
        default=None, repr=False, compare=False
    )


def default_orientation(label_w_mm: float, label_h_mm: float) -> OrientationName:
    """Paper wider than tall → landscape; else portrait."""
    return "landscape" if label_w_mm >= label_h_mm else "portrait"


def is_square_paper(label_w_mm: float, label_h_mm: float) -> bool:
    """Square page (linerless default height = width): rotation gains nothing."""
    return abs(float(label_w_mm) - float(label_h_mm)) < 0.01


def auto_orientation(
    content_size: tuple[int, int], label_w_mm: float, label_h_mm: float
) -> OrientationName:
    """Auto orientation: match the paper, or keep native aspect on square paper."""
    if is_square_paper(label_w_mm, label_h_mm):
        w, h = content_size
        return "landscape" if w >= h else "portrait"
    return default_orientation(label_w_mm, label_h_mm)


def resolve_orientation(
    requested: Optional[str],
    *,
    label_w_mm: float,
    label_h_mm: float,
    default: OrientationName | str = "paper",
) -> OrientationName:
    """Resolve CLI orientation.

    *default*:
      - ``paper`` — follow label aspect (images historically).
      - ``portrait`` / ``landscape`` — fixed content default (documents).
      - ``native`` — do not rotate; keep source aspect (images).
    """
    if requested in ("landscape", "portrait"):
        return requested  # type: ignore[return-value]
    if default in ("portrait", "landscape"):
        return default  # type: ignore[return-value]
    if default == "native":
        # Caller skips rotation when orientation stays "auto" + apply_orientation
        # uses native; we return paper only as a label for the plan.
        return default_orientation(label_w_mm, label_h_mm)
    return default_orientation(label_w_mm, label_h_mm)


def maybe_rotate_native(img: Image.Image) -> tuple[Image.Image, bool]:
    """No-op rotate — keep the image's native orientation."""
    return img, False


def resolve_scale_fit(
    *,
    scale: Optional[str],
    fit: Optional[str],
    scale_up: bool = False,
    default_scale: ScaleName = "fit",
) -> tuple[ScaleName, FitMode]:
    """Resolve CLI --scale/--fit/--scale-up into (scale, object-fit).

    * ``--fit <object-fit>`` alone implies ``--scale fit``.
    * ``--scale fit|fit-width|fit-height`` kept as-is (not overwritten by --fit).
    * Object-fit default is ``cover`` when scaling; ``none`` when ``--scale none``.
    * ``--scale-up`` allows ``contain`` / fit-width / fit-height to enlarge
      (without it, contain never upscales).
    """
    del scale_up  # used by callers via allow_upscale; kept for API stability
    fit_arg = fit
    scale_arg = scale
    if fit_arg is not None and scale_arg is None:
        scale_arg = "fit"
    if scale_arg is None:
        scale_arg = default_scale
    if scale_arg not in SCALE_NAMES:
        raise ValueError(f"unknown --scale {scale_arg!r}")
    scale_n: ScaleName = scale_arg  # type: ignore[assignment]
    if scale_n == "none":
        return "none", "none"
    mode: FitMode = fit_arg if fit_arg is not None else "cover"  # type: ignore[assignment]
    if mode not in FIT_MODES:
        raise ValueError(f"unknown --fit {mode!r}")
    return scale_n, mode


def parse_fit_count(value: object, *, default: FitCountArg = "min") -> FitCountArg:
    """Parse ``--fit-count``: positive int, ``min``, or ``normal``."""
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"invalid --fit-count {value!r}")
    if isinstance(value, int):
        if value < 1:
            raise ValueError("--fit-count must be ≥ 1")
        return value
    if isinstance(value, float):
        if not value.is_integer() or value < 1:
            raise ValueError("--fit-count must be ≥ 1")
        return int(value)
    text = str(value).strip().lower()
    if text in ("min", "normal"):
        return text  # type: ignore[return-value]
    try:
        n = int(text, 10)
    except ValueError as e:
        raise ValueError(
            f"invalid --fit-count {value!r}; use a positive int, 'min', or 'normal'"
        ) from e
    if n < 1:
        raise ValueError("--fit-count must be ≥ 1")
    return n


def resolve_fit_count(
    content_w: float,
    content_h: float,
    page_w: float,
    page_h: float,
    *,
    mode: FitCountArg = "min",
    min_fill: float = DEFAULT_MIN_FILL,
    scale_up: bool = False,
    min_scale: float = 0.0,
) -> int:
    """Choose page count for ``--scale fit`` from content vs one label page.

    *page_w*/*page_h* are one label in the **same orientation as content**
    (e.g. portrait content on landscape stock ⇒ page is ``paper_h × paper_w``).

    ``normal``
        Maximize paper use without extra scale-down: about
        ``aspect × page_cross / page_along`` pages (ceil). Example: aspect
        1:9, page 63×100 → ``9 × 63/100 ≈ 5.67`` → **6** pages.

    ``min`` (default)
        Fewest pages whose cross-axis fill is still ≥ *min_fill* (default
        0.62). Same example → ``ceil(0.62 × 5.67) = 4``.
        Also respects *min_scale* (from ``--min-font-size``) so scale-down
        cannot shrink body text below the floor.

    Without ``--scale-up``, never ask for more pages than native size needs
    (cannot enlarge ink to meet *min_fill*).
    """
    if isinstance(mode, int):
        return max(1, int(mode))

    cw, ch = float(content_w), float(content_h)
    pw, ph = float(page_w), float(page_h)
    if cw <= 0 or ch <= 0 or pw <= 0 or ph <= 0:
        return 1

    fill = max(0.0, min(1.0, float(min_fill)))
    floor = max(0.0, min(1.0, float(min_scale)))

    # Tall vs wide relative to the page aspect → stack axis.
    tall = ch * pw >= cw * ph
    if tall:
        aspect = ch / cw
        n_full = aspect * pw / ph
        native_factor = min(1.0, pw / cw)
        n_native = max(1, math.ceil(ch * native_factor / ph - 1e-12))
    else:
        aspect = cw / ch
        n_full = aspect * ph / pw
        native_factor = min(1.0, ph / ch)
        n_native = max(1, math.ceil(cw * native_factor / pw - 1e-12))

    if mode == "normal":
        n = max(1, math.ceil(n_full - 1e-12))
    else:
        # min: fill floor + optional font-size floor (more pages ⇒ less shrink).
        n = max(1, math.ceil(fill * n_full - 1e-12))
        if floor > 0:
            n = max(n, max(1, math.ceil(floor * n_full - 1e-12)))

    if not scale_up:
        n = min(n, n_native)
    return max(1, int(n))


def slice_grid(
    img: Image.Image,
    tile_w: int,
    tile_h: int,
    *,
    max_tiles: Optional[int] = None,
) -> list[Image.Image]:
    """Slice *img* into tile_w×tile_h pages (row-major). Pads the last cells white."""
    if tile_w <= 0 or tile_h <= 0:
        raise ValueError("invalid tile size")
    cols = max(1, (img.size[0] + tile_w - 1) // tile_w)
    rows = max(1, (img.size[1] + tile_h - 1) // tile_h)
    canvas_w = cols * tile_w
    canvas_h = rows * tile_h
    if img.size != (canvas_w, canvas_h):
        canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
        canvas.paste(img.convert("RGB"), (0, 0))
        img = canvas
    else:
        img = img.convert("RGB")
    tiles: list[Image.Image] = []
    for row in range(rows):
        for col in range(cols):
            if max_tiles is not None and len(tiles) >= max_tiles:
                return tiles
            x0 = col * tile_w
            y0 = row * tile_h
            tiles.append(img.crop((x0, y0, x0 + tile_w, y0 + tile_h)))
    return tiles or [Image.new("RGB", (tile_w, tile_h), (255, 255, 255))]


def layout_for_fit_count(
    img: Image.Image,
    box_w: int,
    box_h: int,
    *,
    scale: ScaleName,
    fit_count: int,
    allow_upscale: bool = True,
    min_scale: float = 0.0,
) -> tuple[list[Image.Image], float, tuple[int, int]]:
    """Scale *img* into label tiles according to --scale + --fit-count C.

    Returns ``(tiles, factor, (cols, rows))``.

    * ``fit`` — pack into ≤C labels along the **dominant** axis (tall →
      vertical stack, wide → horizontal). Used after orientation matching
      so long documents stay readable instead of a hairline on one label.
    * ``fit-width`` — target width = C·page_width; height from aspect → C×X tiles
      when upscaling is allowed.
    * ``fit-height`` — target height = C·page_height; width from aspect → Y×C tiles
      when upscaling is allowed.

    When *allow_upscale* is false, never enlarge (factor ≤ 1): keep the document's
    native size (e.g. rendered font size), but still shrink if it exceeds the
    C-page budget. *min_scale* (from ``--min-font-size``) floors scale-down.
    """
    src = img.convert("RGB")
    sw, sh = src.size
    if sw <= 0 or sh <= 0:
        raise ValueError("empty image for tiling")
    c = max(1, int(fit_count))
    floor = max(0.0, min(1.0, float(min_scale)))

    def _apply_floor(factor: float) -> float:
        if not allow_upscale:
            factor = min(factor, 1.0)
        if floor > 0:
            factor = max(factor, floor)
        return factor

    if scale == "fit":
        # Dominant axis: match how resolve_fit_count counts pages.
        tall = sh * box_w >= sw * box_h
        if tall:
            target_h = box_h * c
            factor = _apply_floor(min(box_w / sw, target_h / sh))
            dw = max(1, int(round(sw * factor)))
            dh = max(1, int(round(sh * factor)))
            scaled = src.resize((dw, dh), _RESAMPLE_LANCZOS)
            canvas_h = min(target_h, max(box_h, ((dh + box_h - 1) // box_h) * box_h))
            canvas = Image.new("RGB", (box_w, canvas_h), (255, 255, 255))
            canvas.paste(scaled, ((box_w - dw) // 2, 0))
            tiles = slice_grid(canvas, box_w, box_h, max_tiles=c)
            return tiles, factor, (1, len(tiles))

        # Wide strip (typical after rotating a long portrait doc onto landscape).
        target_w = box_w * c
        factor = _apply_floor(min(target_w / sw, box_h / sh))
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        scaled = src.resize((dw, dh), _RESAMPLE_LANCZOS)
        cols = min(c, max(1, (dw + box_w - 1) // box_w))
        rows = max(1, (dh + box_h - 1) // box_h)
        canvas = Image.new("RGB", (cols * box_w, rows * box_h), (255, 255, 255))
        y0 = max(0, (box_h - dh) // 2) if rows == 1 else 0
        canvas.paste(scaled, (0, y0))
        return slice_grid(canvas, box_w, box_h, max_tiles=c), factor, (cols, rows)

    if scale == "fit-width":
        # Target width = C·page_width → C×X labels when upscaling.
        target_w = c * box_w
        factor = _apply_floor(target_w / sw)
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        scaled = src.resize((dw, dh), _RESAMPLE_LANCZOS)
        if allow_upscale:
            cols = c  # width forced to C pages; don't lose a column to rounding
        else:
            cols = min(c, max(1, (dw + box_w - 1) // box_w))
        rows = max(1, (dh + box_h - 1) // box_h)
        canvas = Image.new("RGB", (cols * box_w, rows * box_h), (255, 255, 255))
        canvas.paste(scaled, (0, 0))
        return slice_grid(canvas, box_w, box_h), factor, (cols, rows)

    if scale == "fit-height":
        # Target height = C·page_height → Y×C labels when upscaling.
        target_h = c * box_h
        factor = _apply_floor(target_h / sh)
        dw = max(1, int(round(sw * factor)))
        dh = max(1, int(round(sh * factor)))
        scaled = src.resize((dw, dh), _RESAMPLE_LANCZOS)
        if allow_upscale:
            rows = c
        else:
            rows = min(c, max(1, (dh + box_h - 1) // box_h))
        cols = max(1, (dw + box_w - 1) // box_w)
        canvas = Image.new("RGB", (cols * box_w, rows * box_h), (255, 255, 255))
        canvas.paste(scaled, (0, 0))
        return slice_grid(canvas, box_w, box_h), factor, (cols, rows)

    raise ValueError(f"layout_for_fit_count: unsupported scale {scale!r}")


def maybe_rotate_for_orientation(
    img: Image.Image, orientation: OrientationName
) -> tuple[Image.Image, bool]:
    w, h = img.size
    is_landscape = w >= h
    if orientation == "landscape" and not is_landscape:
        return img.transpose(_TRANSPOSE_ROTATE_90), True
    if orientation == "portrait" and is_landscape:
        return img.transpose(_TRANSPOSE_ROTATE_90), True
    return img, False


# Back-compat alias
_maybe_rotate_for_orientation = maybe_rotate_for_orientation


def extract_channel(img: Image.Image, channel: ChannelName = "v") -> Image.Image:
    """Return an ``L`` image from the selected channel (default HSV value)."""
    ch = channel.lower()
    if ch not in CHANNEL_NAMES:
        raise ValueError(f"unknown channel {channel!r}")
    if ch in ("r", "g", "b"):
        rgb = img.convert("RGB")
        return rgb.getchannel({"r": 0, "g": 1, "b": 2}[ch])
    if ch in ("c", "m", "y", "k"):
        cmyk = img.convert("CMYK")
        return cmyk.getchannel({"c": 0, "m": 1, "y": 2, "k": 3}[ch])
    # h / s / v
    hsv = img.convert("HSV")
    return hsv.getchannel({"h": 0, "s": 1, "v": 2}[ch])


def adjust_gray(
    gray: Image.Image,
    *,
    brightness: float = 0.0,
    contrast: float = 0.0,
    exposure: float = 0.0,
) -> Image.Image:
    """Apply brightness/contrast/exposure in -1..1 on an ``L`` image."""
    if gray.mode != "L":
        gray = gray.convert("L")
    b = max(-1.0, min(1.0, float(brightness)))
    c = max(-1.0, min(1.0, float(contrast)))
    e = max(-1.0, min(1.0, float(exposure)))
    if abs(e) > 1e-9:
        mul = 2.0**e

        def _exp(p: int) -> int:
            return max(0, min(255, int(round(p * mul))))

        gray = gray.point(_exp)
    if abs(b) > 1e-9:
        gray = ImageEnhance.Brightness(gray).enhance(1.0 + b)
    if abs(c) > 1e-9:
        gray = ImageEnhance.Contrast(gray).enhance(1.0 + c)
    return gray


def _error_diffuse_gray(
    gray: Image.Image,
    offsets: Sequence[tuple[int, int, int]],
    divisor: int,
    *,
    threshold: int = 128,
) -> Image.Image:
    """Serpentine error-diffusion → mode ``1`` (0=black, 255=white).

    *offsets*: (dx, dy, weight) relative to current pixel; only +y / ±x ahead.
    """
    if gray.mode != "L":
        gray = gray.convert("L")
    w, h = gray.size
    # float buffer so diffused error accumulates
    buf = [[float(gray.getpixel((x, y))) for x in range(w)] for y in range(h)]
    out = Image.new("1", (w, h))
    op = out.load()
    thr = float(threshold)
    for y in range(h):
        # Serpentine: alternate scan direction to break worm artifacts.
        x_range = range(w) if (y % 2 == 0) else range(w - 1, -1, -1)
        mirror = -1 if (y % 2 == 1) else 1
        for x in x_range:
            old = buf[y][x]
            new = 0.0 if old < thr else 255.0
            op[x, y] = 0 if new < 128 else 255
            err = old - new
            for dx, dy, weight in offsets:
                nx = x + dx * mirror
                ny = y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    buf[ny][nx] += err * (weight / divisor)
    return out


# Ostromoukhov (SIGGRAPH 2001) key intensities → (→, ↙, ↓) weights (sum=1).
# Intermediate levels are linearly interpolated.
_OSTRO_KEYS: tuple[tuple[int, float, float, float], ...] = (
    (0, 0.4375, 0.1875, 0.3125),
    (64, 0.5000, 0.1875, 0.3125),
    (85, 0.5625, 0.1875, 0.2500),
    (96, 0.6250, 0.1875, 0.1875),
    (112, 0.6875, 0.1875, 0.1250),
    (128, 0.4375, 0.1875, 0.3125),
    (144, 0.3750, 0.2500, 0.3750),
    (160, 0.3125, 0.3125, 0.3750),
    (170, 0.2500, 0.3750, 0.3750),
    (192, 0.1875, 0.4375, 0.3750),
    (213, 0.1250, 0.4375, 0.4375),
    (255, 0.4375, 0.1875, 0.3125),
)


def _ostro_weights(level: int) -> tuple[float, float, float]:
    g = max(0, min(255, int(level)))
    for i in range(len(_OSTRO_KEYS) - 1):
        g0, a0, b0, c0 = _OSTRO_KEYS[i]
        g1, a1, b1, c1 = _OSTRO_KEYS[i + 1]
        if g0 <= g <= g1:
            if g1 == g0:
                return a0, b0, c0
            t = (g - g0) / (g1 - g0)
            return (
                a0 + (a1 - a0) * t,
                b0 + (b1 - b0) * t,
                c0 + (c1 - c0) * t,
            )
    return _OSTRO_KEYS[-1][1], _OSTRO_KEYS[-1][2], _OSTRO_KEYS[-1][3]


def _sobel_mag(gray: Image.Image) -> list[list[float]]:
    """Normalized 0..1 Sobel magnitude for structure-aware diffusion."""
    if gray.mode != "L":
        gray = gray.convert("L")
    w, h = gray.size
    px = gray.load()
    # Pad by clamping
    def at(x: int, y: int) -> float:
        return float(px[max(0, min(w - 1, x)), max(0, min(h - 1, y))])

    mag = [[0.0] * w for _ in range(h)]
    peak = 1e-6
    for y in range(h):
        for x in range(w):
            gx = (
                -at(x - 1, y - 1)
                + at(x + 1, y - 1)
                - 2 * at(x - 1, y)
                + 2 * at(x + 1, y)
                - at(x - 1, y + 1)
                + at(x + 1, y + 1)
            )
            gy = (
                -at(x - 1, y - 1)
                - 2 * at(x, y - 1)
                - at(x + 1, y - 1)
                + at(x - 1, y + 1)
                + 2 * at(x, y + 1)
                + at(x + 1, y + 1)
            )
            m = (gx * gx + gy * gy) ** 0.5
            mag[y][x] = m
            if m > peak:
                peak = m
    inv = 1.0 / peak
    for y in range(h):
        for x in range(w):
            mag[y][x] *= inv
    return mag


def _bluenoise_gray(gray: Image.Image, *, threshold: int = 128) -> Image.Image:
    from ._bluenoise64 import BLUE_NOISE_64

    if gray.mode != "L":
        gray = gray.convert("L")
    px = gray.load()
    w, h = gray.size
    out = Image.new("1", (w, h))
    op = out.load()
    # Shift mask so *threshold* still maps mid-gray ≈ 50% dots.
    shift = float(threshold) - 128.0
    for y in range(h):
        row = BLUE_NOISE_64[y & 63]
        for x in range(w):
            t = row[x & 63] + shift
            op[x, y] = 0 if px[x, y] < t else 255
    return out


def _ostromoukhov_gray(gray: Image.Image, *, threshold: int = 128) -> Image.Image:
    """Variable-coefficient 3-neighbor error diffusion (Ostromoukhov)."""
    if gray.mode != "L":
        gray = gray.convert("L")
    w, h = gray.size
    buf = [[float(gray.getpixel((x, y))) for x in range(w)] for y in range(h)]
    out = Image.new("1", (w, h))
    op = out.load()
    thr = float(threshold)
    for y in range(h):
        forward = y % 2 == 0
        x_range = range(w) if forward else range(w - 1, -1, -1)
        for x in x_range:
            old = buf[y][x]
            # Tone used for coefficient lookup = original-ish (clamped).
            tone = int(max(0, min(255, round(old))))
            new = 0.0 if old < thr else 255.0
            op[x, y] = 0 if new < 128 else 255
            err = old - new
            c_right, c_dl, c_down = _ostro_weights(tone)
            dx = 1 if forward else -1
            nx = x + dx
            if 0 <= nx < w:
                buf[y][nx] += err * c_right
            if y + 1 < h:
                buf[y + 1][x] += err * c_down
                ndx = x - dx  # down-left relative to scan direction
                if 0 <= ndx < w:
                    buf[y + 1][ndx] += err * c_dl
    return out


def _zhoufang_gray(gray: Image.Image, *, threshold: int = 128) -> Image.Image:
    """Zhou–Fang style: FS diffusion + intensity-dependent threshold modulation."""
    from ._bluenoise64 import BLUE_NOISE_64

    if gray.mode != "L":
        gray = gray.convert("L")
    w, h = gray.size
    buf = [[float(gray.getpixel((x, y))) for x in range(w)] for y in range(h)]
    out = Image.new("1", (w, h))
    op = out.load()
    # FS weights / 16
    offsets = ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1))
    for y in range(h):
        forward = y % 2 == 0
        x_range = range(w) if forward else range(w - 1, -1, -1)
        mirror = 1 if forward else -1
        for x in x_range:
            old = buf[y][x]
            # Modulation amplitude peaks at midtones, low at extremes.
            mid = 1.0 - abs(old - 128.0) / 128.0
            bn = BLUE_NOISE_64[y & 63][x & 63] / 255.0  # 0..1
            thr = float(threshold) + (bn - 0.5) * 64.0 * mid
            new = 0.0 if old < thr else 255.0
            op[x, y] = 0 if new < 128 else 255
            err = old - new
            for dx, dy, weight in offsets:
                nx = x + dx * mirror
                ny = y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    buf[ny][nx] += err * (weight / 16.0)
    return out


def _structure_gray(gray: Image.Image, *, threshold: int = 128) -> Image.Image:
    """Structure-aware ED: keep edges sharp, diffuse in smooth regions."""
    if gray.mode != "L":
        gray = gray.convert("L")
    edge = _sobel_mag(gray)
    w, h = gray.size
    buf = [[float(gray.getpixel((x, y))) for x in range(w)] for y in range(h)]
    out = Image.new("1", (w, h))
    op = out.load()
    offsets = ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1))
    for y in range(h):
        forward = y % 2 == 0
        x_range = range(w) if forward else range(w - 1, -1, -1)
        mirror = 1 if forward else -1
        for x in x_range:
            old = buf[y][x]
            e = edge[y][x]
            # Strong edges → harder threshold (less midtone dithering).
            thr = float(threshold) + (e - 0.35) * 40.0
            new = 0.0 if old < thr else 255.0
            op[x, y] = 0 if new < 128 else 255
            err = old - new
            # Reduce diffusion across structure so strokes stay crisp.
            diffuse = err * (1.0 - 0.85 * e)
            for dx, dy, weight in offsets:
                nx = x + dx * mirror
                ny = y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    # Further attenuate if neighbor is also an edge.
                    scale = 1.0 - 0.5 * edge[ny][nx]
                    buf[ny][nx] += diffuse * (weight / 16.0) * scale
    return out


def _dither_gray(
    gray: Image.Image, method: DitherName, *, threshold: int = 128
) -> Image.Image:
    """Return mode '1' image (0=black, 255=white) from an ``L`` source."""
    if gray.mode != "L":
        gray = gray.convert("L")
    if method == "none" or method == "threshold":
        return gray.point(lambda p: 0 if p < threshold else 255, mode="1")
    if method == "floyd":
        # Pillow FS is fine; keep for speed. (Non-serpentine.)
        return gray.convert("1", dither=_DITHER_FLOYD)
    if method == "bluenoise":
        return _bluenoise_gray(gray, threshold=threshold)
    if method == "ostromoukhov":
        return _ostromoukhov_gray(gray, threshold=threshold)
    if method == "zhoufang":
        return _zhoufang_gray(gray, threshold=threshold)
    if method == "structure":
        return _structure_gray(gray, threshold=threshold)
    if method == "atkinson":
        # Bill Atkinson (Mac): diffuse 6/8, discard 1/4 → lighter, graphic.
        return _error_diffuse_gray(
            gray,
            (
                (1, 0, 1),
                (2, 0, 1),
                (-1, 1, 1),
                (0, 1, 1),
                (1, 1, 1),
                (0, 2, 1),
            ),
            8,
            threshold=threshold,
        )
    if method == "jarvis":
        # Jarvis–Judice–Ninke: wide kernel, smooth gradients.
        return _error_diffuse_gray(
            gray,
            (
                (1, 0, 7),
                (2, 0, 5),
                (-2, 1, 3),
                (-1, 1, 5),
                (0, 1, 7),
                (1, 1, 5),
                (2, 1, 3),
                (-2, 2, 1),
                (-1, 2, 3),
                (0, 2, 5),
                (1, 2, 3),
                (2, 2, 1),
            ),
            48,
            threshold=threshold,
        )
    if method == "stucki":
        return _error_diffuse_gray(
            gray,
            (
                (1, 0, 8),
                (2, 0, 4),
                (-2, 1, 2),
                (-1, 1, 4),
                (0, 1, 8),
                (1, 1, 4),
                (2, 1, 2),
                (-2, 2, 1),
                (-1, 2, 2),
                (0, 2, 4),
                (1, 2, 2),
                (2, 2, 1),
            ),
            42,
            threshold=threshold,
        )
    if method == "ordered":
        # 8×8 Bayer — better tonal steps than 4×4 for anime/halftone.
        bayer8 = (
            (0, 48, 12, 60, 3, 51, 15, 63),
            (32, 16, 44, 28, 35, 19, 47, 31),
            (8, 56, 4, 52, 11, 59, 7, 55),
            (40, 24, 36, 20, 43, 27, 39, 23),
            (2, 50, 14, 62, 1, 49, 13, 61),
            (34, 18, 46, 30, 33, 17, 45, 29),
            (10, 58, 6, 54, 9, 57, 5, 53),
            (42, 26, 38, 22, 41, 25, 37, 21),
        )
        px = gray.load()
        w, h = gray.size
        out = Image.new("1", (w, h))
        op = out.load()
        # Map threshold so 128 still ≈ mid-gray with matrix center.
        scale = (threshold / 128.0) if threshold else 1.0
        for y in range(h):
            for x in range(w):
                t = (bayer8[y & 7][x & 7] / 64.0) * 255.0 * scale
                op[x, y] = 0 if px[x, y] < t else 255
        return out
    raise ValueError(f"unknown dither {method!r}")


def _dither(img: Image.Image, method: DitherName, *, threshold: int = 128) -> Image.Image:
    """Return mode '1' image; uses HSV value unless *img* is already ``L``."""
    if img.mode == "L":
        gray = img
    else:
        gray = extract_channel(ImageOps.exif_transpose(img), "v")
    return _dither_gray(gray, method, threshold=threshold)


def compute_fit_placement(
    src_w: int,
    src_h: int,
    box_w: int,
    box_h: int,
    *,
    fit: FitMode,
    allow_upscale: bool = True,
) -> tuple[int, int, float, tuple[int, int, int, int] | None]:
    """Return (dest_w, dest_h, factor, optional_center_crop_box_on_resized).

    *fill* — stretch to box (may distort).
    *cover* — scale to cover, center-crop.
    *contain* — scale to fit inside; upscales only when *allow_upscale*.
    *none* — 1:1; crop if larger than box.
    """
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        raise ValueError("invalid fit dimensions")

    if fit == "fill":
        return box_w, box_h, (box_w / src_w + box_h / src_h) / 2.0, None

    if fit == "none":
        dw, dh = src_w, src_h
        crop = None
        if dw > box_w or dh > box_h:
            left = max(0, (dw - box_w) // 2)
            top = max(0, (dh - box_h) // 2)
            crop = (left, top, left + min(dw, box_w), top + min(dh, box_h))
            dw, dh = min(dw, box_w), min(dh, box_h)
        return dw, dh, 1.0, crop

    if fit == "cover":
        factor = max(box_w / src_w, box_h / src_h)
        rw = max(1, int(round(src_w * factor)))
        rh = max(1, int(round(src_h * factor)))
        left = max(0, (rw - box_w) // 2)
        top = max(0, (rh - box_h) // 2)
        crop = (left, top, left + box_w, top + box_h)
        return rw, rh, factor, crop

    # contain
    factor = min(box_w / src_w, box_h / src_h)
    if not allow_upscale:
        factor = min(factor, 1.0)
    dw = max(1, int(round(src_w * factor)))
    dh = max(1, int(round(src_h * factor)))
    return dw, dh, factor, None


def compute_scale_size(
    src_w: int,
    src_h: int,
    box_w: int,
    box_h: int,
    *,
    scale: ScaleName | str = "fit",
    fit: FitMode = "cover",
    scale_up: bool = False,
) -> tuple[int, int, float]:
    """Single-label size helper → (dest_w, dest_h, factor)."""
    scale_n, fit_n = resolve_scale_fit(
        scale=scale if scale in SCALE_NAMES else "fit",
        fit=None if scale == "none" else fit,
        scale_up=scale_up,
        default_scale="fit",
    )
    if scale_n == "none":
        fit_n = "none"
    # fit-width / fit-height on a *single* label ⇒ contain along that axis.
    if scale_n in ("fit-width", "fit-height"):
        dw, dh, factor, _ = compute_fit_placement(
            src_w,
            src_h,
            box_w,
            box_h,
            fit="contain",
            allow_upscale=scale_up,
        )
        return dw, dh, factor

    dw, dh, factor, _crop = compute_fit_placement(
        src_w,
        src_h,
        box_w,
        box_h,
        fit=fit_n,
        allow_upscale=scale_up or fit_n in ("cover", "fill"),
    )
    if fit_n == "cover":
        return box_w, box_h, factor
    return dw, dh, factor


def pack_1bit_rows(img: Image.Image) -> tuple[bytes, int, int]:
    """Pack '1' image to GS v 0 bytes (MSB left, set bit = black)."""
    return escpos.pack_1bit_rows_escpos(img)


def trim_whitespace(
    img: Image.Image,
    *,
    bg: tuple[int, int, int] = (255, 255, 255),
    tol: int = 8,
    pad: int = 2,
) -> Image.Image:
    """Crop near-background borders so fit can enlarge real content."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()
    br, bg_, bb = bg

    def _near(x: int, y: int) -> bool:
        r, g, b = px[x, y]
        return abs(r - br) <= tol and abs(g - bg_) <= tol and abs(b - bb) <= tol

    top = 0
    while top < h and all(_near(x, top) for x in range(w)):
        top += 1
    if top >= h:
        return img
    bottom = h - 1
    while bottom > top and all(_near(x, bottom) for x in range(w)):
        bottom -= 1
    left = 0
    while left < w and all(_near(left, y) for y in range(top, bottom + 1)):
        left += 1
    right = w - 1
    while right > left and all(_near(right, y) for y in range(top, bottom + 1)):
        right -= 1
    left = max(0, left - pad)
    top = max(0, top - pad)
    right = min(w - 1, right + pad)
    bottom = min(h - 1, bottom + pad)
    return img.crop((left, top, right + 1, bottom + 1))


def place_raster(
    img: Image.Image,
    geo: escpos.PaperGeometry,
    *,
    path: str = "",
    orientation: OrientationName = "auto",
    dither: DitherName = "floyd",
    margins: Optional[MarginsMm] = None,
    threshold: int = 128,
    dpi: int = escpos.DPI,
    copies: int = 1,
    scale: ScaleName = "fit",
    fit: FitMode = "cover",
    scale_up: bool = False,
    adjust: Optional[ImageAdjust] = None,
    page_index: int = 1,
    page_count: int = 1,
    apply_orientation: bool = True,
    apply_tone: bool = True,
    auto_waterline: bool = True,
) -> tuple[Image.Image, ImageRenderPlan]:
    """Scale/dither a raster onto one label; return 1-bit image + plan.

    When *auto_waterline* is true, the luminance histogram sets tonality
    (high-key / low-key / …) and shifts the binarization waterline from
    *threshold* (the base). Pass ``auto_waterline=False`` when the user
    locked ``--threshold``.
    """
    margins = margins or MarginsMm()
    adj = (adjust or ImageAdjust()).clamp()
    scale_n, fit_n = resolve_scale_fit(
        scale=scale, fit=fit, scale_up=scale_up, default_scale="fit"
    )
    if scale_n == "none":
        fit_n = "none"

    if orientation in ("landscape", "portrait"):
        orient = orientation
    else:
        # auto: match paper (portrait photo → rotate onto landscape label).
        orient = auto_orientation(img.size, geo.width_mm, geo.height_mm)
    if apply_orientation:
        img, rotated = _maybe_rotate_for_orientation(img, orient)
    else:
        rotated = False

    label_w = escpos.mm_to_dots(geo.width_mm, dpi=dpi)
    label_h = escpos.mm_to_dots(geo.height_mm, dpi=dpi)
    ml = escpos.mm_to_dots(margins.left, dpi=dpi)
    mt = escpos.mm_to_dots(margins.top, dpi=dpi)
    mr = escpos.mm_to_dots(margins.right, dpi=dpi)
    mb = escpos.mm_to_dots(margins.bottom, dpi=dpi)
    box_w = max(1, label_w - ml - mr)
    box_h = max(1, label_h - mt - mb)

    # Single-label object-fit (cover/contain/fill/…). Multi-tile layout is
    # handled by layout_for_fit_count in render_images / docprint.
    place_fit = fit_n
    if scale_n in ("fit-width", "fit-height") and fit_n == "cover":
        place_fit = "contain"
    allow_up = scale_up or place_fit in ("cover", "fill")

    rw, rh, factor, crop = compute_fit_placement(
        img.size[0],
        img.size[1],
        box_w,
        box_h,
        fit=place_fit,
        allow_upscale=allow_up,
    )
    if place_fit == "none":
        placed = img
        if crop is not None:
            placed = img.crop(crop)
    elif place_fit == "cover":
        resized = img.resize((rw, rh), _RESAMPLE_LANCZOS)
        assert crop is not None
        placed = resized.crop(crop)
    else:
        placed = (
            img.resize((rw, rh), _RESAMPLE_LANCZOS)
            if (rw, rh) != img.size
            else img
        )

    content_w, content_h = placed.size
    # Center within the printable box; the raster canvas carries the offset.
    x = ml + max(0, (box_w - content_w) // 2)
    y = mt + max(0, (box_h - content_h) // 2)

    rgb = placed.convert("RGB")
    if apply_tone:
        gray = extract_channel(rgb, adj.channel)
        gray = adjust_gray(
            gray,
            brightness=adj.brightness,
            contrast=adj.contrast,
            exposure=adj.exposure,
        )
    else:
        gray = extract_channel(rgb, "v") if rgb.mode != "L" else rgb

    tone = analyze_histogram(gray)
    if auto_waterline:
        tone = waterline_from_tone(tone, base_threshold=threshold)
        effective_thr = tone.waterline
    else:
        effective_thr = max(0, min(255, int(threshold)))
        tone = HistogramTone(
            tonality=tone.tonality,
            mean=tone.mean,
            median=tone.median,
            p10=tone.p10,
            p90=tone.p90,
            stdev=tone.stdev,
            waterline=effective_thr,
        )

    mono = _dither_gray(gray, dither, threshold=effective_thr)

    plan = ImageRenderPlan(
        path=path,
        orientation=orient,
        rotated=rotated,
        dither=dither,
        margins=margins,
        label_w_mm=geo.width_mm,
        label_h_mm=geo.height_mm,
        printable_w_mm=round((box_w * 25.4) / dpi, 3),
        printable_h_mm=round((box_h * 25.4) / dpi, 3),
        image_w_px=content_w,
        image_h_px=content_h,
        placed_x_dots=x,
        placed_y_dots=y,
        placed_w_dots=content_w,
        placed_h_dots=content_h,
        copies=max(1, int(copies)),
        scale=scale_n,
        fit=fit_n,
        scale_factor=round(factor, 4),
        page_index=page_index,
        page_count=page_count,
        brightness=adj.brightness,
        contrast=adj.contrast,
        exposure=adj.exposure,
        channel=adj.channel,
        threshold=int(threshold),
        tonality=tone.tonality,
        histo_mean=tone.mean,
        histo_median=tone.median,
        waterline=effective_thr,
        preview_mono=mono,
    )
    return mono, plan


def prepare_image(
    path: Union[str, Path],
    geo: escpos.PaperGeometry,
    *,
    orientation: OrientationName = "auto",
    dither: DitherName = "floyd",
    margins: Optional[MarginsMm] = None,
    threshold: int = 128,
    dpi: int = escpos.DPI,
    copies: int = 1,
    scale: ScaleName = "fit",
    fit: FitMode = "cover",
    scale_up: bool = False,
    adjust: Optional[ImageAdjust] = None,
    auto_waterline: bool = True,
) -> tuple[Image.Image, ImageRenderPlan]:
    path = Path(path)
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return place_raster(
        img,
        geo,
        path=str(path),
        orientation=orientation,
        dither=dither,
        margins=margins,
        threshold=threshold,
        dpi=dpi,
        copies=copies,
        scale=scale,
        fit=fit,
        scale_up=scale_up,
        adjust=adjust,
        auto_waterline=auto_waterline,
    )


def build_bitmap_job(
    mono: Image.Image,
    geo: escpos.PaperGeometry,
    plan: ImageRenderPlan,
    *,
    post: escpos.PostAction = "cut",
) -> bytes:
    return escpos.build_raster_job(mono, geo, plan, post=post)


def plan_summary(plan: ImageRenderPlan) -> list[str]:
    m = plan.margins
    lines = [
        f"file: {plan.path}",
        f"page: {plan.page_index}/{plan.page_count}",
        f"paper: {plan.label_w_mm:g}x{plan.label_h_mm:g}mm",
        f"orientation: {plan.orientation}"
        + (" (rotated 90°)" if plan.rotated else ""),
        f"scale: {plan.scale} fit={plan.fit} factor={plan.scale_factor:g}",
        f"dither: {plan.dither}",
        f"channel: {plan.channel} brightness={plan.brightness:g} "
        f"contrast={plan.contrast:g} exposure={plan.exposure:g}",
    ]
    if plan.tonality:
        lines.append(
            f"tonality: {plan.tonality} mean={plan.histo_mean:g} "
            f"median={plan.histo_median:g} "
            f"base_thr={plan.threshold} waterline={plan.waterline}"
        )
    lines.extend(
        [
            f"margins_mm: L={m.left:g} T={m.top:g} R={m.right:g} B={m.bottom:g}",
            f"printable: {plan.printable_w_mm:g}x{plan.printable_h_mm:g}mm",
            f"raster: {plan.placed_w_dots}x{plan.placed_h_dots} dots "
            f"at ({plan.placed_x_dots},{plan.placed_y_dots}) (centered if smaller)",
            f"copies: {plan.copies}",
        ]
    )
    return lines


def compose_page_preview(
    plan: ImageRenderPlan,
    *,
    dpi: int,
    mm_to_dots: Callable[..., int],
) -> Image.Image:
    """Full-page RGB preview (white label + black content) for PDF export."""
    mono = plan.preview_mono
    if mono is None:
        raise ValueError(f"no preview raster for {plan.path!r} page {plan.page_index}")
    try:
        label_w = int(mm_to_dots(plan.label_w_mm, dpi))
        label_h = int(mm_to_dots(plan.label_h_mm, dpi))
    except TypeError:
        label_w = int(mm_to_dots(plan.label_w_mm, dpi=dpi))
        label_h = int(mm_to_dots(plan.label_h_mm, dpi=dpi))
    canvas = Image.new("1", (max(1, label_w), max(1, label_h)), 1)
    canvas.paste(mono.convert("1"), (plan.placed_x_dots, plan.placed_y_dots))
    return canvas.convert("RGB")


def preview_output_paths(
    prefix: str,
    count: int,
    *,
    ext: str = "pdf",
) -> list[Path]:
    """Map ``-o`` PREFIX to ``prefix_<seq>.ext`` or ``dir/<seq>.ext``."""
    if count < 1:
        return []
    ext = ext.lstrip(".") or "pdf"
    width = max(1, len(str(count)))
    raw = prefix
    as_dir = raw.endswith(("/", "\\")) or Path(raw).is_dir()
    if as_dir:
        directory = Path(raw)
        directory.mkdir(parents=True, exist_ok=True)
        return [directory / f"{i:0{width}d}.{ext}" for i in range(1, count + 1)]
    base = Path(raw)
    if base.parent and str(base.parent) not in ("", "."):
        base.parent.mkdir(parents=True, exist_ok=True)
    return [
        Path(f"{raw}_{i:0{width}d}.{ext}") for i in range(1, count + 1)
    ]


def _save_pdf_pages(
    pages: Sequence[Image.Image],
    path: Path,
    *,
    dpi: int,
) -> None:
    rgb = [p.convert("RGB") for p in pages]
    first, rest = rgb[0], rgb[1:]
    first.save(
        path,
        "PDF",
        resolution=float(dpi),
        save_all=bool(rest),
        append_images=rest,
    )


def open_preview_file(path: Path) -> None:
    """Open *path* with the desktop default handler (best-effort)."""
    path = Path(path)
    opener = shutil.which("xdg-open") or shutil.which("open")
    if opener:
        subprocess.Popen(
            [opener, str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    raise RuntimeError(f"no viewer command to open {path}")


def write_preview_pdfs(
    plans: Sequence[ImageRenderPlan],
    *,
    output: Optional[str],
    dpi: int,
    mm_to_dots: Callable[..., int],
    open_viewer: bool = True,
    temp_prefix: str = "print-preview-",
) -> list[Path]:
    """Write preview PDF(s) from rendered plans.

    * ``output`` unset → one multi-page temp PDF; open it when *open_viewer*.
    * ``output`` set → one PDF per page: ``prefix_N.pdf`` or ``dir/N.pdf``.
    """
    pages: list[Image.Image] = []
    for plan in plans:
        if plan.preview_mono is None:
            continue
        pages.append(compose_page_preview(plan, dpi=dpi, mm_to_dots=mm_to_dots))
    if not pages:
        return []

    written: list[Path] = []
    if output is None:
        fd, name = tempfile.mkstemp(prefix=temp_prefix, suffix=".pdf")
        os.close(fd)
        path = Path(name)
        _save_pdf_pages(pages, path, dpi=dpi)
        written.append(path)
        print(f"preview: {path}", file=sys.stderr)
        if open_viewer:
            try:
                open_preview_file(path)
            except Exception as e:
                print(f"preview: could not open viewer ({e})", file=sys.stderr)
        return written

    paths = preview_output_paths(output, len(pages), ext="pdf")
    for img, path in zip(pages, paths):
        _save_pdf_pages([img], path, dpi=dpi)
        written.append(path)
        print(f"preview: {path}", file=sys.stderr)
    return written


def render_images(
    paths: Sequence[Union[str, Path]],
    geo: escpos.PaperGeometry,
    *,
    orientation: OrientationName = "auto",
    dither: DitherName = "floyd",
    margins: Optional[MarginsMm] = None,
    threshold: int = 128,
    dpi: int = escpos.DPI,
    copies: int = 1,
    post: escpos.PostAction = "cut",
    scale: ScaleName = "fit",
    fit: FitMode = "cover",
    scale_up: bool = False,
    fit_count: Optional[FitCountArg] = None,
    min_fill: float = DEFAULT_MIN_FILL,
    adjust: Optional[ImageAdjust] = None,
    auto_waterline: bool = True,
) -> list[tuple[bytes, ImageRenderPlan]]:
    scale_n, fit_n = resolve_scale_fit(
        scale=scale, fit=fit, scale_up=scale_up, default_scale="fit"
    )
    margins = margins or MarginsMm()
    fc_mode = parse_fit_count(fit_count, default="min")
    # Multi-tile for fit-width/height, or fit when auto/int asks for pages.
    multi = scale_n in ("fit", "fit-width", "fit-height")

    jobs: list[tuple[bytes, ImageRenderPlan]] = []
    for path in paths:
        if multi and scale_n != "none":
            img = ImageOps.exif_transpose(Image.open(path))
            if orientation in ("landscape", "portrait"):
                orient = orientation
            else:
                # Auto: match paper so the long edge uses the label's long edge.
                orient = auto_orientation(img.size, geo.width_mm, geo.height_mm)
            img, _rot = maybe_rotate_for_orientation(img, orient)
            label_w = escpos.mm_to_dots(geo.width_mm, dpi=dpi)
            label_h = escpos.mm_to_dots(geo.height_mm, dpi=dpi)
            ml = escpos.mm_to_dots(margins.left, dpi=dpi)
            mt = escpos.mm_to_dots(margins.top, dpi=dpi)
            mr = escpos.mm_to_dots(margins.right, dpi=dpi)
            mb = escpos.mm_to_dots(margins.bottom, dpi=dpi)
            box_w = max(1, label_w - ml - mr)
            box_h = max(1, label_h - mt - mb)
            c = resolve_fit_count(
                img.size[0],
                img.size[1],
                box_w,
                box_h,
                mode=fc_mode,
                min_fill=min_fill,
                scale_up=scale_up,
            )
            if scale_n == "fit" and c == 1 and not isinstance(fc_mode, int):
                # Short content: single-label object-fit (readable, no tiling).
                mono, plan = place_raster(
                    img,
                    geo,
                    path=str(path),
                    orientation=orient,
                    dither=dither,
                    margins=margins,
                    threshold=threshold,
                    dpi=dpi,
                    copies=copies,
                    scale=scale_n,
                    fit=fit_n,
                    scale_up=scale_up,
                    adjust=adjust,
                    apply_orientation=False,
                    auto_waterline=auto_waterline,
                )
                jobs.append((build_bitmap_job(mono, geo, plan, post=post), plan))
                continue
            tiles, factor, _grid = layout_for_fit_count(
                img,
                box_w,
                box_h,
                scale=scale_n,
                fit_count=c,
                allow_upscale=scale_up,
            )
            page_count = len(tiles)
            for i, tile in enumerate(tiles, start=1):
                mono, plan = place_raster(
                    tile,
                    geo,
                    path=str(path),
                    orientation=orient,
                    dither=dither,
                    margins=margins,
                    threshold=threshold,
                    dpi=dpi,
                    copies=copies,
                    scale="fit",
                    fit="fill",
                    scale_up=True,
                    adjust=adjust,
                    page_index=i,
                    page_count=page_count,
                    apply_orientation=False,
                    auto_waterline=auto_waterline,
                )
                plan.scale = scale_n
                plan.fit = fit_n
                plan.scale_factor = round(factor, 4)
                jobs.append((build_bitmap_job(mono, geo, plan, post=post), plan))
            continue

        mono, plan = prepare_image(
            path,
            geo,
            orientation=orientation,
            dither=dither,
            margins=margins,
            threshold=threshold,
            dpi=dpi,
            copies=copies,
            scale=scale_n,
            fit=fit_n,
            scale_up=scale_up,
            adjust=adjust,
            auto_waterline=auto_waterline,
        )
        jobs.append((build_bitmap_job(mono, geo, plan, post=post), plan))
    return jobs
