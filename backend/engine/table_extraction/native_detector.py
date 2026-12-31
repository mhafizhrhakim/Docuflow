"""Native PDF table detection and reconstruction helpers.

The detector owns PyMuPDF ruled-table candidate extraction, native cell/header
layout reconstruction, and form-prefix preservation. Dependencies are
injected by the legacy facade so existing helper overrides remain effective.
"""
from __future__ import annotations

from bisect import bisect_left
import re
from statistics import median
from typing import Any, Callable, Mapping

from backend.engine.table_extraction.open_rows import whole_words_in_row
from backend.engine.table_extraction.text_utils import next_in_sequence, row_number_value

NATIVE_DETECTOR_HELPER_NAMES: tuple[str, ...] = (
    "_bbox_overlap_ratio",
    "_clean_rows",
    "logger",
    "_candidate_header_records",
    "_is_probable_column_header_line",
    "_normalize_header_label",
    "_is_numeric_token",
    "_effective_candidate_column_count",
    "_find_header_index",
    "_is_alternating_label_value_grid_candidate",
    "_looks_like_label_value_region",
    "_looks_like_sparse_form_band",
    "_row_population_threshold",
    "page_height_from_bbox",
    "_clean_cell",
    "_cell_area",
    "_cluster_boundaries",
)

def _with_whole_words(raw_rows: list[list[Any]], grid_rows: list[Any], words: list[Any]) -> list[list[Any]]:
    """The rows of a ruled grid without words cut in two by a column rule (v2.42)."""
    result = []
    for index, raw_row in enumerate(raw_rows):
        cells = list(getattr(grid_rows[index], "cells", None) or []) if index < len(grid_rows) else []
        boxes = [tuple(float(value) for value in cell) if cell else None for cell in cells]
        result.append((whole_words_in_row(raw_row, boxes, words) if len(boxes) == len(raw_row) else None) or raw_row)
    return result


def _text_columns_cut_words(
    page: Any,
    bbox: tuple[float, ...],
    cell_bboxes: list[list[tuple[float, ...] | None]],
) -> bool:
    """True when the candidate's inner column edges split printed words."""
    if len(bbox) != 4:
        return False
    x0, y0, x1, y1 = bbox
    edges: set[float] = set()
    for row in cell_bboxes:
        for cell in row:
            if cell and len(cell) == 4:
                for edge in (float(cell[0]), float(cell[2])):
                    if x0 + 1.0 < edge < x1 - 1.0:
                        edges.add(round(edge, 1))
    if not edges:
        return False
    try:
        words = page.get_text("words")
    except Exception:
        return False
    inside = 0
    cut = 0
    for word in words:
        wx0, wy0, wx1, wy1 = (float(value) for value in word[:4])
        middle_y = (wy0 + wy1) / 2.0
        if not (x0 <= wx0 and wx1 <= x1 and y0 <= middle_y <= y1):
            continue
        inside += 1
        if any(wx0 + 2.0 < edge < wx1 - 2.0 for edge in edges):
            cut += 1
    return cut >= 3 or (cut >= 2 and cut * 10 >= inside)


def build_native_detector(helpers: Mapping[str, Any]) -> dict[str, Callable[..., Any]]:
    """Bind native detector routines to the current facade dependencies.

    Binding at call time preserves tests and integrations that monkeypatch
    helper functions on ``table_extractor`` while keeping this module free of
    imports from the large compatibility facade.
    """
    missing = [name for name in NATIVE_DETECTOR_HELPER_NAMES if name not in helpers]
    if missing:
        raise ValueError("Missing native detector dependencies: " + ", ".join(missing))
    _bbox_overlap_ratio = helpers['_bbox_overlap_ratio']
    _clean_rows = helpers['_clean_rows']
    logger = helpers['logger']
    _candidate_header_records = helpers['_candidate_header_records']
    _is_probable_column_header_line = helpers['_is_probable_column_header_line']
    _normalize_header_label = helpers['_normalize_header_label']
    _is_numeric_token = helpers['_is_numeric_token']
    _effective_candidate_column_count = helpers['_effective_candidate_column_count']
    _find_header_index = helpers['_find_header_index']
    _is_alternating_label_value_grid_candidate = helpers['_is_alternating_label_value_grid_candidate']
    _looks_like_label_value_region = helpers['_looks_like_label_value_region']
    _looks_like_sparse_form_band = helpers['_looks_like_sparse_form_band']
    _row_population_threshold = helpers['_row_population_threshold']
    page_height_from_bbox = helpers['page_height_from_bbox']
    _clean_cell = helpers['_clean_cell']
    _cell_area = helpers['_cell_area']
    _cluster_boundaries = helpers['_cluster_boundaries']

    def _native_table_candidates(
        page: Any,
        methods_attempted: list[str],
        methods_failed: list[str],
        *,
        strategies: tuple[str, ...] = ("lines", "text"),
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        seen_bboxes: list[tuple[float, ...]] = []
        page_area = max(1.0, float(page.rect.width) * float(page.rect.height))
        page_words: list[Any] | None = None

        for strategy in strategies:
            methods_attempted.append(strategy)
            try:
                finder = page.find_tables(strategy=strategy)
                for found in (getattr(finder, "tables", []) or []):
                    bbox = tuple(float(value) for value in (getattr(found, "bbox", ()) or ()))
                    if len(bbox) == 4:
                        area_ratio = max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1]) / page_area
                        vertical_ratio = max(0.0, bbox[3] - bbox[1]) / max(1.0, float(page.rect.height))
                    else:
                        area_ratio, vertical_ratio = 1.0, 1.0
                    # Text strategy frequently treats the entire page as a table on
                    # borderless documents. Reject such page-sized candidates and
                    # let the geometric fallback build a narrower item table.
                    if strategy == "text" and (area_ratio >= 0.76 or vertical_ratio >= 0.82):
                        continue
                    if any(
                        _bbox_overlap_ratio(bbox, previous) >= 0.86
                        or (len(bbox) == 4 and len(previous) == 4 and sum(abs(a-b) for a,b in zip(bbox, previous)) <= 6.0)
                        for previous in seen_bboxes
                    ):
                        continue
                    try:
                        raw_rows = found.extract()
                    except Exception:
                        logger.exception("Failed extracting a detected PDF table (%s)", strategy)
                        continue
                    if strategy == "lines":
                        if page_words is None:
                            read_words = getattr(page, "get_text", None)
                            page_words = list(read_words("words") or []) if callable(read_words) else []
                        raw_rows = _with_whole_words(raw_rows or [], getattr(found, "rows", []) or [], page_words)
                    rows = _clean_rows(raw_rows or [])
                    if not rows:
                        continue
                    # Same cells with their printed line breaks kept, for grids
                    # whose cells hold several lines (address / detail boxes).
                    multiline_rows = [
                        ["\n".join(
                            _clean_cell(line) for line in str(cell or "").split("\n") if _clean_cell(line)
                        ) for cell in row]
                        for row in (raw_rows or [])
                    ]
                    row_bboxes: list[tuple[float, ...] | None] = []
                    cell_bboxes: list[list[tuple[float, ...] | None]] = []
                    for row_obj in (getattr(found, "rows", []) or []):
                        row_bbox = getattr(row_obj, "bbox", None)
                        row_bboxes.append(tuple(float(value) for value in row_bbox) if row_bbox and len(row_bbox) == 4 else None)
                        row_cells: list[tuple[float, ...] | None] = []
                        for cell in (getattr(row_obj, "cells", []) or []):
                            row_cells.append(tuple(float(value) for value in cell) if cell and len(cell) == 4 else None)
                        cell_bboxes.append(row_cells)
                    # PyMuPDF should return one row bbox and one cell-geometry row
                    # per extracted row, but keep this robust to version differences.
                    while len(row_bboxes) < len(rows):
                        row_bboxes.append(None)
                    while len(cell_bboxes) < len(rows):
                        cell_bboxes.append([])
                    # A column boundary never runs through the middle of a
                    # printed word in a real table. When the text strategy's
                    # columns cut several words apart ("QUO | TA | TION"),
                    # its columns come from unrelated text, not a table (v2.38).
                    if strategy == "text" and _text_columns_cut_words(page, bbox, cell_bboxes):
                        methods_failed.append("text: columns cut through words")
                        continue
                    seen_bboxes.append(bbox)
                    candidates.append({
                        "bbox": bbox, "rows": rows, "multiline_rows": multiline_rows,
                        "row_bboxes": row_bboxes[:len(rows)],
                        "cell_bboxes": cell_bboxes[:len(rows)],
                        "strategy": strategy,
                        "column_count": int(getattr(found, "col_count", 0) or 0),
                    })
            except Exception as exc:
                methods_failed.append(f"{strategy}: {type(exc).__name__}: {exc}")
                logger.debug("Native table detection strategy %s failed", strategy, exc_info=True)
        return candidates

    def _horizontal_rule_spans(page: Any) -> list[tuple[float, float, float]]:
        """Return merged horizontal vector rules as ``(y, x0, x1)`` spans."""
        try:
            drawings = page.get_drawings()
        except Exception:
            return []

        segments: list[tuple[float, float, float]] = []
        for drawing in drawings:
            for item in drawing.get("items", []):
                if not item or item[0] != "l" or len(item) < 3:
                    continue
                start, end = item[1], item[2]
                if abs(float(start.y) - float(end.y)) > 0.8:
                    continue
                x0, x1 = sorted((float(start.x), float(end.x)))
                if x1 - x0 >= max(24.0, float(page.rect.width) * 0.04):
                    segments.append(((float(start.y) + float(end.y)) / 2.0, x0, x1))

        by_y: list[list[tuple[float, float, float]]] = []
        for segment in sorted(segments, key=lambda value: (value[0], value[1])):
            if not by_y or abs(segment[0] - by_y[-1][0][0]) > 1.2:
                by_y.append([segment])
            else:
                by_y[-1].append(segment)

        spans: list[tuple[float, float, float]] = []
        for group in by_y:
            y = float(median([segment[0] for segment in group]))
            intervals: list[list[float]] = []
            for _line_y, x0, x1 in sorted(group, key=lambda value: value[1]):
                if not intervals or x0 > intervals[-1][1] + 2.5:
                    intervals.append([x0, x1])
                else:
                    intervals[-1][1] = max(intervals[-1][1], x1)
            spans.extend((y, interval[0], interval[1]) for interval in intervals)
        return spans

    def _extract_ruled_header_only_table(
        page: Any,
        visual_lines: list[dict[str, Any]],
        *,
        header_hint: dict[str, Any] | None = None,
        horizontal_rules: list[tuple[float, float, float]] | None = None,
        header_hint_is_candidate: bool = False,
    ) -> dict[str, Any] | None:
        """Keep a source table whose distributed header is ruled but has no rows.

        This fallback is intentionally limited to native text pages and headers
        bracketed by matching horizontal rules. It records only visible headings;
        it never invents empty item records or a document-specific schema.
        """
        if getattr(page, "ocr_word_count", 0):
            return None

        page_width = float(page.rect.width)
        # The multi-header caller computes page drawings once and shares the
        # resulting rules across every candidate. Direct callers retain the
        # original standalone behavior.
        rules = horizontal_rules if horizontal_rules is not None else _horizontal_rule_spans(page)
        if len(rules) < 2:
            return None

        # The multi-header caller passes a candidate selected from this exact
        # visual_lines collection. Re-scanning every visual line to rediscover
        # the same candidate for each hint made the fallback
        # O(header_candidates × page_lines). Standalone compatibility callers
        # that provide an arbitrary hint retain the original candidate-match
        # validation unless they explicitly mark the hint as prevalidated.
        if header_hint is None:
            candidates = _candidate_header_records(visual_lines, page_width)
        elif header_hint_is_candidate:
            candidates = [header_hint]
        else:
            hint_y = float(header_hint.get("y", 0.0))
            hint_x0 = float(header_hint.get("x0", 0.0))
            hint_x1 = float(header_hint.get("x1", 0.0))
            candidates = [
                candidate
                for candidate in _candidate_header_records(visual_lines, page_width)
                if abs(float(candidate.get("y", 0.0)) - hint_y) <= 1.5
                and max(
                    0.0,
                    min(float(candidate.get("x1", 0.0)), hint_x1)
                    - max(float(candidate.get("x0", 0.0)), hint_x0),
                )
                / max(
                    1.0,
                    min(
                        hint_x1 - hint_x0,
                        float(candidate.get("x1", 0.0)) - float(candidate.get("x0", 0.0)),
                    ),
                ) >= 0.90
            ]
        bracketed: list[tuple[float, dict[str, Any], tuple[float, float, float], tuple[float, float, float]]] = []
        for candidate in candidates:
            runs = candidate["runs"]
            if len(runs) < 3 or not _is_probable_column_header_line({"runs": runs}):
                continue
            if float(candidate.get("coverage") or 0.0) < 0.25:
                continue
            header_top = min(float(run["y0"]) for run in runs)
            header_bottom = max(float(run["y1"]) for run in runs)
            header_x0 = min(float(run["x0"]) for run in runs)
            header_x1 = max(float(run["x1"]) for run in runs)

            top_rules = [
                rule for rule in rules
                if 0.0 <= header_top - rule[0] <= 24.0
                and rule[1] <= header_x0 + 4.0
                and rule[2] >= header_x1 - 4.0
            ]
            bottom_rules = [
                rule for rule in rules
                if -3.0 <= rule[0] - header_bottom <= 20.0
                and rule[1] <= header_x0 + 4.0
                and rule[2] >= header_x1 - 4.0
            ]
            for top_rule in top_rules:
                for bottom_rule in bottom_rules:
                    band_height = bottom_rule[0] - top_rule[0]
                    if not 8.0 <= band_height <= 48.0:
                        continue
                    overlap = max(0.0, min(top_rule[2], bottom_rule[2]) - max(top_rule[1], bottom_rule[1]))
                    shortest = max(1.0, min(top_rule[2] - top_rule[1], bottom_rule[2] - bottom_rule[1]))
                    if overlap / shortest < 0.92:
                        continue
                    score = (
                        float(candidate["coverage"]) * 10.0
                        + len(runs)
                        - abs(header_top - top_rule[0]) * 0.1
                        - abs(bottom_rule[0] - header_bottom) * 0.1
                    )
                    bracketed.append((score, candidate, top_rule, bottom_rule))

        if not bracketed:
            return None

        _score, candidate, top_rule, bottom_rule = max(bracketed, key=lambda item: item[0])
        headers = [_normalize_header_label(run["text"]) for run in candidate["runs"]]
        if len(headers) < 3 or sum(bool(value) for value in headers) < 3:
            return None

        header_cells = [
            {
                "row": 0,
                "column": index,
                "text": label,
                "rowspan": 1,
                "colspan": 1,
                "source_bbox": [
                    round(float(run["x0"]), 2), round(float(run["y0"]), 2),
                    round(float(run["x1"]), 2), round(float(run["y1"]), 2),
                ],
            }
            for index, (label, run) in enumerate(zip(headers, candidate["runs"]))
            if label
        ]
        header_bbox = [
            round(min(float(run["x0"]) for run in candidate["runs"]), 2),
            round(min(float(run["y0"]) for run in candidate["runs"]), 2),
            round(max(float(run["x1"]) for run in candidate["runs"]), 2),
            round(max(float(run["y1"]) for run in candidate["runs"]), 2),
        ]
        return {
            "table_index": 1,
            "source_page": int(getattr(page, "number", 0)) + 1,
            "table_role": "line_items",
            "layout_type": "item_table",
            "is_source_table": True,
            "headers": headers,
            "header_rows": [headers],
            "header_cells": header_cells,
            "header_detected": True,
            "header_source": "native_ruled_header_only",
            "column_count": len(headers),
            "row_count": 0,
            "rows": [],
            "source_bbox": [
                round(min(top_rule[1], bottom_rule[1]), 2),
                round(top_rule[0], 2),
                round(max(top_rule[2], bottom_rule[2]), 2),
                round(bottom_rule[0], 2),
            ],
            "header_source_bbox": header_bbox,
            "header_source_bboxes": [header_bbox],
            "row_source_bboxes": [],
            "context_rows": [],
            "summary_items": [],
            "metadata_items": [],
            "detection_strategy": "native_ruled_header_only",
            "detection_confidence": 0.78,
        }

    def _extract_ruled_header_only_tables(
        page: Any,
        visual_lines: list[dict[str, Any]],
        existing_tables: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Return independent ruled header-only regions not already covered by data tables."""
        if getattr(page, "ocr_word_count", 0):
            return []
        headers = _candidate_header_records(visual_lines, float(page.rect.width))
        if not headers:
            return []

        # Drawing extraction is a page-level operation. Previously this helper
        # called get_drawings() once per candidate header (often dozens of
        # times on a dense page). Compute the horizontal rules once and reuse
        # them without changing any geometric acceptance thresholds.
        horizontal_rules = _horizontal_rule_spans(page)
        if len(horizontal_rules) < 2:
            return []

        output: list[dict[str, Any]] = []
        for header in headers:
            table = _extract_ruled_header_only_table(
                page,
                visual_lines,
                header_hint=header,
                horizontal_rules=horizontal_rules,
                header_hint_is_candidate=True,
            )
            if table is None:
                continue
            bbox = table.get("source_bbox")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            table_box = tuple(float(value) for value in bbox)
            overlaps_data_region = False
            for existing in existing_tables:
                existing_bbox = existing.get("source_bbox")
                if not isinstance(existing_bbox, (list, tuple)) or len(existing_bbox) != 4:
                    continue
                overlap = _bbox_overlap_ratio(
                    table_box, tuple(float(value) for value in existing_bbox)
                )
                if overlap >= 0.35:
                    overlaps_data_region = True
                    break
            if overlaps_data_region:
                continue
            if any(
                _bbox_overlap_ratio(
                    table_box, tuple(float(value) for value in previous["source_bbox"])
                ) >= 0.72
                for previous in output
                if isinstance(previous.get("source_bbox"), (list, tuple)) and len(previous["source_bbox"]) == 4
            ):
                continue
            output.append(table)
        return output

    def _native_header_layout(
        candidate: dict[str, Any], header_index: int,
    ) -> tuple[list[str], list[int], int, list[list[str]], list[dict[str, Any]]]:
        """Reconstruct logical columns and explicit multi-level header geometry.

        Header names and group spans come from extracted cell geometry. No known
        header vocabulary is used. ``headers`` remains a flattened compatibility
        field, while ``header_rows`` and ``header_cells`` preserve merged groups for
        a faithful frontend rendering.
        """
        rows: list[list[str]] = candidate["rows"]
        cell_rows: list[list[tuple[float, ...] | None]] = candidate.get("cell_bboxes", [])
        row_bboxes: list[tuple[float, ...] | None] = candidate.get("row_bboxes", [])
        if header_index >= len(rows):
            return [], [], header_index + 1, [], []

        header_cells = cell_rows[header_index] if header_index < len(cell_rows) else []
        header_row_bbox = row_bboxes[header_index] if header_index < len(row_bboxes) else None
        is_raster_grid = candidate.get("strategy") == "ocr_raster_grid"
        header_entries: list[dict[str, Any]] = []
        for col_index, raw_label in enumerate(rows[header_index]):
            label = _normalize_header_label(raw_label)
            if not label:
                continue
            bbox = header_cells[col_index] if col_index < len(header_cells) else None
            # Raster-grid candidates have an explicit physical cell lane for each
            # source index. A header label may therefore be retained even if its
            # header-cell bbox is temporarily unavailable. Native PyMuPDF
            # candidates keep the original stricter label+header-geometry rule:
            # their cell arrays can contain merged/structural slots that are not
            # independent logical columns.
            if bbox is None and not is_raster_grid:
                continue
            header_entries.append({"index": col_index, "label": label, "bbox": bbox})

        split_children: dict[int, list[dict[str, Any]]] = {}
        consumed_header_rows: set[int] = set()
        if header_row_bbox is not None:
            header_band_bottom = float(header_row_bbox[3])
            for child_row_index in range(header_index + 1, min(len(rows), header_index + 4)):
                child_row_bbox = row_bboxes[child_row_index] if child_row_index < len(row_bboxes) else None
                if child_row_bbox is None or float(child_row_bbox[1]) >= header_band_bottom - 0.5:
                    break
                child_cells = cell_rows[child_row_index] if child_row_index < len(cell_rows) else []
                child_entries: list[dict[str, Any]] = []
                for col_index, label in enumerate(rows[child_row_index]):
                    label = _normalize_header_label(label)
                    if not label or col_index >= len(child_cells) or child_cells[col_index] is None:
                        continue
                    if len(label) > 32 or _is_numeric_token(label) or not re.search(r"[A-Za-zÀ-ž]", label):
                        continue
                    child_entries.append({"index": col_index, "label": label, "bbox": child_cells[col_index]})

                if len(child_entries) < 2:
                    continue
                for parent in header_entries:
                    pbox = parent["bbox"]
                    # A parent must have header-cell geometry and end above the
                    # lower header band. Missing geometry cannot establish a
                    # merged parent/child relationship.
                    if pbox is None or float(pbox[3]) >= header_band_bottom - 1.0:
                        continue
                    children = [
                        child for child in child_entries
                        if float(child["bbox"][0]) >= float(pbox[0]) - 1.0
                        and float(child["bbox"][2]) <= float(pbox[2]) + 1.0
                        and float(child["bbox"][1]) >= float(pbox[3]) - 1.5
                        and float(child["bbox"][3]) <= header_band_bottom + 1.5
                    ]
                    if len(children) >= 2:
                        split_children[int(parent["index"])] = sorted(children, key=lambda child: float(child["bbox"][0]))
                        consumed_header_rows.add(child_row_index)

        if is_raster_grid:
            # Raster-grid rows are produced directly from detected physical line
            # intervals: source index N is physical lane N. Preserve blank header
            # lanes from that explicit grid, but do not apply this rule to native
            # 'lines'/'text' candidates whose arrays may encode merged cells or
            # PyMuPDF structural placeholders rather than one-to-one columns.
            split_child_indexes = {
                int(child["index"])
                for children in split_children.values()
                for child in children
            }
            represented_indexes = {int(entry["index"]) for entry in header_entries}
            source_column_count = max(
                int(candidate.get("column_count") or 0),
                len(rows[header_index]),
                max((len(row) for row in rows), default=0),
                max((len(row) for row in cell_rows), default=0),
            )
            for col_index in range(source_column_count):
                if col_index in represented_indexes or col_index in split_child_indexes:
                    continue
                raw_label = rows[header_index][col_index] if col_index < len(rows[header_index]) else ""
                if _normalize_header_label(raw_label):
                    continue
                # This slot is backed by the raster detector's explicit lane
                # index/count. Its cell geometry may be absent in an edge case;
                # never fabricate a bbox or a header label.
                bbox = header_cells[col_index] if col_index < len(header_cells) else None
                header_entries.append({"index": col_index, "label": "", "bbox": bbox})

        # Each logical column retains its source column index and parent/child labels.
        logical_columns: list[dict[str, Any]] = []
        for entry in header_entries:
            index = int(entry["index"])
            label = str(entry["label"])
            children = split_children.get(index)
            if children:
                for child in children:
                    logical_columns.append({
                        "x": float(child["bbox"][0]),
                        "label": f"{label} / {child['label']}",
                        "source_index": int(child["index"]),
                        "parent_index": index,
                        "parent_label": label,
                        "child_label": str(child["label"]),
                        "parent_bbox": entry["bbox"],
                        "child_bbox": child["bbox"],
                    })
            else:
                entry_bbox = entry.get("bbox")
                logical_columns.append({
                    "x": float(entry_bbox[0]) if entry_bbox else float(index),
                    "label": label,
                    "source_index": index,
                    "parent_index": index,
                    "parent_label": label,
                    "child_label": None,
                    "parent_bbox": entry_bbox,
                    "child_bbox": None,
                })
        # Raster-grid source indexes are already ordered left-to-right by the
        # detected physical grid edges. Keep that authoritative order even when
        # one cell bbox is missing. Native candidates retain their original
        # geometry-based sorting behavior.
        if is_raster_grid:
            logical_columns.sort(key=lambda item: int(item["source_index"]))
        else:
            logical_columns.sort(key=lambda item: item["x"])

        headers = [str(column["label"]) for column in logical_columns]
        source_indexes = [int(column["source_index"]) for column in logical_columns]
        header_depth = 2 if split_children else 1
        header_rows: list[list[str]] = [[str(column["parent_label"]) for column in logical_columns]]
        if header_depth == 2:
            header_rows.append([str(column["child_label"] or "") for column in logical_columns])

        structured_cells: list[dict[str, Any]] = []
        handled_parent_indexes: set[int] = set()
        for logical_index, column in enumerate(logical_columns):
            parent_index = int(column["parent_index"])
            if column["child_label"] is not None:
                if parent_index in handled_parent_indexes:
                    continue
                grouped = [
                    (child_index, child_column)
                    for child_index, child_column in enumerate(logical_columns)
                    if int(child_column["parent_index"]) == parent_index and child_column["child_label"] is not None
                ]
                if not grouped:
                    continue
                start_column = min(child_index for child_index, _ in grouped)
                group_count = len(grouped)
                structured_cells.append({
                    "row": 0,
                    "column": start_column,
                    "text": str(column["parent_label"]),
                    "rowspan": 1,
                    "colspan": group_count,
                    "source_bbox": [round(float(v), 2) for v in column["parent_bbox"]],
                })
                for child_index, child_column in grouped:
                    child_bbox = child_column["child_bbox"]
                    structured_cells.append({
                        "row": 1,
                        "column": child_index,
                        "text": str(child_column["child_label"]),
                        "rowspan": 1,
                        "colspan": 1,
                        "source_bbox": [round(float(v), 2) for v in child_bbox] if child_bbox else None,
                    })
                handled_parent_indexes.add(parent_index)
            else:
                structured_cells.append({
                    "row": 0,
                    "column": logical_index,
                    "text": str(column["parent_label"]),
                    "rowspan": header_depth,
                    "colspan": 1,
                    "source_bbox": [round(float(v), 2) for v in column["parent_bbox"]] if column["parent_bbox"] else None,
                })
        structured_cells.sort(key=lambda item: (int(item["row"]), int(item["column"])))
        data_start = max({header_index, *consumed_header_rows}) + 1
        return headers, source_indexes, data_start, header_rows, structured_cells

    def _build_document_form_table(
        candidate: dict[str, Any],
        header_index: int | None,
        table_index: int,
    ) -> dict[str, Any] | None:
        """Preserve a ruled, form-like prefix before the item header as a table.

        This is layout-based: it does not look for TO, DATE, PORT, invoice number,
        or any vendor-specific field. It requires multiple pre-header rows with
        positioned cell content, and uses those cell rectangles to preserve merged
        cells and rows whose column layout differs from the item table.
        """
        if candidate.get("strategy") != "lines" or header_index is None or header_index < 2:
            return None

        rows = candidate.get("rows", [])
        cell_bboxes = candidate.get("cell_bboxes", [])
        row_bboxes = candidate.get("row_bboxes", [])
        row_payloads: list[dict[str, Any]] = []
        x_edges: list[float] = []

        for row_index in range(min(header_index, len(rows))):
            raw_row = rows[row_index] or []
            geometry_row = cell_bboxes[row_index] if row_index < len(cell_bboxes) else []
            cells: list[dict[str, Any]] = []
            for column_index, raw_value in enumerate(raw_row):
                text = _clean_cell(raw_value)
                if not text:
                    continue
                bbox = geometry_row[column_index] if column_index < len(geometry_row) else None
                if not bbox or len(bbox) != 4:
                    continue
                clean_bbox = tuple(float(value) for value in bbox)
                cells.append({"text": text, "bbox": clean_bbox})

            # PyMuPDF can return the same merged-cell text in both the real cell
            # and a broad overlapping cell from the combined form/item grid. Keep
            # the tighter geometry for duplicate, overlapping text; retain equal
            # text in genuinely separate cells when their boxes do not overlap.
            retained: list[dict[str, Any]] = []
            for cell in sorted(cells, key=lambda item: _cell_area(item["bbox"])):
                duplicate_index = None
                for index, previous in enumerate(retained):
                    if _clean_cell(previous["text"]).casefold() != _clean_cell(cell["text"]).casefold():
                        continue
                    if _bbox_overlap_ratio(previous["bbox"], cell["bbox"]) >= 0.85:
                        duplicate_index = index
                        break
                if duplicate_index is None:
                    retained.append(cell)
            retained.sort(key=lambda item: (item["bbox"][0], item["bbox"][1]))
            if not retained:
                continue

            source_row_bbox = row_bboxes[row_index] if row_index < len(row_bboxes) else None
            row_bbox_list = [round(float(value), 2) for value in source_row_bbox] if source_row_bbox else None
            for cell in retained:
                x_edges.extend([float(cell["bbox"][0]), float(cell["bbox"][2])])
            row_payloads.append({"cells": retained, "source_bbox": row_bbox_list})

        # A single line of key/value text is not enough evidence to classify the
        # prefix as a separate table. Require multiple rows and multiple occupied
        # cells across at least two of those rows.
        multi_cell_rows = sum(len(row["cells"]) >= 2 for row in row_payloads)
        if len(row_payloads) < 2 or multi_cell_rows < 2:
            return None

        boundaries = _cluster_boundaries(x_edges)
        if len(boundaries) < 3:
            return None
        column_count = len(boundaries) - 1

        form_rows: list[list[dict[str, Any]]] = []
        flattened_rows: list[list[str]] = []
        row_source_bboxes: list[list[float] | None] = []
        all_cells: list[dict[str, Any]] = []
        for row in row_payloads:
            mapped_cells: list[dict[str, Any]] = []
            flattened = [""] * column_count
            for cell in row["cells"]:
                bbox = cell["bbox"]
                x0, x1 = float(bbox[0]), float(bbox[2])
                start = min(range(len(boundaries)), key=lambda i: abs(boundaries[i] - x0))
                end = min(range(len(boundaries)), key=lambda i: abs(boundaries[i] - x1))
                if abs(boundaries[start] - x0) > 4.0 or abs(boundaries[end] - x1) > 4.0:
                    continue
                start = max(0, min(column_count - 1, start))
                end = max(start + 1, min(column_count, end))
                payload = {
                    "column": start,
                    "colspan": end - start,
                    "text": cell["text"],
                    "source_bbox": [round(float(value), 2) for value in bbox],
                }
                mapped_cells.append(payload)
                if not flattened[start]:
                    flattened[start] = cell["text"]
                else:
                    flattened[start] = f"{flattened[start]} {cell['text']}".strip()
                all_cells.append(cell)
            if not mapped_cells:
                continue
            mapped_cells.sort(key=lambda item: int(item["column"]))
            form_rows.append(mapped_cells)
            flattened_rows.append(flattened)
            row_source_bboxes.append(row["source_bbox"])

        if len(form_rows) < 2:
            return None
        source_bbox = [
            round(min(float(cell["bbox"][0]) for cell in all_cells), 2),
            round(min(float(cell["bbox"][1]) for cell in all_cells), 2),
            round(max(float(cell["bbox"][2]) for cell in all_cells), 2),
            round(max(float(cell["bbox"][3]) for cell in all_cells), 2),
        ]
        return {
            "table_index": table_index,
            "table_role": "document_header",
            "layout_type": "document_form",
            "is_source_table": True,
            "headers": [],
            "header_rows": [],
            "header_cells": [],
            "header_detected": False,
            "header_source": "not_applicable_form_layout",
            "column_count": column_count,
            "row_count": len(form_rows),
            "rows": flattened_rows,
            "form_rows": form_rows,
            "source_bbox": source_bbox,
            "header_source_bbox": None,
            "row_source_bboxes": row_source_bboxes,
            "detection_strategy": "native_ruled_form_prefix",
            "summary_items": [],
            "metadata_items": [],
            "detection_confidence": 0.82,
        }

    def _is_stacked_totals_row(raw_row: list[Any]) -> bool:
        """Label lines next to the same number of amount lines in one row.

        e.g. ["Subtotal\\nTax\\nTotal", "", "100.00\\n10.00\\n110.00"]. An
        address or a long description has no such all-amount companion cell.
        """
        cells = [str(cell or "").strip() for cell in raw_row if str(cell or "").strip()]
        stacks = [[line.strip() for line in cell.split("\n") if line.strip()] for cell in cells]
        amount = re.compile(r"^[(\-]?(?:[A-Za-z$€£¥₹]{0,4}\.?\s?)?\d[\d.,\s]*\)?$")
        amount_stacks = [lines for lines in stacks if len(lines) >= 2 and all(amount.match(line) for line in lines)]
        label_stacks = [
            lines for lines in stacks
            if len(lines) >= 2 and all(re.search(r"[A-Za-zÀ-ž]", line) for line in lines)
        ]
        return any(len(labels) == len(amounts) for labels in label_stacks for amounts in amount_stacks)

    def _lift_header_index(candidate: dict[str, Any], header_index: int) -> int:
        """Start the header at its top band when it spans several printed rows.

        A two-level header ("ORDER QUANTITY" over "Requested | Approved", or
        "LINE" over "NO") is chosen by its lower row because that row has the
        most labels. The row directly above it, touching it, made only of
        short text labels, and with at least one label above an empty slot of
        the chosen row (a label that only exists up there), is part of the same
        header. Starting from it lets the parent/child header logic keep the
        group labels and every column, instead of dropping columns whose label
        sits only in the upper band.
        """
        rows = candidate.get("rows") or []
        row_bboxes = candidate.get("row_bboxes") or []
        while header_index > 0:
            above, current = rows[header_index - 1], rows[header_index]
            above_box = row_bboxes[header_index - 1] if header_index - 1 < len(row_bboxes) else None
            current_box = row_bboxes[header_index] if header_index < len(row_bboxes) else None
            if not above_box or not current_box or abs(float(above_box[3]) - float(current_box[1])) > 2.0:
                break
            labels = [str(cell or "").strip() for cell in above]
            filled = [label for label in labels if label]
            above_cells = (candidate.get("cell_bboxes") or [])[header_index - 1] if header_index - 1 < len(candidate.get("cell_bboxes") or []) else []
            # One label is enough when it is a group cell spanning several
            # lanes ("QUANTITY" over "Ordered | Received").
            spans_lanes = any(
                label and index + 1 < len(above_cells) and above_cells[index + 1] is None
                for index, label in enumerate(labels)
            )
            if not filled or (len(filled) < 2 and not spans_lanes) or any(
                len(label) > 40 or _is_numeric_token(label) or not re.search(r"[A-Za-zÀ-ž]", label)
                for label in filled
            ):
                break
            only_above = any(
                label and (index >= len(current) or not str(current[index] or "").strip())
                for index, label in enumerate(labels)
            )
            if not only_above:
                break
            header_index -= 1
        return header_index

    def _extend_header_down(candidate: dict[str, Any], header_index: int, top: int | None = None) -> int:
        """Last row of a header whose group cells have sub-labels underneath.

        The row directly below the header joins it only when it touches it,
        holds short non-numeric labels, and at least one of those labels sits
        under a slot that has no cell of its own in the header row (a merged
        group cell such as "ORDER QUANTITY" spanning "Requested | Approved").
        Ordinary first data rows never sit under such a span.
        """
        rows = candidate.get("rows") or []
        cells = candidate.get("cell_bboxes") or []
        row_bboxes = candidate.get("row_bboxes") or []
        below = header_index + 1
        if below >= len(rows) or below >= len(cells) or header_index >= len(cells):
            return header_index
        upper_box = row_bboxes[header_index] if header_index < len(row_bboxes) else None
        lower_box = row_bboxes[below] if below < len(row_bboxes) else None
        if not upper_box or not lower_box or abs(float(upper_box[3]) - float(lower_box[1])) > 2.0:
            return header_index
        labels = [str(cell or "").strip() for cell in rows[below]]
        filled = [label for label in labels if label]
        if len(filled) < 2 or any(
            len(label) > 40 or _is_numeric_token(label) or re.search(r"\d{2,}", label)
            or not re.search(r"[A-Za-zÀ-ž]", label)
            for label in filled
        ):
            return header_index
        upper_cells = cells[header_index]
        under_span = any(
            label and index < len(upper_cells) and upper_cells[index] is None
            for index, label in enumerate(labels)
        )
        if not under_span and top is not None and top < header_index:
            # The span can sit higher up: a group label ("ORDER QUANTITY") in
            # an upper header row, a thin unlabeled band in between, and the
            # sub-labels below. Accept when a sub-label sits under a column
            # that is blank in the row above and covered by such a group label
            # (the label itself, or a spanned slot to its right).
            def covered_by_group(column: int) -> bool:
                for row_index in range(top, header_index):
                    row_cells = cells[row_index] if row_index < len(cells) else []
                    row_text = rows[row_index] if row_index < len(rows) else []
                    owner = column
                    while 0 <= owner < len(row_cells) and row_cells[owner] is None:
                        owner -= 1
                    if owner < 0 or owner >= len(row_text):
                        continue
                    if owner != column or any(
                        neighbour < len(row_cells) and row_cells[neighbour] is None
                        for neighbour in (column + 1,)
                    ):
                        if str(row_text[owner] or "").strip():
                            return True
                return False

            upper_text = rows[header_index]
            under_span = sum(
                1 for index, label in enumerate(labels)
                if label and index < len(upper_text) and not str(upper_text[index] or "").strip()
                and covered_by_group(index)
            ) >= 2
        return below if under_span else header_index

    def _compose_stacked_header(
        candidate: dict[str, Any], top: int, bottom: int,
    ) -> tuple[list[str], list[int], int, list[list[str]], list[dict[str, Any]]] | None:
        """Header printed over several physical rows (rows ``top``..``bottom``).

        Every physical column is kept. A label whose cell spans several columns
        (its neighbours have no own cell in that row) becomes a group parent
        with colspan; a column whose label continues on the next row ("LINE"
        over "NO", "UNIT COST" over "(IDR)") is joined top to bottom. The
        flattened ``headers`` stay Excel friendly: "ORDER QUANTITY Requested".
        """
        rows = candidate.get("rows") or []
        cells = candidate.get("cell_bboxes") or []
        band = list(range(top, bottom + 1))
        if any(index >= len(rows) or index >= len(cells) for index in band):
            return None
        width = max(len(rows[index]) for index in band)
        # Owner of each slot per header row: a slot without its own cell box is
        # covered by the nearest cell to its left (a horizontal span).
        owners: list[list[int]] = []
        for index in band:
            row_cells = list(cells[index]) + [None] * (width - len(cells[index]))
            row_owner: list[int] = []
            current = -1
            for column in range(width):
                if row_cells[column] is not None:
                    current = column
                row_owner.append(current if current >= 0 else column)
            owners.append(row_owner)

        def text(row_index: int, column: int) -> str:
            row = rows[row_index]
            return _normalize_header_label(row[column]) if column < len(row) else ""

        flat: list[str] = []
        for column in range(width):
            parts: list[str] = []
            for depth, row_index in enumerate(band):
                label = text(row_index, owners[depth][column])
                if label and (not parts or parts[-1] != label):
                    parts.append(label)
            flat.append(" ".join(parts).strip())
        if sum(bool(label) for label in flat) < 2:
            return None

        header_rows: list[list[str]] = []
        header_cells: list[dict[str, Any]] = []
        for depth, row_index in enumerate(band):
            header_rows.append([text(row_index, owners[depth][column]) for column in range(width)])
            column = 0
            while column < width:
                owner = owners[depth][column]
                span = 1
                while column + span < width and owners[depth][column + span] == owner:
                    span += 1
                label = text(row_index, owner)
                # Same label continuing straight down: one cell with rowspan.
                if depth > 0 and span == 1 and not label:
                    column += span
                    continue
                rowspan = 1
                if span == 1:
                    for deeper in range(depth + 1, len(band)):
                        if text(band[deeper], owners[deeper][column]) == "" and owners[deeper][column] == column:
                            rowspan += 1
                        else:
                            break
                bbox = cells[row_index][owner] if owner < len(cells[row_index]) else None
                header_cells.append({
                    "row": depth, "column": column, "text": label, "rowspan": rowspan, "colspan": span,
                    "source_bbox": [round(float(value), 2) for value in bbox] if bbox else None,
                })
                column += span
        return flat, list(range(width)), bottom + 1, header_rows, header_cells

    def _extract_from_native_candidates(
        candidates: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], float | None]:
        extracted: list[dict[str, Any]] = []
        latest_data_bottom: float | None = None

        for candidate in candidates:
            declared_column_count = int(candidate.get("column_count") or 0)
            effective_column_count = _effective_candidate_column_count(candidate)
            if 0 < effective_column_count < declared_column_count:
                # Trim only universally empty trailing lanes before any header or
                # form classification. Preserve source boxes for the active lanes.
                candidate = dict(candidate)
                candidate["rows"] = [list(row[:effective_column_count]) for row in candidate.get("rows") or []]
                candidate["cell_bboxes"] = [
                    list(row[:effective_column_count]) for row in candidate.get("cell_bboxes") or []
                ]
                candidate["column_count"] = effective_column_count
            rows: list[list[str]] = candidate["rows"]
            if _is_alternating_label_value_grid_candidate(candidate):
                column_count = int(candidate.get("column_count") or max((len(row) for row in rows), default=0))
                normalized_rows = [
                    [_clean_cell(value) for value in list(row[:column_count])]
                    + [""] * max(0, column_count - len(row))
                    for row in rows
                ]
                source_bbox = candidate.get("bbox")
                row_bboxes = candidate.get("row_bboxes") or []
                cell_bboxes = candidate.get("cell_bboxes") or []
                table_payload = {
                    "table_index": len(extracted) + 1,
                    "table_role": "source_grid",
                    "layout_type": "source_grid",
                    "source_grid_kind": "alternating_label_value",
                    "is_source_table": True,
                    "headers": [],
                    "header_rows": [],
                    "header_cells": [],
                    "header_detected": False,
                    "header_source": "not_applicable_source_grid",
                    "column_count": column_count,
                    "row_count": len(normalized_rows),
                    "rows": normalized_rows,
                    "source_bbox": [round(float(value), 2) for value in source_bbox] if source_bbox else None,
                    "row_source_bboxes": [
                        [round(float(value), 2) for value in box] if box else None
                        for box in row_bboxes[:len(normalized_rows)]
                    ],
                    "cell_source_bboxes": [
                        [[round(float(value), 2) for value in box] if box else None for box in row]
                        for row in cell_bboxes[:len(normalized_rows)]
                    ],
                    "context_rows": [],
                    "detection_strategy": candidate.get("strategy", "lines"),
                    "summary_items": [],
                    "metadata_items": [],
                    "detection_confidence": 0.90,
                }
                extracted.append(table_payload)
                if source_bbox and len(source_bbox) == 4:
                    latest_data_bottom = max(latest_data_bottom or float(source_bbox[3]), float(source_bbox[3]))
                continue

            header_index = _find_header_index(rows)
            multiline_rows = candidate.get("multiline_rows") or []
            # Printed line breaks of multi-line cells, keyed by the flattened
            # cell text. Whether they are used is decided at the very end of
            # the pipeline, once the table's final shape and role are known
            # (item tables and merged fragments stay flattened).
            multiline_cell_map = {
                _clean_cell(cell): cell
                for row in multiline_rows for cell in row
                if isinstance(cell, str) and "\n" in cell and _clean_cell(cell)
            } if header_index is None else {}
            if header_index is None:
                data_start = 0
                headers: list[str] = []
                source_indexes: list[int] = []
                header_rows: list[list[str]] = []
                header_cells: list[dict[str, Any]] = []
                header_source = "not_detected_on_page"
                logical_column_count = max(int(candidate["column_count"] or 0), max((len(row) for row in rows), default=0))
            else:
                chosen_header_index = header_index
                header_index = _lift_header_index(candidate, header_index)
                header_bottom = _extend_header_down(candidate, chosen_header_index, header_index)
                stacked = (
                    _compose_stacked_header(candidate, header_index, header_bottom)
                    if header_index < header_bottom else None
                )
                if stacked is not None:
                    headers, source_indexes, data_start, header_rows, header_cells = stacked
                else:
                    header_index = chosen_header_index
                    headers, source_indexes, data_start, header_rows, header_cells = _native_header_layout(candidate, header_index)
                header_source = "detected_in_table_rows"
                if not headers:
                    headers = rows[header_index]
                    source_indexes = list(range(len(headers)))
                    header_rows = [headers]
                    header_cells = [
                        {"row": 0, "column": index, "text": str(label), "rowspan": 1, "colspan": 1, "source_bbox": None}
                        for index, label in enumerate(headers)
                    ]
                    data_start = header_index + 1
                logical_column_count = len(headers)

            if not logical_column_count:
                continue
            threshold = _row_population_threshold(logical_column_count)
            item_rows: list[list[str]] = []
            item_bboxes: list[tuple[float, ...]] = []
            item_bbox_records: list[list[float] | None] = []
            kept_source_rows: list[int] = []
            context_rows: list[dict[str, Any]] = []
            source_boxes: list[tuple[float, ...]] = []
            header_bbox_records = [
                box for box in candidate.get("row_bboxes", [])[header_index:data_start]
                if box is not None
            ] if header_index is not None else []
            header_source_bbox = None
            header_source_bboxes: list[list[float]] = [
                [round(float(value), 2) for value in box]
                for box in header_bbox_records
            ]
            if header_bbox_records:
                header_source_bbox = [
                    round(min(box[0] for box in header_bbox_records), 2),
                    round(min(box[1] for box in header_bbox_records), 2),
                    round(max(box[2] for box in header_bbox_records), 2),
                    round(max(box[3] for box in header_bbox_records), 2),
                ]
                source_boxes.extend(header_bbox_records)
            elif header_source_bbox is not None:
                header_source_bboxes = [header_source_bbox]
            if header_index is not None and header_index < len(candidate.get("cell_bboxes", [])):
                for cell_index in source_indexes:
                    cell_row = candidate["cell_bboxes"][header_index]
                    if cell_index < len(cell_row) and cell_row[cell_index] is not None:
                        source_boxes.append(cell_row[cell_index])

            # A banner printed above the header inside the same ruled grid
            # ("Equipment Section ... Serial #: 232907") describes the first
            # section. Keep it as a positioned section heading instead of
            # dropping everything above the header.
            if header_index is not None:
                pre_row_boxes = candidate.get("row_bboxes") or []
                for pre_index in range(0, header_index):
                    pre_row = rows[pre_index]
                    pre_populated = [cell for cell in pre_row if cell and str(cell).strip()]
                    pre_box = pre_row_boxes[pre_index] if pre_index < len(pre_row_boxes) else None
                    if (
                        len(pre_populated) == 1 and pre_box
                        and re.search(r"[A-Za-zÀ-ž]", str(pre_populated[0]))
                    ):
                        context_rows.append({
                            "type": "possible_section_heading",
                            "cells": pre_row,
                            "text": " ".join(str(cell) for cell in pre_row if cell).strip(),
                            "source_bbox": [round(float(value), 2) for value in pre_box],
                        })

            entry_rows = _rows_with_blank_repeats(candidate, source_indexes, data_start, threshold)
            sparse_numbered_rows: list[tuple[int, list[str], Any, list[str]]] = []
            sparse_context_entry: dict[int, int] = {}
            for index in range(data_start, len(rows)):
                raw_row = rows[index]
                if source_indexes:
                    row = [raw_row[cell_index] if cell_index < len(raw_row) else "" for cell_index in source_indexes]
                else:
                    row = raw_row
                row_bbox = candidate["row_bboxes"][index] if index < len(candidate["row_bboxes"]) else None
                normalized_row = [_normalize_header_label(cell).casefold() for cell in raw_row]
                normalized_header_rows = {
                    tuple(_normalize_header_label(cell).casefold() for cell in header_row)
                    for header_row in (candidate["rows"][header_index:header_index + 1] if header_index is not None else [])
                }
                if normalized_row and tuple(normalized_row) in normalized_header_rows:
                    context_rows.append({
                        "type": "repeated_header",
                        "cells": raw_row,
                        "text": " ".join(cell for cell in raw_row if cell).strip(),
                        "source_bbox": [round(float(value), 2) for value in row_bbox] if row_bbox else None,
                    })
                    continue

                # PyMuPDF may shift a populated cell into an otherwise empty source
                # column when a neighbouring cell is absent. Recover it only when
                # its horizontal geometry substantially overlaps a detected header
                # cell whose corresponding value is empty.
                if source_indexes and row_bbox and index < len(candidate.get("cell_bboxes", [])):
                    row_cells = candidate["cell_bboxes"][index]
                    source_header_cells = candidate.get("cell_bboxes", [])[header_index] if header_index is not None and header_index < len(candidate.get("cell_bboxes", [])) else []
                    used_source_indexes = set(source_indexes)
                    for source_cell_index, source_text in enumerate(raw_row):
                        if source_cell_index in used_source_indexes or not _clean_cell(source_text).strip():
                            continue
                        source_box = row_cells[source_cell_index] if source_cell_index < len(row_cells) else None
                        if source_box is None:
                            continue
                        best_target: tuple[float, int] | None = None
                        for output_index, header_source_index in enumerate(source_indexes):
                            if output_index >= len(row) or row[output_index]:
                                continue
                            header_box = source_header_cells[header_source_index] if header_source_index < len(source_header_cells) else None
                            if header_box is None:
                                continue
                            overlap = max(0.0, min(float(source_box[2]), float(header_box[2])) - max(float(source_box[0]), float(header_box[0])))
                            denominator = max(1.0, min(float(source_box[2]) - float(source_box[0]), float(header_box[2]) - float(header_box[0])))
                            ratio = overlap / denominator
                            if ratio >= 0.72 and (best_target is None or ratio > best_target[0]):
                                best_target = (ratio, output_index)
                        if best_target is not None:
                            row[best_target[1]] = _clean_cell(source_text)
                populated = [cell for cell in row if cell and cell.strip()]
                sparse_number = len(populated) < threshold and index not in entry_rows and bool(row) and row_number_value(row[0]) is not None
                if sparse_number:
                    # v2.33: a numbered row with few filled cells (an empty
                    # weekend line, "3 | x | x | Izin Sakit") is decided after
                    # the loop by the row numbering, not dropped as a footer.
                    # Its usual context entry is kept until then.
                    sparse_numbered_rows.append((index, row, row_bbox, raw_row))
                    sparse_context_entry[index] = len(context_rows)
                if len(populated) < threshold and index not in entry_rows:
                    if row_bbox and any(re.search(r"[A-Za-zÀ-ž]", cell) for cell in populated):
                        context = {
                            "type": "possible_section_heading" if len(populated) == 1 else "unclassified_context",
                            "cells": raw_row,
                            "text": " ".join(cell for cell in raw_row if cell).strip(),
                            "source_bbox": [round(float(value), 2) for value in row_bbox],
                        }
                        if len(populated) == 1 and not item_rows and header_index is not None:
                            # v2.42: a printed row with only a description, right
                            # under the header, can be the end of the last item
                            # of the previous page. The document pass decides.
                            column = next(position for position, cell in enumerate(row) if cell and cell.strip())
                            source_column = source_indexes[column] if source_indexes else column
                            printed = multiline_rows[index] if index < len(multiline_rows) else []
                            lines = str(printed[source_column] if source_column < len(printed) else "").splitlines()
                            context["above_first_item"] = True
                            context["column_index"] = column
                            context["line_count"] = max(1, sum(bool(line.strip()) for line in lines))
                        context_rows.append(context)
                    continue
                if row_bbox:
                    row_height = max(0.0, row_bbox[3] - row_bbox[1])
                    # A tall row is normal for multi-line cells (addresses, long
                    # descriptions). Only a stacked totals footer -- label lines
                    # beside the same number of amount lines in one row -- is
                    # kept out of the item rows, and it is preserved as context
                    # rather than discarded.
                    if (
                        row_height > max(45.0, page_height_from_bbox(candidate["bbox"]) * 0.14)
                        and _is_stacked_totals_row(raw_row)
                    ):
                        context_rows.append({
                            "type": "stacked_totals_context",
                            "cells": raw_row,
                            "text": " ".join(cell for cell in raw_row if cell).strip(),
                            "source_bbox": [round(float(value), 2) for value in row_bbox],
                        })
                        continue
                    item_bboxes.append(row_bbox)
                    item_bbox_records.append([round(float(value), 2) for value in row_bbox])
                    source_boxes.append(row_bbox)
                else:
                    item_bbox_records.append(None)
                item_rows.append(row)
                kept_source_rows.append(index)

            order_key: dict[Any, float] = {}
            empty_band_cells: dict[Any, list[Any]] = {}
            output_width = len(source_indexes) if source_indexes else int(logical_column_count or 0)
            for band_number, band in enumerate(candidate.get("empty_bands") or []):
                before_row = int(band.get("before_row", -1))
                if before_row <= data_start or before_row > len(rows) or not output_width:
                    continue
                key = ("empty_band", band_number)
                order_key[key] = before_row - 0.5 + band_number * 1e-4
                band_cells = list(band.get("cell_bboxes") or [])
                empty_band_cells[key] = [
                    band_cells[source_index] if source_index < len(band_cells) else None
                    for source_index in (source_indexes or range(output_width))
                ]
                sparse_numbered_rows.append((key, [""] * output_width, band.get("row_bbox"), [""] * output_width))
            numbering_accepted: set[Any] = set()
            if item_rows and sparse_numbered_rows:
                accepted = _numbered_rows_in_sequence(item_rows, kept_source_rows, sparse_numbered_rows, order_key)
                numbering_accepted = set(accepted)
                drop_context: set[int] = set()
                for index, row, row_bbox, raw_row in sparse_numbered_rows:
                    if index not in accepted:
                        continue
                    sort_value = order_key.get(index, index)
                    position = bisect_left([order_key.get(value, value) for value in kept_source_rows], sort_value)
                    kept_source_rows.insert(position, index)
                    item_rows.insert(position, row)
                    record = [round(float(value), 2) for value in row_bbox] if row_bbox else None
                    item_bbox_records.insert(position, record)
                    if row_bbox:
                        item_bboxes.append(row_bbox)
                        source_boxes.append(row_bbox)
                    entry = sparse_context_entry.get(index) if isinstance(index, int) else None
                    if entry is not None and entry < len(context_rows):
                        entry_text = " ".join(cell for cell in raw_row if cell).strip()
                        if context_rows[entry].get("text") == entry_text:
                            drop_context.add(entry)
                if drop_context:
                    context_rows[:] = [row for position, row in enumerate(context_rows) if position not in drop_context]

            if not item_rows and (candidate.get("open_rows") or {}).get("wrapped_text_only"):
                # v2.42: the sheet only holds the end of the last description.
                index = len(rows) - 1
                raw_row = rows[index]
                item_rows.append(
                    [raw_row[cell_index] if cell_index < len(raw_row) else "" for cell_index in source_indexes]
                    if source_indexes else list(raw_row)
                )
                kept_source_rows.append(index)
                row_bbox = candidate["row_bboxes"][index]
                item_bboxes.append(row_bbox)
                item_bbox_records.append([round(float(value), 2) for value in row_bbox])
                source_boxes.append(row_bbox)
                context_rows[:] = [
                    context for context in context_rows if context.get("type") not in
                    {"possible_section_heading", "unclassified_context"}
                ]
            if not item_rows:
                continue

            bbox = candidate["bbox"]
            data_bottom = max((row_bbox[3] for row_bbox in item_bboxes), default=(bbox[3] if len(bbox) == 4 else None))
            if data_bottom is not None:
                latest_data_bottom = max(latest_data_bottom or data_bottom, data_bottom)
            max_row_count = max((len(row) for row in item_rows), default=0)
            column_count = max(logical_column_count, max_row_count)
            if source_boxes:
                table_source_bbox = [
                    round(min(box[0] for box in source_boxes), 2),
                    round(min(box[1] for box in source_boxes), 2),
                    round(max(box[2] for box in source_boxes), 2),
                    round(max(box[3] for box in source_boxes), 2),
                ]
            else:
                table_source_bbox = [round(value, 2) for value in bbox] if len(bbox) == 4 else None
            table_payload = {
                "table_index": len(extracted) + 1,
                "table_role": "line_items",
                "layout_type": "item_table",
                "is_source_table": True,
                "headers": headers,
                "header_rows": header_rows,
                "header_cells": header_cells,
                "header_detected": bool(headers),
                "header_source": header_source,
                "column_count": column_count,
                "row_count": len(item_rows),
                "rows": item_rows,
                # v2.33: rows kept only because the row numbering proves them
                # (empty or nearly empty); quality scores do not count them.
                "numbering_rows": [
                    position for position, row_index in enumerate(kept_source_rows)
                    if row_index in numbering_accepted
                ],
                "source_bbox": table_source_bbox,
                "header_source_bbox": header_source_bbox,
                "header_source_bboxes": header_source_bboxes,
                "row_source_bboxes": item_bbox_records,
                "cell_source_bboxes": [
                    [
                        [round(float(value), 2) for value in candidate["cell_bboxes"][row_index][source_index]]
                        if isinstance(row_index, int)
                        and row_index < len(candidate.get("cell_bboxes", []))
                        and source_index < len(candidate["cell_bboxes"][row_index])
                        and candidate["cell_bboxes"][row_index][source_index] is not None
                        else None
                        for source_index in (source_indexes or range(column_count))
                    ] if not isinstance(row_index, tuple) else [
                        [round(float(value), 2) for value in box] if box else None
                        for box in empty_band_cells.get(row_index, [])
                    ]
                    # One geometry row per published row, so skipped context
                    # rows never shift the cell boxes of later rows.
                    for row_index in kept_source_rows
                ],
                "context_rows": context_rows,
                "source_multiline_cells": multiline_cell_map,
                "detection_strategy": candidate["strategy"],
                "summary_items": [],
                "metadata_items": [],
                "detection_confidence": round(min(0.97, 0.68 + len(item_rows) * 0.02 + min(logical_column_count, 12) * 0.008), 2),
            }
            _attach_open_row_context(table_payload, candidate.get("open_rows"), source_indexes)
            _attach_value_line_note(table_payload, candidate.get("value_line"), source_indexes, kept_source_rows)
            if _looks_like_label_value_region(table_payload) or _looks_like_sparse_form_band(
                headers, item_rows, logical_column_count
            ):
                table_payload["table_role"] = "document_header"
                table_payload["layout_type"] = "document_form"
                table_payload["is_source_table"] = True

            # If the same ruled region contains a form-like document header before
            # the item-table header, preserve that prefix as its own table-shaped
            # block. PyMuPDF often merges invoice header cells and the line-item
            # grid into one candidate because some border lines are shared. The
            # prefix is therefore not discarded as metadata; it is reconstructed
            # from the actual cell geometry instead of being forced into the item
            # table's column schema.
            form_table = _build_document_form_table(candidate, header_index, len(extracted) + 1)
            if form_table is not None:
                extracted.append(form_table)
                table_payload["table_index"] = len(extracted) + 1
            extracted.append(table_payload)

        return extracted, latest_data_bottom

    return {
        '_native_table_candidates': _native_table_candidates,
        '_horizontal_rule_spans': _horizontal_rule_spans,
        '_extract_ruled_header_only_table': _extract_ruled_header_only_table,
        '_extract_ruled_header_only_tables': _extract_ruled_header_only_tables,
        '_native_header_layout': _native_header_layout,
        '_build_document_form_table': _build_document_form_table,
        '_extract_from_native_candidates': _extract_from_native_candidates,
    }


_CLOSING_LABEL = re.compile(
    r"\b(?:sub\s*-?\s*total|grand\s*total|total|jumlah|sum|dpp|ppn|pph|vat|gst|tax|pajak|disc(?:ount)?|diskon"
    r"|potongan|ongkir|ongkos|freight|shipping|rounding|pembulatan|saldo|balance|carried|brought|terbilang"
    r"|deposit|dp|down\s*payment|net(?:t|to)?|gross|bruto|materai|meterai)\b", re.I,
)
_AMOUNT = re.compile(r"\d{1,3}(?:[.,\s]{1,2}\d{3})+|\d{4,}")


def _rows_with_blank_repeats(
    candidate: dict[str, Any], source_indexes: list[int], data_start: int, threshold: int,
) -> set[int]:
    """Printed rows of a scan with too few filled cells that are entries all the same (v2.47).

    In a register the repeated cells (vendor, invoice number) are often left
    empty or bridged with a bracket: "Kamar tambahan | 740.000". Such a row
    has too few cells to count as an item and its amount disappeared from the
    table. It is an entry when it is as high as the other rows, uses the text
    and the amount column the full rows use, does not read as a total, and the
    table has at least two of them.

    A pre-printed form with many equal lines and no item numbers goes further:
    every written line is an entry there, also one with a single cell (the
    second half of a long name, a corrected amount, a date), because the lines
    are the rows. Marks in the signature column alone do not make an entry.
    """
    if candidate.get("strategy") != "ocr_raster_grid" or candidate.get("open_rows"):
        return set()
    rows = candidate.get("rows") or []
    boxes = candidate.get("row_bboxes") or []
    if len(boxes) < len(rows):
        return set()
    lanes = list(source_indexes) if source_indexes else list(range(max((len(row) for row in rows), default=0)))
    if len(lanes) < 4:
        return set()

    def cells(index: int) -> dict[int, str]:
        row = rows[index]
        return {lane: str(row[lane]).strip() for lane in lanes if lane < len(row) and row[lane] and str(row[lane]).strip()}

    def tall(index: int) -> float:
        return float(boxes[index][3]) - float(boxes[index][1])

    full = [index for index in range(data_start, len(rows)) if len(cells(index)) >= threshold]
    if len(full) < 4:
        return set()
    height = median([tall(index) for index in full])

    def share(lane: int, test: Callable[[str], Any], filled_only: bool = False) -> float:
        values = [cells(index).get(lane, "") for index in full]
        if filled_only:
            values = [value for value in values if value]
            if len(values) < max(3, 0.25 * len(full)):
                return 0.0
        return sum(bool(test(value)) for value in values) / len(values)

    def words(value: str) -> bool:
        return bool(re.search(r"[A-Za-zÀ-ž]{3,}", value))

    amounts = {lane for lane in lanes if share(lane, _AMOUNT.search) >= 0.6}
    texts = {lane for lane in lanes if lane not in amounts and share(lane, words) >= 0.6}
    bands = [tall(index) for index in range(data_start, len(rows))] + [
        float(band.get("row_bbox", (0, 0, 0, 0))[3]) - float(band.get("row_bbox", (0, 0, 0, 0))[1])
        for band in candidate.get("empty_bands") or []
    ]
    numbered = share(lanes[0], lambda value: row_number_value(value) is not None)
    form = (
        len(bands) >= 15 and numbered < 0.3
        and sum(abs(band - height) <= 0.15 * height for band in bands) >= 0.85 * len(bands)
    )
    written = texts | {lane for lane in lanes if lane not in amounts and share(lane, words, True) >= 0.6}
    found, lone = set(), set()
    for index in range(data_start, len(rows)):
        filled = cells(index)
        if not filled or len(filled) >= threshold or not 0.6 * height <= tall(index) <= 1.5 * height:
            continue
        if any(_CLOSING_LABEL.search(value) for value in filled.values()):
            continue
        text = [lane for lane in texts if words(filled.get(lane, ""))]
        amount = [lane for lane in amounts if _AMOUNT.search(filled.get(lane, ""))]
        if text and amount and min(text) < max(amount):
            found.add(index)
        elif form and (
            amount or any(words(filled.get(lane, "")) for lane in written)
            or len(re.findall(r"\w", filled.get(lanes[0], ""))) >= 4  # only the date
        ):
            lone.add(index)
    if form:
        return found | lone
    return found if len(found) >= 2 else set()


def _attach_open_row_context(
    table: dict[str, Any], info: Any, source_indexes: list[int],
) -> None:
    """Keep the text that was taken out of the items of an open grid (v2.42).

    ``open_rows.split_open_rows`` gives every item its own row. Text above the
    first item, notes between items and everything below the last item stay
    with the table as positioned context, so nothing printed there is lost.
    """
    if not isinstance(info, dict):
        return
    contexts = table.setdefault("context_rows", [])
    for entry in info.get("leading") or []:
        column = entry.get("column")
        if column is not None and source_indexes:
            column = source_indexes.index(column) if column in source_indexes else None
        context = {
            "type": "text_above_first_item",
            "cells": [entry["text"]],
            "text": entry["text"],
            "source_bbox": entry.get("source_bbox"),
            "line_count": int(entry.get("lines") or 1),
        }
        if column is not None:
            context["column_index"] = column
        if entry.get("apart"):
            context["stands_apart"] = True
        elif entry.get("tight"):
            context["keeps_item_spacing"] = True
        contexts.append(context)
    for entry in info.get("sections") or []:
        contexts.append({
            "type": "section_context",
            "cells": [entry["text"]],
            "text": entry["text"],
            "section_between_items": True,
            "source_bbox": entry.get("source_bbox"),
        })
    for entry in info.get("footer") or []:
        contexts.append({
            "type": "table_footer_text",
            "cells": [entry["text"]],
            "text": entry["text"],
            "source_bbox": entry.get("source_bbox"),
        })
    if info.get("wrapped_text_only"):
        table["continues_previous_row"] = True
    table["items_from_open_grid"] = table["item_count"] = int(info.get("item_rows") or 0) or 1
    table["items_on_several_lines"] = int(info.get("wrapped_items") or 0)
    if info.get("carries_forward"):
        table["carries_forward"] = True
    if info.get("values_on_first_line"):
        table["values_on_first_line"] = True
    if info.get("grid_bottom"):
        table["grid_bottom"] = info["grid_bottom"]


def _attach_value_line_note(
    table: dict[str, Any], note: Any, source_indexes: list[int], kept_source_rows: list[Any],
) -> None:
    """Pass on what a sheet with a single item leaves open (v2.42)."""
    if not isinstance(note, dict) or note.get("row") not in kept_source_rows:
        return
    if note.get("values_on_first_line"):
        table["values_on_first_line"] = True
    above = note.get("above")
    if not isinstance(above, dict):
        return
    column = above["column"]
    if source_indexes:
        if column not in source_indexes:
            return
        column = source_indexes.index(column)
    table["text_above_values"] = {
        "row_index": kept_source_rows.index(note["row"]), "column_index": column, "text": above["text"],
        "line_count": above["lines"], "source_bbox": above["source_bbox"], "rest_top": above["rest_top"],
    }


def _numbered_rows_in_sequence(
    item_rows: list[list[str]],
    kept_source_rows: list[int],
    sparse_rows: list[tuple[Any, list[str], Any, list[str]]],
    order_key: Mapping[Any, float] | None = None,
) -> set[Any]:
    """Keys of sparse rows that the table's own row numbering proves are rows.

    The population threshold keeps footers and legal blocks out of item
    tables. A row that carries the next row number of the table is an item
    row however few cells it fills: a timesheet day off, a cancelled line
    ("3 | x | x | Izin Sakit"). An empty printed row without a readable number
    is a row only when the numbers around it leave exactly room for it
    (20, [ ], [ ], 23). Before v2.33 such rows vanished, or a later pass
    glued their number onto the row above.
    """
    order_key = order_key or {}
    entries = sorted(
        [(index, row_number_value(row[0]) if row else None, "kept") for index, row in zip(kept_source_rows, item_rows)]
        + [
            (index, row_number_value(row[0]) if row else None, "empty" if not any(str(cell).strip() for cell in row) else "sparse")
            for index, row, _box, _raw in sparse_rows
        ],
        key=lambda item: order_key.get(item[0], item[0]),
    )
    kept_numbers = sum(1 for _index, value, kind in entries if kind == "kept" and value is not None)
    kept_total = sum(1 for _index, _value, kind in entries if kind == "kept")
    # The table must itself be numbered row by row. When the kept rows carry
    # no numbers and the numbers stand in rows of their own, the grid is
    # offset from the print (each number sits half a row from its item) and
    # adding the number rows would double the table.
    if kept_numbers < 2 or kept_numbers < 0.6 * kept_total:
        return set()

    def fits(previous: int | None, skipped: int, value: int | None) -> bool:
        if previous is None or value is None:
            return False
        expected = previous + 1 + skipped
        if value == expected:
            return True
        # Day numbers wrap at the end of a month (30, [ ], 1).
        return value <= 4 and previous >= 27 and expected - value in (28, 29, 30, 31)

    accepted: set[Any] = set()
    previous: int | None = None
    pending_empty: list[Any] = []
    for position, (index, value, kind) in enumerate(entries):
        if kind == "empty":
            pending_empty.append(index)
            continue
        if kind == "kept":
            if value is not None:
                if fits(previous, len(pending_empty), value):
                    accepted.update(pending_empty)
                previous = value
            pending_empty = []
            continue
        following = next(
            (other_value for _other, other_value, other_kind in entries[position + 1:]
             if other_kind == "kept" and other_value is not None),
            None,
        )
        if value is not None and fits(previous, len(pending_empty), value) and (
            following is None or following > value or next_in_sequence(value, following)
            or (value >= 27 and following <= 4)
        ):
            accepted.add(index)
            accepted.update(pending_empty)
            previous = value
            pending_empty = []
            continue
        # A misread number ("2" for 22, "28" twice) is a row whose number did
        # not survive OCR: it counts like an unread row, and stays when the
        # next number leaves room for it.
        pending_empty.append(index)
    # Rows above the first kept numbered row: walk upwards (16 above 17).
    first_kept = next((pos for pos, (_i, value, kind) in enumerate(entries) if kind == "kept" and value is not None), None)
    if first_kept is not None:
        below = entries[first_kept][1]
        for index, value, kind in reversed(entries[:first_kept]):
            if kind != "sparse" or value is None or below is None or not next_in_sequence(value, below):
                break
            accepted.add(index)
            below = value
    return accepted
