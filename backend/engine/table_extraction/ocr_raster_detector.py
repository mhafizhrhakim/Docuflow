"""OCR raster-grid table detection and reconciliation.

This module owns the image-based ruled-grid path. Dependencies that cross into
other extraction stages are injected so this detector does not import the
legacy table_extractor facade or create circular imports.
"""
from __future__ import annotations

from bisect import bisect_right
import copy
import math
import logging
import re
from statistics import median
from typing import Any, Callable

from ..table_geometry import _bbox_overlap_ratio
from .faint_rules import find_faint_grid
from .open_rows import split_open_rows
from .text_utils import _clean_cell, numbers_covered, row_number_value

logger = logging.getLogger(__name__)


def _cluster_pixel_positions(values: Any, merge_gap: int) -> list[float]:
    """Collapse contiguous line-mask pixels into stable boundary positions."""
    if values is None or len(values) == 0:
        return []
    ordered = sorted(int(value) for value in values)
    groups: list[list[int]] = [[ordered[0]]]
    for value in ordered[1:]:
        if value - groups[-1][-1] <= max(1, int(merge_gap)):
            groups[-1].append(value)
        else:
            groups.append([value])
    return [float(median(group)) for group in groups]

def _scan_source_raster(page: Any) -> tuple[Any, float, float] | None:
    """Render the OCR page near its source-image resolution for line analysis.

    When the PDF embeds a page-sized raster, its effective DPI is measured from
    image dimensions and page-space bounds. The analysis render never upscales
    beyond 240 DPI and never downsamples below the OCR proxy's existing DPI.
    Vector-only pages fall back to the already selected OCR DPI.
    """
    try:
        import numpy as np
        import pymupdf

        from backend.engine.render_budget import bounded_dpi

        original = getattr(page, "_page", page)
        rect = page.rect
        page_area = max(1.0, float(rect.width) * float(rect.height))
        target_dpi = int(getattr(page, "_dpi", 150) or 150)
        try:
            image_info = original.get_image_info(xrefs=True) or []
        except Exception:
            image_info = []
        image_dpis: list[float] = []
        for info in image_info:
            bbox = info.get("bbox")
            if not bbox or len(bbox) != 4:
                continue
            try:
                image_rect = pymupdf.Rect(bbox) & rect
                coverage = image_rect.get_area() / page_area
                if coverage < 0.55 or image_rect.width <= 0 or image_rect.height <= 0:
                    continue
                dpi_x = float(info.get("width", 0)) / image_rect.width * 72.0
                dpi_y = float(info.get("height", 0)) / image_rect.height * 72.0
                effective = min(dpi_x, dpi_y)
                if 72.0 <= effective <= 1200.0:
                    image_dpis.append(effective)
            except Exception:
                continue
        if image_dpis:
            target_dpi = max(target_dpi, int(round(max(image_dpis))))
        target_dpi = min(240, max(96, target_dpi))
        # v2.32: never render beyond the pixel budget (oversized pages).
        target_dpi = bounded_dpi(original.rect, target_dpi)
        pixmap = original.get_pixmap(
            matrix=pymupdf.Matrix(target_dpi / 72.0, target_dpi / 72.0),
            alpha=False,
        )
        if pixmap.width < 200 or pixmap.height < 200:
            return None
        samples = np.frombuffer(pixmap.samples, dtype=np.uint8)
        samples = samples.reshape(pixmap.height, pixmap.width, pixmap.n)
        return samples, float(pixmap.width) / float(rect.width), float(pixmap.height) / float(rect.height)
    except Exception:
        logger.debug("Unable to render source raster for OCR grid segmentation", exc_info=True)
        return None

# --------------------------------------------------------------------------
# Skew- and clutter-tolerant grid geometry
#
# Phone/flatbed scans are routinely rotated by about one degree. A vertical rule
# then drifts several pixels from top to bottom, so no single pixel column
# reaches the coverage a straight rule has, and the whole grid was rejected.
# Stamps, signatures and handwriting touching a table also inflate the region,
# so full-width row rules fell below a width-relative threshold. The helpers
# below measure skew from the page's own long horizontal rules, deskew the
# raster (and OCR word positions) consistently, judge rules relative to the
# region's longest rule, and stop a grid at its outermost rule instead of at
# the clutter boundary. Nothing depends on document type or fixed coordinates.
# --------------------------------------------------------------------------

_MIN_DESKEW_DEGREES = 0.15
_MAX_DESKEW_DEGREES = 5.0


def _horizontal_rule_mask(samples: Any) -> Any:
    import cv2

    if samples.ndim == 2:
        gray = samples
    elif samples.shape[2] == 4:
        gray = cv2.cvtColor(samples, cv2.COLOR_RGBA2GRAY)
    else:
        gray = cv2.cvtColor(samples[:, :, :3], cv2.COLOR_RGB2GRAY)
    height, width = gray.shape[:2]
    block_size = max(21, min(51, int(round(min(width, height) * 0.013))))
    if block_size % 2 == 0:
        block_size += 1
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block_size, 12,
    )
    length = max(14, int(round(width * 0.012)))
    return cv2.morphologyEx(
        binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (length, 1)),
    )


def _estimate_raster_skew_degrees(samples: Any) -> float:
    """Length-weighted median angle of long horizontal rules (0.0 if unclear)."""
    try:
        return _rule_mask_skew_degrees(_horizontal_rule_mask(samples))
    except Exception:
        logger.debug("Raster skew estimation failed", exc_info=True)
        return 0.0


def _rule_mask_skew_degrees(horizontal: Any) -> float:
    """The same angle, read from a mask of horizontal rules."""
    try:
        import cv2
        import numpy as np

        width = horizontal.shape[1]
        contours, _hierarchy = cv2.findContours(horizontal, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        angles: list[float] = []
        weights: list[float] = []
        for contour in contours:
            _x, _y, w, _h = cv2.boundingRect(contour)
            if w < width * 0.15:
                continue
            points = contour.reshape(-1, 2).astype(np.float32)
            vx, vy, _px, _py = cv2.fitLine(points, cv2.DIST_L2, 0, 0.01, 0.01).flatten()
            angle = float(np.degrees(np.arctan2(vy, vx)))
            if angle > 45:
                angle -= 180
            elif angle < -45:
                angle += 180
            angles.append(angle)
            weights.append(float(w))
        if len(angles) < 3:
            return 0.0
        order = sorted(range(len(angles)), key=lambda index: angles[index])
        total = sum(weights)
        running = 0.0
        median_angle = angles[order[-1]]
        for index in order:
            running += weights[index]
            if running >= total / 2.0:
                median_angle = angles[index]
                break
        agreeing = sum(weights[i] for i in range(len(angles)) if abs(angles[i] - median_angle) <= 0.35)
        if agreeing < total * 0.6:
            return 0.0  # rules disagree: probably not a single rigid rotation
        return median_angle
    except Exception:
        logger.debug("Raster skew estimation failed", exc_info=True)
        return 0.0


def _deskew_raster(samples: Any, angle_degrees: float) -> tuple[Any, Any, Any] | None:
    """Rotate so measured rules become horizontal; return (image, forward, inverse)."""
    try:
        import cv2

        height, width = samples.shape[:2]
        center = (width / 2.0, height / 2.0)
        forward = cv2.getRotationMatrix2D(center, float(angle_degrees), 1.0)
        inverse = cv2.invertAffineTransform(forward)
        border = (255,) * (1 if samples.ndim == 2 else samples.shape[2])
        rotated = cv2.warpAffine(
            samples, forward, (width, height), flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT, borderValue=border,
        )
        return rotated, forward, inverse
    except Exception:
        logger.debug("Raster deskew failed", exc_info=True)
        return None


def _shear_raster(samples: Any, slope: float) -> Any | None:
    """Apply the OCR proxy's row leveling (y' = y - slope * x) to the raster."""
    try:
        import cv2
        import numpy as np

        height, width = samples.shape[:2]
        matrix = np.array([[1.0, 0.0, 0.0], [-float(slope), 1.0, 0.0]], dtype=np.float64)
        border = (255,) * (1 if samples.ndim == 2 else samples.shape[2])
        return cv2.warpAffine(
            samples, matrix, (width, height), flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT, borderValue=border,
        )
    except Exception:
        logger.debug("Raster shear failed", exc_info=True)
        return None


def _apply_affine(matrix: Any, x: float, y: float) -> tuple[float, float]:
    return (
        float(matrix[0][0]) * x + float(matrix[0][1]) * y + float(matrix[0][2]),
        float(matrix[1][0]) * x + float(matrix[1][1]) * y + float(matrix[1][2]),
    )


class _DeskewedWordsPage:
    """Page proxy whose OCR words live in the (deskewed) raster's frame.

    OCR proxy words are row-leveled with a shear; that shear is undone first so
    words match the unmodified raster, then the raster's rotation is applied.
    Word boxes keep their size; only centers move, which is exact for the small
    angles accepted here and keeps one word in one cell.
    """

    def __init__(
        self, page: Any, forward: Any, scale_x: float, scale_y: float, word_slope: float = 0.0,
    ) -> None:
        self._wrapped_page = page
        self._forward = forward
        self._scale_x = scale_x
        self._scale_y = scale_y
        self._word_slope = float(word_slope or 0.0)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped_page, name)

    def get_text(self, option: str = "text", *args: Any, **kwargs: Any) -> Any:
        result = self._wrapped_page.get_text(option, *args, **kwargs)
        if option != "words":
            return result
        rect = self._wrapped_page.rect
        moved = []
        for raw in result or []:
            try:
                x0, y0, x1, y1 = (float(value) for value in raw[:4])
            except (TypeError, ValueError):
                moved.append(raw)
                continue
            page_cx = (x0 + x1) / 2.0
            page_cy = (y0 + y1) / 2.0 + self._word_slope * (page_cx - float(rect.x0))
            cx = (page_cx - float(rect.x0)) * self._scale_x
            cy = (page_cy - float(rect.y0)) * self._scale_y
            nx, ny = (
                _apply_affine(self._forward, cx, cy) if self._forward is not None else (cx, cy)
            )
            nx = nx / self._scale_x + float(rect.x0)
            ny = ny / self._scale_y + float(rect.y0)
            half_w, half_h = (x1 - x0) / 2.0, (y1 - y0) / 2.0
            moved.append((nx - half_w, ny - half_h, nx + half_w, ny + half_h, *raw[4:]))
        return moved


def _map_table_geometry_back(
    table: Any, inverse: Any, rect: Any, scale_x: float, scale_y: float, word_slope: float = 0.0,
) -> Any:
    """Map page-space bboxes from the raster frame back to the OCR words' frame.

    Undo the raster rotation (if any), then re-apply the OCR proxy's row
    leveling so table geometry matches the rest of the OCR pipeline.
    """

    def map_box(box: Any) -> list[float]:
        x0, y0, x1, y1 = (float(value) for value in box)
        corners = []
        for px, py in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            ix = (px - float(rect.x0)) * scale_x
            iy = (py - float(rect.y0)) * scale_y
            if inverse is not None:
                ix, iy = _apply_affine(inverse, ix, iy)
            page_x = ix / scale_x + float(rect.x0)
            page_y = iy / scale_y + float(rect.y0) - float(word_slope or 0.0) * (page_x - float(rect.x0))
            corners.append((page_x, page_y))
        xs = [corner[0] for corner in corners]
        ys = [corner[1] for corner in corners]
        return [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]

    def is_box(value: Any) -> bool:
        return (
            isinstance(value, (list, tuple)) and len(value) == 4
            and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
        )

    def walk(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {name: walk(item, name) for name, item in value.items()}
        if "bbox" in key.lower() and is_box(value):
            mapped = map_box(value)
            return tuple(mapped) if isinstance(value, tuple) else mapped
        if isinstance(value, list):
            return [walk(item, key) for item in value]
        return value

    return walk(table)


def _drop_stacked_glyph_columns(
    vertical: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    row_rule_pixels: list[int],
    merge_gap: int,
) -> list[float]:
    """Remove "column rules" that are only glyph strokes stacked row above row (v2.20).

    The projection test sums every vertical-mask pixel in a pixel column, so a
    vertical stroke repeated at the same x on every row (the "1" of "Item 1",
    "Item 2", ... or the stem of a "g" in the same word on every row) can add
    up to a rule's height. A printed rule fills the band between two horizontal
    rules; stacked glyphs fill only the text height of each band. A candidate is
    kept when it runs unbroken for (nearly) a whole row, or fills most of the
    row bands it crosses. Tables without horizontal rules are left alone.
    """
    if len(row_rule_pixels) < 2 or not column_edges:
        return column_edges
    x, y, width, height = region
    band_half = max(1, int(merge_gap)) + 1
    row_pitches = [b - a for a, b in zip(row_rule_pixels, row_rule_pixels[1:]) if b - a > 6]
    if not row_pitches:
        return column_edges
    row_pitch = float(median(row_pitches))
    kept: list[float] = []
    for edge in column_edges:
        left = max(0, int(round(edge)) - band_half)
        right = min(width, int(round(edge)) + band_half + 1)
        band = vertical[y:y + height, x + left:x + right]
        if band.size == 0:
            kept.append(edge)
            continue
        on = band.max(axis=1) > 0
        longest = 0
        current = 0
        for value in on:
            current = current + 1 if value else 0
            longest = max(longest, current)
        if longest >= 0.9 * row_pitch:
            kept.append(edge)
            continue
        coverages = []
        for top, bottom in zip(row_rule_pixels, row_rule_pixels[1:]):
            inner_top, inner_bottom = top + 3, bottom - 2
            if inner_bottom - inner_top < 4:
                continue
            coverages.append(float(on[inner_top:inner_bottom].mean()))
        if coverages and float(median(coverages)) >= 0.8:
            kept.append(edge)
    return kept


def _region_grid_edges(
    horizontal: Any,
    vertical: Any,
    region: tuple[int, int, int, int],
    cluster_pixel_positions_fn: Callable[..., list[float]] | None = None,
) -> tuple[list[float], list[float]]:
    """Row/column rule positions inside a region, robust to adjoining clutter.

    A rule counts when it covers 35% of the region side, or half of the
    region's longest rule when stamps or text inflated the region. Open outer
    borders are still supported: a boundary edge is added only when the
    table's own rules continue into that margin.
    """
    import numpy as np

    cluster = cluster_pixel_positions_fn or _cluster_pixel_positions
    x, y, width, height = region
    h_projection = horizontal[y:y + height, x:x + width].sum(axis=1) / 255.0
    v_projection = vertical[y:y + height, x:x + width].sum(axis=0) / 255.0
    h_max = float(h_projection.max()) if h_projection.size else 0.0
    v_max = float(v_projection.max()) if v_projection.size else 0.0
    row_threshold = min(width * 0.35, max(width * 0.12, h_max * 0.5))
    column_threshold = min(height * 0.35, max(height * 0.12, v_max * 0.5))
    row_positions = np.where(h_projection >= row_threshold)[0]
    column_positions = np.where(v_projection >= column_threshold)[0]
    merge_gap = max(2, int(round(min(width, height) * 0.0015)))
    row_edges = cluster(row_positions, merge_gap)
    column_edges = cluster(column_positions, merge_gap)
    row_rule_pixels = [int(round(value)) for value in row_edges]
    column_edges = _drop_stacked_glyph_columns(
        vertical, region, column_edges, row_rule_pixels, merge_gap,
    )
    column_rule_pixels = [int(round(value)) for value in column_edges]

    def margin_has_rules(axis: str, start: float, stop: float) -> bool:
        start_i, stop_i = int(round(start)), int(round(stop))
        if stop_i - start_i < 2:
            return True
        if axis == "x":
            if not row_rule_pixels:
                return True
            band = horizontal[y:y + height, x + start_i:x + stop_i]
            coverage = [band[min(max(0, r), band.shape[0] - 1)].mean() / 255.0 for r in row_rule_pixels]
        else:
            if not column_rule_pixels:
                return True
            band = vertical[y + start_i:y + stop_i, x:x + width]
            coverage = [band[:, min(max(0, c), band.shape[1] - 1)].mean() / 255.0 for c in column_rule_pixels]
        return bool(coverage) and float(median(coverage)) >= 0.5

    def with_outer(edges: list[float], extent: int, axis: str) -> list[float]:
        result = list(edges)
        if not result:
            return [0.0, float(extent - 1)]
        if result[0] > max(3, extent * 0.02) and margin_has_rules(axis, 0, result[0]):
            result.insert(0, 0.0)
        if extent - 1 - result[-1] > max(3, extent * 0.02) and margin_has_rules(axis, result[-1], extent - 1):
            result.append(float(extent - 1))
        cleaned: list[float] = []
        minimum_spacing = max(3.0, min(width, height) * 0.002)
        for edge in result:
            if not cleaned or edge - cleaned[-1] >= minimum_spacing:
                cleaned.append(edge)
        return cleaned

    return with_outer(row_edges, height, "y"), with_outer(column_edges, width, "x")


def _detect_raster_grid_regions(
    image: Any,
    *,
    cluster_pixel_positions_fn: Callable[..., list[float]] = _cluster_pixel_positions,
) -> tuple[list[tuple[int, int, int, int]], Any, Any] | None:
    """Detect physical ruled-grid regions with scale-relative morphology."""
    try:
        import cv2
        import numpy as np

        if image is None or len(image.shape) < 2:
            return None
        height, width = image.shape[:2]
        if image.ndim == 2:
            gray = image
        elif image.shape[2] == 4:
            gray = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
        else:
            gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2GRAY)

        block_size = int(round(min(width, height) * 0.013))
        block_size = max(21, min(51, block_size))
        if block_size % 2 == 0:
            block_size += 1
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
            cv2.THRESH_BINARY_INV, block_size, 12,
        )
        horizontal_length = max(14, int(round(width * 0.012)))
        vertical_length = max(14, int(round(height * 0.009)))
        horizontal = cv2.morphologyEx(
            binary, cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (horizontal_length, 1)),
        )
        vertical = cv2.morphologyEx(
            binary, cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (1, vertical_length)),
        )
        combined = cv2.morphologyEx(
            cv2.add(horizontal, vertical), cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)),
        )
        contours, _hierarchy = cv2.findContours(
            combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE,
        )
        minimum_width = width * 0.18
        minimum_height = height * 0.012
        minimum_area = width * height * 0.00045
        component_count, labels, stats, _centroids = cv2.connectedComponentsWithStats(
            (combined > 0).astype(np.uint8), connectivity=8,
        )

        own_grid_cache: dict[int, bool] = {}

        def own_structure_is_grid(label: int, box: tuple[int, int, int, int]) -> bool:
            """Whether a component's *own* rules form rows and columns."""
            if label in own_grid_cache:
                return own_grid_cache[label]
            own_grid_cache[label] = _own_structure_is_grid(label, box)
            return own_grid_cache[label]

        def grid_component_boxes(exclude: int) -> list[tuple[int, int, int, int]]:
            boxes = []
            for other in range(1, component_count):
                if other == exclude:
                    continue
                ox, oy, ow, oh, _pixels = (int(value) for value in stats[other])
                if ow < minimum_width or oh < minimum_height or ow * oh < minimum_area:
                    continue
                if own_structure_is_grid(other, (ox, oy, ow, oh)):
                    boxes.append((ox, oy, ow, oh))
            return boxes

        def _own_structure_is_grid(label: int, box: tuple[int, int, int, int]) -> bool:
            bx, by, bw, bh = box
            own = labels[by:by + bh, bx:bx + bw] == label
            own_horizontal = np.where(own, horizontal[by:by + bh, bx:bx + bw], 0).astype(np.uint8)
            own_vertical = np.where(own, vertical[by:by + bh, bx:bx + bw], 0).astype(np.uint8)
            rows, columns = _region_grid_edges(
                own_horizontal, own_vertical, (0, 0, bw, bh), cluster_pixel_positions_fn,
            )
            return len(rows) >= 2 and len(columns) >= 3

        def enclosed_grids(label: int, box: tuple[int, int, int, int]) -> list[tuple[int, tuple[int, int, int, int]]]:
            """Separate ruled components standing clearly inside a frame.

            A table whose outer border is merely detached by a few pixels
            from its inner rules is not a frame: its inner rules run up to the
            border on both sides of one axis at least. Only components inset
            from the frame on both sides of an axis count.
            """
            bx, by, bw, bh = box
            inset_x = max(6.0, bw * 0.008)
            inset_y = max(6.0, bh * 0.008)
            found: list[tuple[int, tuple[int, int, int, int]]] = []
            for other in range(1, component_count):
                if other == label:
                    continue
                ox, oy, ow, oh, _pixels = (int(value) for value in stats[other])
                if ox < bx or oy < by or ox + ow > bx + bw or oy + oh > by + bh:
                    continue
                if ow < minimum_width or oh < minimum_height or ow * oh < minimum_area:
                    continue
                left, right = ox - bx, bx + bw - (ox + ow)
                top, bottom = oy - by, by + bh - (oy + oh)
                if min(left, right) < inset_x and min(top, bottom) < inset_y:
                    continue
                found.append((other, (ox, oy, ow, oh)))
            # Keep only the outermost of nested inner components.
            outermost = []
            for other, inner in found:
                ix, iy, iw, ih = inner
                if any(
                    candidate != other
                    and cx <= ix and cy <= iy and cx + cw >= ix + iw and cy + ch >= iy + ih
                    for candidate, (cx, cy, cw, ch) in found
                ):
                    continue
                outermost.append((other, inner))
            return outermost

        def table_fragments(label: int, box: tuple[int, int, int, int], depth: int = 0) -> list[tuple[int, int, int, int]]:
            # A page/paper border or a panel box is a frame, not a table: its
            # own rules are just an outline. The ruled grids inside it are the
            # tables. Treating the frame as the grid swallowed every line of
            # text between the frame and the table into header cells and
            # added an empty column, or hid the inner table entirely.
            if depth >= 3 or label <= 0 or own_structure_is_grid(label, box):
                return [box]
            inner = enclosed_grids(label, box)
            if not inner:
                # An outline that is no grid itself, encloses none, and only
                # partly covers a real grid is clutter around it (desk or
                # scanner edges, a stamp ring). Used as a region it re-read
                # part of that grid as an extra table. A detached table
                # border fully contains its inner rules and stays as before.
                bx, by, bw, bh = box
                for gx, gy, gw, gh in grid_component_boxes(label):
                    overlaps = gx < bx + bw and gx + gw > bx and gy < by + bh and gy + gh > by
                    contained = gx >= bx - 2 and gy >= by - 2 and gx + gw <= bx + bw + 2 and gy + gh <= by + bh + 2
                    if overlaps and not contained:
                        return []
                # Scanner/desk edges run along the image border; a table's own
                # border does not touch the edge of the scan.
                margin_x = max(3, int(width * 0.01))
                margin_y = max(3, int(height * 0.01))
                if (
                    bx <= margin_x or by <= margin_y
                    or bx + bw >= width - margin_x or by + bh >= height - margin_y
                ):
                    return []
                return [box]
            result: list[tuple[int, int, int, int]] = []
            for other, inner_box in inner:
                result.extend(table_fragments(other, inner_box, depth + 1))
            return result

        fragments: list[tuple[int, int, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w < minimum_width or h < minimum_height:
                continue
            if cv2.contourArea(contour) < minimum_area:
                continue
            point_x, point_y = (int(value) for value in contour[0][0])
            label = int(labels[point_y, point_x]) if 0 <= point_y < height and 0 <= point_x < width else 0
            for fragment in table_fragments(label, (x, y, w, h)):
                # An open frame (only some paper edges visible) does not hide
                # the table, so the same grid can arrive twice.
                if fragment not in fragments:
                    fragments.append(fragment)

        # A header band and its body can be disconnected by raster gaps of only
        # a few pixels. Join only near-touching components with matching page-
        # relative horizontal extent; distant independent tables stay separate.
        fragments.sort(key=lambda box: (box[1], box[0]))
        regions: list[list[int]] = []
        for fragment in fragments:
            x, y, w, h = fragment
            attached = False
            for region in reversed(regions):
                rx, ry, rw, rh = region
                gap = y - (ry + rh)
                horizontal_overlap = max(0, min(rx + rw, x + w) - max(rx, x))
                overlap_ratio = horizontal_overlap / max(1.0, min(rw, w))
                width_difference = abs(rw - w) / max(1.0, width)
                if (
                    -3 <= gap <= max(5, int(round(height * 0.004)))
                    and overlap_ratio >= 0.72
                    and width_difference <= 0.075
                ):
                    left, top = min(rx, x), min(ry, y)
                    right, bottom = max(rx + rw, x + w), max(ry + rh, y + h)
                    region[:] = [left, top, right - left, bottom - top]
                    attached = True
                    break
            if not attached:
                regions.append([x, y, w, h])

        output_regions: list[tuple[int, int, int, int]] = []
        for x, y, w, h in sorted(regions, key=lambda box: (box[1], box[0])):
            row_edges, column_edges = _region_grid_edges(
                horizontal, vertical, (x, y, w, h), cluster_pixel_positions_fn,
            )
            # A real table needs at least one row band and two column lanes.
            if len(row_edges) < 2 or len(column_edges) < 3:
                continue
            if len(row_edges) - 1 > 120 or len(column_edges) - 1 > 32:
                continue
            output_regions.append((x, y, w, h))

        # A faded or broken stretch of the column rules (worn print, a light
        # scan) cuts one grid into an upper and a lower part. They are one
        # table when they share the outline and every column rule, and the gap
        # is no taller than a row and a half; separate tables sit further
        # apart or have their own column layout.
        def structure(region: tuple[int, int, int, int]) -> tuple[list[float], list[float]]:
            rows, columns = _region_grid_edges(horizontal, vertical, region, cluster_pixel_positions_fn)
            return [float(value) for value in rows], [float(region[0] + value) for value in columns]

        tolerance = max(6.0, width * 0.008)
        merged = True
        while merged and len(output_regions) > 1:
            merged = False
            output_regions.sort(key=lambda box: (box[1], box[0]))
            for index in range(len(output_regions) - 1):
                upper, lower = output_regions[index], output_regions[index + 1]
                ux, uy, uw, uh = upper
                lx, ly, lw, lh = lower
                gap = ly - (uy + uh)
                if gap < 0 or abs(ux - lx) > tolerance or abs((ux + uw) - (lx + lw)) > tolerance:
                    continue
                upper_rows, upper_columns = structure(upper)
                lower_rows, lower_columns = structure(lower)
                if len(upper_columns) != len(lower_columns) or len(upper_columns) < 3:
                    continue
                if any(abs(a - b) > tolerance for a, b in zip(upper_columns, lower_columns)):
                    continue
                pitches = [b - a for edges in (upper_rows, lower_rows) for a, b in zip(edges, edges[1:]) if b > a]
                if not pitches:
                    continue
                pitch = float(median(pitches))
                if gap > max(4.0, pitch * 1.5) or gap > height * 0.06:
                    continue
                union = (ux, uy, max(ux + uw, lx + lw) - ux, (ly + lh) - uy)
                output_regions[index:index + 2] = [union]
                merged = True
                break
        return output_regions, horizontal, vertical
    except Exception:
        logger.debug("OpenCV ruled-grid region detection unavailable", exc_info=True)
        return None

def _with_open_side_columns(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    horizontal: Any,
    row_edges: list[float],
    column_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> list[float]:
    """Add the outer column of a table whose left or right border is not printed.

    v2.42: on a pre-printed form the first column often has no line on its
    outer side: the row rules simply run on to the edge of the sheet. When
    other boxes share the page-wide frame, their short rules used to outvote
    those of the table and the item number column was lost. Only the rules
    that reach the outermost column line are asked, and the margin must hold
    text on at least two of the table's lines, a label or value per line.
    """
    try:
        x, y, width, height = region
        if len(column_edges) < 3 or len(row_edges) < 2 or not raw_words:
            return column_edges
        result = list(column_edges)
        rows = [int(round(value)) for value in row_edges]
        for side in ("left", "right"):
            edge = result[0] if side == "left" else result[-1]
            margin = edge if side == "left" else (width - 1) - edge
            if margin <= max(3.0, width * 0.02) or margin > width * 0.30:
                continue
            near = max(4, int(width * 0.03))
            reaching: list[int] = []
            for row in rows:
                top, bottom = max(0, y + row - 2), y + row + 3
                if side == "left":
                    touching = horizontal[top:bottom, x + int(edge) + 2:x + int(edge) + 2 + near]
                    outside = horizontal[top:bottom, x:x + int(edge)]
                else:
                    touching = horizontal[top:bottom, max(x, x + int(edge) - 2 - near):x + int(edge) - 2]
                    outside = horizontal[top:bottom, x + int(edge):x + width]
                if touching.size == 0 or outside.size == 0 or (touching > 0).any(axis=0).mean() < 0.5:
                    continue
                if (outside > 0).any(axis=0).mean() >= 0.6:
                    reaching.append(row)
            if len(reaching) < 2:
                continue
            first, last = min(reaching), max(reaching)
            lines: list[float] = []
            for raw in raw_words:
                if len(raw) < 5 or not str(raw[4] or "").strip():
                    continue
                left = (float(raw[0]) - float(page_rect.x0)) * scale_x - x
                right = (float(raw[2]) - float(page_rect.x0)) * scale_x - x
                center_y = ((float(raw[1]) + float(raw[3])) / 2.0 - float(page_rect.y0)) * scale_y - y
                inside = right <= edge + 2 if side == "left" else left >= edge - 2
                if inside and first <= center_y <= last and not any(abs(center_y - other) < 4 for other in lines):
                    lines.append(center_y)
            if len(lines) < 2:
                continue
            if side == "left":
                result.insert(0, 0.0)
            else:
                result.append(float(width - 1))
        return result
    except Exception:
        logger.debug("Unable to check open table sides", exc_info=True)
        return column_edges


def _infer_row_edges_from_ocr_baselines(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> list[float] | None:
    """Infer missing physical row bands from repeated multi-column OCR baselines.

    This is a fallback for faint/broken raster rules. A baseline is accepted as
    a row anchor only when OCR words occupy multiple independently detected
    column lanes; wrapped prose confined to one cell therefore does not create
    extra rows. All boundaries are derived from observed word geometry.
    """
    try:
        import math

        x, y, width, height = region
        column_count = len(column_edges) - 1
        if column_count < 2 or not raw_words:
            return None

        words: list[dict[str, float | int]] = []
        for raw in raw_words:
            if len(raw) < 5:
                continue
            text = str(raw[4] or "").strip()
            if not text:
                continue
            try:
                x0 = (float(raw[0]) - float(page_rect.x0)) * scale_x
                y0 = (float(raw[1]) - float(page_rect.y0)) * scale_y
                x1 = (float(raw[2]) - float(page_rect.x0)) * scale_x
                y1 = (float(raw[3]) - float(page_rect.y0)) * scale_y
            except (TypeError, ValueError, OverflowError):
                continue
            if x1 <= x0 or y1 <= y0:
                continue
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if not (x <= cx <= x + width and y <= cy <= y + height):
                continue
            column_index = bisect_right(column_edges, cx - x) - 1
            if not 0 <= column_index < column_count:
                continue
            words.append({
                "cy": cy, "height": max(1.0, y1 - y0),
                "column": column_index,
            })

        if len(words) < 4:
            return None
        typical_height = float(median([float(word["height"]) for word in words]))
        baseline_tolerance = max(2.5, min(10.0, typical_height * 0.70))
        baselines: list[list[dict[str, float | int]]] = []
        for word in sorted(words, key=lambda item: float(item["cy"])):
            if baselines:
                current_center = float(median([float(item["cy"]) for item in baselines[-1]]))
                if abs(float(word["cy"]) - current_center) <= baseline_tolerance:
                    baselines[-1].append(word)
                    continue
            baselines.append([word])

        # Require support from several lanes. The threshold grows with the
        # observed grid width but remains usable for two- and three-column forms.
        minimum_lanes = max(2, min(4, int(math.ceil(column_count * 0.45))))
        anchors: list[dict[str, Any]] = []
        for group in baselines:
            lanes = {int(word["column"]) for word in group}
            if len(lanes) < minimum_lanes:
                continue
            anchors.append({
                "center": float(median([float(word["cy"]) for word in group])),
                "lanes": lanes,
                "height": float(median([float(word["height"]) for word in group])),
            })

        if len(anchors) < 2 or len(anchors) > 120:
            return None

        # Collapse near-duplicate OCR baselines produced by glyph-height
        # variation, without merging distinct physical rows.
        min_row_gap = max(typical_height * 1.45, min(height * 0.018, 18.0))
        collapsed: list[list[dict[str, Any]]] = []
        for anchor in anchors:
            if collapsed and float(anchor["center"]) - float(
                median([float(item["center"]) for item in collapsed[-1]])
            ) < min_row_gap:
                collapsed[-1].append(anchor)
            else:
                collapsed.append([anchor])
        # Baselines that had to be collapsed although they are a full text line
        # apart are stacked lines of ONE multi-line cell (address, notes), not
        # rows whose rules faded. Glyph-height jitter is far smaller than that.
        # Inferring rows there would cut a cell in the middle of its text.
        for group in collapsed:
            group_centers = sorted(float(item["center"]) for item in group)
            if any(b - a >= typical_height * 0.9 for a, b in zip(group_centers, group_centers[1:])):
                return None
        centers = [
            float(median([float(item["center"]) for item in group])) - y
            for group in collapsed
        ]
        if len(centers) < 2 or any(right - left < min_row_gap for left, right in zip(centers, centers[1:])):
            return None
        if centers[-1] - centers[0] < height * 0.12:
            return None

        edges = [0.0]
        edges.extend((left + right) / 2.0 for left, right in zip(centers, centers[1:]))
        edges.append(float(height - 1))
        if any(right - left < max(3.0, typical_height * 0.85) for left, right in zip(edges, edges[1:])):
            return None
        return edges
    except Exception:
        logger.debug("Unable to infer raster table rows from OCR baselines", exc_info=True)
        return None


def _full_lines_per_band(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    row_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> tuple[list[int], int] | None:
    """How many text lines filling several columns lie in each row band.

    Returns (count per band, number of such lines on the region), or None when
    the region has too little text to say anything about its rows.
    """
    try:
        import math

        x, y, width, height = region
        row_count = len(row_edges) - 1
        column_count = len(column_edges) - 1
        if row_count < 1 or column_count < 2 or not raw_words:
            return None

        words: list[dict[str, float | int]] = []
        for raw in raw_words:
            if len(raw) < 5 or not str(raw[4] or "").strip():
                continue
            try:
                x0 = (float(raw[0]) - float(page_rect.x0)) * scale_x
                y0 = (float(raw[1]) - float(page_rect.y0)) * scale_y
                x1 = (float(raw[2]) - float(page_rect.x0)) * scale_x
                y1 = (float(raw[3]) - float(page_rect.y0)) * scale_y
            except (TypeError, ValueError, OverflowError):
                continue
            if x1 <= x0 or y1 <= y0:
                continue
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if not (x <= cx <= x + width and y <= cy <= y + height):
                continue
            column_index = bisect_right(column_edges, cx - x) - 1
            if 0 <= column_index < column_count:
                words.append({
                    "cy": cy, "height": max(1.0, y1 - y0),
                    "column": column_index,
                })

        if len(words) < 4:
            return None
        typical_height = float(median([float(word["height"]) for word in words]))
        tolerance = max(2.5, min(10.0, typical_height * 0.70))
        baselines: list[list[dict[str, float | int]]] = []
        for word in sorted(words, key=lambda item: float(item["cy"])):
            if baselines:
                center = float(median([float(item["cy"]) for item in baselines[-1]]))
                if abs(float(word["cy"]) - center) <= tolerance:
                    baselines[-1].append(word)
                    continue
            baselines.append([word])

        minimum_lanes = max(2, min(4, int(math.ceil(column_count * 0.45))))
        anchor_centers = [
            float(median([float(word["cy"]) for word in group]))
            for group in baselines
            if len({int(word["column"]) for word in group}) >= minimum_lanes
        ]
        if len(anchor_centers) < 2:
            return None

        anchors_per_row = [0] * row_count
        for center in anchor_centers:
            row_index = bisect_right(row_edges, center - y) - 1
            if 0 <= row_index < row_count:
                anchors_per_row[row_index] += 1
        return anchors_per_row, len(anchor_centers)
    except Exception:
        logger.debug("Unable to count OCR lines per row band", exc_info=True)
        return None


def _score_row_partition_from_ocr_baselines(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    row_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> float:
    """Score row edges by whether repeated cross-column OCR baselines land in distinct bands.

    Raster line masks can contain short edge fragments that inflate the apparent
    row count while leaving most text inside one giant band. This score measures
    alignment to independent OCR geometry; it does not infer document-specific
    labels, vendors, or table templates.
    """
    counted = _full_lines_per_band(raw_words, page_rect, region, column_edges, row_edges, scale_x, scale_y)
    if counted is None or not sum(counted[0]):
        return 0.0
    anchors_per_row, anchor_count = counted
    one_per_anchor = sum(count == 1 for count in anchors_per_row) / anchor_count
    band_coverage = sum(count > 0 for count in anchors_per_row) / max(1, len(anchors_per_row))
    return (0.70 * one_per_anchor) + (0.30 * band_coverage)


def _printed_rules_hold_every_line(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    horizontal: Any,
    column_edges: list[float],
    row_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> bool:
    """The printed rows already keep all full text lines apart, one per row.

    v2.42: a row without such a line used to count as a broken rule: the end
    of a description carried over from the previous page, or an empty row that
    only fills the form. The rows were then guessed from the text instead, and
    every description moved a few lines to the next item. Rules that cross the
    whole table are printed on purpose and are kept.
    """
    counted = _full_lines_per_band(raw_words, page_rect, region, column_edges, row_edges, scale_x, scale_y)
    if counted is None:
        return False
    anchors_per_row, anchor_count = counted
    if max(anchors_per_row) != 1 or sum(anchors_per_row) != anchor_count:
        return False
    x, y, width, _height = region
    left, right = x + int(column_edges[0]), x + int(column_edges[-1])
    for edge in row_edges[1:-1]:
        band = horizontal[max(0, y + int(round(edge)) - 3):y + int(round(edge)) + 4, left:right]
        if band.size == 0 or (band > 0).any(axis=0).mean() < 0.80:
            return False
    return True


def _infer_column_edges_from_ocr_gaps(
    raw_words: list[Any],
    page_rect: Any,
    region: tuple[int, int, int, int],
    current_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> list[float] | None:
    """Recover missing column lanes from repeated whitespace between OCR cell groups.

    A boundary is accepted only when a comparable horizontal text gap recurs on
    multiple independent baselines. This supplements faint/missing vertical rules
    without depending on known headers, document types, or vendor-specific text.
    Existing physical column geometry remains preferred when it already explains
    at least as many columns.
    """
    try:
        import math

        x, y, width, height = region
        current_column_count = len(current_edges) - 1
        if current_column_count < 1 or not raw_words:
            return None

        words: list[dict[str, float | str]] = []
        for raw in raw_words:
            if len(raw) < 5:
                continue
            text = str(raw[4] or "").strip()
            if not text:
                continue
            try:
                x0 = (float(raw[0]) - float(page_rect.x0)) * scale_x
                y0 = (float(raw[1]) - float(page_rect.y0)) * scale_y
                x1 = (float(raw[2]) - float(page_rect.x0)) * scale_x
                y1 = (float(raw[3]) - float(page_rect.y0)) * scale_y
            except (TypeError, ValueError, OverflowError):
                continue
            if x1 <= x0 or y1 <= y0:
                continue
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if x <= cx <= x + width and y <= cy <= y + height:
                words.append({
                    "x0": x0, "x1": x1, "cy": cy,
                    "height": max(1.0, y1 - y0), "text": text,
                })

        if len(words) < 6:
            return None
        typical_height = float(median([float(word["height"]) for word in words]))
        baseline_tolerance = max(2.5, min(10.0, typical_height * 0.70))
        word_gap_threshold = max(10.0, typical_height * 1.50)
        baselines: list[list[dict[str, float | str]]] = []
        for word in sorted(words, key=lambda item: float(item["cy"])):
            if baselines:
                previous_center = float(median([float(item["cy"]) for item in baselines[-1]]))
                if abs(float(word["cy"]) - previous_center) <= baseline_tolerance:
                    baselines[-1].append(word)
                    continue
            baselines.append([word])

        internal_edges = [float(edge) for edge in current_edges[1:-1]]
        # Collect one vote per baseline for each repeated inter-cell whitespace
        # lane. The following line wrapping within one cell generally has no
        # recurring multi-cell gap at the same x coordinate.
        gap_votes: list[tuple[float, int]] = []
        # Horizontal extent of every multi-word text run, per baseline. A real
        # column gutter is never crossed by running text on another row; a gap
        # that only exists because OCR dropped faint words inside one cell is.
        text_runs: list[tuple[float, float, int]] = []
        for baseline_index, baseline in enumerate(baselines):
            ordered = sorted(baseline, key=lambda item: float(item["x0"]))
            groups: list[list[dict[str, float | str]]] = []
            for word in ordered:
                if groups and float(word["x0"]) - float(groups[-1][-1]["x1"]) <= word_gap_threshold:
                    groups[-1].append(word)
                else:
                    groups.append([word])
            for group in groups:
                if len(group) >= 2:
                    text_runs.append((float(group[0]["x0"]) - x, float(group[-1]["x1"]) - x, baseline_index))
            if len(groups) < 2:
                continue
            for left, right in zip(groups, groups[1:]):
                gap_left = float(left[-1]["x1"]) - x
                gap_right = float(right[0]["x0"]) - x
                # A printed column rule inside this whitespace already
                # separates the two groups; the gap is no evidence of a
                # further column.
                if any(gap_left - 2.0 <= edge <= gap_right + 2.0 for edge in internal_edges):
                    continue
                boundary = (gap_left + gap_right) / 2.0
                if width * 0.015 < boundary < width * 0.985:
                    gap_votes.append((boundary, baseline_index))

        if not gap_votes:
            return None
        gap_votes.sort(key=lambda item: item[0])
        merge_distance = max(15.0, typical_height * 2.50)
        clusters: list[list[tuple[float, int]]] = []
        for vote in gap_votes:
            if clusters and vote[0] - float(median([item[0] for item in clusters[-1]])) <= merge_distance:
                clusters[-1].append(vote)
            else:
                clusters.append([vote])

        minimum_support = max(2, int(math.ceil(len(baselines) * 0.15)))
        inferred_boundaries: list[float] = []
        bridge_margin = max(2.0, typical_height * 0.30)
        for cluster in clusters:
            support = len({baseline_index for _position, baseline_index in cluster})
            if support < minimum_support:
                continue
            boundary = float(median([position for position, _index in cluster]))
            bridged_by = {
                baseline_index
                for left, right, baseline_index in text_runs
                if left < boundary - bridge_margin and right > boundary + bridge_margin
            }
            if len(bridged_by) >= max(2, support):
                # More rows run text straight through this x than leave a gap
                # there: it is missing OCR text inside one cell, not a column.
                continue
            inferred_boundaries.append(boundary)

        inferred_boundaries.sort()
        cleaned: list[float] = []
        minimum_spacing = max(8.0, min(width, height) * 0.012)
        for boundary in inferred_boundaries:
            if not cleaned or boundary - cleaned[-1] >= minimum_spacing:
                cleaned.append(boundary)
        # Whitespace may add a lane where a rule is missing; it never moves or
        # removes a printed column rule.
        cleaned = [
            boundary for boundary in cleaned
            if all(abs(boundary - edge) >= minimum_spacing for edge in internal_edges)
        ]
        inner = sorted(internal_edges + cleaned)
        inferred_edges = [0.0, *inner, float(width - 1)]
        if len(inferred_edges) - 1 <= current_column_count:
            return None
        if len(inferred_edges) - 1 > 32:
            return None
        if any(right - left < minimum_spacing for left, right in zip(inferred_edges, inferred_edges[1:])):
            return None
        return inferred_edges
    except Exception:
        logger.debug("Unable to infer raster table columns from OCR whitespace lanes", exc_info=True)
        return None


def _merge_spanned_header_lanes(
    vertical: Any,
    origin: tuple[float, float],
    row_edges: list[float],
    column_edges: list[float],
    rows: list[list[str]],
    multiline_rows: list[list[str]],
    cell_boxes: list[list[Any]],
    band_indexes: list[int],
    band_words: list[list[list[dict[str, Any]]]] | None = None,
) -> None:
    """Merge lanes of a header cell that spans several columns on a scan.

    Only the top three bands (the header area) are examined. A column divider
    that is absent inside one band but present in the other rows marks a
    merged cell there ("ORDER QUANTITY" over "Requested | Approved"). Its
    lanes are joined into the first lane and the covered slots get no cell box,
    exactly how native PDF tables report spans, so the header composer treats
    digital pages and scans alike.
    """
    try:
        import numpy as np

        if vertical is None or len(column_edges) < 3 or len(row_edges) < 3:
            return
        ox, oy = int(round(origin[0])), int(round(origin[1]))
        mask = np.asarray(vertical) > 0
        height, width = mask.shape[:2]

        def coverage(edge: float, top: float, bottom: float) -> float:
            x = ox + int(round(edge))
            y0, y1 = oy + int(round(top)) + 2, oy + int(round(bottom)) - 2
            if y1 - y0 < 4 or not 0 <= x < width:
                return 0.0
            strip = mask[max(0, y0):min(height, y1), max(0, x - 3):min(width, x + 4)]
            return float(strip.any(axis=1).mean()) if strip.size else 0.0

        internal = range(1, len(column_edges) - 1)
        elsewhere = {
            k: coverage(column_edges[k], row_edges[min(3, len(row_edges) - 2)], row_edges[-1])
            for k in internal
        }
        def has_sublabels(band: int, k: int) -> bool:
            """Short non-numeric labels under both lanes (a header's child row)."""
            if band_words is None:
                return False
            for later in range(band + 1, min(len(band_words), band + 3)):
                lanes = band_words[later]
                if k >= len(lanes) or not (lanes[k - 1] or lanes[k]):
                    continue
                children = (lanes[k - 1], lanes[k])
                return all(
                    0 < len(words) <= 3
                    and all(re.search(r"[A-Za-z]", str(word["text"])) and not re.search(r"\d", str(word["text"])) for word in words)
                    for words in children
                )
            return False

        for position, band in enumerate(band_indexes):
            if band > 2:
                break
            top, bottom = row_edges[band], row_edges[band + 1]
            missing = [k for k in internal if elsewhere[k] >= 0.6 and coverage(column_edges[k], top, bottom) < 0.25]
            if len(missing) > max(1, len(internal) // 3):
                # Most dividers "vanish": lines are just invisible in this band
                # (dark filled bar). Divider coverage proves nothing here.
                missing = []
            # Dark header bars hide their dividers. There, one printed phrase
            # running across a divider at normal word spacing ("ORDER" |
            # "QUANTITY"), with separate sub-labels in the band below, is a
            # group header spanning both lanes.
            if band_words is not None and band + 1 < len(band_words):
                for k in internal:
                    if k in missing:
                        continue
                    left = band_words[band][k - 1] if k - 1 < len(band_words[band]) else []
                    right = band_words[band][k] if k < len(band_words[band]) else []
                    # Sub-labels sit in the next band that has text in these
                    # lanes (a thin empty band can lie in between).
                    if not left or not right:
                        continue
                    last = max(left, key=lambda word: word["x1"])
                    first = min(right, key=lambda word: word["x0"])
                    word_height = max(1.0, min(last["y1"] - last["y0"], first["y1"] - first["y0"]))
                    same_line = abs(last["cy"] - first["cy"]) <= 0.5 * word_height
                    if same_line and 0 <= first["x0"] - last["x1"] <= 0.6 * word_height:
                        missing.append(k)
                missing.sort()
            # Either cue only counts for a group header: sub-labels below.
            missing = [k for k in missing if has_sublabels(band, k)]
            # A group header joins a few lanes. When most dividers "vanish"
            # the lines are just invisible in this band (e.g. a dark filled
            # header bar), which says nothing about merged cells.
            if not missing or len(missing) > max(1, len(internal) // 3):
                continue
            row, multi, boxes = rows[position], multiline_rows[position], cell_boxes[position]
            lane = 0
            while lane < len(row):
                end = lane
                while end + 1 in missing and end + 1 < len(row):
                    end += 1
                if end > lane:
                    row[lane] = " ".join(value for value in row[lane:end + 1] if value).strip()
                    multi[lane] = " ".join(value for value in multi[lane:end + 1] if value).strip()
                    if boxes[lane] is not None and boxes[end] is not None:
                        boxes[lane] = [boxes[lane][0], boxes[lane][1], boxes[end][2], boxes[lane][3]]
                    for covered in range(lane + 1, end + 1):
                        row[covered] = ""
                        multi[covered] = ""
                        boxes[covered] = None
                lane = end + 1
    except Exception:
        logger.debug("Unable to evaluate merged header cells", exc_info=True)


def _anchored_word_center(
    text: str,
    x0: float,
    x1: float,
    height: float,
    region_x0: float,
    column_edges: list[float],
    center: float,
) -> float:
    """Column anchor for an OCR word box that overruns a ruled column edge.

    Word boxes are cut from a detected text line; the last word of a line can
    inherit the line box's right end, which on dark header bands or noisy
    scans runs past the next vertical rule. Such a box is far wider than its
    characters need. When it crosses a column edge, anchor it at the left edge
    with a width the glyphs can plausibly occupy instead of at the box centre.
    Normal boxes, and boxes inside one column, are unchanged.
    """
    width = x1 - x0
    characters = len(text.replace(" ", ""))
    if width <= 0 or height <= 0 or characters == 0:
        return center
    plausible = characters * 0.40 * height
    if width <= 1.8 * plausible:
        return center
    local_x0, local_x1 = x0 - region_x0, x1 - region_x0
    margin = max(2.0, height * 0.25)
    if not any(local_x0 + margin < edge < local_x1 - margin for edge in column_edges[1:-1]):
        return center
    return x0 + plausible / 2.0



def _row_numbers_per_band(
    raw_words: Any,
    page_rect: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    row_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> list[int]:
    """How many plain row numbers ("21") sit in the first column of each row band."""
    x, y, _width, _height = region
    counts = [0] * max(0, len(row_edges) - 1)
    if len(column_edges) < 2 or not counts:
        return counts
    for raw in raw_words or []:
        if len(raw) < 5 or row_number_value(raw[4]) is None:
            continue
        try:
            cx = ((float(raw[0]) + float(raw[2])) / 2.0 - float(page_rect.x0)) * scale_x - x
            cy = ((float(raw[1]) + float(raw[3])) / 2.0 - float(page_rect.y0)) * scale_y - y
        except (TypeError, ValueError):
            continue
        if not column_edges[0] <= cx <= column_edges[1]:
            continue
        band = bisect_right(row_edges, cy) - 1
        if 0 <= band < len(counts):
            counts[band] += 1
    return counts


def _partition_merges_numbered_rows(
    raw_words: Any,
    page_rect: Any,
    region: tuple[int, int, int, int],
    column_edges: list[float],
    raster_edges: list[float],
    inferred_edges: list[float],
    scale_x: float,
    scale_y: float,
) -> bool:
    """The OCR-baseline rows would put two numbered printed rows into one row.

    v2.33: signatures and handwriting that cross the printed row rules made
    the text-baseline partition look better than the rules themselves, and
    rows "18 / 19 / 20" came out as one row. The printed rules win whenever
    they keep row numbers apart that the baseline partition would join.
    """
    raster = _row_numbers_per_band(raw_words, page_rect, region, column_edges, raster_edges, scale_x, scale_y)
    inferred = _row_numbers_per_band(raw_words, page_rect, region, column_edges, inferred_edges, scale_x, scale_y)
    if not any(count >= 2 for count in inferred):
        return False
    return sum(1 for count in raster if count) > sum(1 for count in inferred if count)


def _words_in_raster_grid_cells(
    page: Any,
    region: tuple[int, int, int, int],
    horizontal: Any,
    vertical: Any,
    scale_x: float,
    scale_y: float,
    *,
    cluster_pixel_positions_fn: Callable[..., list[float]] = _cluster_pixel_positions,
    clean_cell_fn: Callable[[Any], str] = _clean_cell,
) -> dict[str, Any] | None:
    """Assign OCR word boxes to the cells of one ruled region.

    v2.42: a form that rules only its columns is read item by item from the
    printed rows first (``open_rows``). Everything else keeps the established
    reading, where faded row rules are inferred from the text baselines.
    """
    def read(infer_rows: bool) -> dict[str, Any] | None:
        return _grid_cells_from_words(
            page, region, horizontal, vertical, scale_x, scale_y, infer_rows=infer_rows,
            cluster_pixel_positions_fn=cluster_pixel_positions_fn, clean_cell_fn=clean_cell_fn,
        )

    printed = None
    try:
        printed = read(False)
        opened = split_open_rows(printed, page.get_text("words", sort=True)) if printed else None
        if opened is not None:
            return opened
    except Exception:
        logger.debug("Unable to read the items of an open raster grid", exc_info=True)
    result = read(True)
    if result is not None and printed and len(printed.get("rows") or []) == len(result.get("rows") or []):
        if printed.get("value_line"):
            result["value_line"] = printed["value_line"]
    return result


def _grid_cells_from_words(
    page: Any,
    region: tuple[int, int, int, int],
    horizontal: Any,
    vertical: Any,
    scale_x: float,
    scale_y: float,
    *,
    infer_rows: bool = True,
    edges: tuple[list[float], list[float]] | None = None,
    cluster_pixel_positions_fn: Callable[..., list[float]] = _cluster_pixel_positions,
    clean_cell_fn: Callable[[Any], str] = _clean_cell,
) -> dict[str, Any] | None:
    """Assign OCR word boxes to physical cell bands, preserving source geometry.

    ``edges`` (v2.47) are row and column lines already measured on the page;
    nothing is then guessed from the text.
    """
    try:
        import numpy as np

        raw_words = page.get_text("words", sort=True)
        page_rect = page.rect
        if not raw_words:
            return None
        x, y, width, height = region
        if edges is not None:
            infer_rows = False
            row_edges, column_edges = list(edges[0]), list(edges[1])
        else:
            row_edges, column_edges = _region_grid_edges(
                horizontal, vertical, region, cluster_pixel_positions_fn,
            )
            # Recover missing vertical separators from repeated OCR word gaps. This
            # is only allowed to increase the lane count when multiple baselines
            # independently support the same x positions.
            column_edges = _with_open_side_columns(
                raw_words, page_rect, region, horizontal, row_edges, column_edges, scale_x, scale_y,
            )
            inferred_column_edges = _infer_column_edges_from_ocr_gaps(
                raw_words, page_rect, region, column_edges, scale_x, scale_y,
            )
            if inferred_column_edges is not None:
                column_edges = inferred_column_edges

        row_count = len(row_edges) - 1
        column_count = len(column_edges) - 1
        if row_count < 1 or column_count < 2:
            return None

        # Low-contrast scans can retain outer borders and vertical lanes while
        # losing most internal horizontal rules. Recover row bands from repeated
        # cross-column OCR baselines instead of collapsing the whole grid into
        # one tall row. Use this only when the raster mask supplies fewer rows
        # than the OCR geometry independently supports.
        inferred_row_edges = _infer_row_edges_from_ocr_baselines(
            raw_words, page_rect, region, column_edges, scale_x, scale_y,
        ) if infer_rows and not _printed_rules_hold_every_line(
            raw_words, page_rect, region, horizontal, column_edges, row_edges, scale_x, scale_y,
        ) else None
        if inferred_row_edges is not None and len(inferred_row_edges) >= 3:
            raster_partition_score = _score_row_partition_from_ocr_baselines(
                raw_words, page_rect, region, column_edges, row_edges, scale_x, scale_y,
            )
            baseline_partition_score = _score_row_partition_from_ocr_baselines(
                raw_words, page_rect, region, column_edges, inferred_row_edges, scale_x, scale_y,
            )
            # Prefer OCR-derived boundaries only when they demonstrably align
            # repeated multi-column baselines better than the raster mask. This
            # catches missing rules and short/noisy border fragments while
            # preserving clean physical grids when their row lines are reliable.
            if (
                baseline_partition_score > raster_partition_score + 0.04
                and not _partition_merges_numbered_rows(
                    raw_words, page_rect, region, column_edges, row_edges, inferred_row_edges, scale_x, scale_y,
                )
            ):
                row_edges = inferred_row_edges
                row_count = len(row_edges) - 1

        cells: list[list[list[dict[str, Any]]]] = [
            [[] for _ in range(column_count)] for _ in range(row_count)
        ]
        region_x0, region_y0 = x, y
        region_x1, region_y1 = x + width, y + height
        for raw in raw_words:
            if len(raw) < 5:
                continue
            text = clean_cell_fn(raw[4])
            if not text:
                continue
            try:
                x0 = (float(raw[0]) - float(page_rect.x0)) * scale_x
                y0 = (float(raw[1]) - float(page_rect.y0)) * scale_y
                x1 = (float(raw[2]) - float(page_rect.x0)) * scale_x
                y1 = (float(raw[3]) - float(page_rect.y0)) * scale_y
            except (TypeError, ValueError, OverflowError):
                continue
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if not (region_x0 <= cx <= region_x1 and region_y0 <= cy <= region_y1):
                continue
            cx = _anchored_word_center(text, x0, x1, y1 - y0, region_x0, column_edges, cx)
            local_x, local_y = cx - region_x0, cy - region_y0
            # The outer edges sit on the frame lines; a word whose centre lies
            # inside the region but a pixel past the frame belongs to the
            # outermost cell, not nowhere.
            column_index = bisect_right(column_edges, local_x) - 1
            row_index = bisect_right(row_edges, local_y) - 1
            local_x0, local_x1 = x0 - region_x0, x1 - region_x0
            local_y0, local_y1 = y0 - region_y0, y1 - region_y0
            # A word box can overrun the frame line (the box is wider than its
            # glyphs). Keep it in the outermost cell when the width its
            # characters plausibly need, measured from the inner end, still
            # centres inside the frame; text that only touches the frame from
            # outside (a stamp beside the table) stays out.
            plausible = max(1.0, len(text.replace(" ", "")) * 0.40 * max(1.0, y1 - y0))
            if column_index >= column_count and local_x0 + min(local_x1 - local_x0, plausible) / 2.0 < column_edges[-1]:
                column_index = column_count - 1
            elif column_index < 0 and local_x1 - min(local_x1 - local_x0, plausible) / 2.0 > column_edges[0]:
                column_index = 0
            inside_height = min(local_y1, row_edges[-1]) - max(local_y0, row_edges[0])
            if (row_index >= row_count or row_index < 0) and inside_height > 0.5 * (local_y1 - local_y0):
                row_index = row_count - 1 if row_index >= row_count else 0
            if not (0 <= row_index < row_count and 0 <= column_index < column_count):
                continue
            cells[row_index][column_index].append({
                "text": text,
                "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "cy": cy,
            })

        rows: list[list[str]] = []
        multiline_rows: list[list[str]] = []
        row_boxes: list[list[float]] = []
        cell_boxes: list[list[list[float]]] = []
        band_indexes: list[int] = []
        empty_bands: list[dict[str, Any]] = []
        min_page_x = float(page_rect.x0)
        min_page_y = float(page_rect.y0)
        for row_index in range(row_count):
            row_values: list[str] = []
            row_multiline_values: list[str] = []
            row_cell_boxes: list[list[float]] = []
            for column_index in range(column_count):
                word_group = sorted(
                    cells[row_index][column_index],
                    key=lambda word: (word["cy"], word["x0"]),
                )
                if word_group:
                    heights = [max(1.0, word["y1"] - word["y0"]) for word in word_group]
                    baseline_tolerance = max(1.5, float(median(heights)) * 0.62)
                    baselines: list[list[dict[str, Any]]] = []
                    for word in word_group:
                        if baselines:
                            previous_center = float(median([item["cy"] for item in baselines[-1]]))
                            # Two words that occupy the same horizontal span are
                            # stacked lines ("VESSEL /" over "PROJECT"), however
                            # close their padded OCR boxes are vertically.
                            stacked = any(
                                min(word["x1"], item["x1"]) - max(word["x0"], item["x0"])
                                > 0.30 * max(1.0, min(word["x1"] - word["x0"], item["x1"] - item["x0"]))
                                for item in baselines[-1]
                            )
                            if abs(word["cy"] - previous_center) <= baseline_tolerance and not stacked:
                                baselines[-1].append(word)
                                continue
                        baselines.append([word])
                    lines = [
                        " ".join(item["text"] for item in sorted(line, key=lambda value: value["x0"]))
                        for line in baselines
                    ]
                    value = " ".join(line for line in lines if line).strip()
                    multiline_value = "\n".join(line for line in lines if line).strip()
                else:
                    value = ""
                    multiline_value = ""
                row_values.append(value)
                row_multiline_values.append(multiline_value)
                local_left = column_edges[column_index]
                local_right = column_edges[column_index + 1]
                row_cell_boxes.append([
                    round(min_page_x + (region_x0 + local_left) / scale_x, 2),
                    round(min_page_y + (region_y0 + row_edges[row_index]) / scale_y, 2),
                    round(min_page_x + (region_x0 + local_right) / scale_x, 2),
                    round(min_page_y + (region_y0 + row_edges[row_index + 1]) / scale_y, 2),
                ])
            if not any(row_values):
                # v2.33: an empty printed row (a shaded day off whose number OCR
                # could not read) is remembered with its position; the table
                # keeps it only when the row numbering around it proves it.
                empty_bands.append({
                    "before_row": len(rows),
                    "height": float(row_edges[row_index + 1] - row_edges[row_index]),
                    "row_bbox": [
                        round(min_page_x + (region_x0 + column_edges[0]) / scale_x, 2),
                        round(min_page_y + (region_y0 + row_edges[row_index]) / scale_y, 2),
                        round(min_page_x + (region_x0 + column_edges[-1]) / scale_x, 2),
                        round(min_page_y + (region_y0 + row_edges[row_index + 1]) / scale_y, 2),
                    ],
                    "cell_bboxes": row_cell_boxes,
                })
            if any(row_values):
                rows.append(row_values)
                multiline_rows.append(row_multiline_values)
                cell_boxes.append(row_cell_boxes)
                band_indexes.append(row_index)
                row_boxes.append([
                    round(min_page_x + (region_x0 + column_edges[0]) / scale_x, 2),
                    round(min_page_y + (region_y0 + row_edges[row_index]) / scale_y, 2),
                    round(min_page_x + (region_x0 + column_edges[-1]) / scale_x, 2),
                    round(min_page_y + (region_y0 + row_edges[row_index + 1]) / scale_y, 2),
                ])

        if not rows or len(rows) < 1:
            return None
        _merge_spanned_header_lanes(
            vertical, (region_x0, region_y0), row_edges, column_edges,
            rows, multiline_rows, cell_boxes, band_indexes, cells,
        )
        bbox = [
            round(min_page_x + (region_x0 + column_edges[0]) / scale_x, 2),
            round(min_page_y + (region_y0 + row_edges[0]) / scale_y, 2),
            round(min_page_x + (region_x0 + column_edges[-1]) / scale_x, 2),
            round(min_page_y + (region_y0 + row_edges[-1]) / scale_y, 2),
        ]
        populated_rows = sum(sum(bool(value) for value in row) >= 2 for row in rows)
        if populated_rows == 0:
            return None
        pitches = [float(row_edges[i + 1] - row_edges[i]) for i in band_indexes if i + 1 < len(row_edges)]
        typical = float(median(pitches)) if pitches else 0.0
        empty_bands = [
            band for band in empty_bands
            if typical and 0.6 * typical <= band["height"] <= 1.6 * typical
        ]
        return {
            "strategy": "ocr_raster_grid",
            "empty_bands": empty_bands,
            "rows": rows,
            "multiline_rows": multiline_rows,
            "row_bboxes": row_boxes,
            "cell_bboxes": cell_boxes,
            "bbox": tuple(bbox),
            "column_count": column_count,
        }
    except Exception:
        logger.debug("Unable to assign OCR words to raster grid cells", exc_info=True)
        return None

def _faint_grid_candidate(
    page: Any,
    gray: Any,
    regions: list[tuple[int, int, int, int]],
    horizontal: Any,
    vertical: Any,
    scale_x: float,
    scale_y: float,
    word_slope: float,
    clean_cell_fn: Callable[[Any], str],
) -> tuple[dict[str, Any], Any, float] | None:
    """A table whose printed lines are faint, with the matrix that straightens it.

    v2.47: only when the established detector did not follow this table itself.
    It keeps every table it can read; a grid it saw as a few loose strips, or
    with a column line missing, or not at all, is taken from the faint lines.
    """
    import cv2
    import numpy as np

    found = find_faint_grid(gray)
    if found is None:
        return None
    grid, matrix = found
    known_rows = known_columns = 0
    left, top, wide, high = grid.box
    for region in regions:
        x, y, w, h = region
        shared = max(0, min(left + wide, x + w) - max(left, x)) * max(0, min(top + high, y + h) - max(top, y))
        rows, columns = _region_grid_edges(horizontal, vertical, region)
        if len(columns) >= 3 and shared >= 0.5 * min(wide * high, w * h):
            known_rows = max(known_rows, len(rows) - 1)
            known_columns = max(known_columns, len(columns) - 1)
    if known_rows >= 0.6 * (len(grid.rows) - 1) and known_columns >= len(grid.columns) - 1:
        return None
    region = grid.box
    x0, y0 = region[0], region[1]
    upright = np.zeros(gray.shape[:2], dtype=np.uint8)
    for x in grid.columns:
        upright[int(grid.rows[0]):int(grid.rows[-1]) + 1, max(0, int(x) - 1):int(x) + 2] = 255
    candidate = _grid_cells_from_words(
        _DeskewedWordsPage(page, matrix, scale_x, scale_y, word_slope), region, None, upright, scale_x, scale_y,
        edges=([y - y0 for y in grid.rows], [x - x0 for x in grid.columns]), clean_cell_fn=clean_cell_fn,
    )
    if candidate is None or sum(sum(bool(clean_cell_fn(v)) for v in row) >= 2 for row in candidate["rows"]) < 2:
        return None
    return candidate, cv2.invertAffineTransform(np.asarray(matrix, dtype=np.float64)), grid.angle


def _extract_ocr_raster_grid_tables(
    page: Any,
    *,
    scan_source_raster_fn: Callable[..., Any] = _scan_source_raster,
    detect_raster_grid_regions_fn: Callable[..., Any] = _detect_raster_grid_regions,
    words_in_raster_grid_cells_fn: Callable[..., Any] = _words_in_raster_grid_cells,
    clean_cell_fn: Callable[[Any], str] = _clean_cell,
    extract_from_native_candidates_fn: Callable[..., Any] | None = None,
) -> list[dict[str, Any]]:
    """Rebuild all clearly ruled OCR regions from raster lines and OCR boxes.

    This supplements the text-baseline heuristics. Each connected physical grid
    is segmented independently, then OCR words are assigned to its actual row
    and column rectangles. Borderless regions remain the responsibility of the
    existing geometry/repeated-lane extraction paths.
    """
    if not getattr(page, "ocr_word_count", 0):
        return []
    rendered = scan_source_raster_fn(page)
    if rendered is None:
        return []
    samples, scale_x, scale_y = rendered
    source_samples = samples
    original_page = page
    inverse_transform = None
    # The OCR page proxy levels word rows with a shear (y - slope * x). Put the
    # raster rules in that same frame, otherwise words and grid lines drift
    # apart across the page on every tilted scan.
    word_slope = float(getattr(original_page, "skew_slope", 0.0) or 0.0)
    if not (word_slope and abs(word_slope) <= 0.12):
        word_slope = 0.0
    skew = _estimate_raster_skew_degrees(samples)
    forward_transform = None
    if _MIN_DESKEW_DEGREES <= abs(skew) <= _MAX_DESKEW_DEGREES:
        deskewed = _deskew_raster(samples, skew)
        if deskewed is not None:
            samples, forward_transform, inverse_transform = deskewed
    if forward_transform is not None or word_slope:
        # Words are moved into the raster's frame: undo the proxy's row
        # leveling, then apply the same rotation as the raster.
        page = _DeskewedWordsPage(original_page, forward_transform, scale_x, scale_y, word_slope)
    try:
        import cv2

        regions_result = detect_raster_grid_regions_fn(samples)
        if regions_result is None:
            return []
        regions, horizontal, vertical = regions_result
        if source_samples.ndim == 2:
            gray = source_samples
        elif source_samples.shape[2] == 4:
            gray = cv2.cvtColor(source_samples, cv2.COLOR_RGBA2GRAY)
        else:
            gray = cv2.cvtColor(source_samples[:, :, :3], cv2.COLOR_RGB2GRAY)
        faint = _faint_grid_candidate(
            original_page, gray, regions, horizontal, vertical, scale_x, scale_y, word_slope, clean_cell_fn,
        )
        candidates: list[dict[str, Any]] = []
        for region in regions:
            candidate = words_in_raster_grid_cells_fn(
                page, region, horizontal, vertical, scale_x, scale_y,
            )
            if candidate is None:
                continue
            # A connected border rectangle can enclose an illustration or a
            # large blank area. Keep only regions with repeated populated rows
            # or a coherent multi-column physical grid.
            row_density = [sum(bool(clean_cell_fn(value)) for value in row) for row in candidate["rows"]]
            if sum(value >= 2 for value in row_density) < 1:
                continue
            if faint is not None and _bbox_overlap_ratio(candidate["bbox"], faint[0]["bbox"]) >= 0.5:
                continue  # a strip of the same table, read whole from its faint lines
            candidates.append(candidate)
        if not candidates and faint is None:
            return []
        if extract_from_native_candidates_fn is None:
            raise ValueError("extract_from_native_candidates_fn is required")

        def publish(found: list[dict[str, Any]], inverse: Any, degrees: float | None) -> list[dict[str, Any]]:
            if not found:
                return []
            tables, _bottom = extract_from_native_candidates_fn(found)
            tables = list(tables) + _unused_grid_candidates_as_forms(found, tables)
            if inverse is not None or word_slope:
                tables = [
                    _map_table_geometry_back(table, inverse, original_page.rect, scale_x, scale_y, word_slope)
                    for table in tables
                ]
            for table in tables:
                table["detection_strategy"] = "ocr_raster_grid"
                if table.get("layout_type") == "document_form":
                    continue
                table["source_grid_evidence"] = "raster_lines_and_ocr_cells"
                if degrees is not None:
                    table["raster_deskew_degrees"] = round(float(degrees), 3)
            return tables

        tables = publish(candidates, inverse_transform, skew if forward_transform is not None else None)
        if faint is not None:
            whole = publish([faint[0]], faint[1], faint[2])
            for table in whole:
                table["faint_rules"] = True
            tables += whole
        for index, table in enumerate(tables, start=1):
            table["table_index"] = index
        return tables
    except Exception:
        logger.debug("OCR raster-grid extraction failed; retaining existing OCR candidates", exc_info=True)
        return []

def _unused_grid_candidates_as_forms(
    candidates: list[dict[str, Any]], tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep ruled grids that produced no data table as document-form regions.

    Physically boxed info panels (addressee, date/order fields) are not line
    items, but users expect to see them. Downstream publication keeps them out
    of the data tables and exposes them as document information instead.
    """
    forms: list[dict[str, Any]] = []
    table_boxes = [
        tuple(float(v) for v in table.get("source_bbox"))
        for table in tables
        if isinstance(table.get("source_bbox"), (list, tuple)) and len(table.get("source_bbox")) == 4
    ]
    for candidate in candidates:
        bbox = candidate.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        box = tuple(float(v) for v in bbox)
        if any(_bbox_overlap_ratio(box, other) >= 0.5 for other in table_boxes):
            continue
        rows = [[_clean_cell(v) for v in row] for row in candidate.get("rows") or []]
        if sum(sum(bool(v) for v in row) >= 2 for row in rows) < 1 or len(rows) < 2:
            continue
        width = max(len(row) for row in rows)
        forms.append({
            "table_role": "document_header",
            "layout_type": "document_form",
            "is_source_table": True,
            "headers": [],
            "header_rows": [],
            "header_cells": [],
            "header_detected": False,
            "header_source": "not_applicable_form_layout",
            "column_count": width,
            "row_count": len(rows),
            "rows": [row + [""] * (width - len(row)) for row in rows],
            "source_bbox": [round(v, 2) for v in box],
            "row_source_bboxes": [list(b) for b in candidate.get("row_bboxes") or []],
            "cell_source_bboxes": [[list(c) for c in row] for row in candidate.get("cell_bboxes") or []],
            "summary_items": [],
            "metadata_items": [],
            "detection_confidence": 0.8,
        })
    return forms


def _maximum_weight_bipartite_assignment(
    weights: list[list[float | None]],
) -> list[tuple[int, int]]:
    """Return a deterministic maximum-weight one-to-one assignment.

    ``None`` represents an ineligible edge. Dummy columns allow any left-side
    candidate to remain unmatched, so the algorithm never forces a weak or
    geometrically invalid pair. The rectangular Hungarian algorithm runs in
    polynomial time and avoids the local-optimum failure of greedy pairing.
    """
    row_count = len(weights)
    if row_count == 0:
        return []
    column_count = len(weights[0])
    if any(len(row) != column_count for row in weights):
        raise ValueError("Assignment weight matrix must be rectangular.")
    if column_count == 0:
        return []

    # There is one private dummy column per row so every row can stay unmatched.
    total_columns = column_count + row_count
    invalid_cost = 1_000_000.0
    costs: list[list[float]] = []
    for row in weights:
        costs.append([
            -float(value) if value is not None and float(value) > 0.0 else invalid_cost
            for value in row
        ] + [0.0] * row_count)

    # Hungarian algorithm for n rows and m columns where n <= m.
    u = [0.0] * (row_count + 1)
    v = [0.0] * (total_columns + 1)
    p = [0] * (total_columns + 1)
    way = [0] * (total_columns + 1)

    for row_index in range(1, row_count + 1):
        p[0] = row_index
        column0 = 0
        min_values = [float("inf")] * (total_columns + 1)
        used = [False] * (total_columns + 1)
        while True:
            used[column0] = True
            active_row = p[column0]
            delta = float("inf")
            next_column = 0
            for column_index in range(1, total_columns + 1):
                if used[column_index]:
                    continue
                reduced_cost = (
                    costs[active_row - 1][column_index - 1]
                    - u[active_row] - v[column_index]
                )
                if reduced_cost < min_values[column_index]:
                    min_values[column_index] = reduced_cost
                    way[column_index] = column0
                if min_values[column_index] < delta:
                    delta = min_values[column_index]
                    next_column = column_index
            for column_index in range(total_columns + 1):
                if used[column_index]:
                    u[p[column_index]] += delta
                    v[column_index] -= delta
                else:
                    min_values[column_index] -= delta
            column0 = next_column
            if p[column0] == 0:
                break
        while True:
            previous_column = way[column0]
            p[column0] = p[previous_column]
            column0 = previous_column
            if column0 == 0:
                break

    assignments: list[tuple[int, int]] = []
    for column_index in range(1, total_columns + 1):
        assigned_row = p[column_index]
        if not assigned_row or column_index > column_count:
            continue
        row_index = assigned_row - 1
        candidate_column = column_index - 1
        value = weights[row_index][candidate_column]
        if value is not None and float(value) > 0.0:
            assignments.append((row_index, candidate_column))
    assignments.sort()
    return assignments


def _merge_ocr_raster_grid_tables(
    current_tables: list[dict[str, Any]],
    raster_tables: list[dict[str, Any]],
    *,
    bbox_overlap_ratio_fn: Callable[..., float] = _bbox_overlap_ratio,
) -> list[dict[str, Any]]:
    """Reconcile OCR raster-grid regions with existing page candidates.

    The merge is region-aware and one-to-one by default. A broad text/geometry
    candidate may overlap more than one physically separate raster grid. In
    that case the raster regions are retained as separate public tables and
    the broad interpretation is preserved as a review alternative instead of
    being allowed to suppress all but one raster region.

    Candidates with the same physical region are reconciled by structure
    quality. Losing interpretations remain available in
    ``candidate_alternatives`` whenever they differ materially. Bounding-box
    overlap alone is never sufficient to discard a spatially independent grid.
    """
    if not raster_tables:
        return current_tables

    def valid_box(table: dict[str, Any]) -> tuple[float, float, float, float] | None:
        box = table.get("source_bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            return None
        try:
            values = tuple(float(value) for value in box)
        except (TypeError, ValueError, OverflowError):
            return None
        if values[2] <= values[0] or values[3] <= values[1]:
            return None
        return values  # type: ignore[return-value]

    def intersection_metrics(
        left: tuple[float, float, float, float],
        right: tuple[float, float, float, float],
    ) -> tuple[float, float, float, float]:
        ix = max(0.0, min(left[2], right[2]) - max(left[0], right[0]))
        iy = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
        area = ix * iy
        left_area = max(1.0, (left[2] - left[0]) * (left[3] - left[1]))
        right_area = max(1.0, (right[2] - right[0]) * (right[3] - right[1]))
        horizontal = ix / max(1.0, min(left[2] - left[0], right[2] - right[0]))
        vertical = iy / max(1.0, min(left[3] - left[1], right[3] - right[1]))
        return area, area / left_area, area / right_area, min(horizontal, vertical)

    def structure_quality(table: dict[str, Any]) -> float:
        rows = table.get("rows") or []
        headers = table.get("headers") or []
        try:
            row_count = max(int(table.get("row_count") or 0), len(rows))
        except (TypeError, ValueError):
            row_count = len(rows)
        try:
            column_count = max(
                int(table.get("column_count") or 0),
                len(headers),
                max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
            )
        except (TypeError, ValueError):
            column_count = max(
                len(headers),
                max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
            )
        if row_count <= 0 or column_count <= 0:
            return 0.0

        populated_rows = 0
        populated_cells = 0
        width_consistent_rows = 0
        # Rows the row numbering proves (an empty day off) are real rows but
        # carry no text; they must not make the grid look sparse (v2.33).
        numbering_rows = set(table.get("numbering_rows") or [])
        if numbering_rows and len(numbering_rows) < len(rows):
            rows = [row for position, row in enumerate(rows) if position not in numbering_rows]
        for row in rows:
            if not isinstance(row, (list, tuple)):
                continue
            values = [str(value or "").strip() for value in row]
            nonempty = sum(bool(value) for value in values)
            populated_cells += nonempty
            if nonempty >= 2:
                populated_rows += 1
            if len(values) == column_count:
                width_consistent_rows += 1
        row_support = populated_rows / max(1, len(rows))
        cell_density = populated_cells / max(1, len(rows) * column_count)
        width_consistency = width_consistent_rows / max(1, len(rows))
        row_scale = min(1.0, row_count / 8.0)
        column_scale = min(1.0, column_count / 8.0)
        has_header = bool(table.get("header_detected") or headers)
        has_grid_evidence = bool(
            table.get("source_grid_evidence")
            or table.get("detection_strategy") == "ocr_raster_grid"
        )
        return (
            0.30 * row_scale
            + 0.18 * column_scale
            + 0.22 * row_support
            + 0.12 * cell_density
            + 0.10 * width_consistency
            + 0.06 * float(has_header)
            + 0.02 * float(has_grid_evidence)
        )

    def candidate_snapshot(table: dict[str, Any]) -> dict[str, Any]:
        """Keep the materially useful source interpretation for audit/review."""
        keys = (
            "source_bbox", "headers", "header_rows", "rows", "row_count",
            "column_count", "row_source_bboxes", "cell_source_bboxes",
            "header_source_bbox", "header_detected", "header_source",
            "detection_strategy", "source_grid_evidence", "table_confidence",
            "detection_confidence",
        )
        return {
            key: copy.deepcopy(table[key])
            for key in keys if key in table
        }

    def freeze_identity(value: Any) -> Any:
        if isinstance(value, dict):
            return tuple(
                (str(key), freeze_identity(item))
                for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
            )
        if isinstance(value, (list, tuple)):
            return tuple(freeze_identity(item) for item in value)
        if isinstance(value, float):
            return round(value, 2)
        if value is None or isinstance(value, (str, int, bool)):
            return value
        return repr(value)

    def alternative_identity(snapshot: dict[str, Any]) -> tuple[Any, ...]:
        rows = snapshot.get("rows") or []
        headers = snapshot.get("headers") or []
        return (
            str(snapshot.get("detection_strategy") or "").casefold(),
            tuple(" ".join(str(value or "").split()).casefold() for value in headers),
            tuple(
                tuple(" ".join(str(value or "").split()).casefold() for value in row)
                for row in rows if isinstance(row, (list, tuple))
            ),
            int(snapshot.get("row_count") or len(rows)),
            int(snapshot.get("column_count") or 0),
            freeze_identity(snapshot.get("row_source_bboxes") or ()),
            freeze_identity(snapshot.get("cell_source_bboxes") or ()),
        )

    def attach_alternative(
        winner: dict[str, Any],
        alternative: dict[str, Any],
        *,
        code: str,
        message: str,
    ) -> None:
        snapshot = candidate_snapshot(alternative)
        identity = alternative_identity(snapshot)
        # A second detector may report the same interpretation with slightly
        # different outer bounds. Do not retain the winner itself as a review
        # alternative unless row/cell geometry or the parsed content differs.
        if alternative_identity(candidate_snapshot(winner)) == identity:
            return
        alternatives = winner.setdefault("candidate_alternatives", [])
        for existing in alternatives:
            if alternative_identity(existing) == identity:
                break
        else:
            alternatives.append(snapshot)
        winner["review_required"] = True
        issues = winner.setdefault("review_issues", [])
        if not any(issue.get("code") == code for issue in issues if isinstance(issue, dict)):
            issues.append({"code": code, "message": message})

    def candidate_geometry_match(
        current: dict[str, Any], raster: dict[str, Any],
    ) -> tuple[bool, float, float, float, float]:
        current_box = valid_box(current)
        raster_box = valid_box(raster)
        if current_box is None or raster_box is None:
            return False, 0.0, 0.0, 0.0, 0.0
        overlap = bbox_overlap_ratio_fn(current_box, raster_box)
        _area, current_coverage, raster_coverage, _min_axis = intersection_metrics(
            current_box, raster_box,
        )
        width_current = current_box[2] - current_box[0]
        width_raster = raster_box[2] - raster_box[0]
        height_current = current_box[3] - current_box[1]
        height_raster = raster_box[3] - raster_box[1]
        horizontal = max(
            0.0, min(current_box[2], raster_box[2]) - max(current_box[0], raster_box[0])
        ) / max(1.0, min(width_current, width_raster))
        vertical = max(
            0.0, min(current_box[3], raster_box[3]) - max(current_box[1], raster_box[1])
        ) / max(1.0, min(height_current, height_raster))
        matches = overlap >= 0.28 and horizontal >= 0.65 and vertical >= 0.20
        score = 0.48 * overlap + 0.24 * horizontal + 0.18 * vertical + 0.10 * min(
            current_coverage, raster_coverage,
        )
        return matches, score, overlap, horizontal, vertical

    def are_distinct_regions(
        tables: list[dict[str, Any]], indices: list[int],
    ) -> bool:
        boxes = [valid_box(tables[index]) for index in indices]
        if len(boxes) < 2 or any(box is None for box in boxes):
            return False
        for left_index, left in enumerate(boxes):
            assert left is not None
            for right in boxes[left_index + 1:]:
                assert right is not None
                if bbox_overlap_ratio_fn(left, right) > 0.12:
                    return False
        return True

    def cluster_candidate_regions(
        tables: list[dict[str, Any]], indices: list[int],
    ) -> list[list[int]]:
        """Group near-identical source envelopes as interpretations of one region.

        Candidate bounds can vary slightly between detector paths. Similar
        envelopes are treated as competing readings of one physical region;
        broad/nested candidates are not clustered merely because one box is
        contained in another.
        """
        ordered_indices = list(dict.fromkeys(indices))
        parents = {index: index for index in ordered_indices}

        def find(index: int) -> int:
            while parents[index] != index:
                parents[index] = parents[parents[index]]
                index = parents[index]
            return index

        def union(left: int, right: int) -> None:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parents[right_root] = left_root

        for position, left_index in enumerate(ordered_indices):
            left = valid_box(tables[left_index])
            if left is None:
                continue
            left_width = max(1.0, left[2] - left[0])
            left_height = max(1.0, left[3] - left[1])
            for right_index in ordered_indices[position + 1:]:
                right = valid_box(tables[right_index])
                if right is None or bbox_overlap_ratio_fn(left, right) < 0.72:
                    continue
                right_width = max(1.0, right[2] - right[0])
                right_height = max(1.0, right[3] - right[1])
                x_tolerance = max(6.0, min(left_width, right_width) * 0.12)
                y_tolerance = max(6.0, min(left_height, right_height) * 0.12)
                if (
                    abs(left[0] - right[0]) <= x_tolerance
                    and abs(left[2] - right[2]) <= x_tolerance
                    and abs(left[1] - right[1]) <= y_tolerance
                    and abs(left[3] - right[3]) <= y_tolerance
                ):
                    union(left_index, right_index)

        groups: dict[int, list[int]] = {}
        for index in ordered_indices:
            groups.setdefault(find(index), []).append(index)
        return list(groups.values())

    def representative_indices(
        tables: list[dict[str, Any]], clusters: list[list[int]],
    ) -> list[int]:
        return [
            max(cluster, key=lambda index: structure_quality(tables[index]))
            for cluster in clusters
        ]

    def children_are_contained(
        parent_box: tuple[float, float, float, float],
        children: list[dict[str, Any]],
        indices: list[int],
        *,
        minimum_child_coverage: float = 0.80,
    ) -> bool:
        """Require each child region to be substantially inside its candidate.

        Aggregate parent-area coverage is intentionally not used: a broad
        source candidate may contain several small but fully evidenced tables
        separated by large whitespace. Each child must independently be
        contained, and the caller separately verifies that child regions are
        pairwise disjoint.
        """
        for index in indices:
            child_box = valid_box(children[index])
            if child_box is None:
                return False
            _area, _parent_coverage, child_coverage, _min_axis = intersection_metrics(
                parent_box, child_box,
            )
            if child_coverage < minimum_child_coverage:
                return False
        return bool(indices)

    def same_envelope(left: tuple[float, float, float, float], right: tuple[float, float, float, float]) -> bool:
        x_tolerance = max(6.0, min(left[2] - left[0], right[2] - right[0]) * 0.12)
        y_tolerance = max(6.0, min(left[3] - left[1], right[3] - right[1]) * 0.12)
        return (
            abs(left[0] - right[0]) <= x_tolerance and abs(left[2] - right[2]) <= x_tolerance
            and abs(left[1] - right[1]) <= y_tolerance and abs(left[3] - right[3]) <= y_tolerance
        )

    def rows_absorbed_from_grid(
        current: dict[str, Any],
        boxes: list[tuple[int, tuple[float, float, float, float]]],
    ) -> int | None:
        """Index of a ruled grid that supplies most rows of a text-gap table
        whose header lies outside that grid; None otherwise."""
        if str(current.get("detection_strategy") or "") in {"lines", "ocr_raster_grid", "native_ruled_form_prefix"}:
            return None
        header_box = current.get("header_source_bbox")
        row_boxes = [
            box for box in current.get("row_source_bboxes") or []
            if isinstance(box, (list, tuple)) and len(box) == 4
        ]
        if not (isinstance(header_box, (list, tuple)) and len(header_box) == 4) or not row_boxes:
            return None
        header_center = (
            (float(header_box[0]) + float(header_box[2])) / 2.0,
            (float(header_box[1]) + float(header_box[3])) / 2.0,
        )

        def inside(point: tuple[float, float], box: tuple[float, float, float, float]) -> bool:
            return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]

        header_height = max(1.0, float(header_box[3]) - float(header_box[1]))
        for index, box in boxes:
            if inside(header_center, box):
                continue
            # A header hugging the grid (an unruled header band directly on
            # top of a ruled body) is that grid's own header: leave it alone.
            if float(header_box[3]) >= box[1] - max(12.0, header_height * 1.5):
                continue
            inside_rows = sum(
                inside(((float(row[0]) + float(row[2])) / 2.0, (float(row[1]) + float(row[3])) / 2.0), box)
                for row in row_boxes
            )
            if inside_rows >= max(1, math.ceil(len(row_boxes) * 0.5)):
                return index
        return None

    # v2.42: a grid whose items were read line by line inside its printed
    # columns explains every text line of its region. Text-gap readings of the
    # same region know neither the columns nor where an item ends; two partial
    # ones used to win because they looked like two separate tables.
    itemised = [
        (table, box) for table in raster_tables
        if int(table.get("items_from_open_grid") or 0) >= 2 and (box := valid_box(table)) is not None
    ]
    if itemised:
        remaining = []
        for current in current_tables:
            current_box = valid_box(current)
            explained = current_box is not None and any(
                intersection_metrics(current_box, box)[1] >= 0.60
                and numbers_covered(current, table) >= 0.85
                for table, box in itemised
            )
            if not explained:
                remaining.append(current)
        current_tables = remaining

    # The same holds for a grid with a rule under every row: two or more
    # text-gap readings of parts of it are not separate tables when the grid
    # holds all their numbers and has more rows than they have together. (Two
    # tables read as one grid give their own rows and the second header.)
    def size(table: dict[str, Any]) -> tuple[int, int]:
        rows = [row for row in table.get("rows") or [] if isinstance(row, (list, tuple))]
        return len(rows), max([len(table.get("headers") or [])] + [len(row) for row in rows])

    for table in raster_tables:
        box = valid_box(table)
        if box is None:
            continue
        parts = [
            current for current in current_tables
            if (current_box := valid_box(current)) is not None
            and intersection_metrics(current_box, box)[1] >= 0.60 and numbers_covered(current, table) >= 0.85
        ]
        row_count, column_count = size(table)
        if (
            len(parts) >= 2 and row_count >= sum(size(part)[0] for part in parts) + len(parts)
            and column_count >= max(size(part)[1] for part in parts)
        ):
            current_tables = [current for current in current_tables if not any(current is part for part in parts)]

    # Text/geometry candidates that are mostly made of physically ruled grid
    # area, but do not follow any one grid's outline, are by-products of OCR
    # word gaps (a fragment of a ruled table, or a broad box gluing a ruled
    # info grid onto a ruled item table). The ruling lines are stronger
    # evidence than whitespace, so those candidates become review alternatives
    # instead of competing with, or swallowing, the physical grids. Candidates
    # with the same outline as a grid still compete on structure below.
    raster_boxes = [(index, box) for index, table in enumerate(raster_tables) if (box := valid_box(table)) is not None]
    explained_current: list[int] = []
    for current_index, current in enumerate(current_tables):
        current_box = valid_box(current)
        if current_box is None or not raster_boxes:
            continue
        if current.get("detection_strategy") == "ocr_raster_grid":
            continue
        if any(same_envelope(current_box, box) for _index, box in raster_boxes):
            continue
        current_area = max(1.0, (current_box[2] - current_box[0]) * (current_box[3] - current_box[1]))
        intersections = [
            (intersection_metrics(current_box, box)[0], index) for index, box in raster_boxes
        ]
        covered = min(1.0, sum(area for area, _index in intersections) / current_area)
        absorbing_host = rows_absorbed_from_grid(current, raster_boxes)
        if absorbing_host is not None:
            # A text-gap table whose header sits outside a ruled grid (an info
            # block above it) but whose rows are mostly grid rows has read the
            # grid's content under the wrong header. The grid is published.
            attach_alternative(
                raster_tables[absorbing_host], current,
                code="candidate_explained_by_ruled_grid",
                message=(
                    "A text-gap interpretation with its header outside a ruled grid "
                    "took most of its rows from inside that grid; the ruled grid is "
                    "published and the text-gap reading is kept for review."
                ),
            )
            explained_current.append(current_index)
            continue
        if covered < 0.60:
            continue
        _area, host_index = max(intersections)
        host_box = valid_box(raster_tables[host_index])
        touched = representative_indices(
            raster_tables,
            cluster_candidate_regions(raster_tables, [index for area, index in intersections if area > 0.0]),
        )
        # (a) a box straddling several ruled grids, or (b) a column strip of one
        # ruled grid that runs through most of its rows. Full-width stacked
        # regions inside one grid are a different case (handled below as
        # separate native regions) and are left alone.
        if sum(area for area, index in intersections if index in touched) / current_area < 0.60:
            continue  # duplicate readings of one grid must not inflate coverage
        straddles = len(touched) >= 2 and are_distinct_regions(raster_tables, touched)
        column_strip = host_box is not None and (
            (current_box[2] - current_box[0]) < 0.75 * (host_box[2] - host_box[0])
            and min(current_box[3], host_box[3]) - max(current_box[1], host_box[1])
            >= 0.60 * (host_box[3] - host_box[1])
        )
        if not (straddles or column_strip):
            continue
        # Leave the established partition rule in charge when it applies: a
        # broad candidate that cleanly contains two or more disjoint grids.
        matched = [
            index for index, raster in enumerate(raster_tables)
            if candidate_geometry_match(current, raster)[0]
        ]
        representatives = representative_indices(
            raster_tables, cluster_candidate_regions(raster_tables, matched),
        )
        if (
            len(representatives) >= 2
            and are_distinct_regions(raster_tables, representatives)
            and children_are_contained(current_box, raster_tables, representatives)
        ):
            continue
        attach_alternative(
            raster_tables[host_index], current,
            code="candidate_explained_by_ruled_grid",
            message=(
                "A text-gap interpretation lies mostly inside physically ruled grid "
                "regions without matching any of them; the ruled grid is published "
                "and the text-gap reading is kept for review."
            ),
        )
        explained_current.append(current_index)
    if explained_current:
        current_tables = [
            table for index, table in enumerate(current_tables) if index not in set(explained_current)
        ]

    # Cluster overlapping detector outputs into source-region interpretations
    # before checking for multiple physical regions. This prevents two OCR
    # readings of one table from hiding a separate table elsewhere on the page.
    raster_region_clusters = cluster_candidate_regions(
        raster_tables, list(range(len(raster_tables))),
    )
    raster_cluster_by_representative = {
        max(cluster, key=lambda index: structure_quality(raster_tables[index])): cluster
        for cluster in raster_region_clusters
    }

    split_groups: dict[int, list[int]] = {}
    for current_index, current in enumerate(current_tables):
        parent_box = valid_box(current)
        if parent_box is None:
            continue
        matched_indices = {
            raster_index
            for raster_index, raster in enumerate(raster_tables)
            if candidate_geometry_match(current, raster)[0]
        }
        clusters = [
            cluster for cluster in raster_region_clusters
            if any(index in matched_indices for index in cluster)
        ]
        representatives = representative_indices(raster_tables, clusters)
        if len(representatives) < 2 or not are_distinct_regions(
            raster_tables, representatives,
        ):
            continue
        if children_are_contained(parent_box, raster_tables, representatives):
            split_groups[current_index] = representatives

    retained: list[dict[str, Any]] = []
    split_current_indices: set[int] = set()
    split_raster_indices: set[int] = set()
    raster_to_current_parents: dict[int, list[int]] = {}
    for current_index, raster_indices in split_groups.items():
        split_current_indices.add(current_index)
        for raster_index in raster_indices:
            raster_to_current_parents.setdefault(raster_index, []).append(current_index)

    for raster_index, current_indices in raster_to_current_parents.items():
        raster_cluster = raster_cluster_by_representative.get(raster_index, [raster_index])
        raster = max(
            (raster_tables[index] for index in raster_cluster),
            key=lambda candidate: structure_quality(candidate),
        )
        primary_current_index = max(
            current_indices,
            key=lambda index: structure_quality(current_tables[index]),
        )
        primary_current = current_tables[primary_current_index]
        raster["region_reconciliation"] = {
            "decision": "multiple_disjoint_raster_regions",
            "physical_region_id": f"ocr-raster:{raster_index}",
            "separate_physical_region": True,
            "source_candidate_bbox": copy.deepcopy(primary_current.get("source_bbox")),
            "source_candidate_row_count": primary_current.get("row_count", len(primary_current.get("rows") or [])),
            "source_candidate_column_count": primary_current.get("column_count", len(primary_current.get("headers") or [])),
        }
        raster["review_required"] = True
        issues = raster.setdefault("review_issues", [])
        if not any(
            isinstance(issue, dict)
            and issue.get("code") == "broad_candidate_partitioned_by_raster_regions"
            for issue in issues
        ):
            issues.append({
                "code": "broad_candidate_partitioned_by_raster_regions",
                "message": (
                    "Multiple non-overlapping raster grid regions occupy a broad source "
                    "candidate. Each raster region is published once; broad interpretations "
                    "are retained as review alternatives."
                ),
            })
        for variant_index in raster_cluster:
            if raster_tables[variant_index] is not raster:
                attach_alternative(
                    raster, raster_tables[variant_index],
                    code="overlapping_raster_region_interpretation",
                    message=(
                        "Another raster-grid interpretation has a near-identical source "
                        "envelope. Its parsed cells are retained as an alternative."
                    ),
                )
        for current_index in current_indices:
            attach_alternative(
                raster, current_tables[current_index],
                code="broad_candidate_partitioned_by_raster_regions",
                message=(
                    "A broad native/geometry interpretation spans multiple separate "
                    "raster regions. The physical raster region is kept separate and "
                    "the broad interpretation is available for review."
                ),
            )
        retained.append(raster)
        split_raster_indices.update(raster_cluster)

    # Handle the inverse many-to-one case as well: a single raster contour can
    # span two independently detected native/geometry tables. Keep those source
    # regions separate and retain the broad raster interpretation as an audit
    # alternative. Otherwise one raster candidate could consume both physical
    # tables and cause a false merge.
    current_region_clusters = [
        eligible_cluster
        for cluster in cluster_candidate_regions(
            current_tables, list(range(len(current_tables))),
        )
        if (eligible_cluster := [
            index for index in cluster if index not in split_current_indices
        ])
    ]
    current_cluster_by_representative = {
        max(cluster, key=lambda index: structure_quality(current_tables[index])): cluster
        for cluster in current_region_clusters
    }

    raster_container_groups: dict[int, list[int]] = {}
    for raster_index, raster in enumerate(raster_tables):
        if raster_index in split_raster_indices:
            continue
        parent_box = valid_box(raster)
        if parent_box is None:
            continue
        matched_indices = {
            current_index
            for current_index, current in enumerate(current_tables)
            if current_index not in split_current_indices
            and candidate_geometry_match(current, raster)[0]
        }
        clusters = [
            cluster for cluster in current_region_clusters
            if any(index in matched_indices for index in cluster)
        ]
        representatives = representative_indices(current_tables, clusters)
        if len(representatives) < 2 or not are_distinct_regions(
            current_tables, representatives,
        ):
            continue
        if children_are_contained(parent_box, current_tables, representatives):
            raster_container_groups[raster_index] = representatives

    split_native_current_indices: set[int] = set()
    current_to_raster_parents: dict[int, list[int]] = {}
    for raster_index, current_indices in raster_container_groups.items():
        for current_index in current_indices:
            current_to_raster_parents.setdefault(current_index, []).append(raster_index)

    # A native physical region is published once even when multiple native
    # candidates or multiple broad raster candidates describe it.
    for current_index, raster_indices in current_to_raster_parents.items():
        current_cluster = current_cluster_by_representative.get(current_index, [current_index])
        current = max(
            (current_tables[index] for index in current_cluster),
            key=lambda candidate: structure_quality(candidate),
        )
        primary_raster_index = max(
            raster_indices,
            key=lambda index: structure_quality(raster_tables[index]),
        )
        primary_raster = raster_tables[primary_raster_index]
        current["region_reconciliation"] = {
            "decision": "multiple_native_regions_within_raster_candidate",
            "physical_region_id": f"native:{current_index}",
            "separate_physical_region": True,
            "raster_candidate_bbox": copy.deepcopy(primary_raster.get("source_bbox")),
            "raster_candidate_row_count": primary_raster.get("row_count", len(primary_raster.get("rows") or [])),
            "raster_candidate_column_count": primary_raster.get("column_count", len(primary_raster.get("headers") or [])),
        }
        for variant_index in current_cluster:
            if current_tables[variant_index] is not current:
                attach_alternative(
                    current, current_tables[variant_index],
                    code="overlapping_native_region_interpretation",
                    message=(
                        "Another native/geometry candidate has a near-identical source "
                        "envelope. Its parsed cells are retained as an alternative."
                    ),
                )
        for raster_index in raster_indices:
            attach_alternative(
                current, raster_tables[raster_index],
                code="broad_raster_candidate_covers_multiple_source_regions",
                message=(
                    "A broad raster candidate spans multiple distinct native/geometry "
                    "source regions. The native physical region remains separate; "
                    "the broad raster interpretation is retained for review."
                ),
            )
        retained.append(current)
        split_native_current_indices.update(current_cluster)

    # Build candidate pairs for all remaining tables, then assign each current
    # candidate and raster region at most once. This prevents a single broad
    # candidate from consuming multiple disjoint regions, and prevents one
    # raster candidate from replacing multiple independent current tables.
    available_current_indices = [
        index for index in range(len(current_tables))
        if index not in split_current_indices
        and index not in split_native_current_indices
    ]
    available_raster_indices = [
        index for index in range(len(raster_tables))
        if index not in split_raster_indices
        and index not in raster_container_groups
    ]
    pair_weights: list[list[float | None]] = []
    for current_index in available_current_indices:
        current = current_tables[current_index]
        row_weights: list[float | None] = []
        for raster_index in available_raster_indices:
            raster = raster_tables[raster_index]
            matches, score, _overlap, _horizontal, _vertical = candidate_geometry_match(
                current, raster,
            )
            if not matches:
                row_weights.append(None)
                continue
            quality_gap = abs(structure_quality(current) - structure_quality(raster))
            # Geometry score remains dominant; a tiny deterministic preference
            # breaks near-exact ties toward the better structural interpretation.
            row_weights.append(score + (1.0 - min(1.0, quality_gap)) * 1e-7)
        pair_weights.append(row_weights)

    assigned_current: dict[int, int] = {}
    assigned_raster: dict[int, int] = {}
    for current_position, raster_position in _maximum_weight_bipartite_assignment(pair_weights):
        current_index = available_current_indices[current_position]
        raster_index = available_raster_indices[raster_position]
        assigned_current[current_index] = raster_index
        assigned_raster[raster_index] = current_index

    selected_raster_indices: set[int] = set()
    for current_index, raster_index in assigned_current.items():
        current = current_tables[current_index]
        raster = raster_tables[raster_index]
        current_quality = structure_quality(current)
        raster_quality = structure_quality(raster)
        # v2.22: two readings of one region where one holds every row of the
        # other plus more. The quality score saturates at eight rows, so it
        # cannot see rows that one reading silently lost (for example after a
        # struck-through row split a grid); the reading that keeps all rows wins.
        superset = _row_superset_winner(current, raster)
        if superset is not None:
            raster_wins = superset == "right"
        else:
            raster_wins = raster_quality + 0.015 >= current_quality
        if raster_wins:
            attach_alternative(
                raster, current,
                code="native_geometry_candidate_alternative",
                message=(
                    "A native/geometry interpretation of this same source region was "
                    "retained as an alternative to the raster-grid reconstruction."
                ),
            )
            retained.append(raster)
            selected_raster_indices.add(raster_index)
        else:
            attach_alternative(
                current, raster,
                code="raster_candidate_alternative",
                message=(
                    "A raster-grid interpretation of this same source region was "
                    "retained as an alternative to the stronger text/geometry candidate."
                ),
            )
            retained.append(current)

    # Preserve current candidates that were not assigned. If one is nearly the
    # same region as an assigned winner, do not silently delete it: keep it as
    # an alternative only when it is strongly co-located; otherwise publish it
    # with a review flag as a potentially independent/nested source region.
    for current_index, current in enumerate(current_tables):
        if (
            current_index in split_current_indices
            or current_index in split_native_current_indices
            or current_index in assigned_current
        ):
            continue
        current_box = valid_box(current)
        related_winner: dict[str, Any] | None = None
        strongest_overlap = 0.0
        if current_box is not None:
            for winner in retained:
                winner_box = valid_box(winner)
                if winner_box is None:
                    continue
                overlap = bbox_overlap_ratio_fn(current_box, winner_box)
                if overlap > strongest_overlap:
                    strongest_overlap = overlap
                    related_winner = winner
        if related_winner is not None and strongest_overlap >= 0.72:
            attach_alternative(
                related_winner, current,
                code="additional_same_region_candidate",
                message=(
                    "An additional candidate overlaps the selected physical region. "
                    "Its interpretation is retained for review rather than published as duplicate output."
                ),
            )
        else:
            if related_winner is not None and strongest_overlap >= 0.28:
                current["review_required"] = True
                current.setdefault("review_issues", []).append({
                    "code": "overlapping_unassigned_source_candidate",
                    "message": (
                        "This candidate overlaps another selected source region but was not "
                        "assigned as the same physical table. Review the region relationship."
                    ),
                })
            retained.append(current)

    # Raster candidates not assigned to an existing candidate are still real
    # source-region evidence. Suppress only a strong same-region alternate of a
    # selected output; do not suppress a distinct grid merely because its box
    # happens to overlap a broad page candidate.
    for raster_index, raster in enumerate(raster_tables):
        if (
            raster_index in split_raster_indices
            or raster_index in raster_container_groups
            or raster_index in assigned_raster
        ):
            if raster_index in split_raster_indices or raster_index in raster_container_groups:
                continue
            # Assigned raster candidates were either selected or retained as
            # alternatives by their current partner above.
            if raster_index in selected_raster_indices:
                continue
            continue

        raster_box = valid_box(raster)
        if raster_box is None:
            continue
        related_winner: dict[str, Any] | None = None
        strongest_overlap = 0.0
        for winner in retained:
            winner_box = valid_box(winner)
            if winner_box is None:
                continue
            overlap = bbox_overlap_ratio_fn(raster_box, winner_box)
            if overlap > strongest_overlap:
                strongest_overlap = overlap
                related_winner = winner
        if related_winner is not None and strongest_overlap >= 0.72:
            attach_alternative(
                related_winner, raster,
                code="additional_raster_same_region_candidate",
                message=(
                    "An additional raster-grid interpretation overlaps the selected "
                    "physical region and is retained as an alternative."
                ),
            )
        else:
            if related_winner is not None and strongest_overlap >= 0.28:
                raster["review_required"] = True
                raster.setdefault("review_issues", []).append({
                    "code": "overlapping_unassigned_raster_region",
                    "message": (
                        "This raster grid overlaps another selected candidate but was not "
                        "matched one-to-one. It is preserved for review to avoid data loss."
                    ),
                })
            retained.append(raster)

    retained.sort(key=lambda table: (
        float((table.get("source_bbox") or [0.0, 0.0])[1]),
        float((table.get("source_bbox") or [0.0, 0.0])[0]),
    ))
    for index, table in enumerate(retained, start=1):
        table["table_index"] = index
    return retained



def _row_identity_keys(table: dict[str, Any]) -> list[str]:
    """Comparable identities of a table's data rows.

    When most rows start with a short numeric identifier (line or item
    number), that number is the identity; otherwise the row's text with all
    whitespace removed. Rows with fewer than two filled cells are ignored.
    """
    rows = [
        [re.sub(r"\s+", "", str(value or "")).casefold() for value in row]
        for row in table.get("rows") or []
        if isinstance(row, (list, tuple))
    ]
    rows = [row for row in rows if sum(bool(value) for value in row) >= 2]
    if not rows:
        return []
    identifiers = [re.fullmatch(r"(\d{1,6})\.?", row[0]) for row in rows]
    if sum(match is not None for match in identifiers) >= max(3, 0.8 * len(rows)):
        return [match.group(1) for match in identifiers if match is not None]
    return ["".join(row) for row in rows]


def _row_superset_winner(left: dict[str, Any], right: dict[str, Any]) -> str | None:
    """"left"/"right" when that reading holds nearly all rows of the other and
    at least two more; None when neither clearly contains the other."""
    left_keys, right_keys = _row_identity_keys(left), _row_identity_keys(right)
    if len(left_keys) < 3 or len(right_keys) < 3:
        return None
    for bigger, smaller, name in ((left_keys, right_keys, "left"), (right_keys, left_keys, "right")):
        if len(bigger) < len(smaller) + 2:
            continue
        bigger_set = set(bigger)
        contained = sum(key in bigger_set for key in smaller) / len(smaller)
        if contained >= 0.9:
            return name
    return None
