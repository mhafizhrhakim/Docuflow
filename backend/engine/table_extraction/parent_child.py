"""Parent/child context inference for extracted tables.

This module contains the source-geometry and content-driven routines used to
infer parent item labels, child identifier lanes, and pre-row section context.
The algorithms are intentionally preserved from the legacy table extractor;
``table_extractor`` re-exports these names for compatibility.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any

from ..table_geometry import _bbox_intersects
from .text_utils import _clean_cell, _is_item_identifier
from .geometry_extraction import _merge_adjacent_section_context_rows


def _table_column_count_for_context(table: dict[str, Any]) -> int:
    """Return the observed column count without assuming a document schema."""
    rows = table.get("rows") or []
    cell_boxes = table.get("cell_source_bboxes") or []
    return max(
        int(table.get("column_count") or 0),
        len(table.get("headers") or []),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        max((len(row) for row in cell_boxes if isinstance(row, (list, tuple))), default=0),
        0,
    )


def _table_column_geometry(table: dict[str, Any]) -> list[tuple[float, float] | None]:
    """Estimate each source column's horizontal extent from observed cell boxes."""
    column_count = _table_column_count_for_context(table)
    cell_boxes = table.get("cell_source_bboxes") or []
    result: list[tuple[float, float] | None] = []
    for column in range(column_count):
        starts: list[float] = []
        ends: list[float] = []
        for row_boxes in cell_boxes:
            if not isinstance(row_boxes, (list, tuple)) or column >= len(row_boxes):
                continue
            box = row_boxes[column]
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            try:
                x0, x1 = float(box[0]), float(box[2])
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(x0) and math.isfinite(x1) and x1 > x0:
                starts.append(x0)
                ends.append(x1)
        if starts:
            result.append((float(median(starts)), float(median(ends))))
        else:
            result.append(None)

    # Header geometry can supply column starts when data-cell OCR boxes are
    # unavailable, for example on a ruled header-only continuation page.
    for header in table.get("header_cells") or []:
        if not isinstance(header, dict):
            continue
        box = header.get("source_bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            x0, x1 = float(box[0]), float(box[2])
            start = max(0, int(header.get("column") or 0))
            span = max(1, int(header.get("colspan") or 1))
        except (TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(x0) and math.isfinite(x1) and x1 > x0):
            continue
        per_column_width = (x1 - x0) / span
        for offset in range(span):
            index = start + offset
            if 0 <= index < len(result) and result[index] is None:
                left = x0 + per_column_width * offset
                result[index] = (left, left + per_column_width)
    return result


def _is_compact_item_identifier(value: Any) -> bool:
    """Recognise compact source tokens without assuming an ID naming scheme."""
    text = _clean_cell(value).strip()
    if not text or len(text) > 24 or re.search(r"\s", text):
        return False
    if not re.fullmatch(r"[\w][\w./#()\-]{0,23}", text, flags=re.UNICODE):
        return False
    return any(character.isalnum() for character in text)


def _identifier_matches_own_column_header(
    value: Any, table: dict[str, Any], identifier_column: int,
) -> bool:
    """Reject a header label mistaken for a parent identifier in the same lane.

    OCR can place a column heading and a nearby description on one visual line.
    Since alphabetic item IDs are valid, the generic compact-ID predicate alone
    cannot distinguish a heading such as ``ITEM`` from a real parent key. Compare
    the candidate only with labels assigned to its inferred identifier column.
    """
    token = re.sub(r"[^\w]+", "", _clean_cell(value).casefold(), flags=re.UNICODE)
    if not token:
        return False

    labels: list[str] = []
    headers = table.get("headers")
    if isinstance(headers, (list, tuple)) and 0 <= identifier_column < len(headers):
        labels.append(_clean_cell(headers[identifier_column]))

    for header_row in table.get("header_rows") or []:
        if isinstance(header_row, (list, tuple)) and 0 <= identifier_column < len(header_row):
            labels.append(_clean_cell(header_row[identifier_column]))

    for cell in table.get("header_cells") or []:
        if not isinstance(cell, dict):
            continue
        try:
            column = int(cell.get("column", -1))
            colspan = max(1, int(cell.get("colspan") or 1))
        except (TypeError, ValueError, OverflowError):
            continue
        if column <= identifier_column < column + colspan:
            labels.append(_clean_cell(cell.get("text", "")))

    for label in labels:
        normalized_label = re.sub(r"[^\w]+", "", label.casefold(), flags=re.UNICODE)
        if token == normalized_label:
            return True
        # Header labels may contain several words (for example, "Item No.")
        # while OCR exposes only one run ("Item"). Compare token boundaries,
        # not arbitrary substrings, to avoid suppressing unrelated identifiers.
        if token in re.findall(r"[\w]+", label.casefold(), flags=re.UNICODE):
            return True
    return False


def _infer_item_identifier_column_index(table: dict[str, Any]) -> int | None:
    """Infer a compact item-key lane from repeated row values and geometry.

    The score uses observed token consistency, uniqueness, position, and width.
    It does not assume that IDs are letters, numbers, or a particular format.
    """
    rows = table.get("rows") or []
    column_count = _table_column_count_for_context(table)
    if len(rows) < 2 or column_count < 2:
        return None

    geometry = _table_column_geometry(table)
    table_box = table.get("source_bbox")
    table_x0 = table_x1 = None
    if isinstance(table_box, (list, tuple)) and len(table_box) == 4:
        try:
            table_x0, table_x1 = float(table_box[0]), float(table_box[2])
        except (TypeError, ValueError, OverflowError):
            table_x0 = table_x1 = None
    table_width = (table_x1 - table_x0) if table_x0 is not None and table_x1 is not None and table_x1 > table_x0 else None

    candidates: list[tuple[float, int]] = []
    for column in range(column_count):
        values = [
            _clean_cell(row[column]).strip()
            for row in rows
            if isinstance(row, (list, tuple)) and column < len(row) and _clean_cell(row[column]).strip()
        ]
        if len(values) < 2:
            continue
        compact_values = [value for value in values if _is_compact_item_identifier(value)]
        compact_ratio = len(compact_values) / len(values)
        unique_ratio = len({value.casefold() for value in compact_values}) / max(1, len(compact_values))
        if compact_ratio < 0.70 or len({value.casefold() for value in compact_values}) < 2:
            continue

        numeric_ratio = sum(
            bool(re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d+)?|\d+(?:[./-]\d+)+)", value))
            for value in compact_values
        ) / max(1, len(compact_values))

        leftness = 0.5
        narrowness = 0.0
        if column < len(geometry) and geometry[column] and table_width:
            col_x0, col_x1 = geometry[column]
            center_ratio = ((col_x0 + col_x1) / 2.0 - table_x0) / table_width
            leftness = max(0.0, min(1.0, 1.0 - center_ratio))
            narrowness = max(0.0, min(1.0, 1.0 - (col_x1 - col_x0) / table_width))
        elif table_width and column < 2:
            # When cell geometry is missing, the earlier observed columns are
            # a weak structural prior, not a fixed schema assumption.
            leftness = 1.0 - (column / max(1, column_count - 1))

        score = compact_ratio * 5.0 + unique_ratio * 2.0 + leftness * 4.0 + narrowness * 1.5 - numeric_ratio * 1.0
        candidates.append((score, column))

    if not candidates:
        return None
    score, column = max(candidates)
    return column if score >= 8.0 else None


def _infer_text_column_index(table: dict[str, Any]) -> int | None:
    """Infer the most description-like column from the observed cell content.

    This is intentionally independent of header wording and column position.
    It favours columns containing multi-word alphabetic text and uses source
    width only as a tie-breaker; numeric, identifier, and short unit lanes are
    not treated as the description lane.
    """
    rows = table.get("rows") or []
    column_count = _table_column_count_for_context(table)
    if not rows or column_count < 2:
        return None
    geometry = _table_column_geometry(table)
    table_box = table.get("source_bbox")
    table_width = 0.0
    if isinstance(table_box, (list, tuple)) and len(table_box) == 4:
        try:
            table_width = max(1.0, float(table_box[2]) - float(table_box[0]))
        except (TypeError, ValueError, OverflowError):
            table_width = 0.0

    scores: list[tuple[float, int]] = []
    for column in range(column_count):
        values: list[str] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or column >= len(row):
                continue
            value = _clean_cell(row[column]).strip()
            if value:
                values.append(value)
        if not values:
            scores.append((-1.0, column))
            continue

        letter_values = [value for value in values if re.search(r"[A-Za-zÀ-ž]", value)]
        if not letter_values:
            scores.append((-1.0, column))
            continue
        total_chars = sum(max(1, len(value)) for value in letter_values)
        alpha_chars = sum(len(re.findall(r"[A-Za-zÀ-ž]", value)) for value in letter_values)
        alpha_ratio = alpha_chars / max(1, total_chars)
        average_alpha_length = alpha_chars / max(1, len(letter_values))
        multiword_ratio = sum(len(value.split()) >= 2 for value in letter_values) / len(letter_values)
        long_text_ratio = sum(len(value) >= 18 for value in letter_values) / len(letter_values)
        numeric_only_ratio = sum(
            bool(re.fullmatch(r"\s*[-+]?[$€£₹]?\s*\d[\d,./%()\s-]*\s*", value))
            for value in values
        ) / len(values)
        identifier_ratio = sum(
            bool(re.fullmatch(r"\s*[A-Za-z0-9][A-Za-z0-9./_-]{0,24}\s*", value))
            and not bool(re.search(r"\s", value.strip()))
            for value in values
        ) / len(values)

        width_score = 0.0
        if column < len(geometry) and geometry[column] and table_width > 0:
            width_score = min(1.0, max(0.0, (geometry[column][1] - geometry[column][0]) / table_width))

        score = (
            average_alpha_length * 0.55
            + alpha_ratio * 8.0
            + multiword_ratio * 8.0
            + long_text_ratio * 5.0
            + width_score * 5.0
            - numeric_only_ratio * 15.0
            - identifier_ratio * 5.0
        )
        scores.append((score, column))

    best_score, best_column = max(scores, default=(-1.0, -1))
    return best_column if best_score >= 8.0 else None


def _infer_context_column_index(
    table: dict[str, Any],
    source_bbox: Any = None,
) -> int | None:
    """Map source context to a column using observed geometry, not a fixed index."""
    column_count = _table_column_count_for_context(table)
    if column_count <= 0:
        return None

    if isinstance(source_bbox, (list, tuple)) and len(source_bbox) == 4:
        try:
            context_x0, context_x1 = float(source_bbox[0]), float(source_bbox[2])
        except (TypeError, ValueError, OverflowError):
            context_x0 = context_x1 = math.nan
        if math.isfinite(context_x0) and math.isfinite(context_x1) and context_x1 > context_x0:
            geometry = _table_column_geometry(table)
            best: tuple[float, int] | None = None
            context_width = context_x1 - context_x0
            for column, extent in enumerate(geometry):
                if not extent:
                    continue
                column_x0, column_x1 = extent
                column_width = max(1.0, column_x1 - column_x0)
                overlap = max(0.0, min(context_x1, column_x1) - max(context_x0, column_x0))
                overlap_ratio = overlap / max(1.0, min(context_width, column_width))
                tolerance = max(7.0, min(context_width, column_width) * 0.30)
                start_alignment = max(0.0, 1.0 - abs(context_x0 - column_x0) / tolerance)
                score = start_alignment * 0.70 + overlap_ratio * 0.30
                candidate = (score, column)
                if best is None or candidate > best:
                    best = candidate
            if best is not None and best[0] >= 0.20:
                return best[1]

    return _infer_text_column_index(table)


def _column_x_anchor(table: dict[str, Any], column_index: int | None) -> float | None:
    """Return the observed left edge of a column, with a geometry-only fallback."""
    if column_index is None:
        return None
    geometry = _table_column_geometry(table)
    if 0 <= column_index < len(geometry) and geometry[column_index]:
        return geometry[column_index][0]
    table_box = table.get("source_bbox")
    column_count = _table_column_count_for_context(table)
    if isinstance(table_box, (list, tuple)) and len(table_box) == 4 and column_count > 0:
        try:
            x0, x1 = float(table_box[0]), float(table_box[2])
            if x1 > x0:
                return x0 + (x1 - x0) * column_index / column_count
        except (TypeError, ValueError, OverflowError):
            return None
    return None




def _parent_context_lookback_limit(page_height: float) -> float:
    """Bound a preceding parent block using the page's own geometry."""
    return max(190.0, min(float(page_height) * 0.25, 360.0))


def _table_header_bottom_for_parent_search(table: dict[str, Any]) -> float | None:
    """Return the lowest observed header edge before parent-context search.

    Parent item labels may appear after the table header, but document fields
    above it (for example, vessel/date/reference pairs) must never be promoted
    to parent identifiers merely because they share the identifier lane.
    """
    boxes: list[list[float]] = []
    single = table.get("header_source_bbox")
    if isinstance(single, (list, tuple)) and len(single) == 4:
        try:
            boxes.append([float(value) for value in single])
        except (TypeError, ValueError, OverflowError):
            pass
    for box in table.get("header_source_bboxes") or []:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            boxes.append([float(value) for value in box])
        except (TypeError, ValueError, OverflowError):
            continue
    valid_bottoms = [box[3] for box in boxes if math.isfinite(box[3])]
    return max(valid_bottoms) if valid_bottoms else None


def _table_header_horizontal_coverage(table: dict[str, Any]) -> float | None:
    """Measure how much of the table width is represented by detected headers.

    A single recovered header cell (for example, only a rightmost ``HS code``
    label) must not automatically act as a full-width boundary for parent
    context in a headerless OCR reconstruction.  When geometry is unavailable,
    return ``None`` and preserve the conservative legacy boundary behavior.
    """
    table_box = table.get("source_bbox")
    if not isinstance(table_box, (list, tuple)) or len(table_box) != 4:
        return None
    try:
        table_left = float(table_box[0])
        table_right = float(table_box[2])
    except (TypeError, ValueError, OverflowError):
        return None
    table_width = table_right - table_left
    if not math.isfinite(table_width) or table_width <= 0:
        return None

    header_boxes: list[tuple[float, float]] = []
    for cell in table.get("header_cells") or []:
        if not isinstance(cell, dict):
            continue
        # Empty placeholder cells describe layout, not detected header text.
        # Counting them would turn a one-label partial header into a false
        # full-width barrier for parent context.
        if not _clean_cell(cell.get("text", "")).strip():
            continue
        box = cell.get("source_bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            left, right = float(box[0]), float(box[2])
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(left) and math.isfinite(right) and right > left:
            header_boxes.append((max(table_left, left), min(table_right, right)))

    # Some structure recognizers expose header labels by column but provide
    # no per-cell header bbox.  Use the observed data-column geometry for only
    # the columns that actually have a non-empty header label.
    populated_header_columns: set[int] = set()
    for header_row in [table.get("headers") or [], *(table.get("header_rows") or [])]:
        if not isinstance(header_row, (list, tuple)):
            continue
        populated_header_columns.update(
            index for index, value in enumerate(header_row)
            if _clean_cell(value).strip()
        )
    if populated_header_columns:
        column_geometry = _table_column_geometry(table)
        for index in sorted(populated_header_columns):
            if index >= len(column_geometry) or column_geometry[index] is None:
                continue
            left, right = column_geometry[index]
            header_boxes.append((max(table_left, left), min(table_right, right)))

    # Prefer populated individual header cells/columns, because a combined
    # header bbox can hide sparse recovery (one detected label represented as
    # though it spanned the whole row). Fall back to source bboxes only when
    # no populated header text could be mapped to geometry.
    if not header_boxes:
        for raw_box in [table.get("header_source_bbox"), *(table.get("header_source_bboxes") or [])]:
            if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
                continue
            try:
                left, right = float(raw_box[0]), float(raw_box[2])
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(left) and math.isfinite(right) and right > left:
                header_boxes.append((max(table_left, left), min(table_right, right)))

    intervals = sorted((left, right) for left, right in header_boxes if right > left)
    if not intervals:
        return None
    covered = 0.0
    current_left, current_right = intervals[0]
    for left, right in intervals[1:]:
        if left <= current_right:
            current_right = max(current_right, right)
        else:
            covered += current_right - current_left
            current_left, current_right = left, right
    covered += current_right - current_left
    return max(0.0, min(1.0, covered / table_width))


def _collect_parent_description_details(
    table: dict[str, Any],
    visual_lines: list[dict[str, Any]],
    description_run: dict[str, Any],
    first_child_y: float,
    page_width: float,
) -> tuple[list[str], list[list[float]]]:
    """Collect aligned continuation lines belonging to a parent description.

    Parent headings in OCR invoices may be followed by specifications (model,
    dimensions, pressure, tag numbers) before their lettered child rows. Those
    lines are part of the same description block, not independent item rows.
    The destination lane and right edge are inferred from the extracted table's
    cell geometry; no fixed description-column number or field vocabulary is
    assumed.
    """
    try:
        title_bottom = float(description_run.get("y1", description_run.get("y", 0.0)))
        source_left = float(description_run.get("x0", 0.0))
    except (TypeError, ValueError, OverflowError):
        return [], []

    description_column = _infer_text_column_index(table)
    geometry = _table_column_geometry(table)
    column_left = source_left
    column_right: float | None = None
    if description_column is not None and 0 <= description_column < len(geometry):
        current = geometry[description_column]
        if current is not None:
            column_left = float(current[0])
        if description_column + 1 < len(geometry):
            next_column = geometry[description_column + 1]
            if next_column is not None and float(next_column[0]) > column_left:
                column_right = float(next_column[0]) - 2.0

    table_box = table.get("source_bbox")
    if column_right is None and isinstance(table_box, (list, tuple)) and len(table_box) == 4:
        try:
            candidate_right = float(table_box[2])
            if candidate_right > column_left:
                column_right = candidate_right
        except (TypeError, ValueError, OverflowError):
            pass
    tolerance = max(12.0, min(30.0, float(page_width) * 0.025))
    details: list[str] = []
    boxes: list[list[float]] = []
    seen: set[str] = set()

    for line in sorted(visual_lines, key=lambda item: float(item.get("y", 0.0))):
        line_y = float(line.get("y", 0.0))
        if not (title_bottom + 1.5 < line_y < float(first_child_y) - 2.0):
            continue
        runs = sorted(
            [run for run in line.get("runs", []) if isinstance(run, dict)],
            key=lambda run: float(run.get("x0", 0.0)),
        )
        if not runs:
            continue
        aligned_starts = [
            index for index, run in enumerate(runs)
            if abs(float(run.get("x0", 0.0)) - column_left) <= tolerance
        ]
        if not aligned_starts:
            continue
        start_index = aligned_starts[0]
        selected: list[dict[str, Any]] = []
        for run in runs[start_index:]:
            text = _clean_cell(run.get("text", "")).strip()
            if not text:
                continue
            x0 = float(run.get("x0", 0.0))
            x1 = float(run.get("x1", x0))
            if x0 < column_left - tolerance:
                continue
            if column_right is not None and x0 >= column_right:
                break
            # The run is retained by its left edge; OCR boxes can extend a
            # little beyond the neighbouring lane without changing ownership.
            selected.append(run)
        line_text = _clean_cell(" ".join(_clean_cell(run.get("text", "")) for run in selected)).strip()
        if not line_text or not re.search(r"[A-Za-zÀ-ž0-9]", line_text):
            continue
        normalized = re.sub(r"\W+", "", line_text.casefold())
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        details.append(line_text)
        boxes.append([
            round(min(float(run["x0"]) for run in selected), 2),
            round(min(float(run["y0"]) for run in selected), 2),
            round(max(float(run["x1"]) for run in selected), 2),
            round(max(float(run["y1"]) for run in selected), 2),
        ])
    return details, boxes


_ITEM_NUMBER = re.compile(r"[-+]?[\d.,]*\d[\d.,]*%?")


def _item_row_bands(table: dict[str, Any]) -> list[tuple[float, float]]:
    """Vertical extent of every table row that is a priced/quantified item.

    v2.31.2: a parent heading is a label above its child items. A line that
    already belongs to an item row of this table (it has its own quantity,
    price or amount) is that item, never a heading over the others.
    """
    rows = table.get("rows") or []
    boxes = table.get("row_source_bboxes") or []
    bands: list[tuple[float, float]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or index >= len(boxes):
            continue
        numbers = sum(
            1 for value in list(row)[1:]
            if _ITEM_NUMBER.fullmatch(_clean_cell(value).strip() or "-") and re.search(r"\d", str(value))
        )
        if numbers < 2:
            continue
        box = boxes[index]
        try:
            y0, y1 = float(box[1]), float(box[3])
        except (TypeError, ValueError, IndexError, OverflowError):
            continue
        if y1 > y0:
            bands.append((y0, y1))
    return bands


def _inside_item_row(bands: list[tuple[float, float]], run: dict[str, Any]) -> bool:
    try:
        center = (float(run.get("y0", 0.0)) + float(run.get("y1", run.get("y0", 0.0)))) / 2.0
    except (TypeError, ValueError, OverflowError):
        return False
    return any(top - 1.0 <= center <= bottom + 1.0 for top, bottom in bands)


def _line_reads_as_item(line: dict[str, Any], after_x: float) -> bool:
    """Two or more number values right of the label: an item line, not a heading."""
    count = 0
    for run in line.get("runs", []):
        try:
            if float(run.get("x0", 0.0)) <= after_x:
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        for token in _clean_cell(run.get("text", "")).split():
            if _ITEM_NUMBER.fullmatch(token) and re.search(r"\d", token):
                count += 1
    return count >= 2


def _attach_pre_row_context(page: Any, table: dict[str, Any], visual_lines: list[dict[str, Any]]) -> None:
    """Keep source text between a table header and its first item as context."""
    header_box = table.get("header_source_bbox")
    row_boxes = table.get("row_source_bboxes") or []
    first_row = next((box for box in row_boxes if isinstance(box, (list, tuple)) and len(box) == 4), None)
    table_box = table.get("source_bbox")
    if not (isinstance(header_box, (list, tuple)) and len(header_box) == 4 and first_row and table_box and len(table_box) == 4):
        return
    y0, y1 = float(header_box[3]), float(first_row[1])
    found_earlier = [
        context for context in table.get("context_rows") or []
        if isinstance(context, dict) and context.get("above_first_item")
        and isinstance(context.get("source_bbox"), (list, tuple)) and len(context["source_bbox"]) == 4
    ]
    if found_earlier:
        _note_item_spacing(table, found_earlier, row_boxes, bool(getattr(page, "ocr_word_count", 0)))
    # v2.42: context found between or below the items says nothing about the
    # text above the first one.
    if any(
        not (isinstance(context, dict) and isinstance(context.get("source_bbox"), (list, tuple))
             and len(context["source_bbox"]) == 4 and float(context["source_bbox"][1]) >= y1)
        for context in table.get("context_rows") or []
    ):
        return
    if not 0 < y1 - y0:
        return
    if y1 - y0 > 90:
        # A long description goes on from the previous page line after line. A
        # larger distance without that is another part of the page.
        ys = [float(line.get("y", 0.0)) for line in visual_lines if y0 < float(line.get("y", 0.0)) < y1]
        steps = [below - above for above, below in zip(ys, ys[1:])]
        if len(ys) < 4 or max(steps) > max(3.0, float(median(steps))) * 2.3 or ys[0] - y0 > 30 or y1 - ys[-1] > 30:
            return
    header_boxes = [
        [float(value) for value in box]
        for box in (table.get("header_source_bboxes") or [])
        if isinstance(box, (list, tuple)) and len(box) == 4
    ]

    def inside_header(run: dict[str, Any]) -> bool:
        # A second header line (units, "No.") merged into the column labels.
        x0, y0_, x1, y1_ = (float(run.get(key, 0.0)) for key in ("x0", "y0", "x1", "y1"))
        covered = sum(
            max(0.0, min(x1, box[2]) - max(x0, box[0]))
            for box in header_boxes
            if min(y1_, box[3]) - max(y0_, box[1]) > 0.5 * max(1.0, y1_ - y0_)
        )
        return covered >= 0.6 * max(1.0, x1 - x0)

    # A centred label can stand right of where the text of its column starts,
    # so the rows show how far the table reaches to the left (v2.42).
    table_left = min(float(box[0]) for box in [table_box, *row_boxes] if isinstance(box, (list, tuple)) and len(box) == 4)
    contexts = []
    for line in visual_lines:
        if not y0 < float(line.get("y", 0)) < y1:
            continue
        runs = [run for run in line.get("runs", []) if float(run.get("x1", 0)) >= table_left and float(run.get("x0", 0)) <= float(table_box[2])]
        if header_boxes and runs and all(inside_header(run) for run in runs):
            continue
        text = " ".join(str(run.get("text", "")).strip() for run in runs).strip()
        if text and re.search(r"[A-Za-zÀ-ž]", text) and not _is_item_identifier(text):
            box = [min(float(run["x0"]) for run in runs), min(float(run["y0"]) for run in runs), max(float(run["x1"]) for run in runs), max(float(run["y1"]) for run in runs)]
            contexts.append({
                "type": "section_context",
                "text": text,
                "source_bbox": [round(value, 2) for value in box],
                "column_index": _infer_context_column_index(table, box),
                "above_first_item": True,
            })
    if contexts:
        _note_item_spacing(table, contexts, row_boxes, bool(getattr(page, "ocr_word_count", 0)))
        table["context_rows"] = _merge_adjacent_section_context_rows(contexts) + list(table.get("context_rows") or [])


def _note_item_spacing(
    table: dict[str, Any], contexts: list[dict[str, Any]], row_boxes: list[Any], on_scan: bool,
) -> None:
    """How the text above the first item is spaced, compared with the items (v2.42).

    The last line of a description from the previous page stands as far from
    the first item as the end of any item from the next one. The document pass
    uses this together with the number of items that take several lines.
    """
    boxes = [box for box in row_boxes if isinstance(box, (list, tuple)) and len(box) == 4]
    if not str(table.get("detection_strategy") or "").startswith("geometry") or len(boxes) != len(row_boxes):
        return
    line_height = float(median(float(context["source_bbox"][3]) - float(context["source_bbox"][1]) for context in contexts))
    gaps = [float(below[1]) - float(above[3]) for above, below in zip(boxes, boxes[1:])]
    distance = float(boxes[0][1]) - float(contexts[-1]["source_bbox"][3])
    # The first item on a page of its own shows no usual distance.
    usual = float(median(gaps)) if gaps else line_height * 0.25
    headings = [
        min(float(box[1]) - float(context["source_bbox"][3]) for box in below)
        for context in table.get("context_rows") or []
        if isinstance(context, dict) and context.get("section_between_items") and context.get("source_bbox")
        and (below := [box for box in boxes if float(box[1]) >= float(context["source_bbox"][3]) - 3.0])
    ]
    if headings and abs(distance - float(median(headings))) < abs(distance - usual):
        return
    # Word boxes of a scan vary by a point or two in height.
    if distance <= usual + max(2.5 if on_scan else 1.5, line_height * 0.15):
        for context in contexts:
            context["keeps_item_spacing"] = True


def _attach_repeated_numeric_parent_context(
    page: Any, table: dict[str, Any], visual_lines: list[dict[str, Any]],
) -> None:
    """Attach a source-visible section key/label above headerless OCR rows.

    Repeated-numeric-lane recovery has no item-ID column: the first output
    column is a description. Therefore parent identity must be recovered from
    a preceding baseline where a compact key and a label share one visual row,
    with the label aligned to the child description lane.
    """
    rows = table.get("rows") or []
    row_boxes = table.get("row_source_bboxes") or []
    if not rows or not isinstance(rows[0], (list, tuple)) or not rows[0]:
        return
    valid_boxes = [
        box for box in row_boxes
        if isinstance(box, (list, tuple)) and len(box) == 4
    ]
    if not valid_boxes:
        return
    try:
        page_width = float(page.rect.width)
        page_number = int(getattr(page, "number", 0)) + 1
    except Exception:
        return

    first_row_box = min(valid_boxes, key=lambda box: float(box[1]))
    first_child_y = float(first_row_box[1])
    first_child_bottom = float(first_row_box[3])
    header_bottom = _table_header_bottom_for_parent_search(table)
    header_coverage = _table_header_horizontal_coverage(table)
    # A broad header band remains a hard boundary.  A sparse header is not
    # sufficient on its own to block a parent block above the visible header;
    # that exception is gated below by aligned continuation-detail evidence.
    sparse_header = header_coverage is not None and header_coverage < 0.25
    first_description = _clean_cell(rows[0][0]).strip()
    description_run = None
    for line in visual_lines:
        for run in line.get("runs", []):
            run_text = _clean_cell(run.get("text", "")).strip()
            if not run_text:
                continue
            if run_text.casefold() == first_description.casefold() or (
                first_description.casefold() in run_text.casefold()
                and len(run_text) <= max(120, len(first_description) + 24)
            ):
                run_y0 = float(run.get("y0", 0.0))
                run_y1 = float(run.get("y1", run_y0))
                run_y = (run_y0 + run_y1) / 2.0
                # Row bboxes represent full cell/row height, while OCR visual
                # lines use text baselines.  Compare the matching first-cell
                # run against the row interval rather than its top edge; a
                # tall row otherwise makes a correctly aligned description
                # appear 15–25 px away and prevents parent recovery.
                if run_y1 >= first_child_y - 3.0 and run_y0 <= first_child_bottom + 3.0:
                    description_run = run
                    break
        if description_run is not None:
            break
    if description_run is None:
        return

    description_x = float(description_run.get("x0", 0.0))
    candidates: list[
        tuple[
            float, dict[str, Any], dict[str, Any], dict[str, Any],
            list[str], list[list[float]],
        ]
    ] = []
    for line in visual_lines:
        line_y = float(line.get("y", 0.0))
        distance = first_child_y - line_y
        candidate_precedes_header = header_bottom is not None and line_y <= header_bottom + 1.0
        if candidate_precedes_header and not sparse_header:
            continue
        if not (2.0 < distance <= _parent_context_lookback_limit(float(page.rect.height))):
            continue
        runs = sorted(line.get("runs", []), key=lambda run: float(run.get("x0", 0.0)))
        for label_index, label_run in enumerate(runs):
            label = _clean_cell(label_run.get("text", "")).strip()
            label_x = float(label_run.get("x0", 0.0))
            if (
                label_index == 0
                or abs(label_x - description_x) > max(18.0, page_width * 0.04)
                or len(label.split()) < 3
                or len(label) > 120
                or ":" in label
                or not re.search(r"[A-Za-zÀ-ž]", label)
            ):
                continue
            if _line_reads_as_item(line, float(label_run.get("x1", label_x))):
                continue  # v2.31.2: an item with its own numbers, not a heading
            for id_run in runs[:label_index]:
                identifier_text = _clean_cell(id_run.get("text", "")).strip()
                normalized_id = identifier_text.rstrip(".)")
                if not _is_compact_item_identifier(identifier_text):
                    continue
                id_x1 = float(id_run.get("x1", id_run.get("x0", 0.0)))
                if not (0 <= label_x - id_x1 <= max(55.0, page_width * 0.12)):
                    continue
                detail_lines, detail_boxes = _collect_parent_description_details(
                    table, visual_lines, label_run, first_child_y, page_width,
                )
                # When an OCR-derived header is only a small fragment of the
                # table width, accept a preceding parent heading only if its
                # own aligned multiline block corroborates that interpretation.
                # This prevents a sparse header from hiding a genuine parent
                # group while avoiding promotion of ordinary document fields.
                if candidate_precedes_header and len(detail_lines) < 2:
                    continue
                candidates.append((
                    distance, line, id_run, label_run, detail_lines, detail_boxes,
                ))

    if not candidates:
        return
    (
        _distance, _parent_line, id_run, label_run,
        detail_lines, detail_boxes,
    ) = min(candidates, key=lambda item: item[0])
    identifier_text = _clean_cell(id_run.get("text", "")).strip()
    identifier = identifier_text.rstrip(".)")
    description = _clean_cell(label_run.get("text", "")).strip()
    # Keep the parent label semantically separate from its specification lines.
    # The lines remain available in ``detail_lines`` and are joined only by the
    # presentation layer when the context is rendered.
    source_runs = (id_run, label_run)
    parent_bbox = [
        round(min(float(run["x0"]) for run in source_runs), 2),
        round(min(float(run["y0"]) for run in source_runs), 2),
        round(max(float(run["x1"]) for run in source_runs), 2),
        round(max([float(run["y1"]) for run in source_runs] + [box[3] for box in detail_boxes]), 2),
    ]
    description_bbox = [
        round(min([float(label_run["x0"])] + [box[0] for box in detail_boxes]), 2),
        round(float(label_run["y0"]), 2),
        round(max([float(label_run["x1"])] + [box[2] for box in detail_boxes]), 2),
        round(max([float(label_run["y1"])] + [box[3] for box in detail_boxes]), 2),
    ]
    table["parent_item_context"] = {
        "identifier": identifier,
        "description": description,
        "detail_lines": detail_lines,
        "source_bbox": parent_bbox,
        "description_source_bbox": description_bbox,
        "column_index": 0,
        "identifier_column_index": None,
        "child_item_ids": [],
        "source_page": page_number,
        "identifier_needs_review": False,
    }
    table["row_parent_links"] = [
        {"row_index": index, "child_identifier": None, "parent_identifier": identifier}
        for index, _row in enumerate(rows)
    ]
    context_rows = table.setdefault("context_rows", [])
    # Remove a broad pre-reconstruction heading candidate when its source box
    # overlaps the now-verified compact parent baseline. Keeping both would
    # expose an unrelated page-metadata block as though it were the parent.
    context_rows[:] = [
        item for item in context_rows
        if not (
            item.get("type") == "possible_section_heading"
            and _bbox_intersects(item.get("source_bbox"), parent_bbox)
        )
    ]
    context_text = "\n".join(
        [f"{identifier}) {description}".strip(), *detail_lines]
    ).strip()
    context_rows.insert(0, {
        "type": "parent_item_heading",
        "text": context_text,
        "source_bbox": parent_bbox,
    })


def _attach_parent_item_context(page: Any, table: dict[str, Any], visual_lines: list[dict[str, Any]]) -> None:
    """Attach a source-visible parent label to repeated compact child rows.

    The identifier lane and description lane are inferred from source row
    geometry and observed content. No fixed column index or ID alphabet is
    assumed.
    """
    rows = table.get("rows") or []
    if table.get("items_from_open_grid"):
        # v2.42: the lines around these items were already told apart while
        # the rows were built; text above the first item is not its parent.
        return
    if table.get("row_recovery_strategy") == "ocr_repeated_numeric_lanes":
        _attach_repeated_numeric_parent_context(page, table, visual_lines)
        return

    identifier_column = _infer_item_identifier_column_index(table)
    if identifier_column is None:
        return

    child_ids: list[str] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or identifier_column >= len(row):
            continue
        value = _clean_cell(row[identifier_column]).strip()
        if _is_compact_item_identifier(value) and value.casefold() not in {item.casefold() for item in child_ids}:
            child_ids.append(value)
    if len(child_ids) < 2:
        return

    row_boxes = table.get("row_source_bboxes") or []
    if not any(isinstance(box, (list, tuple)) and len(box) == 4 for box in row_boxes):
        return
    try:
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        raw_words = page.get_text("words", sort=True)
    except Exception:
        return

    table_bbox = table.get("source_bbox")
    if isinstance(table_bbox, (list, tuple)) and len(table_bbox) == 4:
        try:
            table_x0, _table_y0, table_x1, _table_y1 = (float(value) for value in table_bbox)
        except (TypeError, ValueError, OverflowError):
            table_x0, table_x1 = 0.0, page_width
    else:
        table_x0, table_x1 = 0.0, page_width
    header_bottom = _table_header_bottom_for_parent_search(table)
    horizontal_margin = max(3.0, page_width * 0.01)

    child_words: list[dict[str, Any]] = []
    normalized_ids = {value.casefold() for value in child_ids}
    for row_index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or identifier_column >= len(row):
            continue
        child_value = _clean_cell(row[identifier_column]).strip()
        if child_value.casefold() not in normalized_ids:
            continue
        row_bbox = row_boxes[row_index] if row_index < len(row_boxes) else None
        if not isinstance(row_bbox, (list, tuple)) or len(row_bbox) != 4:
            continue
        try:
            row_center = (float(row_bbox[1]) + float(row_bbox[3])) / 2.0
            row_height = max(1.0, float(row_bbox[3]) - float(row_bbox[1]))
        except (TypeError, ValueError, OverflowError):
            continue
        for raw in raw_words:
            if len(raw) < 5 or _clean_cell(raw[4]).strip().casefold() != child_value.casefold():
                continue
            try:
                x0, y0, x1, y1 = (float(raw[i]) for i in range(4))
            except (TypeError, ValueError, OverflowError):
                continue
            cy = (y0 + y1) / 2.0
            if x1 < table_x0 - horizontal_margin or x0 > table_x1 + horizontal_margin:
                continue
            if abs(cy - row_center) <= max(4.0, row_height * 0.65):
                child_words.append({"x0": x0, "x1": x1, "cy": cy, "text": child_value})

    if not child_words:
        return
    child_lane_x = float(median(word["x0"] for word in child_words))
    first_child_y = min(word["cy"] for word in child_words)

    item_bands = _item_row_bands(table)
    candidates: list[tuple[float, dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    for line in visual_lines:
        line_y = float(line.get("y", 0.0))
        distance = first_child_y - line_y
        if header_bottom is not None and line_y <= header_bottom + 1.0:
            continue
        if not (2.0 < distance <= _parent_context_lookback_limit(page_height)):
            continue
        for run in line.get("runs", []):
            token = _clean_cell(run.get("text", "")).strip()
            if (
                not _is_compact_item_identifier(token)
                or token.casefold() in normalized_ids
                or _identifier_matches_own_column_header(token, table, identifier_column)
            ):
                continue
            # v2.31.2: the code of an item row whose code cell came out empty
            # (OCR read it together with the row number) is that item, not a
            # parent heading over the items below it.
            if _inside_item_row(item_bands, run) or _line_reads_as_item(
                line, float(run.get("x1", run.get("x0", 0.0)))
            ):
                continue
            if abs(float(run.get("x0", 0.0)) - child_lane_x) > page_width * 0.025:
                continue
            if float(run.get("x1", run.get("x0", 0.0))) < table_x0 - horizontal_margin:
                continue
            descriptions = [
                other for other in line.get("runs", [])
                if float(other.get("x0", 0.0)) > float(run.get("x1", run.get("x0", 0.0)))
                and re.search(r"[A-Za-zÀ-ž]", _clean_cell(other.get("text", "")))
                and float(other.get("x0", 0.0)) <= table_x1 + horizontal_margin
            ]
            if not descriptions:
                continue
            description_column = _infer_text_column_index(table)
            description_x = _column_x_anchor(table, description_column)
            description = min(
                descriptions,
                key=lambda other: abs(float(other.get("x0", 0.0)) - description_x)
                if description_x is not None else float(other.get("x0", 0.0)),
            )
            candidates.append((distance, line, run, description))

    parent_identifier: str | None = None
    parent_description_run: dict[str, Any] | None = None
    parent_id_run: dict[str, Any] | None = None
    if candidates:
        _distance, _line, parent_id_run, parent_description_run = min(
            candidates, key=lambda item: item[0]
        )
        description = _clean_cell(parent_description_run.get("text", "")).strip()
        parent_identifier = _clean_cell(parent_id_run.get("text", "")).strip()
    else:
        # When OCR misses the parent key, retain the preceding description only
        # if additional aligned detail lines corroborate a parent item block.
        description_column = _infer_text_column_index(table)
        description_lane_x = _column_x_anchor(table, description_column)
        if description_lane_x is None:
            return

        label_candidates: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for line in visual_lines:
            line_y = float(line.get("y", 0.0))
            distance = first_child_y - line_y
            if header_bottom is not None and line_y <= header_bottom + 1.0:
                continue
            if not (2.0 < distance <= _parent_context_lookback_limit(page_height)):
                continue
            for run in line.get("runs", []):
                text = _clean_cell(run.get("text", "")).strip()
                if _inside_item_row(item_bands, run) or _line_reads_as_item(
                    line, float(run.get("x1", run.get("x0", 0.0)))
                ):
                    continue  # v2.31.2: part of an item row, not a parent label
                if (
                    len(text.split()) < 3 or len(text) > 120 or ":" in text
                    or not re.search(r"[A-Za-zÀ-ž]", text)
                    or abs(float(run.get("x0", 0.0)) - description_lane_x) > page_width * 0.035
                    or float(run.get("x1", 0.0)) < table_x0 - horizontal_margin
                    or float(run.get("x0", 0.0)) > table_x1 + horizontal_margin
                ):
                    continue
                aligned_detail_lines = [
                    other for other_line in visual_lines
                    if float(line.get("y", 0.0)) < float(other_line.get("y", 0.0)) < first_child_y
                    for other in other_line.get("runs", [])
                    if ":" in _clean_cell(other.get("text", ""))
                    and abs(float(other.get("x0", 0.0)) - description_lane_x) <= page_width * 0.035
                ]
                if len(aligned_detail_lines) >= 2:
                    label_candidates.append((distance, line, run))
        if not label_candidates:
            return
        _distance, _line, parent_description_run = min(label_candidates, key=lambda item: item[0])
        description = _clean_cell(parent_description_run.get("text", "")).strip()

    if parent_description_run is None and parent_id_run is None:
        return
    detail_lines: list[str] = []
    detail_boxes: list[list[float]] = []
    if parent_description_run is not None:
        detail_lines, detail_boxes = _collect_parent_description_details(
            table, visual_lines, parent_description_run, first_child_y, page_width,
        )
        # ``description`` is the parent label only. Keep aligned specifications
        # in ``detail_lines`` so consumers can distinguish identity from details.
    source_boxes = [run for run in (parent_id_run, parent_description_run) if run]
    parent_bbox = [
        round(min(float(run["x0"]) for run in source_boxes), 2),
        round(min(float(run["y0"]) for run in source_boxes), 2),
        round(max(float(run["x1"]) for run in source_boxes), 2),
        round(max([float(run["y1"]) for run in source_boxes] + [box[3] for box in detail_boxes]), 2),
    ]
    description_bbox = None
    if parent_description_run is not None:
        description_bbox = [
            round(min([float(parent_description_run["x0"])] + [box[0] for box in detail_boxes]), 2),
            float(parent_description_run["y0"]),
            round(max([float(parent_description_run["x1"])] + [box[2] for box in detail_boxes]), 2),
            round(max([float(parent_description_run["y1"])] + [box[3] for box in detail_boxes]), 2),
        ]
    table["parent_item_context"] = {
        "identifier": parent_identifier,
        "description": description,
        "detail_lines": detail_lines,
        "source_bbox": parent_bbox,
        "description_source_bbox": description_bbox,
        "column_index": _infer_context_column_index(table, description_bbox),
        "identifier_column_index": identifier_column,
        "child_item_ids": child_ids,
        "source_page": int(getattr(page, "number", 0)) + 1,
        "identifier_needs_review": parent_identifier is None,
    }
    table["row_parent_links"] = [
        {
            "row_index": index,
            "child_identifier": _clean_cell(row[identifier_column]).strip(),
            "parent_identifier": parent_identifier,
        }
        for index, row in enumerate(rows)
        if isinstance(row, (list, tuple))
        and identifier_column < len(row)
        and _clean_cell(row[identifier_column]).strip().casefold() in normalized_ids
    ]
    if parent_identifier is None:
        table["review_required"] = True
        table["validation_status"] = "needs_review"
        table.setdefault("review_issues", []).append({
            "code": "parent_identifier_not_read",
            "message": "Konteks induk terlihat, tetapi nomor induknya tidak terbaca OCR dan perlu diperiksa.",
            "source_bbox": parent_bbox,
        })


def drop_parent_context_duplicating_a_row(table: dict[str, Any]) -> bool:
    """Remove a parent heading that is really one of the table's own items.

    v2.31.2: whatever led to it, a "parent" whose identifier is a row's own
    identifier, or whose label is the start of a row's own description, would
    show that item twice (once as a bold heading). The rows stay as they are.
    """
    rows = [row for row in table.get("rows") or [] if isinstance(row, (list, tuple))]
    if not rows:
        return False

    def norm(value: Any) -> str:
        return re.sub(r"\s+", " ", _clean_cell(value)).strip().casefold()

    cells = [norm(cell) for row in rows for cell in row]
    contexts = table.get("context_rows")
    removed_heading = False
    if isinstance(contexts, list):
        kept = []
        for item in contexts:
            if isinstance(item, dict) and item.get("type") == "parent_item_heading":
                first = norm(str(item.get("text") or "").splitlines()[0] if item.get("text") else "")
                label = re.sub(r"^[^\s)]+\)\s*", "", first)  # without the "12)" key
                if len(label) >= 8 and any(cell.startswith(label) for cell in cells):
                    removed_heading = True
                    continue
            kept.append(item)
        contexts[:] = kept

    parent = table.get("parent_item_context")
    if not isinstance(parent, dict):
        return removed_heading

    identifier = norm(parent.get("identifier"))
    column = parent.get("identifier_column_index")
    columns = [column] if isinstance(column, int) and column >= 0 else [0, 1]
    duplicate = bool(identifier) and any(
        index < len(row) and norm(row[index]) == identifier for row in rows for index in columns
    )
    label = norm(str(parent.get("description") or "").splitlines()[0] if parent.get("description") else "")
    if not duplicate and len(label) >= 8:
        duplicate = any(norm(cell).startswith(label) for row in rows for cell in row)
    if not duplicate:
        return removed_heading
    table["parent_item_context"] = None
    table.pop("row_parent_links", None)
    return True
