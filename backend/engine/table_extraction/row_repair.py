"""Row repairs for numbered OCR tables (v2.23).

Two defects seen on scanned delivery notes, both repaired without changing
the number or order of rows (so every row-indexed structure stays aligned):

* A struck-through first line of a multi-line item ("NOT RECEIVED") is split
  off by the strike line and shown as a section heading above its row; a
  handwritten note on the row becomes another heading below it. The fragment
  is moved back into the row it belongs to when that row is clearly too short
  for this table (it lost part of its height) and fragment plus row are about
  one normal row tall. A genuine heading next to a normal row is left alone.
* Text from a round stamp lands in the line-number cell ("170\\n20"). When a
  numbered column runs in sequence, only the line that fits the sequence stays.

Every repair adds a review issue naming the original text.
"""
from __future__ import annotations

import re
import statistics
from typing import Any

_ID = re.compile(r"\d{1,6}\.?")


def _box(value: Any) -> list[float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            return [float(item) for item in value]
        except (TypeError, ValueError):
            return None
    return None


def _id_value(text: Any) -> int | None:
    value = str(text or "").strip()
    return int(value.rstrip(".")) if _ID.fullmatch(value) else None


def _numbered(table: dict[str, Any]) -> bool:
    rows = [row for row in table.get("rows") or [] if isinstance(row, list) and row]
    if len(rows) < 5:
        return False
    numbered = sum(_id_value(row[0]) is not None or "\n" in str(row[0]) for row in rows)
    return numbered >= 0.8 * len(rows)


def _flag(table: dict[str, Any], row_index: int, column: int, code: str, message: str, raw: str) -> None:
    rows = table.get("rows") or []
    flags = table.setdefault("rows_need_review", [False] * len(rows))
    reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
    while len(flags) < len(rows):
        flags.append(False)
    while len(reasons) < len(rows):
        reasons.append([])
    flags[row_index] = True
    if code not in reasons[row_index]:
        reasons[row_index].append(code)
    cells = table.setdefault("cell_review_flags", [[False] * len(row) for row in rows])
    if row_index < len(cells) and isinstance(cells[row_index], list):
        while len(cells[row_index]) <= column:
            cells[row_index].append(False)
        cells[row_index][column] = True
    boxes = table.get("cell_source_bboxes") or []
    bbox = None
    if row_index < len(boxes) and isinstance(boxes[row_index], list) and column < len(boxes[row_index]):
        bbox = _box(boxes[row_index][column])
    table.setdefault("review_issues", []).append({
        "code": code,
        "message": message,
        "raw_text": raw,
        "row_index": row_index,
        "column_index": column,
        "source_bbox": [round(value, 2) for value in bbox] if bbox else None,
    })
    table["review_required"] = True
    table["validation_status"] = "needs_review"


def repair_numbered_cells(table: dict[str, Any]) -> int:
    """Keep only the in-sequence number in a line-number cell holding stray text."""
    if not _numbered(table):
        return 0
    rows = table["rows"]
    repaired = 0
    for index, row in enumerate(rows):
        cell = str(row[0] or "")
        if "\n" not in cell:
            continue
        parts = [part.strip() for part in cell.split("\n") if part.strip()]
        previous = next((_id_value(rows[k][0]) for k in range(index - 1, -1, -1) if _id_value(rows[k][0]) is not None), None)
        following = next((_id_value(rows[k][0]) for k in range(index + 1, len(rows)) if _id_value(rows[k][0]) is not None), None)
        fitting = [
            part for part in parts
            if (value := _id_value(part)) is not None
            and (previous is None or value > previous)
            and (following is None or value < following)
        ]
        if len(fitting) != 1:
            continue
        row[0] = fitting[0]
        repaired += 1
        _flag(
            table, index, 0, "line_number_stray_text_removed",
            f"Sel nomor berisi '{cell.replace(chr(10), ' / ')}'; teks di luar urutan nomor "
            "(kemungkinan cap/stempel) disisihkan. Cocokkan dengan PDF sumber.",
            cell,
        )
    return repaired


def merge_split_row_fragments(table: dict[str, Any]) -> int:
    """Put fragments of a short numbered row back into it (struck lines, notes)."""
    if not _numbered(table):
        return 0
    rows = table["rows"]
    row_boxes = [_box(item) for item in table.get("row_source_bboxes") or []]
    if len(row_boxes) != len(rows) or any(box is None for box in row_boxes):
        return 0
    heights = [box[3] - box[1] for box in row_boxes if box[3] > box[1]]
    if len(heights) < 5:
        return 0
    typical = statistics.median(heights)
    cell_boxes = table.get("cell_source_bboxes") or []
    contexts = table.get("context_rows") or []
    kept: list[dict[str, Any]] = []
    merged = 0
    for context in contexts:
        target = _fragment_target(context, rows, row_boxes, cell_boxes, typical)
        if target is None:
            kept.append(context)
            continue
        row_index, column, text, box = target
        current = str(rows[row_index][column] or "").strip()
        above = box[1] < row_boxes[row_index][1]
        rows[row_index][column] = f"{text} {current}".strip() if above else f"{current} {text}".strip()
        row_box = row_boxes[row_index]
        row_boxes[row_index] = [min(row_box[0], box[0]), min(row_box[1], box[1]), max(row_box[2], box[2]), max(row_box[3], box[3])]
        table["row_source_bboxes"][row_index] = [round(value, 2) for value in row_boxes[row_index]]
        if row_index < len(cell_boxes) and isinstance(cell_boxes[row_index], list) and column < len(cell_boxes[row_index]):
            cell_box = _box(cell_boxes[row_index][column]) or box
            cell_boxes[row_index][column] = [
                round(min(cell_box[0], box[0]), 2), round(min(cell_box[1], box[1]), 2),
                round(max(cell_box[2], box[2]), 2), round(max(cell_box[3], box[3]), 2),
            ]
        merged += 1
        _flag(
            table, row_index, column, "row_fragment_merged",
            f"Teks '{text}' sempat terpisah dari baris ini (misalnya karena baris dicoret atau "
            "ada catatan tangan) dan sudah digabung kembali. Cocokkan dengan PDF sumber.",
            text,
        )
    if merged:
        table["context_rows"] = kept
    return merged


def _fragment_target(
    context: Any,
    rows: list[list[Any]],
    row_boxes: list[list[float]],
    cell_boxes: list[Any],
    typical: float,
) -> tuple[int, int, str, list[float]] | None:
    if not isinstance(context, dict) or context.get("type") != "possible_section_heading":
        return None
    cells = context.get("cells")
    box = _box(context.get("source_bbox"))
    if not isinstance(cells, list) or box is None or len(cells) != len(rows[0]):
        return None
    filled = [index for index, value in enumerate(cells) if str(value or "").strip()]
    if len(filled) != 1 or filled[0] == 0:
        return None
    column = filled[0]
    text = re.sub(r"\s+", " ", str(cells[column])).strip()
    centre = (box[1] + box[3]) / 2.0
    if not (row_boxes[0][1] <= centre <= row_boxes[-1][3]):
        return None
    above = max((index for index, row_box in enumerate(row_boxes) if row_box[3] <= centre + 1.0), default=None)
    below = min((index for index, row_box in enumerate(row_boxes) if row_box[1] >= centre - 1.0), default=None)
    candidates = [index for index in (above, below) if index is not None]
    if not candidates:
        return None

    def id_centre(index: int) -> float:
        boxes = cell_boxes[index] if index < len(cell_boxes) and isinstance(cell_boxes[index], list) else []
        id_box = _box(boxes[0]) if boxes else None
        source = id_box or row_boxes[index]
        return (source[1] + source[3]) / 2.0

    target = min(candidates, key=lambda index: (abs(id_centre(index) - centre), -index))
    if _id_value(rows[target][0]) is None:
        return None
    row_box = row_boxes[target]
    height = row_box[3] - row_box[1]
    span = max(row_box[3], box[3]) - min(row_box[1], box[1])
    if height >= 0.9 * typical or span > 1.3 * typical:
        return None
    return target, column, text, box


def drop_context_inside_other_tables(tables: list[dict[str, Any]]) -> int:
    """Context lines read inside another table's area belong to that table."""
    boxes = [(_box(table.get("source_bbox")), table) for table in tables if isinstance(table, dict)]
    removed = 0
    for box, table in boxes:
        contexts = table.get("context_rows") or []
        if not contexts:
            continue
        kept = []
        for context in contexts:
            context_box = _box(context.get("source_bbox")) if isinstance(context, dict) else None
            inside = False
            if context_box is not None and context.get("type") == "post_table_context":
                area = max(1.0, (context_box[2] - context_box[0]) * (context_box[3] - context_box[1]))
                for other_box, other in boxes:
                    if other is table or other_box is None:
                        continue
                    overlap_w = max(0.0, min(context_box[2], other_box[2]) - max(context_box[0], other_box[0]))
                    overlap_h = max(0.0, min(context_box[3], other_box[3]) - max(context_box[1], other_box[1]))
                    if overlap_w * overlap_h / area >= 0.5:
                        inside = True
                        break
            if inside:
                removed += 1
            else:
                kept.append(context)
        if len(kept) != len(contexts):
            table["context_rows"] = kept
    return removed
