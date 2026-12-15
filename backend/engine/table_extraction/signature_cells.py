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
        x0 = min(box[0] for box in boxes) - 2
        y0 = min(box[1] for box in boxes) - 2
        x1 = max(box[2] for box in boxes) + 2
        y1 = max(box[3] for box in boxes) + 2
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
        self._origin = (x0, y0)
        self._scale = scale
        self.ready = True

    def measure(self, box: tuple[float, float, float, float]) -> tuple[float, int, int] | None:
        if not self.ready:
            return None
        x0, y0, x1, y1 = box
        width, height = x1 - x0, y1 - y0
        left = x0 + width * _SIDE_INSET
        right = x1 - width * _SIDE_INSET
        top = y0 + height * _BAND_TOP
        bottom = y0 + height * _BAND_BOTTOM
        ox, oy = self._origin
        s = self._scale
        c0, c1 = int(round((left - ox) * s)), int(round((right - ox) * s))
        r0, r1 = int(round((top - oy) * s)), int(round((bottom - oy) * s))
        region = self._dark[max(0, r0):max(0, r1), max(0, c0):max(0, c1)]
        if region.size == 0:
            return None
        count = int(region.sum())
        return count / region.size, count, int(region.size)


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
            measured = meter.measure(box) if box else None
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
            measured = meter.measure(box) if box else None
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
