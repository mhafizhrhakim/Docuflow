"""Signature columns: show whether a row is signed, not what OCR made of it (v2.34).

A handwritten paraf or signature is not text. OCR turns it into letters such
as "WM", "mw" or "Ww", which look like data and mean nothing. In a column
whose header names a signature (Paraf, TTD, Tanda tangan, Signature, ...),
the cell instead shows ``✓`` when there is ink in it and stays empty when
there is none. Whatever OCR read is kept in ``signature_cell_text`` for the
tooltip, so nothing is thrown away.

Ink is measured on the rendered page inside the cell, in a band across the
cell's middle so a signature spilling over from the row above or below does
not count, and against empty cells of the same row so grey shading and scan
noise do not count either (a shaded, noisy row needs a correspondingly
larger excess) (OCR reads letters into that noise, so OCR text is
used as evidence only when the cell has no geometry to measure).

Only signature-titled columns are touched. "Diketahui oleh" / "Disetujui
oleh" columns often hold a typed name, so they are left as they are. On
digital pages a typed value is always kept; an empty cell with drawn ink
gets ``✓``.
"""
from __future__ import annotations

import re
from math import sqrt
from statistics import median
from typing import Any

SIGNATURE_MARK = "✓"

_QUALIFIERS = (
    "karyawan", "pegawai", "petugas", "pemohon", "atasan", "staf", "staff",
    "employee", "supervisor", "penerima", "pengirim", "pemeriksa", "receiver",
)
_SIGNATURE_HEADER = re.compile(
    r"^(?:paraf|ttd|t\s*\.?\s*t\s*\.?\s*d|tanda\s*-?\s*tangan|tandatangan|"
    r"signature|signed|sign|initials?)"
    r"(?:\s+(?:" + "|".join(_QUALIFIERS) + r"))?$",
    re.IGNORECASE,
)
# The ink band: the middle third of the cell, inset from the side rules.
_BAND_TOP, _BAND_BOTTOM = 0.33, 0.67
_SIDE_INSET = 0.08
_RENDER_DPI = 150
# A signed cell has at least this much more dark area than the row's empty
# cells (fraction of the band), and at least this many more dark pixels.
_MIN_INK_EXCESS = 0.02
_MIN_INK_PIXELS = 12
_DARK_LEVEL = 100
_RULE_LEVEL = 175
_RULE_COVERAGE = 0.75
_MAX_RENDER_PIXELS = 12_000_000


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _normalized_header(value: Any) -> str:
    text = _clean(value).casefold()
    text = re.sub(r"[():.,;*/_]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def signature_columns(table: dict[str, Any]) -> list[int]:
    """Columns whose header names a signature (Paraf, TTD, Signature, ...)."""
    labels: dict[int, list[str]] = {}
    for index, header in enumerate(table.get("headers") or []):
        labels.setdefault(index, []).append(header)
    for header_row in table.get("header_rows") or []:
        if isinstance(header_row, (list, tuple)):
            for index, header in enumerate(header_row):
                labels.setdefault(index, []).append(header)
    columns = []
    for index, values in sorted(labels.items()):
        texts = [_normalized_header(value) for value in values if _clean(value)]
        if texts and any(_SIGNATURE_HEADER.match(text) for text in texts):
            # A grouped header ("Paraf" over "Nama | Tanggal") would name the
            # group, not this column: every label must be signature-like.
            if all(_SIGNATURE_HEADER.match(text) for text in texts):
                columns.append(index)
    return columns


def _box(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(item) for item in value)
    except (TypeError, ValueError):
        return None
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return x0, y0, x1, y1


class _InkMeter:
    """Dark-pixel share in the middle band of cells, from one page render."""

    def __init__(self, page: Any, boxes: list[tuple[float, float, float, float]]):
        self.ready = False
        source_page = getattr(page, "_page", page)
        if not boxes or not callable(getattr(source_page, "get_pixmap", None)):
            return
        if int(getattr(source_page, "rotation", 0) or 0) % 360:
            return
        try:
            import numpy as np
            import pymupdf
        except Exception:
            return
        # Room above the first row and below the last for the rules that
        # bracket them (v2.37).
        # On a tilted scan the far end of a wide table's rules is up to
        # about 8 % of its width higher or lower (v2.37).
        pad = 2 + 0.8 * median(box[3] - box[1] for box in boxes) + 0.08 * (
            max(box[2] for box in boxes) - min(box[0] for box in boxes)
        )
        x0 = min(box[0] for box in boxes) - 2
        y0 = min(box[1] for box in boxes) - pad
        x1 = max(box[2] for box in boxes) + 2
        y1 = max(box[3] for box in boxes) + pad
        scale = _RENDER_DPI / 72.0
        area = (x1 - x0) * (y1 - y0) * scale * scale
        if area > _MAX_RENDER_PIXELS:
            scale *= (_MAX_RENDER_PIXELS / area) ** 0.5
        try:
            pixmap = source_page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale),
                clip=pymupdf.Rect(x0, y0, x1, y1),
                colorspace=pymupdf.csGRAY,
                alpha=False,
            )
            image = np.frombuffer(pixmap.samples, dtype=np.uint8)
            image = image.reshape(pixmap.height, pixmap.stride)[:, : pixmap.width]
        except Exception:
            return
        self._dark = image < _DARK_LEVEL
        # Printed rules on a scan are thin and soft (often lighter than ink
        # after blur and JPEG), so they are found on a lighter threshold.
        self._rule = image < _RULE_LEVEL
        self._origin = (x0, y0)
        self._scale = scale
        self._rule_cache: dict[tuple[int, int], list[tuple[float, float]]] = {}
        self.ready = True

    def _strip_rules(self, c0: int, c1: int) -> list[tuple[float, float]]:
        """Printed row rules across pixel columns c0..c1, top to bottom.

        Each rule is (pixel row at c0, slope in rows per column). A scan is
        rarely level, and OCR's cell boxes do not follow the tilt: at 3° a
        box at the right edge of a wide table can sit a whole row above the
        cell it names (v2.37). The rules themselves show where rows are.
        """
        key = (c0, c1)
        if key in self._rule_cache:
            return self._rule_cache[key]
        import numpy as np
        mask = self._rule
        c0, c1 = max(0, c0), min(mask.shape[1], c1)
        width = c1 - c0
        rules: list[tuple[float, float]] = []
        if width >= 12:
            region = mask[:, c0:c1]
            height = region.shape[0]
            columns = np.arange(width)
            rows = np.arange(height)
            found: list[tuple[int, float, float]] = []
            for slope in np.linspace(-0.08, 0.08, 33):  # about ±4.5°
                shifted = rows[:, None] + np.round(slope * columns)[None, :].astype(int)
                inside = (shifted >= 0) & (shifted < height)
                hits = np.zeros(shifted.shape, dtype=bool)
                hits[inside] = region[shifted[inside], np.broadcast_to(columns, shifted.shape)[inside]]
                counts = hits.sum(axis=1)
                # A rule is thin: a few pixels above or below it the strip is
                # clear. Inside grey shading neither side is, so shading is no
                # rule; its edge is where the row's rule is anyway.
                clear = counts < 0.5 * width
                above = np.concatenate([np.zeros(4, dtype=bool), clear[:-4]]) if height > 4 else clear
                below = np.concatenate([clear[4:], np.zeros(4, dtype=bool)]) if height > 4 else clear
                for row in np.nonzero((counts >= _RULE_COVERAGE * width) & (above | below))[0]:
                    found.append((int(counts[row]), float(row), float(slope)))
            for _count, row, slope in sorted(found, reverse=True):
                # One rule is found at several neighbouring rows and slopes.
                if all(abs(row - other) > 3.0 for other, _slope in rules):
                    rules.append((row, slope))
            rules.sort()
        self._rule_cache[key] = rules
        return rules

    def _pixels(self, box: tuple[float, float, float, float]) -> tuple[int, int, float, float]:
        x0, y0, x1, y1 = box
        width = x1 - x0
        ox, oy = self._origin
        s = self._scale
        return (
            int(round((x0 + width * _SIDE_INSET - ox) * s)),
            int(round((x1 - width * _SIDE_INSET - ox) * s)),
            (y0 - oy) * s,
            (y1 - oy) * s,
        )

    def _bracket(self, rules: list[tuple[float, float]], top: float, bottom: float,
                 near: float | None = None) -> tuple[float, float, float] | None:
        """The two neighbouring rules around a row: by overlap with the box, or nearest a centre."""
        height = bottom - top
        best = None
        best_score = None
        for (top_row, top_slope), (bottom_row, bottom_slope) in zip(rules, rules[1:]):
            gap = bottom_row - top_row
            if gap < 0.5 * height or gap > 1.6 * height:
                continue
            if near is None:
                score = min(bottom_row, bottom) - max(top_row, top)
                if score < 0.5 * height:
                    continue
                score = -score
            else:
                score = abs((top_row + bottom_row) / 2.0 - near)
                if score > 0.45 * gap:
                    continue
            if best_score is None or score < best_score:
                best_score, best = score, (top_row, bottom_row, (top_slope + bottom_slope) / 2.0)
        return best

    def measure(self, box: tuple[float, float, float, float],
                anchor: tuple[float, float, float, float] | None = None) -> tuple[float, int, int] | None:
        """Ink share in the middle third of the cell.

        ``anchor`` is the first cell of the same row. Where printed rules
        bracket it, the row's true position there is known, and following
        the rules' tilt gives its position at this cell (v2.37).
        """
        if not self.ready:
            return None
        import numpy as np
        c0, c1, box_top, box_bottom = self._pixels(box)
        c0, c1 = max(0, c0), min(self._dark.shape[1], c1)
        if c1 <= c0:
            return None
        band = None
        rules = self._strip_rules(c0, c1)
        anchor_rules: list[tuple[float, float]] = []
        a0 = a1 = 0
        if anchor is not None:
            a0, a1, anchor_top, anchor_bottom = self._pixels(anchor)
            a0, a1 = max(0, a0), min(self._dark.shape[1], a1)
            anchor_rules = self._strip_rules(a0, a1) if a1 > a0 else []
        # A table rule runs across the whole table at the page's tilt. A pen
        # stroke in the cell can line up for a moment at another angle, and
        # never reaches the row's first cell.
        # The tilt is read from the wider of the two strips: over a narrow
        # first column a few pixels of noise change the angle a lot.
        wide, narrow = (rules, anchor_rules) if (c1 - c0) >= (a1 - a0) else (anchor_rules, rules)
        reference = wide or narrow
        dominant = float(np.median([slope for _row, slope in reference])) if reference else 0.0
        if rules:
            rules = [rule for rule in rules if abs(rule[1] - dominant) <= 0.012]
            if anchor_rules:
                rules = [
                    (row, slope) for row, slope in rules
                    if any(abs(row + dominant * (a0 - c0) - other) <= 6.0 for other, _s in anchor_rules)
                ]
        if anchor_rules and rules:
            left = self._bracket(anchor_rules, anchor_top, anchor_bottom)
            if left is not None:
                slope = dominant
                left_centre = (left[0] + left[1]) / 2.0 + slope * ((a0 + a1) / 2.0 - a0)
                centre = left_centre + slope * (c0 - (a0 + a1) / 2.0)
                band = self._bracket(rules, box_top, box_bottom, near=centre)
                if band is None:
                    # The rules here are broken or faint: the row is where the
                    # tilt from its first cell puts it.
                    gap = left[1] - left[0]
                    band = (centre - gap / 2.0, centre + gap / 2.0, slope)
        if band is None:
            band = self._bracket(rules, box_top, box_bottom)
        if band is None:
            r0 = int(round(box_top + (box_bottom - box_top) * _BAND_TOP))
            r1 = int(round(box_top + (box_bottom - box_top) * _BAND_BOTTOM))
            region = self._dark[max(0, r0):max(0, r1), c0:c1]
            if region.size == 0:
                return None
            count = int(region.sum())
            return count / region.size, count, int(region.size)
        top_row, bottom_row, slope = band
        gap = bottom_row - top_row
        columns = np.arange(c0, c1)
        start = np.round(top_row + gap * _BAND_TOP + slope * (columns - c0)).astype(int)
        stop = np.round(top_row + gap * _BAND_BOTTOM + slope * (columns - c0)).astype(int)
        count = size = 0
        for column, a, b in zip(columns, start, stop):
            a, b = max(0, int(a)), min(self._dark.shape[0], int(b))
            if b > a:
                count += int(self._dark[a:b, column].sum())
                size += b - a
        if size == 0:
            return None
        return count / size, count, size


def _issue_cells(issue: dict[str, Any]) -> list[tuple[int, int]]:
    cells = []
    try:
        row = int(issue.get("row_index"))
        column = int(issue.get("column_index"))
        cells.append((row, column))
    except (TypeError, ValueError):
        pass
    for cell in issue.get("cells") or []:
        if isinstance(cell, (list, tuple)) and len(cell) >= 2:
            try:
                cells.append((int(cell[0]), int(cell[1])))
            except (TypeError, ValueError):
                continue
    return cells


def _drop_signature_review(table: dict[str, Any], cells: set[tuple[int, int]]) -> None:
    """OCR-quality marks on a signature cell describe the scribble: drop them."""
    if not cells:
        return
    removed_codes: dict[int, set[str]] = {}
    issues = table.get("review_issues")
    if isinstance(issues, list):
        kept = []
        for issue in issues:
            referenced = _issue_cells(issue) if isinstance(issue, dict) else []
            hit = [cell for cell in referenced if cell in cells]
            if not hit:
                kept.append(issue)
                continue
            for row, _column in hit:
                removed_codes.setdefault(row, set()).add(str(issue.get("code")))
            remaining = [cell for cell in referenced if cell not in cells]
            if not remaining:
                continue
            issue = {**issue, "cells": [list(cell) for cell in remaining]}
            if (_row_of(issue), _column_of(issue)) in cells:
                issue.pop("row_index", None)
                issue.pop("column_index", None)
            kept.append(issue)
        table["review_issues"] = kept

    for key in ("cell_review_flags", "cell_confidence"):
        grid = table.get(key)
        if not isinstance(grid, list):
            continue
        empty = False if key == "cell_review_flags" else None
        for row, column in cells:
            if row < len(grid) and isinstance(grid[row], list) and column < len(grid[row]):
                grid[row][column] = empty
    # No correction suggestions for a scribble: its word evidence is emptied
    # (the letters OCR read stay in ``signature_cell_text``). The entry stays a
    # mapping, as the suggestion API expects one per cell.
    evidence = table.get("cell_word_evidence")
    if isinstance(evidence, list):
        for row, column in cells:
            if row < len(evidence) and isinstance(evidence[row], list) and column < len(evidence[row]):
                current = evidence[row][column]
                base = dict(current) if isinstance(current, dict) else {}
                evidence[row][column] = {**base, "raw_text": "", "words": [], "signature_mark": True}

    # A row stays marked for every reason that still stands.
    flags = table.get("cell_review_flags")
    row_flags = table.get("rows_need_review")
    row_reasons = table.get("row_review_reasons")
    remaining_issues = [issue for issue in table.get("review_issues") or [] if isinstance(issue, dict)]
    for row, codes in removed_codes.items():
        still = {
            str(issue.get("code")) for issue in remaining_issues
            if _row_of(issue) == row or any(cell_row == row for cell_row, _ in _issue_cells(issue))
        }
        had_reasons = False
        if isinstance(row_reasons, list) and row < len(row_reasons) and isinstance(row_reasons[row], list):
            had_reasons = bool(row_reasons[row])
            row_reasons[row] = [code for code in row_reasons[row] if code not in codes or code in still]
        if not (isinstance(row_flags, list) and row < len(row_flags) and had_reasons):
            continue
        cell_left = isinstance(flags, list) and row < len(flags) and isinstance(flags[row], list) and any(flags[row])
        reasons_left = bool(row_reasons[row]) if isinstance(row_reasons, list) and row < len(row_reasons) else False
        row_flags[row] = bool(cell_left or reasons_left or still)


def _column_of(issue: dict[str, Any]) -> int | None:
    try:
        return int(issue.get("column_index"))
    except (TypeError, ValueError):
        return None


def _row_of(issue: dict[str, Any]) -> int | None:
    try:
        return int(issue.get("row_index"))
    except (TypeError, ValueError):
        return None


def mark_signature_cells(page: Any, table: dict[str, Any], *, ocr_page: bool) -> None:
    """Replace signature scribble text with ✓ / empty in signature columns."""
    columns = signature_columns(table)
    rows = table.get("rows")
    if not columns or not isinstance(rows, list) or not rows:
        return
    cell_boxes = table.get("cell_source_bboxes") or []

    def cell_box(row: int, column: int) -> tuple[float, float, float, float] | None:
        if row < len(cell_boxes) and isinstance(cell_boxes[row], (list, tuple)) and column < len(cell_boxes[row]):
            return _box(cell_boxes[row][column])
        return None

    boxes = [
        box
        for row_boxes in cell_boxes if isinstance(row_boxes, (list, tuple))
        for value in row_boxes
        if (box := _box(value)) is not None
    ]
    if not ocr_page and not boxes:
        # Digital tables without cell geometry: typed values stay as they are.
        return
    meter = _InkMeter(page, boxes)

    original_text: dict[str, str] = dict(table.get("signature_cell_text") or {})
    touched: set[tuple[int, int]] = set()
    marks = 0
    for row_index, row in enumerate(rows):
        if not isinstance(row, list):
            continue
        reference = []
        for column in range(len(row)):
            if column in columns or _clean(row[column]):
                continue
            box = cell_box(row_index, column)
            measured = meter.measure(box, cell_box(row_index, 0)) if box else None
            if measured is not None:
                reference.append(measured[0])
        baseline = median(reference) if reference else 0.0
        # How much empty cells of this row differ from each other: shaded or
        # noisy rows need a larger excess before a cell counts as signed.
        # Median absolute deviation, so one inked neighbour (a "Diketahui"
        # scribble with no text) does not inflate it.
        spread = 1.4826 * median(abs(value - baseline) for value in reference) if len(reference) >= 3 else 0.0
        for column in columns:
            if column >= len(row):
                continue
            text = _clean(row[column])
            box = cell_box(row_index, column)
            measured = meter.measure(box, cell_box(row_index, 0)) if box else None
            inked = False
            if measured is not None:
                share, count, size = measured
                noise = max(sqrt(baseline * (1 - baseline) / max(1, size)), spread)
                excess_pixels = count - baseline * size
                inked = (
                    share - baseline >= _MIN_INK_EXCESS + 3 * noise
                    and excess_pixels >= _MIN_INK_PIXELS
                )
            if ocr_page:
                # Measured ink decides. Without cell geometry, OCR having read
                # something there is the only evidence of a mark.
                signed = inked if measured is not None else bool(text)
                value = SIGNATURE_MARK if signed else ""
                if text and text != SIGNATURE_MARK:
                    original_text[f"{row_index}:{column}"] = text
                touched.add((row_index, column))
            else:
                if text:
                    continue
                value = SIGNATURE_MARK if inked else ""
            if value == SIGNATURE_MARK:
                marks += 1
            row[column] = value
    if ocr_page:
        _drop_signature_review(table, touched)
    table["signature_columns"] = columns
    if original_text:
        table["signature_cell_text"] = original_text
    table["signature_marks"] = marks
