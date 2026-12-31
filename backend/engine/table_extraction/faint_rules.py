"""Ruled tables whose printed lines came out faint, broken or tilted (v2.47).

The established raster detector needs strokes that survive as solid runs. A
light printer, a photocopy or a pale grey grid leaves a line as a row of dots:
a person still sees the table, the detector sees nothing and the table was
guessed from the text instead. Here a line is measured over many short pieces
of the page. A piece votes when most of it is inked; a position is a line when
most pieces across the table vote for it. Gaps, text sitting on the line and a
slight bend therefore cost a few votes, not the whole line.

This is only asked on pages where the established detector did not already read
the same table. Nothing depends on a document type or on fixed coordinates.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from statistics import median
from typing import Any

logger = logging.getLogger(__name__)

# A line must be seen in this share of the pieces it crosses.
_ROW_SUPPORT = 0.55
# A column line stands alone (paper on both sides) in this share of the rows.
_COLUMN_ALONE = 0.60
_MIN_ROWS = 5
_MAX_ROWS = 120
_MIN_COLUMNS = 3
_MAX_COLUMNS = 24
_MAX_TILT = 3.0


@dataclass(frozen=True)
class FaintGrid:
    """One ruled table: edges are pixels of the straightened page."""

    angle: float
    rows: list[float]
    columns: list[float]
    row_support: list[float]
    column_support: list[float]

    @property
    def box(self) -> tuple[int, int, int, int]:
        x0, y0 = int(self.columns[0]), int(self.rows[0])
        return x0, y0, int(self.columns[-1]) - x0 + 1, int(self.rows[-1]) - y0 + 1


def _ink(gray: Any) -> Any:
    """Anything a little darker than the paper around it, faint print included."""
    import cv2
    import numpy as np

    paper = cv2.GaussianBlur(gray, (0, 0), max(6.0, min(gray.shape[:2]) * 0.007))
    return ((paper.astype(np.int16) - gray.astype(np.int16)) > 10).astype(np.uint8)


def _tilt(ink: Any) -> float:
    """The rotation that makes the page's lines sharpest."""
    import cv2
    import numpy as np

    height, width = ink.shape
    scale = min(1.0, 1100.0 / max(height, width))
    small = cv2.resize(ink * 255, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape

    def sharpness(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
        profile = cv2.warpAffine(small, matrix, (w, h)).sum(axis=1).astype(np.float64)
        return float(((profile[1:] - profile[:-1]) ** 2).sum())

    coarse = max(np.arange(-_MAX_TILT, _MAX_TILT + 0.01, 0.25), key=sharpness)
    return float(max(np.arange(coarse - 0.25, coarse + 0.251, 0.05), key=sharpness))


def _votes(ink: Any, piece: int) -> Any:
    """Share of inked pixels per page row, for every short piece of the width."""
    import cv2
    import numpy as np

    height, width = ink.shape
    pieces = max(1, width // piece)
    thick = cv2.dilate(ink, np.ones((3, 1), np.uint8))
    return np.stack([thick[:, i * piece:(i + 1) * piece].mean(axis=1) for i in range(pieces)], axis=1)


def _positions(support: Any, floor: float, gap: int) -> list[int]:
    """The strongest position of every stretch that reaches the floor."""
    import numpy as np

    groups: list[list[int]] = []
    for position in np.flatnonzero(support >= floor):
        if groups and position - groups[-1][-1] <= gap:
            groups[-1].append(int(position))
        else:
            groups.append([int(position)])
    return [group[int(np.argmax(support[group]))] for group in groups]


def _row_lines(ink: Any) -> tuple[list[int], list[float]] | None:
    """Horizontal lines sharing one left and right end."""
    import cv2
    import numpy as np

    height, width = ink.shape
    piece = max(20, width // 55)
    votes = (_votes(ink, piece) > 0.55).astype(np.uint8)
    votes = cv2.dilate(votes, np.ones((5, 1), np.uint8))  # a line may bend a little
    lines = _positions(votes.mean(axis=1), 0.25, 8)
    if len(lines) < _MIN_ROWS:
        return None
    ends = []
    for y in lines:
        seen = np.flatnonzero(votes[y])
        ends.append((int(seen[0]), int(seen[-1])))
    left = int(round(float(np.percentile([a for a, _b in ends], 25))))
    right = int(round(float(np.percentile([b for _a, b in ends], 75))))
    if right - left + 1 < 8:
        return None
    support = votes[:, left:right + 1].mean(axis=1)
    rows = _positions(support, _ROW_SUPPORT, 8)
    # Lines of another block (a letterhead, a signature box) sit far away from
    # the table's own rows: keep the longest stretch without such a jump.
    steps = [b - a for a, b in zip(rows, rows[1:])]
    if len(rows) < _MIN_ROWS:
        return None
    limit = max(8.0 * float(median(steps)), 4.0)
    best, start = (0, 0), 0
    for index in range(1, len(rows) + 1):
        if index == len(rows) or rows[index] - rows[index - 1] > limit:
            if index - start > best[1] - best[0]:
                best = (start, index)
            start = index
    rows = rows[best[0]:best[1]]
    if not _MIN_ROWS <= len(rows) <= _MAX_ROWS:
        return None
    return rows, [float(support[y]) for y in rows]


def _upright(ink: Any, top: int, bottom: int) -> float:
    """How far (px, top to bottom) the column lines lean after straightening the rows."""
    import cv2
    import numpy as np

    part = ink[top:bottom]
    height, width = part.shape
    reach = max(3, int(round(height * 0.012)))

    def sharpness(lean: float) -> float:
        matrix = np.array([[1.0, -lean / height, lean / 2.0], [0.0, 1.0, 0.0]])
        profile = cv2.warpAffine(part * 255, matrix, (width, height)).sum(axis=0).astype(np.float64)
        return float(((profile[1:] - profile[:-1]) ** 2).sum())

    return float(max(range(-reach, reach + 1), key=sharpness))


def _column_lines(ink: Any, rows: list[int]) -> tuple[list[int], list[float]] | None:
    """Vertical lines that fill the row bands and stand alone.

    Handwriting and print repeat strokes at the same place on many rows. Such a
    stroke is as tall as the letter, not as the row, and has other strokes
    right beside it. A printed line fills the band from rule to rule and has
    paper on both sides, also where the cell is empty.
    """
    import cv2
    import numpy as np

    bands = [(a + 4, b - 3) for a, b in zip(rows, rows[1:]) if b - a > 12]
    if len(bands) < _MIN_ROWS - 1:
        return None
    wide = cv2.dilate(ink, np.ones((1, 3), np.uint8))
    fill = np.stack([wide[a:b].mean(axis=0) for a, b in bands], axis=0)
    fill = cv2.dilate(fill, np.ones((1, 3), np.uint8))
    raw = np.stack([ink[a:b].mean(axis=0) for a, b in bands], axis=0)
    lines, support = [], []
    for x in _positions((fill >= 0.35).mean(axis=0) * 0.5 + (fill >= 0.5).mean(axis=0) * 0.5, 0.40, 12):
        beside = [part for part in (raw[:, max(0, x - 14):max(0, x - 5)], raw[:, x + 6:x + 15]) if part.shape[1]]
        around = np.max([part.max(axis=1) for part in beside], axis=0) if beside else np.zeros(len(bands))
        full = float((fill[:, x] >= 0.7).mean())
        alone = float((fill[:, x] - around >= 0.3).mean())
        # Where nothing is written beside it, a line is still there; a stroke is not.
        quiet = around < 0.12
        stays = float((fill[quiet, x] >= 0.35).mean()) if quiet.sum() >= max(4, 0.25 * len(bands)) else 0.0
        if alone >= _COLUMN_ALONE or alone >= 0.45 and (full + alone >= 1.1 or stays >= 0.85):
            lines.append(int(x))
            support.append(min(1.0, (full + alone) / 2.0))
    if not _MIN_COLUMNS <= len(lines) <= _MAX_COLUMNS:
        return None
    return lines, support


def _without_loose_ends(ink: Any, rows: list[int], columns: list[int]) -> tuple[int, int]:
    """First and last row line of the part the column lines run through.

    The edge of the sheet or a line under a letterhead can be as long as the
    table is wide. The space between it and the table is higher than a row and
    no column line stands in it. (A high header band does have column lines.)
    """
    import cv2
    import numpy as np

    wide = cv2.dilate(ink, np.ones((1, 7), np.uint8))

    pitch = float(median([b - a for a, b in zip(rows, rows[1:])]))

    def loose(top: int, bottom: int) -> bool:
        if bottom - top <= 1.6 * pitch:
            return False
        band = wide[top + 4:max(top + 5, bottom - 3)][:, columns]
        return float((band.mean(axis=0) >= 0.30).mean()) < 0.4

    first, last = 0, len(rows) - 1
    while last - first >= _MIN_ROWS and loose(rows[first], rows[first + 1]):
        first += 1
    while last - first >= _MIN_ROWS and loose(rows[last - 1], rows[last]):
        last -= 1
    return first, last


def _with_open_sides(ink: Any, rows: list[int], columns: list[int], support: list[float]) -> None:
    """Add the outer edge when the rows run on past the last printed column line.

    The outer border of a form is often missing: cut off by the scanner, or
    never printed. The row lines still reach that far, so the cells are there.
    """
    import cv2
    import numpy as np

    width = ink.shape[1]
    lines = np.stack([
        cv2.dilate(ink[max(0, y - 3):y + 4], np.ones((1, 5), np.uint8)).max(axis=0) for y in rows
    ], axis=0)
    piece = max(10, width // 110)
    seen = np.array([
        (lines[:, i * piece:(i + 1) * piece].mean(axis=1) >= 0.6).mean() >= 0.6 for i in range(width // piece)
    ])
    least = max(24, int(width * 0.03))
    for side in ("left", "right"):
        edge = columns[0] if side == "left" else columns[-1]
        step = -1 if side == "left" else 1
        index, reached = edge // piece + step, edge
        while 0 <= index < len(seen) and seen[index]:
            reached = index * piece if side == "left" else min(width - 1, (index + 1) * piece)
            index += step
        if abs(reached - edge) >= least:
            columns.insert(0 if side == "left" else len(columns), int(reached))
            support.insert(0 if side == "left" else len(support), 0.0)


def find_faint_grid(gray: Any) -> tuple[FaintGrid, Any] | None:
    """The page's ruled table, or None. Also returns the straightening matrix."""
    try:
        import cv2
        import numpy as np

        if gray is None or gray.ndim != 2 or min(gray.shape) < 300:
            return None
        height, width = gray.shape
        ink = _ink(gray)
        angle = _tilt(ink)
        matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
        level = cv2.warpAffine(gray, matrix, (width, height), borderValue=255)
        ink = _ink(level)
        found = _row_lines(ink)
        if found is None:
            return None
        rows, row_support = found
        top, bottom = rows[0], rows[-1]
        lean = _upright(ink, top, bottom + 1)
        if lean:
            span = float(bottom + 1 - top)
            shear = np.array([[1.0, -lean / span, lean * (top / span + 0.5)], [0.0, 1.0, 0.0]])
            matrix = shear @ np.vstack([matrix, [0.0, 0.0, 1.0]])
            level = cv2.warpAffine(gray, matrix, (width, height), borderValue=255)
            ink = _ink(level)
        columns = _column_lines(ink, rows)
        if columns is None:
            return None
        lines, column_support = columns
        first, last = _without_loose_ends(ink, rows, lines)
        rows, row_support = rows[first:last + 1], row_support[first:last + 1]
        _with_open_sides(ink, rows, lines, column_support)
        grid = FaintGrid(angle, [float(y) for y in rows], [float(x) for x in lines], row_support, column_support)
        if lines[-1] - lines[0] < width * 0.30:
            return None
        return grid, matrix
    except Exception:
        logger.debug("Faint rule detection failed", exc_info=True)
        return None
