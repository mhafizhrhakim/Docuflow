"""Upper bound on how many pixels one page render may produce (v2.32).

A PDF page can be far larger than paper (an engineering sheet, or a broken
file declaring a 5 x 5 m page). Rendering such a page at the usual 150-240 dpi
needs gigabytes of memory, and the operating system then kills the whole
backend process, taking every user's running job with it. Every full-page or
large-crop render asks this module for its resolution instead, so the render
stays within a fixed pixel budget. Normal pages (A4 to A0 at the usual
resolutions) are far below the budget and render exactly as before.
"""
from __future__ import annotations

import math
from typing import Any

# About an A0 sheet at 150 dpi, or an A4 page at 600 dpi.
MAX_RENDER_PIXELS = 36_000_000
# The colored-stamp side channel only needs a coarse picture of the page.
MAX_STAMP_RENDER_PIXELS = 12_000_000
_MIN_DPI = 36


def _area_square_inches(rect: Any) -> float:
    try:
        width = float(getattr(rect, "width", 0.0) or 0.0)
        height = float(getattr(rect, "height", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0:
        return 0.0
    return (width / 72.0) * (height / 72.0)


def bounded_dpi(rect: Any, dpi: float, max_pixels: int = MAX_RENDER_PIXELS) -> int:
    """``dpi``, lowered only as far as needed to keep the render within budget."""
    requested = int(dpi)
    area = _area_square_inches(rect)
    if area <= 0:
        return requested
    limit = int(math.floor(math.sqrt(max_pixels / area)))
    return max(_MIN_DPI, min(requested, limit)) if limit < requested else requested


def bounded_scale(rect: Any, scale: float, max_pixels: int = MAX_RENDER_PIXELS) -> float:
    """Render scale (pixels per point), lowered only when over budget."""
    area = _area_square_inches(rect)
    if area <= 0 or scale <= 0:
        return scale
    pixels = area * (72.0 * scale) ** 2
    if pixels <= max_pixels:
        return scale
    return max(_MIN_DPI / 72.0, math.sqrt(max_pixels / area) / 72.0)
