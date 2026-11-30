"""Split columns that text grouping merged, using a boundary shared by header and data.

PDF text extraction and OCR line grouping join words whose visual gap is small.
Two adjacent columns whose contents nearly touch (a right-aligned quantity and a
left-aligned unit, for example) then become one column and one header such as
"Invoice quantity Unit". This pass looks inside each column for a word boundary
that

* appears in the header (words on both sides, none crossing it), and
* appears at the same x in (nearly) every populated data row, with both sides
  lane-aligned (left side ends together or starts together, right side starts
  together or ends together).

Only then is the column split. No column names, vendors or coordinates are
used. If the text rebuilt from word positions does not reproduce the original
cell text exactly, the table is left untouched.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any

_ALIGN_TOLERANCE = 2.5
_CROSS_TOLERANCE = 0.4


def _box(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in value)
        except (TypeError, ValueError):
            return None
        if x1 > x0 and y1 > y0:
            return x0, y0, x1, y1
    return None


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).casefold()


def _lines(words: list[tuple[float, float, float, float, str]]) -> list[list[tuple[float, float, float, float, str]]]:
    """Group words into visual lines, each sorted left to right."""
    ordered = sorted(words, key=lambda w: ((w[1] + w[3]) / 2.0, w[0]))
    lines: list[list[tuple[float, float, float, float, str]]] = []
    for word in ordered:
        cy = (word[1] + word[3]) / 2.0
        height = max(1.0, word[3] - word[1])
        if lines:
            last = lines[-1]
            last_cy = median([(w[1] + w[3]) / 2.0 for w in last])
            if abs(cy - last_cy) <= height * 0.5:
                last.append(word)
                continue
        lines.append([word])
    return [sorted(line, key=lambda w: w[0]) for line in lines]


def _text(words: list[tuple[float, float, float, float, str]]) -> str:
    return " ".join(" ".join(w[4] for w in line) for line in _lines(words)).strip()


def _sides(words, boundary: float):
    left = [w for w in words if w[2] <= boundary + _CROSS_TOLERANCE]
    right = [w for w in words if w[0] >= boundary - _CROSS_TOLERANCE]
    crossing = [w for w in words if w not in left and w not in right]
    return left, right, crossing


_MONTHS = (
    "jan|feb|mar|apr|may|mei|jun|jul|aug|agu|agt|sep|oct|okt|nov|dec|des"
)
_ATOMIC_PATTERNS = (
    # Dates written with spaces: "01 Dec 2026", "Dec 1, 2026", "1 Desember 2026".
    re.compile(rf"^\d{{1,2}}[ .-]+(?:{_MONTHS})[a-z]*\.?[ .-]+\d{{2,4}}$", re.IGNORECASE),
    re.compile(rf"^(?:{_MONTHS})[a-z]*\.?\s+\d{{1,2}},?\s+\d{{2,4}}$", re.IGNORECASE),
    # Numbers grouped with spaces: "5 501,00", "1 250 000".
    re.compile(r"^[-+(]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?\)?$"),
    # Currency or unit prefix + amount: "Rp 1.850.000", "USD 5,00", "IDR 4,800,000".
    re.compile(r"^[A-Za-z$€£¥]{1,4}\.?\s?[-(]?\d[\d.,]*\)?$"),
)


def _is_atomic_value(text: str) -> bool:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return any(pattern.match(value) for pattern in _ATOMIC_PATTERNS)


def _kind(text: str) -> str:
    value = re.sub(r"\s+", "", str(text or ""))
    if re.fullmatch(r"[-+(]?[\d.,/%]+\)?", value):
        return "number"
    if re.fullmatch(r"[A-Za-z]{1,6}\.?", value):
        return "short_word"
    return "mixed"


def _spread(values: list[float]) -> float:
    return (max(values) - min(values)) if values else math.inf


def _find_boundary(header_words, row_words: list[list[Any]]) -> tuple[float, int] | None:
    """Return (boundary_x, supporting_rows) for the best shared boundary, if any."""
    candidates: list[float] = []
    for line in _lines(header_words):
        for left, right in zip(line, line[1:]):
            if right[0] - left[2] > 0.3:
                candidates.append((left[2] + right[0]) / 2.0)
    if not candidates:
        return None
    populated = [words for words in row_words if words]
    if len(populated) < 2:
        return None
    best: tuple[float, int] | None = None
    for boundary in candidates:
        h_left, h_right, h_cross = _sides(header_words, boundary)
        if h_cross or not h_left or not h_right:
            continue
        support = 0
        left_ends: list[float] = []
        left_starts: list[float] = []
        right_starts: list[float] = []
        right_ends: list[float] = []
        violated = False
        for words in populated:
            left, right, cross = _sides(words, boundary)
            if cross:
                violated = True
                break
            if left and right:
                support += 1
                left_ends.append(max(w[2] for w in left))
                left_starts.append(min(w[0] for w in left))
                right_starts.append(min(w[0] for w in right))
                right_ends.append(max(w[2] for w in right))
        if violated:
            continue
        needed = max(2, math.ceil(len(populated) * 0.8))
        if support < needed:
            continue
        left_aligned = min(_spread(left_ends), _spread(left_starts)) <= _ALIGN_TOLERANCE
        right_aligned = min(_spread(right_starts), _spread(right_ends)) <= _ALIGN_TOLERANCE
        if not (left_aligned and right_aligned):
            continue
        # Equal-width values (dates, grouped numbers) line up by coincidence.
        # Never split a value that reads as one atomic unit, and require each
        # side to keep one consistent kind across the rows.
        pairs = []
        for words in populated:
            left, right, _ = _sides(words, boundary)
            if left and right:
                pairs.append((_text(left), _text(right)))
        if any(_is_atomic_value(f"{l} {r}") for l, r in pairs):
            continue
        left_kinds = {_kind(l) for l, _ in pairs}
        right_kinds = {_kind(r) for _, r in pairs}
        if len(left_kinds) != 1 or len(right_kinds) != 1:
            continue
        if "mixed" in left_kinds | right_kinds and support < 3:
            continue
        if best is None or support > best[1]:
            best = (boundary, support)
    return best


def split_merged_columns(page: Any, table: dict[str, Any]) -> bool:
    """Split columns in place when header and data share an internal boundary."""
    try:
        rows = table.get("rows")
        headers = table.get("headers")
        bounds = table.get("column_source_bounds")
        row_boxes = [_box(b) for b in table.get("row_source_bboxes") or []]
        header_boxes = [
            _box(b) for b in (table.get("header_source_bboxes") or [table.get("header_source_bbox")])
        ]
        header_boxes = [b for b in header_boxes if b]
        if not (
            isinstance(rows, list) and isinstance(headers, list) and isinstance(bounds, list)
            and rows and header_boxes and len(bounds) == len(headers)
            and len(row_boxes) == len(rows) and all(row_boxes)
            and all(isinstance(r, list) and len(r) == len(headers) for r in rows)
        ):
            return False
        raw_words = page.get_text("words") or []
        words = []
        for raw in raw_words:
            try:
                words.append((float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]), str(raw[4])))
            except (TypeError, ValueError, IndexError):
                continue
        if not words:
            return False

        def in_band(word, box) -> bool:
            cy = (word[1] + word[3]) / 2.0
            return box[1] - 1.0 <= cy <= box[3] + 1.0

        changed = False
        for column in range(len(headers) - 1, -1, -1):
            bound = table["column_source_bounds"][column]
            try:
                left_x, right_x = float(bound[0]), float(bound[-1])
            except (TypeError, ValueError, IndexError):
                continue

            def in_column(word) -> bool:
                cx = (word[0] + word[2]) / 2.0
                return left_x <= cx <= right_x

            header_words = [w for w in words if in_column(w) and any(in_band(w, b) for b in header_boxes)]
            row_words = [[w for w in words if in_column(w) and in_band(w, box)] for box in row_boxes]
            found = _find_boundary(header_words, row_words)
            if found is None:
                continue
            boundary, support = found

            # Rebuild texts from words and require an exact match with the
            # current cells; otherwise this column is not touched.
            h_left, h_right, _ = _sides(header_words, boundary)
            if _norm(_text(h_left) + _text(h_right)) != _norm(headers[column]):
                continue
            new_values: list[tuple[str, str]] = []
            consistent = True
            for row, cell_words in zip(table["rows"], row_words):
                left, right, _ = _sides(cell_words, boundary)
                left_text, right_text = _text(left), _text(right)
                if _norm(left_text + right_text) != _norm(row[column]):
                    consistent = False
                    break
                new_values.append((left_text, right_text))
            if not consistent:
                continue

            _apply_split(table, column, boundary, _text(h_left), _text(h_right), new_values)
            table.setdefault("column_split_evidence", []).append({
                "column_index": column,
                "boundary_x": round(boundary, 2),
                "supporting_rows": support,
                "rule": "header_and_data_share_word_boundary",
            })
            changed = True
        return changed
    except Exception:
        return False


def _apply_split(table, column, boundary, left_header, right_header, values) -> None:
    table["headers"] = table["headers"][:column] + [left_header, right_header] + table["headers"][column + 1:]
    header_rows = table.get("header_rows")
    if isinstance(header_rows, list) and header_rows:
        rebuilt = []
        for index, header_row in enumerate(header_rows):
            if not isinstance(header_row, list) or len(header_row) <= column:
                rebuilt.append(header_row)
                continue
            if len(header_rows) == 1 or index == len(header_rows) - 1:
                insert = [left_header, right_header]
            else:
                insert = [header_row[column], ""]
            rebuilt.append(header_row[:column] + insert + header_row[column + 1:])
        table["header_rows"] = rebuilt
    cells = []
    for cell in table.get("header_cells") or []:
        if not isinstance(cell, dict):
            cells.append(cell)
            continue
        start = int(cell.get("column", 0) or 0)
        span = max(1, int(cell.get("colspan", 1) or 1))
        if start > column:
            cells.append({**cell, "column": start + 1})
        elif start == column and span == 1:
            box = _box(cell.get("source_bbox"))
            left_box = [box[0], box[1], boundary, box[3]] if box else None
            right_box = [boundary, box[1], box[2], box[3]] if box else None
            cells.append({**cell, "text": left_header, "source_bbox": left_box})
            cells.append({**cell, "column": column + 1, "text": right_header, "source_bbox": right_box})
        elif start <= column < start + span:
            cells.append({**cell, "colspan": span + 1})
        else:
            cells.append(cell)
    if cells:
        table["header_cells"] = cells
    table["rows"] = [
        row[:column] + [left, right] + row[column + 1:]
        for row, (left, right) in zip(table["rows"], values)
    ]
    bound = table["column_source_bounds"][column]
    table["column_source_bounds"] = (
        table["column_source_bounds"][:column]
        + [[float(bound[0]), round(boundary, 2)], [round(boundary, 2), float(bound[-1])]]
        + table["column_source_bounds"][column + 1:]
    )
    for key in ("cell_source_bboxes", "cell_bboxes"):
        grid = table.get(key)
        if not isinstance(grid, list):
            continue
        new_grid = []
        for row in grid:
            if not isinstance(row, list) or len(row) <= column:
                new_grid.append(row)
                continue
            box = _box(row[column])
            pieces = (
                [[box[0], box[1], boundary, box[3]], [boundary, box[1], box[2], box[3]]]
                if box else [row[column], row[column]]
            )
            new_grid.append(row[:column] + pieces + row[column + 1:])
        table[key] = new_grid
    processed: set[int] = set()
    for key in ("cell_review_flags", "cell_confidence"):
        grid = table.get(key)
        if not isinstance(grid, list) or id(grid) in processed:
            continue
        processed.add(id(grid))
        for index, row in enumerate(grid):
            if isinstance(row, list) and len(row) > column:
                grid[index] = row[:column] + [row[column], row[column]] + row[column + 1:]
    for key in ("cell_word_evidence", "cell_ocr_data"):
        grid = table.get(key)
        if not isinstance(grid, list) or id(grid) in processed:
            continue
        processed.add(id(grid))
        for index, row in enumerate(grid):
            if not isinstance(row, list) or len(row) <= column:
                continue
            cell = row[column]
            if not isinstance(cell, dict):
                grid[index] = row[:column] + [cell, cell] + row[column + 1:]
                continue
            left_words, right_words = [], []
            for word in cell.get("words") or []:
                box = _box(word.get("source_bbox")) if isinstance(word, dict) else None
                center = (box[0] + box[2]) / 2.0 if box else None
                (left_words if center is not None and center < boundary else right_words).append(word)
            left_cell = {**cell, "words": left_words,
                         "raw_text": " ".join(str(w.get("text", "")) for w in left_words).strip()}
            right_cell = {**cell, "words": right_words,
                          "raw_text": " ".join(str(w.get("text", "")) for w in right_words).strip()}
            grid[index] = row[:column] + [left_cell, right_cell] + row[column + 1:]
    lanes = table.get("observed_data_lanes")
    if isinstance(lanes, list) and len(lanes) == len(table["headers"]) - 1:
        table["observed_data_lanes"] = lanes[:column + 1] + [round(boundary, 2)] + lanes[column + 1:]
    if table.get("column_count"):
        table["column_count"] = len(table["headers"])

    def shift(entries: Any) -> None:
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, list):
                shift(entry)
            elif isinstance(entry, dict):
                index = entry.get("column_index")
                if isinstance(index, int) and index > column:
                    entry["column_index"] = index + 1

    for key in ("row_continuations", "row_continuation_evidence", "context_rows"):
        shift(table.get(key))
