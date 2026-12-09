"""Recover native PDF table cells from positioned text spans.

This is a conservative geometry repair for source-backed native tables where
paragraph extraction has merged adjacent columns or collapsed multi-line
headers. It derives column bands from source header spans, assigns native text
spans by horizontal geometry, and applies the reconstruction only when every
existing data token is preserved. It does not use supplier names or fixed
column vocabularies.
"""
from __future__ import annotations

import re
from collections import Counter
from statistics import median
from typing import Any


def _valid_box(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        box = tuple(float(item) for item in value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(item == item and abs(item) != float("inf") for item in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return box  # type: ignore[return-value]


def _span_records(page: Any) -> list[dict[str, Any]]:
    try:
        payload = page.get_text("dict")
    except Exception:
        return []
    records: list[dict[str, Any]] = []
    for block in payload.get("blocks", []) if isinstance(payload, dict) else []:
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = re.sub(r"\s+", " ", str(span.get("text") or "")).strip()
                box = _valid_box(span.get("bbox"))
                if not text or box is None:
                    continue
                records.append({"text": text, "bbox": box})
    return records


def _token_multiset(value: Any) -> Counter[str]:
    return Counter(token.casefold() for token in re.findall(r"[\w]+(?:[.,][\w]+)*", str(value or ""), re.UNICODE))


def _merge_boxes(boxes: list[tuple[float, float, float, float]]) -> list[float] | None:
    if not boxes:
        return None
    return [
        round(min(box[0] for box in boxes), 2),
        round(min(box[1] for box in boxes), 2),
        round(max(box[2] for box in boxes), 2),
        round(max(box[3] for box in boxes), 2),
    ]


def reconstruct_native_table_cells_from_spans(page: Any, table: dict[str, Any]) -> bool:
    """Rebuild column cells for a native table with stronger positioned evidence.

    Returns True only when a materially richer column model is recovered and
    the reconstructed row text preserves every token in the previous result.
    """
    if not isinstance(table, dict) or int(getattr(page, "ocr_word_count", 0) or 0) > 0:
        return False
    rows = table.get("rows")
    if not isinstance(rows, list) or not rows:
        return False
    row_boxes_raw = table.get("row_source_bboxes") or []
    if len(row_boxes_raw) < len(rows):
        return False
    row_boxes = [_valid_box(item) for item in row_boxes_raw[:len(rows)]]
    if any(box is None for box in row_boxes):
        return False
    if len(rows) > 3:
        return False

    previous_columns = int(table.get("column_count") or max((len(row) for row in rows), default=0))
    header_labels = table.get("headers") or []
    if previous_columns < 2 or len(rows) != 1:
        return False

    spans = _span_records(page)
    if not spans:
        return False
    page_bbox = _valid_box(table.get("source_bbox"))
    if page_bbox is None:
        return False

    header_boxes = [
        box for box in (
            _valid_box(item) for item in (table.get("header_source_bboxes") or [])
        ) if box is not None
    ]
    if not header_boxes:
        header_boxes = [
            box for box in (
                _valid_box(item.get("source_bbox"))
                for item in (table.get("header_cells") or [])
                if isinstance(item, dict)
            ) if box is not None
        ]
    if not header_boxes:
        return False

    row_top = min(box[1] for box in row_boxes if box is not None)
    header_top = min(box[1] for box in header_boxes)
    header_bottom = min(row_top, max(box[3] for box in header_boxes))
    if header_bottom <= header_top:
        return False

    # Keep only text spans inside the source header band and horizontally
    # associated with the candidate's actual table region.
    header_spans = [
        item for item in spans
        if item["bbox"][1] >= header_top - 2.0
        and item["bbox"][3] <= header_bottom + 2.0
        and item["bbox"][2] > page_bbox[0] - 3.0
        and item["bbox"][0] < page_bbox[2] + 3.0
    ]
    if len(header_spans) < max(3, previous_columns):
        return False

    heights = [max(1.0, item["bbox"][3] - item["bbox"][1]) for item in header_spans]
    x_gap_tolerance = max(1.0, median(heights) * 0.35)
    # Cluster header spans into physical columns when their horizontal ranges
    # overlap (multi-level header) or nearly touch within a small glyph-height
    # tolerance. Adjacent columns separated by real whitespace remain distinct.
    parent = list(range(len(header_spans)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        a, b = find(left), find(right)
        if a != b:
            parent[b] = a

    for left_index, left in enumerate(header_spans):
        left_box = left["bbox"]
        for right_index in range(left_index + 1, len(header_spans)):
            right_box = header_spans[right_index]["bbox"]
            gap = max(0.0, max(left_box[0], right_box[0]) - min(left_box[2], right_box[2]))
            overlap = min(left_box[2], right_box[2]) - max(left_box[0], right_box[0])
            if overlap > 0 or gap <= x_gap_tolerance:
                # Avoid joining adjacent columns merely because their text
                # spans overlap vertically: a small horizontal gap is required
                # for non-overlapping header fragments to be one logical cell.
                union(left_index, right_index)

    groups: dict[int, list[dict[str, Any]]] = {}
    for index, item in enumerate(header_spans):
        groups.setdefault(find(index), []).append(item)
    columns = sorted(
        groups.values(),
        key=lambda group: min(item["bbox"][0] for item in group),
    )
    if len(columns) <= previous_columns or len(columns) < 3:
        return False

    column_centers = [
        (min(item["bbox"][0] for item in group) + max(item["bbox"][2] for item in group)) / 2.0
        for group in columns
    ]
    if any(right - left < 3.0 for left, right in zip(column_centers, column_centers[1:])):
        return False
    boundaries = [
        (left + right) / 2.0 for left, right in zip(column_centers, column_centers[1:])
    ]

    reconstructed_headers: list[str] = []
    reconstructed_header_boxes: list[list[float] | None] = []
    for group in columns:
        ordered = sorted(group, key=lambda item: (item["bbox"][1], item["bbox"][0]))
        text_parts: list[str] = []
        for item in ordered:
            text = item["text"]
            if not text_parts or text.casefold() not in text_parts[-1].casefold():
                text_parts.append(text)
        reconstructed_headers.append(" ".join(text_parts).strip())
        reconstructed_header_boxes.append(_merge_boxes([item["bbox"] for item in group]))

    reconstructed_rows: list[list[str]] = []
    reconstructed_cell_boxes: list[list[list[float] | None]] = []
    for row_box in row_boxes:
        assert row_box is not None
        row_spans = [
            item for item in spans
            if min(row_box[3], item["bbox"][3]) > max(row_box[1], item["bbox"][1])
            and item["bbox"][2] > row_box[0] - 2.0
            and item["bbox"][0] < row_box[2] + 2.0
        ]
        cells: list[list[dict[str, Any]]] = [[] for _ in columns]
        for item in row_spans:
            center = (item["bbox"][0] + item["bbox"][2]) / 2.0
            column_index = 0
            while column_index < len(boundaries) and center >= boundaries[column_index]:
                column_index += 1
            if 0 <= column_index < len(cells):
                cells[column_index].append(item)
        row_values: list[str] = []
        row_cell_boxes: list[list[float] | None] = []
        for cell_spans in cells:
            ordered = sorted(cell_spans, key=lambda item: (item["bbox"][1], item["bbox"][0]))
            row_values.append(" ".join(item["text"] for item in ordered).strip())
            row_cell_boxes.append(_merge_boxes([item["bbox"] for item in ordered]))
        reconstructed_rows.append(row_values)
        reconstructed_cell_boxes.append(row_cell_boxes)

    # Apply only when all original row tokens are retained. This prevents a
    # better-looking geometric split from silently dropping source text.
    old_tokens: Counter[str] = Counter()
    new_tokens: Counter[str] = Counter()
    for row in rows:
        for value in row if isinstance(row, (list, tuple)) else []:
            old_tokens.update(_token_multiset(value))
    for row in reconstructed_rows:
        for value in row:
            new_tokens.update(_token_multiset(value))
    if old_tokens - new_tokens:
        return False
    if any(sum(bool(value) for value in row) < 2 for row in reconstructed_rows):
        return False
    if any(sum(bool(value) for value in row) < 1 for row in reconstructed_rows):
        return False

    table["headers"] = reconstructed_headers
    table["header_rows"] = [reconstructed_headers]
    table["column_count"] = len(columns)
    table["header_detected"] = True
    table["header_source"] = "native_positioned_text_spans"
    table["header_source_bboxes"] = [box for box in reconstructed_header_boxes if box]
    table["header_cells"] = [
        {
            "row": 0,
            "column": index,
            "text": label,
            "rowspan": 1,
            "colspan": 1,
            "source_bbox": reconstructed_header_boxes[index],
        }
        for index, label in enumerate(reconstructed_headers)
    ]
    table["rows"] = reconstructed_rows
    table["row_count"] = len(reconstructed_rows)
    table["cell_source_bboxes"] = reconstructed_cell_boxes
    table["cell_assignment_source"] = "native_positioned_text_spans"
    table["cell_reconstruction_evidence"] = {
        "strategy": "header_interval_clusters_and_row_span_centers",
        "header_cluster_count": len(columns),
        "original_column_count": previous_columns,
        "token_conservation": "passed",
        "source_geometry_required": True,
    }
    # The old wide cell may have been reported as a structural issue. Remove
    # only the now-resolved missing-header finding; preserve unrelated review.
    issues = table.get("review_issues")
    if isinstance(issues, list):
        table["review_issues"] = [
            issue for issue in issues
            if not (isinstance(issue, dict) and issue.get("code") == "header_not_detected")
        ]
        table["review_required"] = bool(table["review_issues"])
    return True


def _word_records(page: Any) -> list[dict[str, Any]]:
    """Read positioned word boxes, retaining word-level splits inside PDF spans."""
    try:
        payload = page.get_text("words")
    except Exception:
        payload = []
    records: list[dict[str, Any]] = []
    for item in payload or []:
        if not isinstance(item, (list, tuple)) or len(item) < 5:
            continue
        text = re.sub(r"\s+", " ", str(item[4] or "")).strip()
        box = _valid_box(item[:4])
        if text and box is not None:
            records.append({"text": text, "bbox": box})
    return records or _span_records(page)


def _normalized_words(value: Any) -> list[str]:
    return [token.casefold() for token in re.findall(r"[a-z0-9]+", str(value or ""), re.IGNORECASE)]


def attach_native_cell_geometry_from_words(page: Any, table: dict[str, Any]) -> bool:
    """Attach per-cell source boxes to native tables using positioned header words.

    This is geometry-only: existing headers and row values are never changed.
    Header labels anchor columns in source order, including adjacent columns
    whose words share a single PDF text span (for example Qty. and Unit).
    """
    if not isinstance(table, dict) or int(getattr(page, "ocr_word_count", 0) or 0) > 0:
        return False
    rows = table.get("rows")
    headers = table.get("headers")
    if not isinstance(rows, list) or not rows or not isinstance(headers, (list, tuple)):
        return False
    if table.get("cell_source_bboxes") and any(
        isinstance(row, (list, tuple)) and any(_valid_box(box) for box in row)
        for row in table.get("cell_source_bboxes") or []
    ):
        return False
    if len(headers) < 2:
        return False
    row_boxes = [_valid_box(box) for box in (table.get("row_source_bboxes") or [])[:len(rows)]]
    if len(row_boxes) != len(rows) or any(box is None for box in row_boxes):
        return False

    header_boxes = [
        box for box in (_valid_box(item) for item in (table.get("header_source_bboxes") or []))
        if box is not None
    ]
    if not header_boxes:
        header_box = _valid_box(table.get("header_source_bbox"))
        if header_box is not None:
            header_boxes = [header_box]
    if not header_boxes:
        return False
    header_top = min(box[1] for box in header_boxes)
    header_bottom = max(box[3] for box in header_boxes)
    header_left = min(box[0] for box in header_boxes)
    header_right = max(box[2] for box in header_boxes)

    words = _word_records(page)
    header_words = sorted(
        [
            item for item in words
            if item["bbox"][1] >= header_top - 2.5
            and item["bbox"][3] <= header_bottom + 2.5
            and item["bbox"][2] > header_left - 4.0
            and item["bbox"][0] < header_right + 4.0
        ],
        # Tiny floating-point baseline differences (often <0.01 pt) must not
        # reorder words horizontally within one printed header line.
        key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]),
    )
    if not header_words:
        return False

    # Align the flattened header token sequence with source words. This handles
    # adjacent labels that PyMuPDF groups into one span but exposes as words.
    anchors: list[float] = []
    cursor = 0
    for label in headers:
        expected = _normalized_words(label)
        if not expected:
            return False
        matched: list[dict[str, Any]] = []
        for token in expected:
            found_index = None
            for word_index in range(cursor, len(header_words)):
                actual = _normalized_words(header_words[word_index]["text"])
                if actual and token in actual:
                    found_index = word_index
                    break
            if found_index is None:
                # Some PDF word splitters retain punctuation in a neighboring
                # token; allow a compact substring only when it is unambiguous.
                for word_index in range(cursor, len(header_words)):
                    actual_text = "".join(_normalized_words(header_words[word_index]["text"]))
                    if token and token in actual_text:
                        found_index = word_index
                        break
            if found_index is None:
                return False
            matched.append(header_words[found_index])
            cursor = found_index + 1
        centers = [
            (item["bbox"][0] + item["bbox"][2]) / 2.0
            for item in matched
        ]
        anchors.append(sum(centers) / len(centers))

    if any(right - left < 2.0 for left, right in zip(anchors, anchors[1:])):
        return False
    reconstructed: list[list[list[float] | None]] = []
    for row_index, row_box in enumerate(row_boxes):
        assert row_box is not None
        row_words = [
            item for item in words
            if min(row_box[3], item["bbox"][3]) > max(row_box[1], item["bbox"][1])
            and item["bbox"][2] > row_box[0] - 2.0
            and item["bbox"][0] < row_box[2] + 2.0
        ]
        # Assign source words by matching the already-extracted cell text and
        # using its header anchor to resolve repeated tokens. This is safer than
        # midpoint-only bands when a wide Description column extends close to
        # the Qty. lane. Cell text itself is never modified.
        row_values = rows[row_index] if isinstance(rows[row_index], (list, tuple)) else []
        used: set[int] = set()
        row_cells: list[list[float] | None] = []
        for column_index, cell_value in enumerate(row_values[:len(headers)]):
            expected_tokens = Counter(_normalized_words(cell_value))
            selected: list[dict[str, Any]] = []
            remaining = expected_tokens.copy()
            ranked_words = []
            for word_index, item in enumerate(row_words):
                if word_index in used:
                    continue
                actual_tokens = Counter(_normalized_words(item["text"]))
                overlap_count = sum((actual_tokens & remaining).values())
                if overlap_count <= 0:
                    continue
                center = (item["bbox"][0] + item["bbox"][2]) / 2.0
                ranked_words.append((abs(center - anchors[column_index]), word_index, item, actual_tokens))
            for _distance, word_index, item, actual_tokens in sorted(ranked_words, key=lambda value: value[0]):
                overlap = actual_tokens & remaining
                if not overlap:
                    continue
                used.add(word_index)
                selected.append(item)
                remaining.subtract(overlap)
                remaining += Counter()  # discard zero/negative counters
                if not remaining:
                    break
            row_cells.append(_merge_boxes([item["bbox"] for item in selected]))
        while len(row_cells) < len(headers):
            row_cells.append(None)
        reconstructed.append(row_cells)

    if not any(box for row in reconstructed for box in row):
        return False
    if any(len(row) != len(headers) for row in reconstructed):
        return False
    table["cell_source_bboxes"] = reconstructed
    table["cell_assignment_source"] = "native_header_word_anchors"
    table["cell_geometry_evidence"] = {
        "strategy": "ordered_header_word_centers",
        "header_anchor_count": len(anchors),
        "row_count": len(reconstructed),
        "column_count": len(headers),
        "source_geometry_required": True,
        "row_values_modified": False,
    }
    return True
