"""Source-row reconciliation and continuation reconstruction.

This module reconciles native detector fragments and geometry-derived rows using
source coordinates and text evidence. It deliberately has no dependency on the
page extraction orchestrator; the orchestrator supplies already detected table
candidates and visual source lines.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from ..table_geometry import _bbox_overlap_ratio, _horizontal_source_overlap_ratio
from .header_resolver import _normalize_header_label
from .open_rows import is_rule_like
from .text_utils import _clean_cell, _is_numeric_token


def _merge_native_row_fragments(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join adjacent native one-row fragments only when lanes and IDs agree.

    PyMuPDF can return each ruled line of a borderless/vertically spaced table
    as a separate candidate. Shared horizontal extent, column count, row shape,
    and a consecutive source identifier sequence are required before merging.
    """
    merged: list[dict[str, Any]] = []

    def identifier(table: dict[str, Any]) -> int | None:
        rows = table.get("rows") or []
        if len(rows) != 1 or not rows[0]:
            return None
        match = re.fullmatch(r"\s*(\d{1,4})[.)]?\s*", _clean_cell(rows[0][0]))
        return int(match.group(1)) if match else None

    def effective_row_width(table: dict[str, Any]) -> int:
        rows = table.get("rows") or []
        if len(rows) != 1 or not isinstance(rows[0], (list, tuple)):
            return 0
        return max(
            (index + 1 for index, value in enumerate(rows[0]) if _clean_cell(value)),
            default=0,
        )

    def same_horizontal_lanes(left: dict[str, Any], right: dict[str, Any]) -> bool:
        a, b = left.get("source_bbox"), right.get("source_bbox")
        if not a or not b or len(a) != 4 or len(b) != 4:
            return False
        aw, bw = max(1.0, float(a[2]) - float(a[0])), max(1.0, float(b[2]) - float(b[0]))
        overlap = max(0.0, min(float(a[2]), float(b[2])) - max(float(a[0]), float(b[0])))
        return overlap / min(aw, bw) >= 0.94 and abs(aw - bw) <= max(4.0, aw * 0.025)

    index = 0
    while index < len(tables):
        first = tables[index]
        first_id = identifier(first)
        if (
            first_id is None or first.get("detection_strategy") != "lines"
            or not first.get("headers") or int(first.get("row_count") or 0) != 1
        ):
            merged.append(first)
            index += 1
            continue

        group = [first]
        next_index = index + 1
        expected_id = first_id + 1
        while next_index < len(tables):
            candidate = tables[next_index]
            candidate_id = identifier(candidate)
            if (
                candidate.get("detection_strategy") != "lines"
                or int(candidate.get("row_count") or 0) != 1
                or candidate.get("headers")
                or effective_row_width(candidate) != int(first.get("column_count") or 0)
                or candidate_id != expected_id
                or not same_horizontal_lanes(first, candidate)
            ):
                break
            prev_bbox = (group[-1].get("row_source_bboxes") or [None])[-1]
            next_bbox = (candidate.get("row_source_bboxes") or [None])[0]
            if not prev_bbox or not next_bbox or float(next_bbox[1]) <= float(prev_bbox[1]):
                break
            previous_height = max(1.0, float(prev_bbox[3]) - float(prev_bbox[1]))
            next_height = max(1.0, float(next_bbox[3]) - float(next_bbox[1]))
            physical_gap = float(next_bbox[1]) - float(prev_bbox[3])
            allowed_gap = max(4.0, min(32.0, max(previous_height, next_height) * 1.8))
            if physical_gap > allowed_gap:
                break
            group.append(candidate)
            expected_id += 1
            next_index += 1

        if len(group) == 1:
            merged.append(first)
            index += 1
            continue

        combined = dict(first)
        logical_columns = int(first.get("column_count") or len(first.get("headers", [])))
        combined["rows"] = [
            list(row[:logical_columns]) + [""] * max(0, logical_columns - len(row))
            for item in group for row in item.get("rows", [])
        ]
        combined["row_source_bboxes"] = [box for item in group for box in item.get("row_source_bboxes", [])]
        combined["row_count"] = len(combined["rows"])
        combined["source_bbox"] = [
            round(min(float(item["source_bbox"][0]) for item in group), 2),
            round(min(float(item["source_bbox"][1]) for item in group), 2),
            round(max(float(item["source_bbox"][2]) for item in group), 2),
            round(max(float(item["source_bbox"][3]) for item in group), 2),
        ]
        combined["merged_fragment_count"] = len(group)
        combined["detection_confidence"] = round(min(0.97, float(first.get("detection_confidence") or 0.0) + 0.02 * (len(group) - 1)), 2)
        merged.append(combined)
        index = next_index

    return merged


def _row_token_counts(row: Any) -> dict[str, int]:
    """Return normalized token counts for comparing duplicate source rows."""
    from collections import Counter

    text = " ".join(_clean_cell(value) for value in (row or []) if _clean_cell(value))
    tokens = re.findall(r"[a-zà-ž0-9]+(?:[.,/%+#-][a-zà-ž0-9]+)*", text.casefold())
    return dict(Counter(tokens))


def _row_token_coverage(source_row: Any, target_row: Any) -> float:
    """Measure how much of a fragment row is present in a reconstructed row.

    Geometry candidates may include continuation text in a cell while native
    line candidates contain only the anchor line. Comparing token coverage in
    this direction lets the shorter, better-aligned native row identify its
    counterpart without requiring identical cell segmentation.
    """
    source = _row_token_counts(source_row)
    target = _row_token_counts(target_row)
    total = sum(source.values())
    if total < 3:
        return 0.0
    matched = sum(min(count, target.get(token, 0)) for token, count in source.items())
    return matched / total


def _rows_share_identifier_and_numeric_values(source_row: Any, target_row: Any) -> bool:
    """Recover row identity when geometry has absorbed adjacent cell text.

    Numeric evidence is collected from numeric tokens in all non-identifier
    cells, not only cells whose entire value is numeric. This supports source
    rows where OCR/native geometry has appended descriptive words to an amount
    cell while preserving the original numeric token.
    """
    source = list(source_row or [])
    target = list(target_row or [])
    if not source or not target:
        return False
    source_id = _clean_cell(source[0]).casefold()
    target_id = _clean_cell(target[0]).casefold()
    if not source_id or source_id != target_id:
        return False

    numeric_pattern = re.compile(r"(?<![A-Za-z0-9])[-+]?\d+(?:[.,]\d+)*(?:%?)")

    def numeric_tokens(row: list[Any]) -> list[str]:
        tokens: list[str] = []
        for value in row[1:]:
            text = _clean_cell(value)
            if not text:
                continue
            tokens.extend(
                token.replace("−", "-").casefold()
                for token in numeric_pattern.findall(text)
            )
        return tokens

    source_numeric = numeric_tokens(source)
    target_numeric = numeric_tokens(target)
    if len(source_numeric) < 2 or len(target_numeric) < 2:
        return False
    target_counts: dict[str, int] = {}
    for value in target_numeric:
        target_counts[value] = target_counts.get(value, 0) + 1
    matched = 0
    for value in source_numeric:
        if target_counts.get(value, 0) > 0:
            matched += 1
            target_counts[value] -= 1
    return matched >= 2 and matched / len(source_numeric) >= 0.35


def _table_row_boxes(table: dict[str, Any]) -> list[list[float] | None]:
    rows = table.get("rows") or []
    boxes = table.get("row_source_bboxes") or []
    return [
        [float(value) for value in boxes[index]]
        if index < len(boxes) and isinstance(boxes[index], (list, tuple)) and len(boxes[index]) == 4
        else None
        for index in range(len(rows))
    ]


def _find_matching_table_row(
    fragment_row: Any,
    fragment_bbox: Any,
    table: dict[str, Any],
    *,
    minimum_geometry_overlap: float = 0.55,
    minimum_text_coverage: float = 0.80,
) -> tuple[int, float] | None:
    """Find the same physical row inside a larger table candidate.

    A match normally needs source-coordinate overlap plus row-content agreement.
    When a geometry row has expanded into continuation text below its anchor,
    an identical row identifier, matching numeric tokens, and aligned top edges
    provide an alternate proof of identity.
    """
    if not isinstance(fragment_bbox, (list, tuple)) or len(fragment_bbox) != 4:
        return None
    rows = table.get("rows") or []
    boxes = _table_row_boxes(table)
    best: tuple[float, int] | None = None
    fragment_box = tuple(float(value) for value in fragment_bbox)
    fragment_height = max(1.0, fragment_box[3] - fragment_box[1])
    for index, row in enumerate(rows):
        target_box = boxes[index] if index < len(boxes) else None
        if not target_box:
            continue
        target_tuple = tuple(float(value) for value in target_box)
        overlap = _bbox_overlap_ratio(fragment_box, target_tuple)
        coverage = _row_token_coverage(fragment_row, row)
        anchor_numeric_match = _rows_share_identifier_and_numeric_values(fragment_row, row)
        target_height = max(1.0, target_tuple[3] - target_tuple[1])
        top_delta = abs(fragment_box[1] - target_tuple[1])
        top_aligned = top_delta <= max(7.5, min(fragment_height, target_height) * 0.30)
        geometry_match = overlap >= minimum_geometry_overlap
        expanded_anchor_match = anchor_numeric_match and top_aligned
        fragment_values = list(fragment_row or [])
        target_values = list(row or [])
        same_row_identifier = bool(
            fragment_values and target_values
            and _clean_cell(fragment_values[0]).strip().casefold()
            == _clean_cell(target_values[0]).strip().casefold()
            and _clean_cell(fragment_values[0]).strip()
        )
        horizontal_alignment = _horizontal_source_overlap_ratio(fragment_box, target_tuple)
        # Some line detectors return a narrow, full-height geometry row while
        # ruled-cell detection returns the same baseline across the whole table.
        # In that situation area overlap is low, but a matching first-column key,
        # top alignment, strong horizontal overlap and token coverage prove that
        # both candidates describe the same physical row. This alternate proof
        # intentionally does not require two numeric values (simple tables may
        # only contain one numeric lane).
        aligned_identifier_match = (
            same_row_identifier
            and top_aligned
            and horizontal_alignment >= 0.80
            and coverage >= minimum_text_coverage
        )
        if not geometry_match and not expanded_anchor_match and not aligned_identifier_match:
            continue
        if coverage < minimum_text_coverage and not anchor_numeric_match:
            continue
        geometry_score = overlap if geometry_match else (0.78 if aligned_identifier_match else 0.72)
        content_score = max(coverage, 0.82 if anchor_numeric_match else 0.0)
        score = geometry_score * 0.55 + content_score * 0.45
        if best is None or score > best[0]:
            best = (score, index)
    return (best[1], best[0]) if best is not None else None


def _header_column_bounds(table: dict[str, Any]) -> list[tuple[float, float] | None]:
    """Get source-derived x-lanes, preferring explicit then observed cell geometry.

    Header text extraction can lose an individual header label even when body
    cells still expose a stable physical lane. Falling back to repeated cell
    boxes keeps continuation assignment and frontend column sizing tied to the
    source geometry rather than shifting every value into its neighbour.
    """
    headers = table.get("headers") or []
    count = max(len(headers), int(table.get("column_count") or 0))
    bounds: list[tuple[float, float] | None] = [None] * count

    explicit = table.get("column_source_bounds") or table.get("column_bounds")
    if isinstance(explicit, (list, tuple)) and len(explicit) == count:
        for index, item in enumerate(explicit):
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    left, right = float(item[0]), float(item[1])
                except (TypeError, ValueError, OverflowError):
                    continue
                if right > left:
                    bounds[index] = (left, right)

    for cell in table.get("header_cells") or []:
        if not isinstance(cell, dict):
            continue
        box = cell.get("source_bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            start = max(0, int(cell.get("column") or 0))
            span = max(1, int(cell.get("colspan") or 1))
            x0, x1 = float(box[0]), float(box[2])
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 <= x0:
            continue
        width = (x1 - x0) / span
        for offset in range(span):
            column = start + offset
            if column >= len(bounds) or bounds[column] is not None:
                continue
            bounds[column] = (x0 + width * offset, x0 + width * (offset + 1))

    if all(item is not None for item in bounds):
        return bounds

    # Repeated body cell boxes are independent evidence for a column even when
    # one or more header labels were not recovered by OCR.
    samples: list[list[tuple[float, float]]] = [[] for _ in range(count)]
    for row in table.get("cell_source_bboxes") or []:
        if not isinstance(row, (list, tuple)):
            continue
        for column, box in enumerate(row[:count]):
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            try:
                left, right = float(box[0]), float(box[2])
            except (TypeError, ValueError, OverflowError):
                continue
            if right > left:
                samples[column].append((left, right))
    for column, column_samples in enumerate(samples):
        if bounds[column] is not None or not column_samples:
            continue
        lefts = sorted(item[0] for item in column_samples)
        rights = sorted(item[1] for item in column_samples)
        middle = len(column_samples) // 2
        left, right = lefts[middle], rights[middle]
        if right > left:
            bounds[column] = (left, right)
    return bounds


def _source_box_overlap_ratio(left: list[float], right: list[float]) -> float:
    """Return intersection over the smaller source-box area."""
    width = max(0.0, min(left[2], right[2]) - max(left[0], right[0]))
    height = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
    intersection = width * height
    area_left = max(1.0, (left[2] - left[0]) * (left[3] - left[1]))
    area_right = max(1.0, (right[2] - right[0]) * (right[3] - right[1]))
    return intersection / min(area_left, area_right)


def _append_source_continuations_to_rows(
    page: Any,
    table: dict[str, Any],
    visual_lines: list[dict[str, Any]],
    *,
    excluded_source_bboxes: list[list[float]] | None = None,
    total_source_bboxes: list[list[float]] | None = None,
) -> None:
    """Attach source continuations to their parent row and physical column.

    The row anchors delimit continuation bands. Each text run is assigned by
    horizontal overlap with the source header columns, so descriptions and
    other multiline cells are not blindly appended to a fixed column index.
    """
    if table.get("items_from_open_grid"):
        # v2.42: every text line inside this grid was already given to its
        # item, its footer or its context while the rows were built.
        return
    rows = table.get("rows") or []
    row_boxes = _table_row_boxes(table)
    columns = _header_column_bounds(table)
    if not rows or not any(columns) or len(row_boxes) != len(rows):
        return
    valid_rows = [(index, box) for index, box in enumerate(row_boxes) if box is not None]
    if not valid_rows:
        return

    # Infer numeric lanes from repeated body evidence before attaching free-
    # standing continuation text. A page reference or other alphanumeric text
    # can sit horizontally below the final amount cell; geometric alignment
    # alone must not promote it into that financial value. Require at least two
    # observed numeric cells and a strong per-column majority, so a single
    # sparse/ambiguous cell is never classified by guess.
    numeric_columns: set[int] = set()
    column_count = max(
        len(columns),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    for column_index in range(column_count):
        values = [
            _clean_cell(row[column_index])
            for row in rows
            if isinstance(row, (list, tuple))
            and column_index < len(row)
            and _clean_cell(row[column_index])
        ]
        numeric_count = sum(_is_numeric_token(value) for value in values)
        if len(values) >= 2 and numeric_count >= 2 and numeric_count / len(values) >= 0.65:
            numeric_columns.add(column_index)

    table_bbox = table.get("source_bbox")
    table_right = float(table_bbox[2]) if isinstance(table_bbox, (list, tuple)) and len(table_bbox) == 4 else float(page.rect.width)
    table_left = float(table_bbox[0]) if isinstance(table_bbox, (list, tuple)) and len(table_bbox) == 4 else 0.0
    last_bottom = float(table_bbox[3]) if isinstance(table_bbox, (list, tuple)) and len(table_bbox) == 4 else float(page.rect.height)
    # The final source item can have several description-column continuation
    # lines below its anchor row. Estimate this allowance from the observed
    # vertical cadence of the table rows, with a footer guard, rather than a
    # fixed point count that truncates longer descriptions.
    row_tops = sorted(float(box[1]) for _index, box in valid_rows)
    row_steps = [right - left for left, right in zip(row_tops, row_tops[1:]) if right > left]
    if row_steps:
        row_steps.sort()
        median_step = row_steps[len(row_steps) // 2]
    else:
        median_step = max(18.0, float(valid_rows[-1][1][3]) - float(valid_rows[-1][1][1]))
    footer_guard = max(14.0, min(24.0, float(page.rect.height) * 0.025))
    continuation_allowance = max(22.0, median_step * 1.65)
    if len(valid_rows) == 1:
        # A single-item source table can carry several wrapped attribute lines.
        # Allow a modest geometry-scaled continuation band; page/footer guards
        # and excluded source regions below still bound this search.
        continuation_allowance = max(48.0, median_step * 3.0)
    last_row_anchor_bottom = float(valid_rows[-1][1][3])
    observed_content_bottom = max(last_bottom, last_row_anchor_bottom)
    # If the table's own source bbox already extends materially below the last
    # anchor, it records detected wrapped/detail content. Do not add another
    # full row-cadence allowance beyond that evidence: it can pull notes,
    # signatures or footer text into the final item. Add adaptive allowance
    # only when the source bbox ends at (or very near) the final anchor.
    has_observed_continuation_extent = (
        last_bottom > last_row_anchor_bottom + max(4.0, median_step * 0.18)
    )
    continuation_bottom = min(
        float(page.rect.height) - footer_guard,
        observed_content_bottom if has_observed_continuation_extent
        else observed_content_bottom + continuation_allowance,
    )

    for position, (row_index, current_box) in enumerate(valid_rows):
        lower = float(current_box[3]) + 1.0
        if position + 1 < len(valid_rows):
            upper = float(valid_rows[position + 1][1][1]) - 1.0
        else:
            # v2.42: the totals close the list. Whatever is printed below them
            # ("CHECKED AND COMPLETE") is not text of the last item.
            upper = min([continuation_bottom, *(
                float(box[1]) for box in total_source_bboxes or [] if float(box[1]) > lower
            )])
            if table.get("items_end_above") is not None:
                # A note printed across the columns closes it as well.
                upper = min(upper, float(table["items_end_above"]))
        if upper <= lower:
            continue

        additions: dict[int, list[str]] = {}
        addition_records: dict[int, list[dict[str, Any]]] = {}
        attribute_continuations: list[dict[str, Any]] = []
        for line in visual_lines:
            try:
                y = float(line.get("y", 0.0))
            except (TypeError, ValueError, OverflowError):
                continue
            if not (lower < y < upper):
                continue
            runs = line.get("runs", [])
            line_text_for_filter = " ".join(
                _clean_cell(run.get("text", "")) for run in runs if isinstance(run, dict)
            ).strip()
            if is_rule_like(line_text_for_filter):
                # v2.42: a signature line or divider drawn with characters
                # ("____", "----") is not text of the item above it.
                continue
            # Suppress generic running page furniture. This is syntax-based,
            # not tied to a supplier, language phrase, page index, or position.
            if re.search(r"\b(?:page|pg\.?)\s*[:#]?\s*\d+\s*(?:[/|–—-]\s*\d+)?\b", line_text_for_filter, re.I):
                continue
            if re.search(r"\b\d+\s*/\s*\d+\s*$", line_text_for_filter):
                continue
            line_box = None
            valid_run_boxes = []
            for candidate_run in runs:
                try:
                    valid_run_boxes.append([
                        float(candidate_run.get(key, 0.0))
                        for key in ("x0", "y0", "x1", "y1")
                    ])
                except (TypeError, ValueError, OverflowError):
                    continue
            if valid_run_boxes:
                line_box = [
                    min(box[0] for box in valid_run_boxes),
                    min(box[1] for box in valid_run_boxes),
                    max(box[2] for box in valid_run_boxes),
                    max(box[3] for box in valid_run_boxes),
                ]
            if line_box and any(
                _source_box_overlap_ratio(line_box, excluded) >= 0.25
                for excluded in (excluded_source_bboxes or [])
            ):
                continue
            # Several OCR/PDF text runs can occupy the same visual baseline.
            # Group runs by their source column before de-duplication so labels
            # and values such as "Part No:" + "615006" stay together. Filtering
            # the short value run independently would otherwise mistake it for
            # a duplicate of another metadata line containing the same number.
            line_additions: dict[int, list[tuple[float, str, list[float]]]] = {}
            for run in line.get("runs", []):
                text = _clean_cell(run.get("text", ""))
                if not text:
                    continue
                try:
                    x0, x1 = float(run.get("x0", 0.0)), float(run.get("x1", 0.0))
                except (TypeError, ValueError, OverflowError):
                    continue
                width = max(1.0, x1 - x0)
                if x1 <= table_left or x0 >= table_right:
                    continue
                best_column: tuple[float, int] | None = None
                for column_index, bounds in enumerate(columns):
                    if bounds is None:
                        continue
                    overlap = max(0.0, min(x1, bounds[1]) - max(x0, bounds[0]))
                    ratio = overlap / width
                    center_inside = bounds[0] - 1.5 <= (x0 + x1) / 2.0 <= bounds[1] + 1.5
                    score = max(ratio, 0.75 if center_inside else 0.0)
                    if score >= 0.55 and (best_column is None or score > best_column[0]):
                        best_column = (score, column_index)
                if best_column is not None:
                    # Continuation text may enter a numeric lane only when the
                    # source run itself is numeric. This prevents unrelated
                    # references/page identifiers beneath a table from
                    # contaminating amount/quantity cells while preserving
                    # ordinary description continuations and labelled attrs.
                    if best_column[1] in numeric_columns and not _is_numeric_token(text):
                        continue
                    line_additions.setdefault(best_column[1], []).append((
                        x0,
                        text,
                        [round(float(run.get(key, 0.0)), 2) for key in ("x0", "y0", "x1", "y1")],
                    ))

            for column_index, positioned_runs in line_additions.items():
                ordered_runs = sorted(positioned_runs, key=lambda item: item[0])
                line_text = " ".join(value for _x, value, _box in ordered_runs).strip()
                line_source_bbox = [
                    min(box[0] for _x, _value, box in ordered_runs),
                    min(box[1] for _x, _value, box in ordered_runs),
                    max(box[2] for _x, _value, box in ordered_runs),
                    max(box[3] for _x, _value, box in ordered_runs),
                ] if ordered_runs else None
                if not line_text:
                    continue
                # Label/value metadata printed below an item belongs to that
                # item, but is not part of its primary description cell. Keep
                # it as structured continuation evidence rather than flattening
                # every attribute into the description string.
                attribute_match = re.match(r"^\s*([^:]{2,36}):(?=\s|$)", line_text)
                attribute_label = _normalize_header_label(attribute_match.group(1)).casefold() if attribute_match else ""
                if attribute_match:
                    # A labelled continuation whose label matches the header
                    # of the physical column it occupies is part of that cell,
                    # not detached item metadata. For example, a separate
                    # ``Description: ...`` line below an item must remain in
                    # the Description cell. Other attributes (Part No,
                    # Suppliers Ref, etc.) remain structured context rows.
                    headers = table.get("headers") or []
                    column_header = (
                        _normalize_header_label(_clean_cell(headers[column_index])).casefold()
                        if 0 <= column_index < len(headers)
                        else ""
                    )
                    attribute_value = line_text[attribute_match.end():].strip()
                    if (
                        attribute_label
                        and column_header
                        and attribute_label == column_header
                        and attribute_value
                    ):
                        additions.setdefault(column_index, []).append(line_text)
                        addition_records.setdefault(column_index, []).append({
                            "text": line_text,
                            "source_bbox": line_source_bbox,
                            "kind": "wrapped_continuation",
                        })
                    else:
                        attribute_continuations.append({
                            "type": "item_attribute_continuation",
                            "row_index": row_index,
                            "column_index": column_index,
                            "text": line_text,
                            "source_y": round(y, 2),
                            "source_bbox": line_source_bbox,
                            "kind": "item_attribute_continuation",
                        })
                else:
                    additions.setdefault(column_index, []).append(line_text)
                    addition_records.setdefault(column_index, []).append({
                        "text": line_text,
                        "source_bbox": line_source_bbox,
                        "kind": "source_continuation",
                    })

        if attribute_continuations:
            existing_context = table.setdefault("context_rows", [])
            existing_signatures = {
                (
                    int(item.get("row_index", -1)),
                    int(item.get("column_index", -1)),
                    _clean_cell(item.get("text", "")).casefold(),
                    tuple(item.get("source_bbox") or []),
                )
                for item in existing_context if isinstance(item, dict)
                and item.get("type") == "item_attribute_continuation"
            }
            for item in attribute_continuations:
                item["source_page"] = int(getattr(page, "number", 0)) + 1
                signature = (
                    int(item.get("row_index", -1)),
                    int(item.get("column_index", -1)),
                    _clean_cell(item.get("text", "")).casefold(),
                    tuple(item.get("source_bbox") or []),
                )
                if signature not in existing_signatures:
                    existing_context.append(item)
                    existing_signatures.add(signature)
        if not additions:
            continue
        row = rows[row_index]
        if not isinstance(row, list):
            row = list(row) if isinstance(row, tuple) else []
            rows[row_index] = row
        while len(row) < len(columns):
            row.append("")
        for column_index, values in additions.items():
            current = _clean_cell(row[column_index]) if column_index < len(row) else ""
            seen = current.casefold()
            unique_values = []
            for value in values:
                if value.casefold() in seen:
                    continue
                if any(value.casefold() in existing.casefold() for existing in unique_values):
                    continue
                unique_values.append(value)
            if unique_values:
                row[column_index] = "\n".join(([current] if current else []) + unique_values)
                # Keep reconciliation-derived provenance additive and separate
                # from the legacy ``row_continuations`` contract. Existing
                # consumers rely on that field's source-marker semantics and
                # stable counts; generic wrapped text must not be inserted into
                # it or reorder its records.
                continuation_evidence = table.setdefault("row_continuation_evidence", [])
                while len(continuation_evidence) < len(rows):
                    continuation_evidence.append([])
                existing_records = continuation_evidence[row_index]
                if isinstance(existing_records, dict):
                    existing_records = [existing_records]
                elif isinstance(existing_records, tuple):
                    existing_records = list(existing_records)
                elif not isinstance(existing_records, list):
                    existing_records = []
                continuation_evidence[row_index] = existing_records

                records = addition_records.get(column_index, [])
                existing_signatures = {
                    (
                        int(record.get("column_index", -1)),
                        _clean_cell(record.get("text")).casefold(),
                        tuple(record.get("source_bbox") or []),
                    )
                    for record in existing_records if isinstance(record, dict)
                }
                for value in unique_values:
                    matching = next((
                        record for record in records
                        if _clean_cell(record.get("text")).casefold() == value.casefold()
                    ), None)
                    continuation_record = {
                        "column_index": column_index,
                        "text": value,
                        "kind": (matching or {}).get("kind", "source_continuation"),
                        "source_bbox": (matching or {}).get("source_bbox"),
                    }
                    signature = (
                        column_index,
                        value.casefold(),
                        tuple(continuation_record.get("source_bbox") or []),
                    )
                    if signature not in existing_signatures:
                        existing_records.append(continuation_record)
                        existing_signatures.add(signature)


def _row_occupancy_similarity(rows: list[Any], candidate_row: Any, column_count: int) -> float:
    """Compare a fragment's populated-cell pattern with rows already in a table."""
    if column_count <= 0 or not isinstance(candidate_row, (list, tuple)):
        return 0.0
    candidate_mask = [
        bool(_clean_cell(candidate_row[index])) if index < len(candidate_row) else False
        for index in range(column_count)
    ]
    candidate_count = sum(candidate_mask)
    if candidate_count < min(2, column_count):
        return 0.0
    best = 0.0
    for row in rows:
        if not isinstance(row, (list, tuple)):
            continue
        row_mask = [
            bool(_clean_cell(row[index])) if index < len(row) else False
            for index in range(column_count)
        ]
        intersection = sum(a and b for a, b in zip(candidate_mask, row_mask))
        union = sum(a or b for a, b in zip(candidate_mask, row_mask))
        if union:
            best = max(best, intersection / union)
    return best


def _continuation_lines_support_fragment(
    table: dict[str, Any],
    previous_box: tuple[float, float, float, float],
    fragment_box: tuple[float, float, float, float],
    visual_lines: list[dict[str, Any]],
) -> bool:
    """Detect multiline cell text between two aligned row anchors.

    Evidence is based on multiple visual baselines falling into the same
    source-derived table column. The column is selected from the observed cell
    geometry, not by a fixed description-column index or header name.
    """
    lower = float(previous_box[3]) + 0.8
    upper = float(fragment_box[1]) - 0.8
    if upper <= lower:
        return False
    columns = _header_column_bounds(table)
    valid_columns = [
        (index, bounds, max(0.0, float(bounds[1]) - float(bounds[0])))
        for index, bounds in enumerate(columns)
        if bounds is not None
    ]
    if not valid_columns:
        return False
    widths = sorted(item[2] for item in valid_columns)
    median_width = widths[len(widths) // 2]
    counts: dict[int, set[float]] = {}
    for line in visual_lines:
        try:
            y = float(line.get("y", 0.0))
        except (TypeError, ValueError, OverflowError):
            continue
        if not (lower < y < upper):
            continue
        line_columns: set[int] = set()
        for run in line.get("runs", []):
            text = _clean_cell(run.get("text", ""))
            if not text:
                continue
            try:
                x0 = float(run.get("x0", 0.0))
                x1 = float(run.get("x1", 0.0))
            except (TypeError, ValueError, OverflowError):
                continue
            width = max(1.0, x1 - x0)
            best: tuple[float, int] | None = None
            for column_index, bounds, _column_width in valid_columns:
                overlap = max(0.0, min(x1, bounds[1]) - max(x0, bounds[0]))
                ratio = overlap / width
                center = (x0 + x1) / 2.0
                center_inside = bounds[0] - 1.5 <= center <= bounds[1] + 1.5
                score = max(ratio, 0.75 if center_inside else 0.0)
                if score >= 0.55 and (best is None or score > best[0]):
                    best = (score, column_index)
            if best is not None:
                line_columns.add(best[1])
        for column_index in line_columns:
            counts.setdefault(column_index, set()).add(round(y, 1))
    return any(
        len(baselines) >= 2
        and next((width for index, _bounds, width in valid_columns if index == column_index), 0.0) >= median_width
        for column_index, baselines in counts.items()
    )


def _has_intervening_source_header(
    candidates: list[dict[str, Any]],
    primary: dict[str, Any],
    fragment: dict[str, Any],
    after_y: float,
    before_y: float,
) -> bool:
    """Prevent continuation fragments from crossing a newly detected table header."""
    primary_bbox = primary.get("source_bbox")
    for candidate in candidates:
        if candidate is primary or candidate is fragment or not candidate.get("header_detected"):
            continue
        header_bbox = candidate.get("header_source_bbox") or candidate.get("source_bbox")
        if not isinstance(header_bbox, (list, tuple)) or len(header_bbox) != 4:
            continue
        try:
            header_y = float(header_bbox[1])
        except (TypeError, ValueError, OverflowError):
            continue
        if not (after_y < header_y < before_y):
            continue
        if _horizontal_source_overlap_ratio(primary_bbox, candidate.get("source_bbox")) >= 0.80:
            return True
    return False


def _table_candidate_geometry_quality(table: dict[str, Any]) -> tuple[float, ...]:
    """Score how directly a complete candidate is supported by source geometry.

    This is deliberately independent of column count: a candidate is not better
    merely because it split one visual lane into more logical columns.
    """
    rows = table.get("rows") or []
    column_count = max(
        int(table.get("column_count") or 0),
        len(table.get("headers") or []),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    row_boxes = _table_row_boxes(table)
    row_geometry_coverage = (
        sum(box is not None for box in row_boxes) / max(1, len(rows))
    )

    cell_boxes = table.get("cell_source_bboxes") or []
    expected_cells = max(1, len(rows) * max(1, column_count))
    valid_cell_boxes = sum(
        isinstance(box, (list, tuple)) and len(box) == 4
        for row in cell_boxes if isinstance(row, (list, tuple))
        for box in row
    )
    cell_geometry_coverage = min(1.0, valid_cell_boxes / expected_cells)

    header_cells = [
        cell for cell in (table.get("header_cells") or [])
        if isinstance(cell, dict)
    ]
    valid_header_boxes = sum(
        isinstance(cell.get("source_bbox"), (list, tuple))
        and len(cell.get("source_bbox")) == 4
        for cell in header_cells
    )
    header_geometry_coverage = (
        valid_header_boxes / max(1, len(header_cells)) if header_cells else 0.0
    )

    # Measure whether observed body-cell centers fall under their corresponding
    # source header lane. This rewards consistent column geometry, not wider or
    # narrower tables by themselves.
    header_bounds = _header_column_bounds(table)
    alignment_hits = 0
    alignment_samples = 0
    if header_bounds:
        for row in cell_boxes:
            if not isinstance(row, (list, tuple)):
                continue
            for column, cell_box in enumerate(row[:len(header_bounds)]):
                bounds = header_bounds[column]
                if bounds is None or not isinstance(cell_box, (list, tuple)) or len(cell_box) != 4:
                    continue
                try:
                    x0, x1 = float(cell_box[0]), float(cell_box[2])
                except (TypeError, ValueError, OverflowError):
                    continue
                if x1 <= x0:
                    continue
                center = (x0 + x1) / 2.0
                alignment_samples += 1
                if bounds[0] - 2.0 <= center <= bounds[1] + 2.0:
                    alignment_hits += 1
    column_alignment = alignment_hits / max(1, alignment_samples)

    if rows and column_count:
        row_shape_consistency = sum(
            len(row) == column_count for row in rows if isinstance(row, (list, tuple))
        ) / max(1, len(rows))
    else:
        row_shape_consistency = 0.0

    strategy = str(table.get("detection_strategy") or "").casefold()
    direct_vector_grid = 1.0 if strategy in {"lines", "native", "native_lines"} else 0.0
    header_detected = 1.0 if table.get("header_detected") else 0.0
    try:
        confidence = max(0.0, min(1.0, float(table.get("detection_confidence") or 0.0)))
    except (TypeError, ValueError, OverflowError):
        confidence = 0.0

    return (
        round(cell_geometry_coverage, 6),
        round(header_geometry_coverage, 6),
        round(column_alignment, 6),
        round(row_geometry_coverage, 6),
        round(row_shape_consistency, 6),
        header_detected,
        direct_vector_grid,
        round(confidence, 6),
    )


def _have_distinct_physical_regions(
    left: dict[str, Any],
    right: dict[str, Any],
) -> bool:
    """Return whether Phase 5C explicitly assigned different physical regions.

    Region identities are only authoritative when both candidates carry the
    explicit separation marker. Ordinary source candidates without that
    evidence continue through the existing row-level reconciliation rules.
    """
    left_region = left.get("region_reconciliation")
    right_region = right.get("region_reconciliation")
    if not isinstance(left_region, dict) or not isinstance(right_region, dict):
        return False
    if not (
        left_region.get("separate_physical_region")
        and right_region.get("separate_physical_region")
    ):
        return False
    left_id = left_region.get("physical_region_id")
    right_id = right_region.get("physical_region_id")
    return bool(left_id and right_id and left_id != right_id)


def _same_complete_source_table(
    left: dict[str, Any],
    right: dict[str, Any],
) -> bool:
    """Prove two complete candidates describe the same source rows and region.

    Candidate deduplication requires overlapping table bounds, row-by-row source
    geometry alignment, and high text agreement. Missing row geometry is not
    enough evidence to collapse candidates.
    """
    if _have_distinct_physical_regions(left, right):
        return False

    left_rows = left.get("rows") or []
    right_rows = right.get("rows") or []
    left_count = int(left.get("row_count") or len(left_rows))
    right_count = int(right.get("row_count") or len(right_rows))
    if left_count < 2 or left_count != right_count or len(left_rows) != len(right_rows):
        return False

    left_box, right_box = left.get("source_bbox"), right.get("source_bbox")
    if not (
        isinstance(left_box, (list, tuple)) and len(left_box) == 4
        and isinstance(right_box, (list, tuple)) and len(right_box) == 4
    ):
        return False
    try:
        left_bbox = tuple(float(value) for value in left_box)
        right_bbox = tuple(float(value) for value in right_box)
    except (TypeError, ValueError, OverflowError):
        return False
    if _bbox_overlap_ratio(left_bbox, right_bbox) < 0.86:
        return False
    if _horizontal_source_overlap_ratio(left_bbox, right_bbox) < 0.90:
        return False

    left_boxes, right_boxes = _table_row_boxes(left), _table_row_boxes(right)
    if len(left_boxes) != left_count or len(right_boxes) != right_count:
        return False

    matched_rows = 0
    for left_row, right_row, left_row_box, right_row_box in zip(
        left_rows, right_rows, left_boxes, right_boxes
    ):
        if left_row_box is None or right_row_box is None:
            return False
        left_row_bbox = tuple(float(value) for value in left_row_box)
        right_row_bbox = tuple(float(value) for value in right_row_box)
        left_height = max(1.0, left_row_bbox[3] - left_row_bbox[1])
        right_height = max(1.0, right_row_bbox[3] - right_row_bbox[1])
        # Native ruled rows often use the full physical cell band, while
        # geometry-derived rows use only the text baseline envelope. Their top
        # edges can therefore differ by several PDF points even when they
        # describe the same physical row. Require substantial bbox overlap
        # below, and allow a modest baseline-envelope offset here. This is a
        # coordinate-scale tolerance, not a document-specific rule.
        top_tolerance = max(8.0, min(left_height, right_height) * 0.45)
        if abs(left_row_bbox[1] - right_row_bbox[1]) > top_tolerance:
            return False
        if _horizontal_source_overlap_ratio(left_row_bbox, right_row_bbox) < 0.85:
            return False
        if _bbox_overlap_ratio(left_row_bbox, right_row_bbox) < 0.40:
            return False

        left_text = " ".join(_clean_cell(value) for value in left_row if _clean_cell(value))
        right_text = " ".join(_clean_cell(value) for value in right_row if _clean_cell(value))
        if not left_text or not right_text:
            return False
        left_to_right = _row_token_coverage(left_row, right_row)
        right_to_left = _row_token_coverage(right_row, left_row)
        normalized_left = re.sub(r"\s+", " ", left_text).casefold().strip()
        normalized_right = re.sub(r"\s+", " ", right_text).casefold().strip()
        # A one-way coverage score can hide data loss: a short/incomplete OCR
        # candidate may be entirely contained in a longer row. Require strong
        # agreement in both directions unless the normalized row text matches.
        symmetric_text_agreement = min(left_to_right, right_to_left)
        if normalized_left != normalized_right and symmetric_text_agreement < 0.90:
            return False
        matched_rows += 1

    return matched_rows == left_count


def _collapse_complete_same_region_candidates(
    tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Publish one evidence-ranked interpretation for duplicate full candidates.

    Distinct regions remain independent. When alternative candidates describe
    the same complete source rows but disagree on the number of columns, the
    best source-geometry-supported candidate is published and the alternative
    interpretation is retained for review rather than silently discarded.
    """
    remaining = [table for table in (tables or []) if isinstance(table, dict)]
    collapsed: list[dict[str, Any]] = []

    while remaining:
        primary_seed = remaining.pop(0)
        duplicate_group = [primary_seed]
        still_remaining: list[dict[str, Any]] = []
        for candidate in remaining:
            if _same_complete_source_table(primary_seed, candidate):
                duplicate_group.append(candidate)
            else:
                still_remaining.append(candidate)
        remaining = still_remaining

        if len(duplicate_group) == 1:
            collapsed.append(primary_seed)
            continue

        # Stable max keeps original pipeline order as the final tie-breaker.
        primary = max(duplicate_group, key=_table_candidate_geometry_quality)
        alternatives = [item for item in duplicate_group if item is not primary]
        primary["source_candidate_count"] = max(
            int(primary.get("source_candidate_count") or 1), len(duplicate_group)
        )
        primary["candidate_reconciliation"] = {
            "status": "duplicate_complete_candidates_collapsed",
            "candidate_count": len(duplicate_group),
            "reason": "same_source_region_row_geometry_and_content",
        }
        def normalized_rows(candidate: dict[str, Any]) -> list[str]:
            return [
                re.sub(
                    r"\s+", " ",
                    " ".join(_clean_cell(value) for value in row if _clean_cell(value)),
                ).casefold().strip()
                for row in (candidate.get("rows") or [])
            ]

        primary_rows_signature = normalized_rows(primary)
        has_alternative_interpretation = any(
            int(item.get("column_count") or len(item.get("headers") or []))
            != int(primary.get("column_count") or len(primary.get("headers") or []))
            or (item.get("headers") or []) != (primary.get("headers") or [])
            or normalized_rows(item) != primary_rows_signature
            for item in alternatives
        )
        if has_alternative_interpretation:
            primary["candidate_alternatives"] = [
                {
                    "headers": copy.deepcopy(item.get("headers") or []),
                    "header_rows": copy.deepcopy(item.get("header_rows") or []),
                    "rows": copy.deepcopy(item.get("rows") or []),
                    "column_count": int(item.get("column_count") or len(item.get("headers") or [])),
                    "row_count": int(item.get("row_count") or len(item.get("rows") or [])),
                    "source_bbox": copy.deepcopy(item.get("source_bbox")),
                    "row_source_bboxes": copy.deepcopy(item.get("row_source_bboxes") or []),
                    "cell_source_bboxes": copy.deepcopy(item.get("cell_source_bboxes") or []),
                    "detection_strategy": item.get("detection_strategy"),
                    "detection_confidence": item.get("detection_confidence"),
                }
                for item in alternatives
            ]
            primary["review_required"] = True
            primary["validation_status"] = "needs_review"
            issues = primary.get("review_issues")
            if not isinstance(issues, list):
                issues = []
                primary["review_issues"] = issues
            if not any(
                isinstance(issue, dict)
                and issue.get("code") == "duplicate_full_table_interpretation"
                for issue in issues
            ):
                issues.append({
                    "code": "duplicate_full_table_interpretation",
                    "message": (
                        "Multiple complete candidates describe the same source rows "
                        "but disagree on the column structure. The strongest source-geometry "
                        "interpretation was selected; inspect the retained alternative."
                    ),
                    "source_bbox": copy.deepcopy(primary.get("source_bbox")),
                })
        collapsed.append(primary)

    collapsed.sort(
        key=lambda table: (
            float((table.get("source_bbox") or [0.0, 0.0])[1]),
            float((table.get("source_bbox") or [0.0, 0.0])[0]),
        )
    )
    return collapsed


def _merge_horizontal_table_fragments(
    tables: list[dict[str, Any]],
    page: Any,
) -> list[dict[str, Any]]:
    """Merge complementary left/right fragments of one physically continuous table.

    This is intentionally stricter than ordinary candidate overlap matching:
    fragments must have the same number of rows, matching row baselines and
    header baseline, and nearly touching horizontal source bounds. Two separate
    side-by-side tables with a real gutter or different row rhythm remain apart.
    """
    remaining = [table for table in (tables or []) if isinstance(table, dict)]
    page_width = float(getattr(getattr(page, "rect", None), "width", 600.0) or 600.0)
    maximum_gap = max(7.0, page_width * 0.012)
    merged: list[dict[str, Any]] = []

    def valid_bbox(value: Any) -> tuple[float, float, float, float] | None:
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            box = tuple(float(item) for item in value)
        except (TypeError, ValueError, OverflowError):
            return None
        return box if box[2] > box[0] and box[3] > box[1] else None

    def vertical_match(left: tuple[float, ...], right: tuple[float, ...]) -> bool:
        left_height = max(1.0, left[3] - left[1])
        right_height = max(1.0, right[3] - right[1])
        overlap = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
        overlap_ratio = overlap / min(left_height, right_height)
        center_delta = abs((left[1] + left[3]) / 2.0 - (right[1] + right[3]) / 2.0)
        return overlap_ratio >= 0.72 and center_delta <= max(3.5, min(left_height, right_height) * 0.20)

    while remaining:
        primary = remaining.pop(0)
        changed = True
        while changed:
            changed = False
            primary_box = valid_bbox(primary.get("source_bbox"))
            primary_rows = primary.get("rows") or []
            primary_row_boxes = _table_row_boxes(primary)
            if primary_box is None or len(primary_rows) < 2:
                break
            primary_columns = max(int(primary.get("column_count") or 0), len(primary.get("headers") or []))
            if primary_columns <= 0:
                break
            for candidate_index, candidate in enumerate(remaining):
                if _have_distinct_physical_regions(primary, candidate):
                    continue
                candidate_box = valid_bbox(candidate.get("source_bbox"))
                candidate_rows = candidate.get("rows") or []
                candidate_row_boxes = _table_row_boxes(candidate)
                candidate_columns = max(int(candidate.get("column_count") or 0), len(candidate.get("headers") or []))
                if candidate_box is None or len(candidate_rows) != len(primary_rows) or candidate_columns <= 0:
                    continue
                if not (candidate.get("header_detected") and primary.get("header_detected")):
                    continue
                if primary_columns + candidate_columns > 16:
                    continue
                # The table regions must be nearly contiguous in X; overlap means
                # they are alternate interpretations handled by the other pass.
                if primary_box[0] <= candidate_box[0]:
                    left_box, right_box = primary_box, candidate_box
                    left_table, right_table = primary, candidate
                else:
                    left_box, right_box = candidate_box, primary_box
                    left_table, right_table = candidate, primary
                gap = right_box[0] - left_box[2]
                if gap < -1.5 or gap > maximum_gap:
                    continue
                if not vertical_match(primary_box, candidate_box):
                    continue
                # Header bands must align independently of the item rows.
                left_header = valid_bbox(left_table.get("header_source_bbox")) or (left_box[0], left_box[1], left_box[2], min(left_box[3], left_box[1] + 24.0))
                right_header = valid_bbox(right_table.get("header_source_bbox")) or (right_box[0], right_box[1], right_box[2], min(right_box[3], right_box[1] + 24.0))
                if not vertical_match(left_header, right_header):
                    continue
                if len(primary_row_boxes) != len(primary_rows) or len(candidate_row_boxes) != len(candidate_rows):
                    continue
                if not all(
                    left_row is not None and right_row is not None and vertical_match(
                        tuple(float(value) for value in left_row),
                        tuple(float(value) for value in right_row),
                    )
                    for left_row, right_row in zip(primary_row_boxes, candidate_row_boxes)
                ):
                    continue

                left_headers = list(left_table.get("headers") or [])
                right_headers = list(right_table.get("headers") or [])
                left_rows = [list(row or []) for row in (left_table.get("rows") or [])]
                right_rows = [list(row or []) for row in (right_table.get("rows") or [])]
                left_width = max(int(left_table.get("column_count") or 0), len(left_headers))
                right_width = max(int(right_table.get("column_count") or 0), len(right_headers))
                for row in left_rows:
                    row.extend([""] * max(0, left_width - len(row)))
                for row in right_rows:
                    row.extend([""] * max(0, right_width - len(row)))

                # Compose the merged table in physical left-to-right order.
                target = left_table
                other = right_table
                target["headers"] = left_headers + right_headers
                left_header_rows = left_table.get("header_rows") or [left_headers]
                right_header_rows = right_table.get("header_rows") or [right_headers]
                def normalized_header_rows(source_rows: Any, width: int, fallback: list[str]) -> list[list[str]]:
                    rows_value = source_rows if isinstance(source_rows, list) and source_rows else [fallback]
                    normalized: list[list[str]] = []
                    for source_row in rows_value:
                        values = list(source_row) if isinstance(source_row, (list, tuple)) else []
                        values = [str(value or "") for value in values[:width]]
                        values.extend([""] * max(0, width - len(values)))
                        normalized.append(values)
                    return normalized or [[""] * width]

                left_header_rows = normalized_header_rows(left_header_rows, left_width, left_headers)
                right_header_rows = normalized_header_rows(right_header_rows, right_width, right_headers)
                header_row_count = max(len(left_header_rows), len(right_header_rows))
                target["header_rows"] = [
                    list(left_header_rows[row_index] if row_index < len(left_header_rows) else [""] * left_width)
                    + list(right_header_rows[row_index] if row_index < len(right_header_rows) else [""] * right_width)
                    for row_index in range(header_row_count)
                ]
                target["rows"] = [left_row + right_row for left_row, right_row in zip(left_rows, right_rows)]
                target["column_count"] = left_width + right_width
                target["row_count"] = len(target["rows"])
                target["source_bbox"] = [
                    min(left_box[0], right_box[0]),
                    min(left_box[1], right_box[1]),
                    max(left_box[2], right_box[2]),
                    max(left_box[3], right_box[3]),
                ]
                left_geometry_rows = _table_row_boxes(left_table)
                right_geometry_rows = _table_row_boxes(right_table)
                target["row_source_bboxes"] = [
                    [
                        min(float(left_row[0]), float(right_row[0])),
                        min(float(left_row[1]), float(right_row[1])),
                        max(float(left_row[2]), float(right_row[2])),
                        max(float(left_row[3]), float(right_row[3])),
                    ]
                    for left_row, right_row in zip(left_geometry_rows, right_geometry_rows)
                    if left_row is not None and right_row is not None
                ]
                left_header_bbox = valid_bbox(left_table.get("header_source_bbox"))
                right_header_bbox = valid_bbox(right_table.get("header_source_bbox"))
                if left_header_bbox and right_header_bbox:
                    target["header_source_bbox"] = [
                        min(left_header_bbox[0], right_header_bbox[0]),
                        min(left_header_bbox[1], right_header_bbox[1]),
                        max(left_header_bbox[2], right_header_bbox[2]),
                        max(left_header_bbox[3], right_header_bbox[3]),
                    ]
                target["header_source_bboxes"] = [
                    list(box) for box in (
                        list(left_table.get("header_source_bboxes") or [])
                        + list(right_table.get("header_source_bboxes") or [])
                    ) if valid_bbox(box)
                ]

                def concat_row_metadata(key: str) -> None:
                    left_values = left_table.get(key)
                    right_values = right_table.get(key)
                    if not isinstance(left_values, list) and not isinstance(right_values, list):
                        return
                    left_values = left_values if isinstance(left_values, list) else [[] for _ in target["rows"]]
                    right_values = right_values if isinstance(right_values, list) else [[] for _ in target["rows"]]
                    combined = []
                    for row_index in range(len(target["rows"])):
                        left_value = left_values[row_index] if row_index < len(left_values) else []
                        right_value = right_values[row_index] if row_index < len(right_values) else []
                        left_list = list(left_value) if isinstance(left_value, (list, tuple)) else []
                        right_list = list(right_value) if isinstance(right_value, (list, tuple)) else []
                        if key in {"row_continuations", "row_continuation_evidence"}:
                            shifted_records = []
                            for record in right_list:
                                if isinstance(record, dict):
                                    shifted = dict(record)
                                    try:
                                        shifted["column_index"] = int(shifted.get("column_index") or 0) + left_width
                                    except (TypeError, ValueError, OverflowError):
                                        pass
                                    shifted_records.append(shifted)
                                else:
                                    shifted_records.append(record)
                            right_list = shifted_records
                        combined.append(left_list + right_list)
                    target[key] = combined

                for key in ("row_continuations", "row_continuation_evidence", "cell_source_bboxes", "cell_ocr_data", "cell_word_evidence"):
                    concat_row_metadata(key)
                target_header_cells = []
                for cell in left_table.get("header_cells") or []:
                    if isinstance(cell, dict):
                        target_header_cells.append(dict(cell))
                for cell in right_table.get("header_cells") or []:
                    if isinstance(cell, dict):
                        shifted = dict(cell)
                        shifted["column"] = int(shifted.get("column") or 0) + left_width
                        target_header_cells.append(shifted)
                target["header_cells"] = target_header_cells
                left_context = left_table.get("context_rows") or []
                right_context = right_table.get("context_rows") or []
                combined_context = [dict(item) for item in left_context if isinstance(item, dict)]
                for item in right_context:
                    if not isinstance(item, dict):
                        continue
                    shifted = dict(item)
                    if shifted.get("column_index") is not None:
                        try:
                            shifted["column_index"] = int(shifted["column_index"]) + left_width
                        except (TypeError, ValueError, OverflowError):
                            pass
                    combined_context.append(shifted)
                target["context_rows"] = combined_context
                left_bounds = left_table.get("column_source_bounds") or []
                right_bounds = right_table.get("column_source_bounds") or []
                if len(left_bounds) == left_width and len(right_bounds) == right_width:
                    target["column_source_bounds"] = list(left_bounds) + list(right_bounds)
                target["source_candidate_count"] = int(primary.get("source_candidate_count") or 1) + int(candidate.get("source_candidate_count") or 1)
                target["horizontal_fragment_reconciliation"] = {
                    "status": "merged",
                    "reason": "matching_header_and_row_baselines_with_contiguous_source_bounds",
                    "fragment_count": 2,
                }
                target["detection_confidence"] = min(
                    0.99,
                    max(float(primary.get("detection_confidence") or 0.0), float(candidate.get("detection_confidence") or 0.0)) + 0.03,
                )
                remaining.pop(candidate_index)
                primary = target
                changed = True
                break
        merged.append(primary)
    return merged


def _reconcile_overlapping_row_fragments(
    tables: list[dict[str, Any]],
    page: Any,
    visual_lines: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Reconcile alternate table interpretations using source-row evidence.

    Native line detection can report a complete header-plus-first-row block and
    then each later body row as a separate table. A geometry reconstruction may
    independently cover the full table. This pass uses row-level bbox overlap
    plus text-token coverage to merge the fragments into the most complete
    candidate, preserving richer native column layouts and discarding only
    candidates proven to describe the same physical rows.
    """
    candidates = [table for table in (tables or []) if isinstance(table, dict)]
    if len(candidates) < 2:
        return candidates
    candidates = _merge_horizontal_table_fragments(candidates, page)
    if len(candidates) < 2:
        return candidates

    def table_rank(table: dict[str, Any]) -> tuple[int, int, int, int, float]:
        rows = table.get("rows") or []
        count = int(table.get("row_count") or len(rows))
        headers = table.get("headers") or []
        return (
            count,
            int(bool(table.get("header_detected"))),
            int(table.get("column_count") or len(headers)),
            sum(bool(_clean_cell(value)) for row in rows for value in (row or [])),
            float(table.get("detection_confidence") or 0.0),
        )

    ordered = sorted(candidates, key=table_rank, reverse=True)
    retained: list[dict[str, Any]] = []
    consumed_ids: set[int] = set()

    for primary in ordered:
        if id(primary) in consumed_ids:
            continue
        primary_rows = primary.get("rows") or []
        primary_count = int(primary.get("row_count") or len(primary_rows))
        if primary_count < 2:
            retained.append(primary)
            continue

        primary_boxes = _table_row_boxes(primary)
        matched_fragments: list[tuple[dict[str, Any], list[tuple[int, int, float]]]] = []
        for fragment in ordered:
            if fragment is primary or id(fragment) in consumed_ids:
                continue
            if _have_distinct_physical_regions(primary, fragment):
                continue
            fragment_rows = fragment.get("rows") or []
            fragment_count = int(fragment.get("row_count") or len(fragment_rows))
            if fragment_count < 1 or fragment_count >= primary_count:
                continue
            fragment_boxes = _table_row_boxes(fragment)
            row_matches: list[tuple[int, int, float]] = []
            for fragment_index, (fragment_row, fragment_box) in enumerate(zip(fragment_rows, fragment_boxes)):
                if fragment_box is None:
                    continue
                match = _find_matching_table_row(fragment_row, fragment_box, primary)
                if match is not None:
                    primary_index, score = match
                    row_matches.append((fragment_index, primary_index, score))
            if len(row_matches) == fragment_count:
                matched_fragments.append((fragment, row_matches))

        if not matched_fragments:
            retained.append(primary)
            continue

        # Preserve how many independent detector candidates contributed to the
        # reconciled table. This is provenance, not a count of extra output rows.
        source_candidate_count = int(primary.get("source_candidate_count") or 1)
        source_candidate_count += len(matched_fragments)
        primary["source_candidate_count"] = source_candidate_count
        primary["merged_fragment_count"] = len(primary_rows) if (primary_rows := primary.get("rows") or []) else 0

        # Promote a richer source header only when its body row is independently
        # matched to the same primary table. This recovers split logical columns
        # such as a separately observed quantity/unit pair without guessing from
        # header names.
        for fragment, matches in matched_fragments:
            fragment_headers = fragment.get("headers") or []
            primary_headers = primary.get("headers") or []
            if (
                fragment.get("header_detected")
                and len(fragment_headers) > len(primary_headers)
                and fragment.get("header_cells")
            ):
                # A header-only/one-row native candidate can carry more precise
                # column geometry than a page-wide geometry reconstruction.
                for key in (
                    "headers", "header_rows", "header_cells", "header_detected",
                    "header_source", "header_source_bbox", "header_source_bboxes",
                ):
                    if key in fragment:
                        primary[key] = fragment[key]

            primary_rows = primary.get("rows") or []
            primary_row_boxes = primary.get("row_source_bboxes") or []
            fragment_rows = fragment.get("rows") or []
            fragment_boxes = fragment.get("row_source_bboxes") or []
            for fragment_index, primary_index, _score in matches:
                if fragment_index >= len(fragment_rows) or primary_index >= len(primary_rows):
                    continue
                fragment_row = list(fragment_rows[fragment_index] or [])
                current_row = list(primary_rows[primary_index] or [])
                fragment_populated = sum(bool(_clean_cell(value)) for value in fragment_row)
                current_populated = sum(bool(_clean_cell(value)) for value in current_row)
                if (
                    len(fragment_row) > len(current_row)
                    or (len(fragment_row) == len(current_row) and fragment_populated > current_populated)
                ):
                    primary_rows[primary_index] = fragment_row
                # Keep the narrow anchor row, not the expanded geometry band,
                # so the text between this row and the next anchor can be
                # assigned to the correct source cell below.
                if fragment_index < len(fragment_boxes) and fragment_boxes[fragment_index] is not None:
                    while len(primary_row_boxes) < len(primary_rows):
                        primary_row_boxes.append(None)
                    primary_row_boxes[primary_index] = fragment_boxes[fragment_index]
            primary["rows"] = primary_rows
            primary["row_source_bboxes"] = primary_row_boxes
            consumed_ids.add(id(fragment))

        # Some PDFs expose a single physical table as a header plus a partial
        # geometry reconstruction and then one-row native fragments below it.
        # Continue the table only when the row shape and horizontal source grid
        # match, no new header starts in between, and multiline text occupies a
        # consistent wide column in the gap. This avoids relying on a fixed
        # maximum vertical gap and does not merge unrelated tables merely
        # because they happen to have a similar width.
        primary_rows = primary.get("rows") or []
        primary_row_boxes = primary.get("row_source_bboxes") or []
        primary_width = max(
            int(primary.get("column_count") or 0),
            len(primary.get("headers") or []),
        )
        primary_bbox = primary.get("source_bbox")
        for fragment in ordered:
            if fragment is primary or id(fragment) in consumed_ids:
                continue
            if _have_distinct_physical_regions(primary, fragment):
                continue
            fragment_rows = fragment.get("rows") or []
            fragment_count = int(fragment.get("row_count") or len(fragment_rows))
            if fragment_count != 1 or fragment.get("header_detected"):
                continue
            if primary_width < 2 or int(fragment.get("column_count") or 0) != primary_width:
                continue
            fragment_bbox = fragment.get("source_bbox")
            if _horizontal_source_overlap_ratio(primary_bbox, fragment_bbox) < 0.92:
                continue
            fragment_boxes = _table_row_boxes(fragment)
            if not fragment_boxes or fragment_boxes[0] is None:
                continue
            fragment_box = tuple(float(value) for value in fragment_boxes[0])
            valid_primary_boxes = [
                tuple(float(value) for value in box)
                for box in primary_row_boxes
                if isinstance(box, (list, tuple)) and len(box) == 4
            ]
            if not valid_primary_boxes:
                continue
            previous_box = max(valid_primary_boxes, key=lambda box: box[1])
            if fragment_box[1] <= previous_box[3]:
                continue
            if _row_occupancy_similarity(primary_rows, fragment_rows[0], primary_width) < 0.72:
                continue
            if _has_intervening_source_header(
                ordered, primary, fragment, previous_box[3], fragment_box[1],
            ):
                continue
            row_tops = sorted(box[1] for box in valid_primary_boxes)
            row_steps = [right - left for left, right in zip(row_tops, row_tops[1:]) if right > left]
            if row_steps:
                row_steps.sort()
                median_step = row_steps[len(row_steps) // 2]
            else:
                median_step = max(18.0, previous_box[3] - previous_box[1])
            max_gap = max(48.0, median_step * 2.4)
            gap = fragment_box[1] - previous_box[3]
            if gap > max_gap:
                continue
            if gap > max(8.0, median_step * 0.55) and not _continuation_lines_support_fragment(
                primary, previous_box, fragment_box, visual_lines,
            ):
                continue
            fragment_row = list(fragment_rows[0] or [])
            if len(fragment_row) < primary_width:
                fragment_row.extend([""] * (primary_width - len(fragment_row)))
            primary_rows.append(fragment_row)
            primary_row_boxes.append(list(fragment_box))
            consumed_ids.add(id(fragment))
            if isinstance(primary_bbox, (list, tuple)) and len(primary_bbox) == 4:
                primary_bbox = [
                    float(primary_bbox[0]), float(primary_bbox[1]),
                    float(primary_bbox[2]), max(float(primary_bbox[3]), fragment_box[3]),
                ]
                primary["source_bbox"] = primary_bbox

        primary["rows"] = primary_rows
        primary["row_source_bboxes"] = primary_row_boxes
        primary["row_count"] = len(primary.get("rows") or [])
        primary["column_count"] = max(
            len(primary.get("headers") or []),
            max((len(row) for row in (primary.get("rows") or []) if isinstance(row, (list, tuple))), default=0),
        )
        primary["row_reconciliation"] = "source_row_geometry_and_content"
        retained.append(primary)

    for table in ordered:
        if id(table) not in consumed_ids and table not in retained:
            retained.append(table)

    retained.sort(
        key=lambda table: (
            float((table.get("source_bbox") or [0.0, 0.0])[1]),
            float((table.get("source_bbox") or [0.0, 0.0])[0]),
        )
    )
    return _collapse_complete_same_region_candidates(retained)
