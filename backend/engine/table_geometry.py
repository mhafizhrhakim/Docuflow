"""Pure geometry primitives shared by the PDF table extraction pipeline.

These helpers intentionally operate only on source rectangles and numeric
coordinates. Keeping them independent of the extraction pipeline makes their
semantics straightforward to test and reuse across native-PDF and OCR paths.
"""
from __future__ import annotations

from statistics import median
from typing import Any


def _bbox_overlap_ratio(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Return overlap area divided by the smaller bbox area."""
    if len(left) != 4 or len(right) != 4:
        return 0.0
    ix0, iy0 = max(left[0], right[0]), max(left[1], right[1])
    ix1, iy1 = min(left[2], right[2]), min(left[3], right[3])
    intersection = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    left_area = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
    right_area = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
    smaller_area = min(left_area, right_area)
    return intersection / smaller_area if smaller_area else 0.0


def _cluster_boundaries(values: list[float], tolerance: float = 2.5) -> list[float]:
    """Merge nearly-identical cell edges caused by PDF line-coordinate noise."""
    if not values:
        return []
    clusters: list[list[float]] = []
    for value in sorted(values):
        if clusters and abs(value - float(median(clusters[-1]))) <= tolerance:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return [float(median(cluster)) for cluster in clusters]


def _cell_area(bbox: tuple[float, ...] | list[float]) -> float:
    if len(bbox) != 4:
        return float("inf")
    return max(0.0, float(bbox[2]) - float(bbox[0])) * max(0.0, float(bbox[3]) - float(bbox[1]))


def page_height_from_bbox(bbox: tuple[float, ...]) -> float:
    if len(bbox) != 4:
        return 0.0
    return max(0.0, bbox[3] - bbox[1])


def _bbox_intersects(left: Any, right: Any) -> bool:
    """Return whether two source rectangles materially overlap."""
    if not left or not right or len(left) != 4 or len(right) != 4:
        return False
    x_overlap = min(float(left[2]), float(right[2])) - max(float(left[0]), float(right[0]))
    y_overlap = min(float(left[3]), float(right[3])) - max(float(left[1]), float(right[1]))
    if x_overlap <= 0 or y_overlap <= 0:
        return False
    left_width = max(1.0, float(left[2]) - float(left[0]))
    return x_overlap / left_width >= 0.18


def _bbox_union(boxes: list[Any]) -> list[float] | None:
    valid: list[tuple[float, float, float, float]] = []
    for box in boxes:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            values = tuple(float(value) for value in box)
        except (TypeError, ValueError):
            continue
        if values[2] > values[0] and values[3] > values[1]:
            valid.append(values)
    if not valid:
        return None
    return [
        round(min(box[0] for box in valid), 2),
        round(min(box[1] for box in valid), 2),
        round(max(box[2] for box in valid), 2),
        round(max(box[3] for box in valid), 2),
    ]


def _horizontal_source_overlap_ratio(left: Any, right: Any) -> float:
    """Return the horizontal overlap relative to the narrower source region."""
    if not (
        isinstance(left, (list, tuple)) and len(left) == 4
        and isinstance(right, (list, tuple)) and len(right) == 4
    ):
        return 0.0
    try:
        left_start, left_end = float(left[0]), float(left[2])
        right_start, right_end = float(right[0]), float(right[2])
    except (TypeError, ValueError, OverflowError):
        return 0.0
    left_width = max(0.0, left_end - left_start)
    right_width = max(0.0, right_end - right_start)
    narrower = min(left_width, right_width)
    if narrower <= 0:
        return 0.0
    overlap = max(0.0, min(left_end, right_end) - max(left_start, right_start))
    return overlap / narrower
