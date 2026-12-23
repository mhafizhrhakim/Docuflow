"""Build a table from the words inside an area the user selected (v2.38).

The user draws a box around a table on the PDF preview and may place column
lines. Rows come from the words' baselines, columns from the given lines or,
when none are given, from vertical gaps that no line crosses. Nothing is
guessed beyond the selected area: every value is text that lies in the box.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_right
from statistics import median
from typing import Any, Iterable

MAX_WORDS = 20000
MAX_COLUMNS = 60

_NUMBER_LIKE = re.compile(r"^[\s(+\-]*[\d.,]+[)%]?$")


# Same limit the detected tables use (validation.py): below it a cell is
# marked yellow so the value is checked against the PDF.
LOW_OCR_CONFIDENCE = 0.75


def _word_tuple(word: Any) -> tuple[str, float, float, float, float, float | None] | None:
    """(text, x0, y0, x1, y1, confidence); confidence is None for PDF text."""
    if isinstance(word, dict):
        values = [word.get("text"), word.get("x0"), word.get("y0"), word.get("x1"), word.get("y1")]
        raw_confidence = word.get("confidence")
    elif isinstance(word, (list, tuple)) and len(word) >= 5:
        values = list(word[:5])
        raw_confidence = word[5] if len(word) >= 6 else None
    else:
        return None
    confidence: float | None
    try:
        confidence = float(raw_confidence) if raw_confidence is not None else None
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None and not (math.isfinite(confidence) and 0.0 <= confidence <= 1.0):
        confidence = None
    text = str(values[0] or "").strip()
    if not text:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in values[1:5])
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
        return None
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return text, x0, y0, x1, y1, confidence


def _normalized_box(bbox: Iterable[Any]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (float(value) for value in list(bbox)[:4])
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _group_lines(words: list[tuple], height: float) -> list[list[tuple]]:
    """Group words whose vertical centres sit on the same baseline."""
    lines: list[dict[str, Any]] = []
    tolerance = max(1.5, 0.45 * height)
    for word in sorted(words, key=lambda item: ((item[2] + item[4]) / 2.0, item[1])):
        centre = (word[2] + word[4]) / 2.0
        target = None
        for line in reversed(lines[-3:]):
            if abs(centre - line["centre"]) <= tolerance:
                target = line
                break
        if target is None:
            lines.append({"centre": centre, "words": [word]})
        else:
            target["words"].append(word)
            target["centre"] = sum((item[2] + item[4]) / 2.0 for item in target["words"]) / len(target["words"])
    lines.sort(key=lambda line: line["centre"])
    return [sorted(line["words"], key=lambda item: item[1]) for line in lines]


# A figure, a currency sign, or both: "120,000", "(3.5)", "12%", "¥", "USD".
_FIGURE_LIKE = re.compile(r"^(?:[-–(]?[$€£¥₹]?\d[\d.,]*\)?%?|[$€£¥₹]|USD|IDR|EUR|JPY|SGD|Rp\.?)$", re.IGNORECASE)


def suggest_columns(lines: list[list[tuple]], x0: float, x1: float, height: float) -> list[float]:
    """Column lines at vertical gaps that no (or almost no) text line crosses."""
    if not lines:
        return []
    # Coverage is counted on a half-point grid.
    step = 0.5
    start, stop = int(math.floor(x0 / step)), int(math.ceil(x1 / step))
    width = max(1, stop - start)
    covered = [0] * width
    for line in lines:
        mark = [False] * width
        for word in line:
            wx0, wx1 = word[1], word[3]
            left = max(0, int(math.floor(wx0 / step)) - start)
            right = min(width, int(math.ceil(wx1 / step)) - start)
            for index in range(left, right):
                mark[index] = True
        for index, value in enumerate(mark):
            if value:
                covered[index] += 1
    # With many lines one wide line (a title, a wrapped description) may
    # cross a column gap; tolerate up to 15% of lines then.
    allowed = int(len(lines) * 0.15) if len(lines) >= 7 else 0
    minimum_gap = max(4.0, 0.6 * height)
    # Figures sit closer together than words of a description do ("620,000
    # 84819000", "¥ 310,000"), so a narrower gap counts when a number is next
    # to it on the lines that have text on both sides.
    narrow_gap = max(3.0, 0.25 * height)

    def numbers_beside(left_edge: float, right_edge: float) -> bool:
        reach = 2.0 * height
        lines_with_both = 0
        with_number = 0
        for line in lines:
            left = [word for word in line if left_edge - reach <= word[3] <= left_edge + 0.5]
            right = [word for word in line if right_edge - 0.5 <= word[1] <= right_edge + reach]
            if not left or not right:
                continue
            lines_with_both += 1
            nearest_left = max(left, key=lambda word: word[3])[0]
            nearest_right = min(right, key=lambda word: word[1])[0]
            if _FIGURE_LIKE.match(nearest_left) or _FIGURE_LIKE.match(nearest_right):
                with_number += 1
        return lines_with_both > 0 and with_number * 2 > lines_with_both
    first = next((index for index, value in enumerate(covered) if value > 0), None)
    last = next((index for index in range(width - 1, -1, -1) if covered[index] > 0), None)
    if first is None or last is None:
        return []
    columns: list[float] = []
    index = first
    while index <= last:
        if covered[index] <= allowed:
            gap_start = index
            while index <= last and covered[index] <= allowed:
                index += 1
            size = (index - gap_start) * step
            left_edge, right_edge = (start + gap_start) * step, (start + index) * step
            if size >= minimum_gap or (size >= narrow_gap and numbers_beside(left_edge, right_edge)):
                columns.append(round((left_edge + right_edge) / 2.0, 1))
        else:
            index += 1
    return columns[: MAX_COLUMNS - 1]


def _is_continuation(values: list[str], key_column: int | None, text_columns: set[int]) -> bool:
    if key_column is None or values[key_column].strip():
        return False
    filled = [index for index, value in enumerate(values) if value.strip()]
    return bool(filled) and all(index in text_columns for index in filled)


def _lowest_confidence(words: list[tuple]) -> float | None:
    scores = [word[5] for word in words if len(word) > 5 and word[5] is not None]
    return round(min(scores), 4) if scores else None


def _lower(first: float | None, second: float | None) -> float | None:
    if first is None:
        return second
    if second is None:
        return first
    return min(first, second)


def _confidence_review(
    rows: list[list[str]],
    scores: list[list[float | None]],
    cell_boxes: list[list[list[float] | None]],
    row_boxes: list[list[float]],
) -> dict[str, Any]:
    """Yellow marks for cells read by OCR with low confidence, as detected tables have."""
    flags: list[list[bool]] = []
    row_flags: list[bool] = []
    reasons: list[list[str]] = []
    issues: list[dict[str, Any]] = []
    for row_index, (values, row_scores) in enumerate(zip(rows, scores)):
        row_marks = []
        for column_index, (value, score) in enumerate(zip(values, row_scores)):
            low = bool(value.strip()) and score is not None and score < LOW_OCR_CONFIDENCE
            row_marks.append(low)
            if low:
                issues.append({
                    "code": "low_ocr_confidence",
                    "message": f"Confidence OCR sel ini {score:.0%}; cocokkan teks dengan PDF sumber.",
                    "row_index": row_index,
                    "column_index": column_index,
                    "confidence": score,
                    "source_bbox": cell_boxes[row_index][column_index] or row_boxes[row_index],
                })
        flags.append(row_marks)
        row_flags.append(any(row_marks))
        reasons.append(["low_ocr_confidence"] if any(row_marks) else [])
    return {
        "review_issues": issues,
        "rows_need_review": row_flags,
        "row_review_reasons": reasons,
        "cell_review_flags": flags,
        "cell_confidence": scores,
    }


def build_area_table(
    words: Iterable[Any],
    bbox: Iterable[Any],
    columns: Iterable[Any] | None = None,
    *,
    first_row_header: bool = False,
    join_wrapped_lines: bool = True,
) -> dict[str, Any]:
    """Return a table built only from the words inside ``bbox``.

    ``columns`` are x positions of column lines in page points. ``None`` asks
    for suggested lines; an empty list keeps everything in one column.
    """
    x0, y0, x1, y1 = _normalized_box(bbox)
    selected = []
    for raw in list(words)[:MAX_WORDS]:
        word = _word_tuple(raw)
        if word is None:
            continue
        centre_x, centre_y = (word[1] + word[3]) / 2.0, (word[2] + word[4]) / 2.0
        if x0 <= centre_x <= x1 and y0 <= centre_y <= y1:
            selected.append(word)
    height = median([word[4] - word[2] for word in selected]) if selected else 8.0
    lines = _group_lines(selected, height)

    if columns is None:
        boundaries = suggest_columns(lines, x0, x1, height)
        columns_source = "suggested"
    else:
        boundaries = []
        for value in columns:
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number) and x0 < number < x1:
                boundaries.append(round(number, 1))
        boundaries = sorted(set(boundaries))[: MAX_COLUMNS - 1]
        columns_source = "user"
    column_count = len(boundaries) + 1

    rows: list[list[str]] = []
    cell_boxes: list[list[list[float] | None]] = []
    row_boxes: list[list[float]] = []
    cell_scores: list[list[float | None]] = []
    for line in lines:
        cells: list[list[tuple]] = [[] for _ in range(column_count)]
        for word in line:
            centre = (word[1] + word[3]) / 2.0
            cells[bisect_right(boundaries, centre)].append(word)
        rows.append([" ".join(word[0] for word in cell) for cell in cells])
        cell_scores.append([_lowest_confidence(cell) for cell in cells])
        cell_boxes.append([
            [round(min(w[1] for w in cell), 2), round(min(w[2] for w in cell), 2),
             round(max(w[3] for w in cell), 2), round(max(w[4] for w in cell), 2)] if cell else None
            for cell in cells
        ])
        row_boxes.append([
            round(min(w[1] for w in line), 2), round(min(w[2] for w in line), 2),
            round(max(w[3] for w in line), 2), round(max(w[4] for w in line), 2),
        ])

    headers: list[str] = [""] * column_count
    header_box: list[float] | None = None
    if first_row_header and rows:
        headers = rows.pop(0)
        cell_boxes.pop(0)
        cell_scores.pop(0)
        header_box = row_boxes.pop(0)

    if join_wrapped_lines and len(rows) >= 2:
        # A line that leaves the key column empty and only continues text
        # columns is the second line of a wrapped cell (a long description).
        filled_share = [sum(1 for row in rows if row[column].strip()) / len(rows) for column in range(column_count)]
        key_column = next((column for column, share in enumerate(filled_share) if share >= 0.6), None)
        text_columns = {
            column for column in range(column_count)
            if sum(1 for row in rows if row[column].strip() and not _NUMBER_LIKE.match(row[column]))
            >= max(1, sum(1 for row in rows if row[column].strip()) * 0.5)
        }
        merged_rows, merged_cells, merged_boxes = [rows[0]], [cell_boxes[0]], [row_boxes[0]]
        merged_scores = [cell_scores[0]]
        for values, boxes, row_box, scores in zip(rows[1:], cell_boxes[1:], row_boxes[1:], cell_scores[1:]):
            if _is_continuation(values, key_column, text_columns):
                previous, previous_boxes = merged_rows[-1], merged_cells[-1]
                previous_scores = merged_scores[-1]
                for column, value in enumerate(values):
                    if not value.strip():
                        continue
                    previous_scores[column] = _lower(previous_scores[column], scores[column])
                    previous[column] = f"{previous[column]}\n{value}" if previous[column].strip() else value
                    if boxes[column] is not None:
                        old = previous_boxes[column]
                        previous_boxes[column] = boxes[column] if old is None else [
                            min(old[0], boxes[column][0]), min(old[1], boxes[column][1]),
                            max(old[2], boxes[column][2]), max(old[3], boxes[column][3]),
                        ]
                last = merged_boxes[-1]
                merged_boxes[-1] = [min(last[0], row_box[0]), min(last[1], row_box[1]),
                                    max(last[2], row_box[2]), max(last[3], row_box[3])]
            else:
                merged_rows.append(values)
                merged_cells.append(boxes)
                merged_boxes.append(row_box)
                merged_scores.append(scores)
        rows, cell_boxes, row_boxes, cell_scores = merged_rows, merged_cells, merged_boxes, merged_scores

    review = _confidence_review(rows, cell_scores, cell_boxes, row_boxes)

    has_header = any(value.strip() for value in headers)
    return {
        "headers": headers,
        "header_rows": [list(headers)] if has_header else [],
        "header_cells": [],
        "header_detected": has_header,
        "header_source_bbox": header_box,
        "rows": rows,
        "row_count": len(rows),
        "column_count": column_count,
        "cell_source_bboxes": cell_boxes,
        "row_source_bboxes": row_boxes,
        "source_bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
        "columns": boundaries,
        "columns_source": columns_source,
        "word_count": len(selected),
        "layout_type": "manual_area",
        "table_role": "data",
        "is_source_table": True,
        "is_data_table": True,
        "detection_strategy": "manual_area",
        "manual_area": True,
        **review,
    }
