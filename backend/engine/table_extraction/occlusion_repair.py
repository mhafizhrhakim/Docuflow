"""Repairs for ruled scan tables damaged by a stamp or a hand note (v2.29).

Two failures seen when a stamp lies over printed rows:

* The page OCR misses a whole item line under the stamp. Only the item number
  survives, and it is attached to the row above as a wrapped line ("113\\n114").
  The item silently disappears from the table.
* Stamp text ("RECEIVED", a date, the vessel name) is read as cell text.

Repairs:

* A row-number cell holding two numbers that both fit the sequence between the
  neighbouring rows is split: the second number gets its own row, placed in the
  ruled band where that number was printed, and its cells are read again from
  the page image (stamp color removed). The new row is always marked for
  review. An item number is never dropped.
* In a ruled scan table, a word that runs over a rule between two columns is
  not printed cell text (printed text stays inside its rules). It is taken out
  of the cell and named in the review message.

Values are only ever split, re-read or reduced to what is printed inside the
cell, and every repaired row is marked for review with its reason.
"""
from __future__ import annotations

import re
import statistics
from typing import Any

# Row-aligned lists in a finished table (one entry per row).
_ROW_ALIGNED_KEYS = (
    "row_source_bboxes", "cell_source_bboxes", "rows_need_review", "row_review_reasons",
    "cell_review_flags", "row_confidence", "cell_confidence", "cell_ocr_data",
    "cell_word_evidence", "row_continuation_evidence", "row_classifications",
)
_INT = re.compile(r"\d{1,6}")


def _box(value: Any) -> list[float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            return [float(item) for item in value]
        except (TypeError, ValueError):
            return None
    return None


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _int_value(text: Any) -> int | None:
    value = _clean(text).rstrip(".")
    return int(value) if _INT.fullmatch(value) else None


def _ruled_scan_items(table: dict[str, Any]) -> bool:
    return (
        "raster_grid" in str(table.get("detection_strategy") or "")
        and str(table.get("table_role") or "line_items") == "line_items"
        and any(_clean(header) for header in (table.get("headers") or []))
    )


def _mark(table: dict[str, Any], row_index: int, columns: list[int], code: str, message: str) -> None:
    rows = table.get("rows") or []
    width = max((len(row) for row in rows if isinstance(row, list)), default=0)
    flags = table.setdefault("rows_need_review", [])
    reasons = table.setdefault("row_review_reasons", [])
    cells = table.setdefault("cell_review_flags", [])
    while len(flags) < len(rows):
        flags.append(False)
    while len(reasons) < len(rows):
        reasons.append([])
    while len(cells) < len(rows):
        cells.append([False] * width)
    while len(cells[row_index]) < width:
        cells[row_index].append(False)
    for column in columns:
        cells[row_index][column] = True
    flags[row_index] = True
    if code not in reasons[row_index]:
        reasons[row_index].append(code)
    table.setdefault("review_issues", []).append({
        "code": code, "message": message, "row_index": row_index,
        "column_index": columns[0] if columns else 0,
        "cells": [[row_index, column] for column in columns],
    })
    table["review_required"] = True
    table["validation_status"] = "needs_review"


def _shift_row_references(table: dict[str, Any], index: int) -> None:
    """Every row reference at or after ``index`` moves down by one."""
    def shift(value: Any) -> Any:
        return value + 1 if isinstance(value, int) and value >= index else value

    for issue in table.get("review_issues") or []:
        if not isinstance(issue, dict):
            continue
        issue["row_index"] = shift(issue.get("row_index"))
        if isinstance(issue.get("cells"), list):
            issue["cells"] = [
                [shift(cell[0]), cell[1]] if isinstance(cell, (list, tuple)) and len(cell) == 2 else cell
                for cell in issue["cells"]
            ]
    for key in ("continuation_segments", "context_rows"):
        for item in table.get(key) or []:
            if isinstance(item, dict):
                for field in ("row_index", "before_row", "after_row", "anchor_row_index"):
                    if field in item:
                        item[field] = shift(item[field])
    for position, item in enumerate(table.get("row_classifications") or []):
        if isinstance(item, dict):
            item["row_index"] = position
            item["row_number"] = position + 1


def insert_row(
    table: dict[str, Any], index: int, values: list[str],
    cell_boxes: list[list[float]], row_box: list[float],
) -> None:
    """Insert a row and keep every row-aligned structure aligned."""
    rows = table["rows"]
    count = len(rows)
    width = len(values)
    _shift_row_references(table, index)
    for key in _ROW_ALIGNED_KEYS:
        value = table.get(key)
        if not isinstance(value, list) or len(value) != count:
            continue
        if key == "row_source_bboxes":
            value.insert(index, [round(item, 2) for item in row_box])
        elif key == "cell_source_bboxes":
            value.insert(index, [[round(item, 2) for item in box] for box in cell_boxes])
        elif key == "rows_need_review":
            value.insert(index, True)
        elif key == "row_review_reasons":
            value.insert(index, [])
        elif key == "cell_review_flags":
            value.insert(index, [True] * width)
        elif key == "row_confidence":
            value.insert(index, 0.0)
        elif key == "cell_confidence":
            value.insert(index, [0.0] * width)
        elif key in ("cell_ocr_data", "cell_word_evidence"):
            value.insert(index, [
                {"raw_text": text, "words": [], "status": "recovered_by_crop", "final_value": text,
                 "source_bbox": [round(item, 2) for item in box]}
                for text, box in zip(values, cell_boxes)
            ])
        elif key == "row_continuation_evidence":
            value.insert(index, [])
        elif key == "row_classifications":
            template = dict(value[min(index, count - 1)]) if count else {}
            template.update({"type": "data_row", "source_bbox": [round(item, 2) for item in row_box]})
            value.insert(index, template)
    rows.insert(index, list(values))
    for position, item in enumerate(table.get("row_classifications") or []):
        if isinstance(item, dict):
            item["row_index"] = position
            item["row_number"] = position + 1
    if isinstance(table.get("row_count"), int):
        table["row_count"] = len(rows)


def _numbered(rows: list[list[Any]]) -> bool:
    firsts = [_clean(row[0]) for row in rows if isinstance(row, list) and row and _clean(row[0])]
    if len(firsts) < 4:
        return False
    numbered = sum(
        1 for text in firsts
        if _int_value(text) is not None or all(_int_value(part) is not None for part in text.split())
    )
    return numbered >= 0.8 * len(firsts)


def split_rows_with_two_item_numbers(page: Any, table: dict[str, Any], reader: Any) -> int:
    """Give an item number that was merged into the row above its own row again."""
    if not _ruled_scan_items(table):
        return 0
    rows = table.get("rows") or []
    if not _numbered(rows):
        return 0
    row_boxes = [_box(item) for item in table.get("row_source_bboxes") or []]
    cell_boxes = table.get("cell_source_bboxes") or []
    if len(row_boxes) != len(rows) or len(cell_boxes) != len(rows) or any(box is None for box in row_boxes):
        return 0
    heights = [box[3] - box[1] for box in row_boxes if box and box[3] > box[1]]
    typical = statistics.median(heights) if heights else 20.0
    width = max(len(row) for row in rows)
    numeric_columns = {
        column for column in range(1, width)
        if (values := [_clean(row[column]) for row in rows if column < len(row) and _clean(row[column])])
        and sum(1 for value in values if re.fullmatch(r"[\d.,()\-]+", value)) >= 0.8 * len(values)
    }
    split = 0
    index = 0
    while index < len(rows):
        row = rows[index]
        parts = [part for part in str(row[0] or "").split() if part.strip()] if row else []
        numbers = [_int_value(part) for part in parts]
        if len(parts) < 2 or any(number is None for number in numbers):
            index += 1
            continue
        previous = next((_int_value(rows[k][0]) for k in range(index - 1, -1, -1) if _int_value(rows[k][0]) is not None), None)
        following = next((_int_value(rows[k][0]) for k in range(index + 1, len(rows)) if _int_value(rows[k][0]) is not None), None)
        fitting = [
            number for number in numbers
            if (previous is None or number > previous) and (following is None or number < following)
        ]
        if len(fitting) != len(numbers) or sorted(numbers) != numbers or len(set(numbers)) != len(numbers):
            index += 1
            continue
        current_box = row_boxes[index]
        next_top = row_boxes[index + 1][1] if index + 1 < len(rows) else current_box[3] + typical * len(numbers)
        gap = next_top - current_box[3]
        if gap < 0.5 * typical * (len(numbers) - 1):
            index += 1  # no room for a missing row between this row and the next
            continue
        band_height = gap / (len(numbers) - 1)
        first, extra = numbers[0], numbers[1:]
        row[0] = str(first)
        template = cell_boxes[index] if isinstance(cell_boxes[index], list) else []
        for offset, number in enumerate(extra):
            top = current_box[3] + band_height * offset
            bottom = top + band_height
            boxes = [
                [float(box[0]), top, float(box[2]), bottom] if _box(box) else [current_box[0], top, current_box[2], bottom]
                for box in template
            ] or [[current_box[0], top, current_box[2], bottom]]
            values = [str(number)] + [""] * (len(row) - 1)
            for column in range(1, len(row)):
                if column < len(boxes):
                    reading = reader(page, boxes[column], column) or ""
                    if column in numeric_columns:
                        # A number column keeps only the number (stamp text
                        # read next to it is dropped).
                        found = re.search(r"\d[\d.,]*", reading)
                        reading = found.group(0) if found else ""
                    values[column] = reading
            new_index = index + 1 + offset
            insert_row(table, new_index, values, boxes[:len(row)], [current_box[0], top, current_box[2], bottom])
            row_boxes.insert(new_index, [current_box[0], top, current_box[2], bottom])
            _mark(
                table, new_index, list(range(len(row))), "row_recovered_from_merged_number",
                f"Baris no. {number} hampir tidak terbaca (kemungkinan tertutup cap) dan sempat tergabung ke "
                f"baris no. {first}. Baris dipisah kembali dan isinya dibaca ulang dari gambar; "
                "cocokkan dengan PDF sumber.",
            )
            split += 1
        index += 1 + len(extra)
    return split


def remove_words_crossing_rules(table: dict[str, Any]) -> int:
    """Take text that runs over a column rule (stamp, hand note) out of cells."""
    if not _ruled_scan_items(table):
        return 0
    rows = table.get("rows") or []
    boxes = table.get("cell_source_bboxes") or []
    ocr = table.get("cell_ocr_data") or []
    removed_rows = 0
    for r, row in enumerate(rows):
        if r >= len(boxes) or r >= len(ocr) or not isinstance(row, list):
            continue
        removed: list[str] = []
        touched: set[int] = set()
        for c in range(len(row)):
            if c >= len(boxes[r]) or c >= len(ocr[r]) or not isinstance(ocr[r][c], dict):
                continue
            box = _box(boxes[r][c])
            if box is None:
                continue
            value = str(row[c] or "")
            for word in ocr[r][c].get("words") or []:
                wbox = _box(word.get("source_bbox")) if isinstance(word, dict) else None
                text = _clean(word.get("text") if isinstance(word, dict) else "")
                if wbox is None or not text:
                    continue
                over_left = box[0] - wbox[0] if c > 0 else 0.0
                over_right = wbox[2] - box[2] if c < len(row) - 1 else 0.0
                inside = min(wbox[2], box[2]) - max(wbox[0], box[0])
                if inside < 4.0 or max(over_left, over_right) < 6.0:
                    continue
                pattern = re.compile(r"(?<!\S)" + re.escape(text) + r"(?!\S)")
                matches = list(pattern.finditer(value))
                if not matches:
                    continue
                last = matches[-1]
                value = (value[:last.start()] + value[last.end():])
                value = re.sub(r"[ \t]{2,}", " ", value).strip()
                removed.append(text)
                touched.add(c)
                touched.add(c + 1 if over_right >= over_left else c - 1)
            row[c] = value
        if removed:
            columns = sorted(column for column in touched if 0 <= column < len(row))
            _mark(
                table, r, columns, "text_crosses_column_rule",
                "Tulisan yang melewati garis kolom (kemungkinan cap, coretan, atau tulisan tangan) tidak dimasukkan "
                f"ke sel: {', '.join(repr(text) for text in removed)}. Teks yang tertutupnya mungkin tidak terbaca; "
                "cocokkan baris ini dengan PDF sumber.",
            )
            removed_rows += 1
    return removed_rows


def _unshift_row_references(table: dict[str, Any], removed: int, into: int) -> None:
    """References to ``removed`` point to ``into``; later rows move up by one."""
    def shift(value: Any) -> Any:
        if not isinstance(value, int):
            return value
        if value == removed:
            value = into
        return value - 1 if value > removed else value

    for issue in table.get("review_issues") or []:
        if not isinstance(issue, dict):
            continue
        issue["row_index"] = shift(issue.get("row_index"))
        if isinstance(issue.get("cells"), list):
            issue["cells"] = [
                [shift(cell[0]), cell[1]] if isinstance(cell, (list, tuple)) and len(cell) == 2 else cell
                for cell in issue["cells"]
            ]
    for key in ("continuation_segments", "context_rows"):
        for item in table.get(key) or []:
            if isinstance(item, dict):
                for field in ("row_index", "before_row", "after_row", "anchor_row_index"):
                    if field in item:
                        item[field] = shift(item[field])


def delete_row(table: dict[str, Any], index: int, into: int) -> None:
    """Remove a row whose content was merged into row ``into``."""
    rows = table["rows"]
    count = len(rows)
    for key in _ROW_ALIGNED_KEYS:
        value = table.get(key)
        if isinstance(value, list) and len(value) == count:
            if key == "rows_need_review" and value[index]:
                value[into] = True
            elif key == "row_review_reasons" and isinstance(value[index], list):
                value[into] = list(dict.fromkeys(list(value[into] or []) + value[index]))
            elif key == "cell_review_flags" and isinstance(value[index], list) and isinstance(value[into], list):
                value[into] = [bool(a) or bool(b) for a, b in zip(value[into], value[index])]
            del value[index]
    del rows[index]
    _unshift_row_references(table, index, into)
    for position, item in enumerate(table.get("row_classifications") or []):
        if isinstance(item, dict):
            item["row_index"] = position
            item["row_number"] = position + 1
    if isinstance(table.get("row_count"), int):
        table["row_count"] = len(rows)


def merge_complementary_fragments(table: dict[str, Any]) -> int:
    """Join the two halves of a row split by a strike-through line.

    A pen line through the middle of a ruled row is read as a row rule, so one
    item becomes two short rows: one with the item number, the other with the
    quantity, each holding half of the description. Two adjacent rows are
    joined when only one of them has an item number, their number and value
    cells never both hold a value, and together they are no taller than one
    ordinary row.
    """
    if not _ruled_scan_items(table):
        return 0
    rows = table.get("rows") or []
    if not _numbered(rows) or len(rows) < 4:
        return 0
    row_boxes = [_box(item) for item in table.get("row_source_bboxes") or []]
    if len(row_boxes) != len(rows) or any(box is None for box in row_boxes):
        return 0
    heights = sorted(box[3] - box[1] for box in row_boxes if box[3] > box[1])
    typical = statistics.median(heights) if heights else 0.0
    if typical <= 0:
        return 0
    width = max(len(row) for row in rows)
    numeric_columns = set()
    for column in range(1, width):
        values = [_clean(row[column]) for row in rows if column < len(row) and _clean(row[column])]
        if values and sum(1 for value in values if re.fullmatch(r"[\d.,()\-]+", value)) >= 0.8 * len(values):
            numeric_columns.add(column)
    merged = 0
    index = 0
    while index + 1 < len(rows):
        upper, lower = rows[index], rows[index + 1]
        upper_number, lower_number = _int_value(upper[0]), _int_value(lower[0])
        one_numbered = (upper_number is None) != (lower_number is None) and not (_clean(upper[0]) and upper_number is None) and not (_clean(lower[0]) and lower_number is None)
        combined = row_boxes[index + 1][3] - row_boxes[index][1]
        clash = any(
            _clean(upper[column]) and _clean(lower[column])
            for column in numeric_columns if column < len(upper) and column < len(lower)
        )
        short = (row_boxes[index][3] - row_boxes[index][1]) < 0.8 * typical and (row_boxes[index + 1][3] - row_boxes[index + 1][1]) < 0.8 * typical
        if not one_numbered or clash or not short or combined > 1.35 * typical:
            index += 1
            continue
        keep, drop = (index, index + 1) if upper_number is not None else (index + 1, index)
        joined = []
        for column in range(width):
            top = _clean(upper[column]) if column < len(upper) else ""
            bottom = _clean(lower[column]) if column < len(lower) else ""
            joined.append(" ".join(part for part in (top, bottom) if part))
        rows[keep][:] = joined
        box = [min(row_boxes[index][0], row_boxes[index + 1][0]), row_boxes[index][1],
               max(row_boxes[index][2], row_boxes[index + 1][2]), row_boxes[index + 1][3]]
        table["row_source_bboxes"][keep] = [round(value, 2) for value in box]
        cells = table.get("cell_source_bboxes") or []
        if len(cells) == len(rows) and isinstance(cells[keep], list) and isinstance(cells[drop], list):
            cells[keep] = [
                [round(min(a[0], b[0]), 2), round(min(a[1], b[1]), 2), round(max(a[2], b[2]), 2), round(max(a[3], b[3]), 2)]
                if _box(a) and _box(b) else a
                for a, b in zip(cells[keep], cells[drop])
            ]
        delete_row(table, drop, keep)
        row_boxes[keep] = box
        del row_boxes[drop]
        kept = min(keep, drop)
        _mark(
            table, kept, list(range(width)), "row_fragment_merged",
            "Baris ini sempat terbelah dua oleh garis coretan dan sudah digabung kembali "
            f"(nomor {joined[0]}). Cocokkan dengan PDF sumber.",
        )
        merged += 1
        index = kept + 1
    return merged


_GLUED_LABEL_COLON = re.compile(r"(?<=[A-Za-z]{2}):(?=\d)")


def space_after_label_colons(table: dict[str, Any]) -> int:
    """OCR drops the narrow space in "no: 998701". Put it back in text cells.

    Only a colon directly after a word of two or more letters and directly
    before a digit is touched ("IMPA no:998701" -> "IMPA no: 998701"); times
    ("10:30"), links and number-only cells are left as read.
    """
    changed = 0
    for row in table.get("rows") or []:
        if not isinstance(row, list):
            continue
        for column, value in enumerate(row):
            text = str(value or "")
            if ":" not in text or not re.search(r"[A-Za-z]{2}", text):
                continue
            fixed = _GLUED_LABEL_COLON.sub(": ", text)
            if fixed != text:
                row[column] = fixed
                changed += 1
    return changed
