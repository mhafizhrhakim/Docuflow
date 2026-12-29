"""Layout-aware PDF table extraction for digital and scanned documents.

The extractor prefers PyMuPDF's line-based table structure when credible. For
borderless tables, it uses source-positioned row and column geometry. OCR word
boxes feed the same structural validation and reconstruction path for scans.
Amount/total cues are used internally only to prevent non-table OCR text from
contaminating item rows; they are never published as separate output data.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation
import logging
import math
import re
import time
from statistics import median
from typing import Any, Callable, Iterable

from .table_geometry import (
    _bbox_intersects,
    _bbox_overlap_ratio,
    _bbox_union,
    _cell_area,
    _cluster_boundaries,
    _horizontal_source_overlap_ratio,
    page_height_from_bbox,
)
from .table_extraction.header_resolver import (
    _find_header_index,
    _header_cell_has_data_signature,
    _is_header_like_run,
    _is_probable_column_header_line,
    _normalize_header_label,
    _ocr_header_label_quality,
)
from .table_extraction.text_utils import (
    _MONEY_TOKEN_RE,
    _NUMERIC_TOKEN_RE,
    _OCR_NUMERIC_CONFUSABLES,
    _OCR_NUMERIC_EDGE_QUOTES,
    _clean_cell,
    _is_item_identifier,
    _is_numeric_geometry_token,
    _is_numeric_token,
    _ocr_numeric_recovery_candidate,
)
from .table_extraction.row_reconstructor import (
    _extract_ocr_rows_by_dynamic_identifier_anchors,
    _extract_ocr_rows_by_horizontal_rules,
    _extract_ocr_rows_by_quantity_anchors,
    _extract_ocr_rows_by_repeated_numeric_lanes,
    _extract_ocr_rows_by_vertical_item_anchors,
)
from .table_extraction.table_classifier import (
    _effective_candidate_column_count,
    _is_alternating_label_value_grid_candidate,
    _looks_like_label_value_region,
    _looks_like_sparse_form_band,
    classify_table_regions,
    filter_non_data_table_regions,
)
from .table_extraction.reconciliation import (
    _append_source_continuations_to_rows,
    _continuation_lines_support_fragment,
    _find_matching_table_row,
    _header_column_bounds,
    _has_intervening_source_header,
    _merge_native_row_fragments,
    _reconcile_overlapping_row_fragments,
    _row_occupancy_similarity,
    _row_token_counts,
    _row_token_coverage,
    _rows_share_identifier_and_numeric_values,
    _table_row_boxes,
)
from .table_extraction.parent_child import (
    _attach_parent_item_context,
    _attach_pre_row_context,
    _attach_repeated_numeric_parent_context,
    _column_x_anchor,
    _infer_context_column_index,
    _infer_item_identifier_column_index,
    _infer_text_column_index,
    _is_compact_item_identifier,
    _table_column_count_for_context,
    _table_column_geometry,
)

from .table_extraction.models import PageExtractionResult
from .table_extraction import ocr_raster_detector as _ocr_raster_detector
from .table_extraction import geometry_extraction as _geometry_extraction
from .table_extraction import page_analysis as _page_analysis
from .table_extraction import summary_extraction as _summary_extraction
from .table_extraction import numeric_recovery as _numeric_recovery
from .table_extraction import table_continuation as _table_continuation
from .table_extraction import ocr_text_recovery as _ocr_text_recovery
from .table_extraction import ocr_geometry as _ocr_geometry
from .table_extraction.native_detector import (
    NATIVE_DETECTOR_HELPER_NAMES,
    build_native_detector,
)
from .table_extraction.pipeline import (
    PAGE_PIPELINE_HELPER_NAMES,
    run_page_extraction_pipeline,
)
from .table_extraction.validation import (
    _annotate_ocr_table_review,
    _attach_ocr_cell_evidence,
    _attach_native_cell_evidence,
    _has_ocr_text_in_bbox,
    _ocr_cell_evidence,
    _ocr_confidence_for_bbox,
    validate_table_structure,
)

logger = logging.getLogger(__name__)


def _native_detector_services() -> dict[str, Callable[..., Any]]:
    """Build detector callables from the current compatibility helper globals."""
    dependencies = {name: globals()[name] for name in NATIVE_DETECTOR_HELPER_NAMES}
    return build_native_detector(dependencies)

# Numeric tokens used for geometric classification, not to infer column names.
# A summary value is deliberately stricter than a generic number so dates, item
# numbers, bank account numbers, and quantities are not mistaken for amounts.




def _clean_rows(raw_rows: Iterable[Iterable[Any]]) -> list[list[str]]:
    return [[_clean_cell(cell) for cell in row] for row in raw_rows]


def _split_repeated_quantity_measure(table: dict[str, Any]) -> None:
    """Separate a repeatedly combined numeric quantity and unit from one cell.

    This is enabled only when the source has a quantity header, no independent
    unit header, and multiple rows confirm the same number-plus-token shape.
    The unit token is learned from the source values; no unit vocabulary is
    maintained here. Rows without a recoverable unit remain visible and are
    marked for review.
    """
    headers = [str(value or "").strip() for value in table.get("headers", [])]
    normalized = [re.sub(r"[^a-z]", "", value.casefold()) for value in headers]
    quantity_indexes = [index for index, label in enumerate(normalized)
                        if label in {"qty", "quantity", "quantities"}]
    unit_indexes = [index for index, label in enumerate(normalized)
                    if label in {"unit", "uom", "unitofmeasure", "measure"}]
    header_rows = table.get("header_rows") or [headers]
    if len(quantity_indexes) != 1 or unit_indexes or len(header_rows) != 1:
        return

    quantity_index = quantity_indexes[0]
    # When the extractor has per-cell source geometry, that geometry defines
    # the physical column structure. Do not invent a new Unit column merely
    # because two or more cell values contain "number + token" (for example,
    # "2 sets"). A source cell can legitimately contain that complete value.
    # Quantity/unit splitting remains a fallback only when cell-level geometry
    # is unavailable and no independent unit header was detected.
    cell_geometry = table.get("cell_source_bboxes") or []
    geometry_supported_rows = 0
    for row_index, row in enumerate(table.get("rows") or []):
        row_boxes = cell_geometry[row_index] if row_index < len(cell_geometry) else []
        if (
            quantity_index < len(row_boxes)
            and isinstance(row_boxes[quantity_index], (list, tuple))
            and len(row_boxes[quantity_index]) == 4
        ):
            geometry_supported_rows += 1
    if geometry_supported_rows >= 2:
        return
    rows = table.get("rows") or []
    measure_pattern = re.compile(
        r"^([+-]?\d[\d,.]*)(?:\s+)([A-Za-zÀ-ž][A-Za-zÀ-ž0-9/.-]*)$"
    )
    parsed = [
        measure_pattern.fullmatch(str(row[quantity_index] or "").strip())
        if quantity_index < len(row) else None
        for row in rows
    ]
    nonempty = sum(bool(quantity_index < len(row) and str(row[quantity_index] or "").strip())
                   for row in rows)
    confirmed = sum(match is not None for match in parsed)
    if confirmed < 2 or confirmed < max(2, (nonempty + 1) // 2):
        return

    insert_at = quantity_index + 1
    # The source prints the unit in its own lane without a header label of its
    # own. Keep that lane's displayed header empty, as printed, and give only
    # the flat Excel header a derived name.
    quantity_label = headers[quantity_index]
    unit_label = f"{quantity_label} unit"
    source_header_row = list(header_rows[0])  # copy: it may be the headers list itself
    table["headers"].insert(insert_at, unit_label)
    table["header_rows"] = [[*source_header_row[:insert_at], "", *source_header_row[insert_at:]]]
    table.setdefault("derived_columns", []).append({
        "column_index": insert_at,
        "reason": "unit_lane_without_source_header",
    })
    for row_index, row in enumerate(rows):
        while len(row) < len(headers):
            row.append("")
        match = parsed[row_index]
        unit_value = match.group(2) if match else ""
        if match:
            row[quantity_index] = match.group(1)
        row.insert(insert_at, unit_value)

    for cell in table.get("header_cells", []):
        if int(cell.get("column", -1)) >= insert_at:
            cell["column"] = int(cell["column"]) + 1
    # The unit lane has no label in the source: an empty header cell keeps
    # the printed layout ("Qty" stays over the numbers only).
    table.setdefault("header_cells", []).append({
        "row": 0, "column": insert_at, "text": "", "rowspan": 1,
        "colspan": 1, "source_bbox": None,
    })
    table["header_cells"].sort(key=lambda cell: (int(cell.get("row", 0)), int(cell.get("column", 0))))
    table["column_count"] = len(table["headers"])
    table["row_count"] = len(rows)
    if any(match is None for match in parsed):
        review = table.setdefault("rows_need_review", [False] * len(rows))
        reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        for index, match in enumerate(parsed):
            if match is None:
                review[index] = True
                reasons[index] = [*reasons[index], "quantity_unit_not_separated"]


def _split_merged_identifier_description_table(table: dict[str, Any]) -> bool:
    """Split a source-derived identifier+description column when OCR merged it.

    This runs only when the extracted source header itself explicitly contains
    an identifier label and an item/description label in one cell, while a
    separate quantity label occupies the final column. It does not assign a
    schema to arbitrary two-column tables.
    """
    headers = [_clean_cell(item) for item in table.get("headers", [])]
    if len(headers) != 2:
        return False

    merged_header = headers[0]
    quantity_header = headers[1]
    identifier_header_match = re.match(
        r"^(?P<identifier>.*?\b(?:no\.?|number|#))\s+"
        r"(?P<item>(?:item|description|particulars|details|product|goods)\b.*)$",
        merged_header,
        flags=re.IGNORECASE,
    )
    if not identifier_header_match:
        return False
    if not re.search(r"\b(?:qty|quantity)\b", quantity_header, flags=re.IGNORECASE):
        return False

    raw_rows = table.get("rows", [])
    if not isinstance(raw_rows, list) or len(raw_rows) < 2:
        return False

    parsed_rows: list[list[str]] = []
    split_count = 0
    for row in raw_rows:
        cells = [_clean_cell(value) for value in row] if isinstance(row, (list, tuple)) else []
        first = cells[0] if cells else ""
        rest = cells[1:] if len(cells) > 1 else [""]
        match = re.match(r"^\s*(\d{1,4})(?:[.)])?\s+(.+?)\s*$", first)
        if match:
            parsed_rows.append([match.group(1), match.group(2).strip(), *rest])
            split_count += 1
        else:
            # Keep the row without fabricating an identifier. Place its source
            # text in the description lane and leave the identifier empty.
            parsed_rows.append(["", first, *rest])

    nonempty_count = sum(
        1 for row in raw_rows
        if isinstance(row, (list, tuple)) and any(_clean_cell(value) for value in row)
    )
    if nonempty_count == 0 or split_count / nonempty_count < 0.70:
        return False

    identifier_header = identifier_header_match.group("identifier").strip()
    item_header = identifier_header_match.group("item").strip()
    new_headers = [identifier_header, item_header, quantity_header]

    table["headers"] = new_headers
    table["header_rows"] = [new_headers]
    table["header_cells"] = [
        {"row": 0, "column": index, "text": label, "rowspan": 1, "colspan": 1, "source_bbox": None}
        for index, label in enumerate(new_headers)
    ]
    table["column_count"] = 3
    table["rows"] = parsed_rows
    table["row_count"] = len(parsed_rows)
    table["header_detected"] = True
    table["header_source"] = "split_from_source_header"
    table["row_normalization"] = "split_identifier_from_merged_description"
    return True






















def _word_runs_on_visual_baselines(page: Any) -> list[dict[str, Any]]:
    """Compatibility wrapper for page-level visual-line analysis."""
    return _page_analysis.word_runs_on_visual_baselines(
        page,
        is_item_identifier_fn=_is_item_identifier,
        is_numeric_token_fn=_is_numeric_token,
        logger=logger,
    )



def _without_browser_print_footer_lines(
    lines: list[dict[str, Any]], page_height: float,
) -> list[dict[str, Any]]:
    """Compatibility wrapper for page-level OCR footer filtering."""
    return _page_analysis.without_browser_print_footer_lines(
        lines, page_height, clean_cell_fn=_clean_cell,
    )







def _native_table_candidates(
    page: Any,
    methods_attempted: list[str],
    methods_failed: list[str],
    *,
    strategies: tuple[str, ...] = ("lines", "text"),
) -> list[dict[str, Any]]:
    return _native_detector_services()["_native_table_candidates"](
        page, methods_attempted, methods_failed, strategies=strategies,
    )




def _horizontal_rule_spans(page: Any) -> list[tuple[float, float, float]]:
    return _native_detector_services()["_horizontal_rule_spans"](page)




def _extract_ruled_header_only_table(
    page: Any,
    visual_lines: list[dict[str, Any]],
    *,
    header_hint: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    return _native_detector_services()["_extract_ruled_header_only_table"](
        page, visual_lines, header_hint=header_hint,
    )




def _extract_ruled_header_only_tables(
    page: Any,
    visual_lines: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return _native_detector_services()["_extract_ruled_header_only_tables"](
        page, visual_lines, existing_tables,
    )




def _row_population_threshold(column_count: int) -> int:
    # A candidate item row should occupy multiple columns. This eliminates
    # merged footer/legal/bank blocks without matching their text labels.
    return max(2, min(column_count, int((column_count * 0.45) + 0.999)))




def _native_header_layout(
    candidate: dict[str, Any], header_index: int,
) -> tuple[list[str], list[int], int, list[list[str]], list[dict[str, Any]]]:
    return _native_detector_services()["_native_header_layout"](candidate, header_index)






def _cluster_pixel_positions(values: Any, merge_gap: int) -> list[float]:
    return _ocr_raster_detector._cluster_pixel_positions(values, merge_gap)



def _scan_source_raster(page: Any) -> tuple[Any, float, float] | None:
    return _ocr_raster_detector._scan_source_raster(page)



def _detect_raster_grid_regions(image: Any) -> tuple[list[tuple[int, int, int, int]], Any, Any] | None:
    return _ocr_raster_detector._detect_raster_grid_regions(
        image, cluster_pixel_positions_fn=_cluster_pixel_positions,
    )



def _words_in_raster_grid_cells(
    page: Any,
    region: tuple[int, int, int, int],
    horizontal: Any,
    vertical: Any,
    scale_x: float,
    scale_y: float,
) -> dict[str, Any] | None:
    return _ocr_raster_detector._words_in_raster_grid_cells(
        page, region, horizontal, vertical, scale_x, scale_y,
        cluster_pixel_positions_fn=_cluster_pixel_positions,
        clean_cell_fn=_clean_cell,
    )



def _extract_ocr_raster_grid_tables(page: Any) -> list[dict[str, Any]]:
    return _ocr_raster_detector._extract_ocr_raster_grid_tables(
        page,
        scan_source_raster_fn=_scan_source_raster,
        detect_raster_grid_regions_fn=_detect_raster_grid_regions,
        words_in_raster_grid_cells_fn=_words_in_raster_grid_cells,
        clean_cell_fn=_clean_cell,
        extract_from_native_candidates_fn=_extract_from_native_candidates,
    )



def _merge_ocr_raster_grid_tables(
    current_tables: list[dict[str, Any]],
    raster_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return _ocr_raster_detector._merge_ocr_raster_grid_tables(
        current_tables, raster_tables,
        bbox_overlap_ratio_fn=_bbox_overlap_ratio,
    )




def _extract_from_native_candidates(
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], float | None]:
    return _native_detector_services()["_extract_from_native_candidates"](candidates)








def _build_document_form_table(
    candidate: dict[str, Any],
    header_index: int | None,
    table_index: int,
) -> dict[str, Any] | None:
    return _native_detector_services()["_build_document_form_table"](
        candidate, header_index, table_index,
    )








# OCR line and header geometry helpers live in table_extraction.ocr_geometry.
_OCR_GEOMETRY_HELPER_NAMES = (
    '_assign_run_to_column',
    '_is_repeated_identifier_data_line',
    '_compact_identifier_lane_profile',
    '_table_row_median_height',
    '_repeated_identifier_table_is_structurally_better',
    '_estimate_ocr_column_x_slope',
    '_shift_line_x',
    '_is_identifier_led_data_line',
    '_candidate_header_records',
    '_split_stacked_header_run_by_columns',
    '_merge_stacked_header_labels',
    '_line_column_cells',
    '_split_run_at_column_boundaries',
    '_column_boundaries_from_observed_lanes',
    '_is_wide_observed_text_lane',
    '_infer_ocr_continuation_column',
    '_positioned_word_group',
    '_column_boundaries_from_header',
    '_assign_run_to_geometry_column',
    '_assign_continuation_column',
    '_split_header_runs_by_observed_lanes',
    '_split_run_on_observed_lanes',
)

def _ocr_geometry_services() -> dict[str, Callable[..., Any]]:
    dependencies = {
        '_MONEY_TOKEN_RE': _MONEY_TOKEN_RE,
        '_clean_cell': _clean_cell,
        '_is_header_like_run': _is_header_like_run,
        '_is_item_identifier': _is_item_identifier,
        '_is_numeric_token': _is_numeric_token,
    }
    return _ocr_geometry.build_ocr_geometry(dependencies)

_SUMMARY_EXTRACTION_HELPER_NAMES = (
    '_MONEY_TOKEN_RE',
    '_bbox_intersects',
    '_bbox_overlap_ratio',
    '_clean_cell',
    '_is_item_identifier',
    '_word_runs_on_visual_baselines',
)


def _summary_extraction_services() -> dict[str, Callable[..., Any]]:
    dependencies = {name: globals()[name] for name in _SUMMARY_EXTRACTION_HELPER_NAMES}
    return _summary_extraction.build_summary_extraction(dependencies)

_NUMERIC_RECOVERY_HELPER_NAMES = (
    '_OCR_NUMERIC_EDGE_QUOTES',
    '_bbox_overlap_ratio',
    '_clean_cell',
    '_is_numeric_token',
    '_ocr_confidence_for_bbox',
    '_ocr_numeric_recovery_candidate',
    '_stamp_numeric_crop_bbox_from_ocr_lanes',
    '_stamp_numeric_cell_crop_bbox',
    '_read_stamp_occluded_numeric_value',
    '_parse_arithmetic_numeric_cell',
    '_format_recovered_decimal',
)


def _numeric_recovery_services() -> dict[str, Callable[..., Any]]:
    dependencies = {name: globals()[name] for name in _NUMERIC_RECOVERY_HELPER_NAMES}
    return _numeric_recovery.build_numeric_recovery(dependencies)

_TABLE_CONTINUATION_HELPER_NAMES = (
    '_bbox_overlap_ratio',
    '_bbox_union',
    '_clean_cell',
    '_estimate_ocr_column_x_slope',
    '_is_item_identifier',
    '_is_numeric_geometry_token',
    '_is_numeric_token',
    '_is_probable_column_header_line',
    '_is_repeated_identifier_data_line',
    '_ocr_header_label_quality',
    '_split_run_at_column_boundaries',
    '_merge_adjacent_header_fragments',
)


def _table_continuation_services() -> dict[str, Callable[..., Any]]:
    dependencies = {name: globals()[name] for name in _TABLE_CONTINUATION_HELPER_NAMES}
    return _table_continuation.build_table_continuation(dependencies)


def _normalize_confusable_numeric_ocr_cells(page: Any, table: dict[str, Any]) -> None:
    return _numeric_recovery_services()['_normalize_confusable_numeric_ocr_cells'](page, table)

def _stamp_numeric_cell_crop_bbox(
    table: dict[str, Any], row_index: int, column_index: int, page: Any = None,
) -> list[float] | None:
    return _numeric_recovery_services()['_stamp_numeric_cell_crop_bbox'](
        table, row_index, column_index, page,
    )

def _stamp_numeric_crop_bbox_from_ocr_lanes(
    page: Any,
    table: dict[str, Any],
    row_index: int,
    column_index: int,
    valid_box: Callable[[Any], bool],
) -> list[float] | None:
    return _numeric_recovery_services()['_stamp_numeric_crop_bbox_from_ocr_lanes'](
        page, table, row_index, column_index, valid_box,
    )

def _read_stamp_occluded_numeric_value(
    page: Any, table: dict[str, Any], row_index: int, column_index: int,
) -> dict[str, Any] | None:
    return _numeric_recovery_services()['_read_stamp_occluded_numeric_value'](
        page, table, row_index, column_index,
    )

def _annotate_colored_stamp_overlaps(page: Any, table: dict[str, Any]) -> None:
    return _numeric_recovery_services()['_annotate_colored_stamp_overlaps'](page, table)

def _clear_non_numeric_text_from_ocr_numeric_lanes(table: dict[str, Any]) -> None:
    return _numeric_recovery_services()['_clear_non_numeric_text_from_ocr_numeric_lanes'](table)

def _parse_arithmetic_numeric_cell(value: Any) -> Decimal | None:
    return _numeric_recovery_services()['_parse_arithmetic_numeric_cell'](value)

def _format_recovered_decimal(value: Decimal) -> str:
    return _numeric_recovery_services()['_format_recovered_decimal'](value)

def _recover_missing_numeric_cells_from_repeated_table_arithmetic(
    table: dict[str, Any],
) -> None:
    return _numeric_recovery_services()['_recover_missing_numeric_cells_from_repeated_table_arithmetic'](table)


def _is_currency_marker(value: str) -> bool:
    return _summary_extraction_services()["_is_currency_marker"](value)

def _find_summary_candidates(
    page: Any,
    visual_lines: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    return _summary_extraction_services()["_find_summary_candidates"](page, visual_lines)

def _detach_ocr_summary_candidates_from_item_rows(
    page: Any,
    tables: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    data_bottom: float | None,
) -> float | None:
    return _summary_extraction_services()["_detach_ocr_summary_candidates_from_item_rows"](
        page, tables, candidates, data_bottom,
    )

def _suppress_duplicate_ocr_header_rows(table: dict[str, Any]) -> None:
    return _summary_extraction_services()["_suppress_duplicate_ocr_header_rows"](table)



def _assign_run_to_column(run: dict[str, Any], column_starts: list[float]):
    return _ocr_geometry_services()['_assign_run_to_column'](run=run, column_starts=column_starts)

def _is_repeated_identifier_data_line(line: dict[str, Any], lines: list[dict[str, Any]], page_width: float):
    return _ocr_geometry_services()['_is_repeated_identifier_data_line'](line=line, lines=lines, page_width=page_width)

def _compact_identifier_lane_profile(table: dict[str, Any]):
    return _ocr_geometry_services()['_compact_identifier_lane_profile'](table=table)

def _table_row_median_height(table: dict[str, Any]):
    return _ocr_geometry_services()['_table_row_median_height'](table=table)

def _repeated_identifier_table_is_structurally_better(existing: dict[str, Any], recovered: dict[str, Any]):
    return _ocr_geometry_services()['_repeated_identifier_table_is_structurally_better'](existing=existing, recovered=recovered)

def _estimate_ocr_column_x_slope(lines: list[dict[str, Any]], page_width: float):
    return _ocr_geometry_services()['_estimate_ocr_column_x_slope'](lines=lines, page_width=page_width)

def _shift_line_x(line: dict[str, Any], shift: float):
    return _ocr_geometry_services()['_shift_line_x'](line=line, shift=shift)

def _is_identifier_led_data_line(line: dict[str, Any]):
    return _ocr_geometry_services()['_is_identifier_led_data_line'](line=line)

def _candidate_header_records(lines: list[dict[str, Any]], page_width: float, *, ocr_page: bool=False):
    return _ocr_geometry_services()['_candidate_header_records'](lines=lines, page_width=page_width, ocr_page=ocr_page)

def _split_stacked_header_run_by_columns(run: dict[str, Any], column_starts: list[float]):
    return _ocr_geometry_services()['_split_stacked_header_run_by_columns'](run=run, column_starts=column_starts)

def _merge_stacked_header_labels(header: dict[str, Any], lines: list[dict[str, Any]], *, page_width: float, ocr_page: bool=False, ruled_off: Any=None):
    return _ocr_geometry_services()['_merge_stacked_header_labels'](header=header, lines=lines, page_width=page_width, ocr_page=ocr_page, ruled_off=ruled_off)

def _line_column_cells(line: dict[str, Any], column_starts: list[float], column_count: int, column_boundaries: list[float] | None=None):
    return _ocr_geometry_services()['_line_column_cells'](line=line, column_starts=column_starts, column_count=column_count, column_boundaries=column_boundaries)

def _split_run_at_column_boundaries(run: dict[str, Any], boundaries: list[float], *, collapse_overlapping_duplicates: bool=False, split_crossing_boxes: bool=False, split_crossing_runs_by_word_start: bool=False, column_starts: list[float] | None=None):
    return _ocr_geometry_services()['_split_run_at_column_boundaries'](run=run, boundaries=boundaries, collapse_overlapping_duplicates=collapse_overlapping_duplicates, split_crossing_boxes=split_crossing_boxes, split_crossing_runs_by_word_start=split_crossing_runs_by_word_start, column_starts=column_starts)

def _column_boundaries_from_observed_lanes(lanes: list[float]):
    return _ocr_geometry_services()['_column_boundaries_from_observed_lanes'](lanes=lanes)

def _is_wide_observed_text_lane(column: int, lanes: list[float]):
    return _ocr_geometry_services()['_is_wide_observed_text_lane'](column=column, lanes=lanes)

def _infer_ocr_continuation_column(runs: list[dict[str, Any]], column_starts: list[float], column_boundaries: list[float], first_lane_boundary: float):
    return _ocr_geometry_services()['_infer_ocr_continuation_column'](runs=runs, column_starts=column_starts, column_boundaries=column_boundaries, first_lane_boundary=first_lane_boundary)

def _positioned_word_group(words: list[dict[str, Any]]):
    return _ocr_geometry_services()['_positioned_word_group'](words=words)

def _column_boundaries_from_header(header_runs: list[dict[str, Any]]):
    return _ocr_geometry_services()['_column_boundaries_from_header'](header_runs=header_runs)

def _assign_run_to_geometry_column(run: dict[str, Any], column_starts: list[float], boundaries: list[float]):
    return _ocr_geometry_services()['_assign_run_to_geometry_column'](run=run, column_starts=column_starts, boundaries=boundaries)

def _assign_continuation_column(run: dict[str, Any], header_runs: list[dict[str, Any]], column_starts: list[float], previous_column: int | None, previous_run: dict[str, Any] | None):
    return _ocr_geometry_services()['_assign_continuation_column'](run=run, header_runs=header_runs, column_starts=column_starts, previous_column=previous_column, previous_run=previous_run)

def _split_header_runs_by_observed_lanes(header: dict[str, Any], lines: list[dict[str, Any]], *, ocr_page: bool=False):
    return _ocr_geometry_services()['_split_header_runs_by_observed_lanes'](header=header, lines=lines, ocr_page=ocr_page)

def _split_run_on_observed_lanes(run: dict[str, Any], lanes: list[float]):
    return _ocr_geometry_services()['_split_run_on_observed_lanes'](run=run, lanes=lanes)

# Preserve the two intentional patch points without forcing the geometry
# service registry to use facade wrappers during ordinary extraction.
_DEFAULT_OCR_GEOMETRY_PATCH_POINTS = {
    '_estimate_ocr_column_x_slope': _estimate_ocr_column_x_slope,
    '_shift_line_x': _shift_line_x,
}

# High-level geometry extraction lives in table_extraction.geometry_extraction.
# Keep these facade wrappers so existing imports and monkeypatch seams remain stable.
_GEOMETRY_EXTRACTION_HELPER_NAMES = (
    '_assign_continuation_column',
    '_assign_run_to_geometry_column',
    '_bbox_overlap_ratio',
    '_candidate_header_records',
    '_clean_cell',
    '_column_boundaries_from_header',
    '_column_boundaries_from_observed_lanes',
    '_estimate_ocr_column_x_slope',
    '_infer_ocr_continuation_column',
    '_is_item_identifier',
    '_is_numeric_token',
    '_is_repeated_identifier_data_line',
    '_is_wide_observed_text_lane',
    '_line_column_cells',
    '_merge_stacked_header_labels',
    '_ocr_header_label_quality',
    '_shift_line_x',
    '_split_header_runs_by_observed_lanes',
    '_split_run_at_column_boundaries',
    '_split_run_on_observed_lanes',
)


def _geometry_extraction_helpers() -> dict[str, Callable[..., Any]]:
    helpers = {name: globals()[name] for name in _GEOMETRY_EXTRACTION_HELPER_NAMES}
    services = _ocr_geometry_services()
    for name in _OCR_GEOMETRY_HELPER_NAMES:
        helpers[name] = services[name]
    # Honor replacements of the two deliberate facade-level patch points.
    # In the normal path the builder-provided services are reused directly,
    # avoiding a new helper registry for every shifted OCR line.
    for name, default in _DEFAULT_OCR_GEOMETRY_PATCH_POINTS.items():
        current = globals()[name]
        if current is not default:
            helpers[name] = current
    return helpers


def _extract_geometry_table(
    page: Any,
    lines: list[dict[str, Any]],
    summary_candidates: list[dict[str, Any]] | None = None,
    *,
    header_hint: dict[str, Any] | None = None,
    stop_before_y: float | None = None,
) -> tuple[dict[str, Any] | None, float | None]:
    helpers = _geometry_extraction_helpers()
    return _geometry_extraction.extract_geometry_table(
        page, lines, summary_candidates,
        header_hint=header_hint, stop_before_y=stop_before_y,
        helpers=helpers,
    )


def _is_page_identity_band(header: dict[str, Any]) -> bool:
    helpers = {'_clean_cell': _clean_cell}
    return _geometry_extraction.is_page_identity_band(header, helpers=helpers)


def _suppress_page_identity_header_bands(
    headers: list[dict[str, Any]], page_width: float,
) -> list[dict[str, Any]]:
    helpers = {
        '_is_page_identity_band': _is_page_identity_band,
        '_ocr_header_label_quality': _ocr_header_label_quality,
    }
    return _geometry_extraction.suppress_page_identity_header_bands(
        headers, page_width, helpers=helpers,
    )


def _extract_geometry_tables(
    page: Any,
    lines: list[dict[str, Any]],
    summary_candidates: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], float | None]:
    helpers = _geometry_extraction_helpers()
    # Preserve runtime monkeypatches of the legacy single-table entry point.
    helpers['_extract_geometry_table'] = _extract_geometry_table
    helpers['_suppress_page_identity_header_bands'] = _suppress_page_identity_header_bands
    return _geometry_extraction.extract_geometry_tables(
        page, lines, summary_candidates, helpers=helpers,
    )














def _ocr_text_recovery_services() -> dict[str, Callable[..., Any]]:
    dependencies = {
        '_bbox_overlap_ratio': _bbox_overlap_ratio,
        '_clean_cell': _clean_cell,
        '_is_numeric_token': _is_numeric_token,
    }
    return _ocr_text_recovery.build_ocr_text_recovery(dependencies)


def _recover_missing_ocr_text_line_from_geometry(page: Any, table: dict[str, Any]) -> None:
    """Compatibility wrapper for geometry-guided OCR line recovery."""
    return _ocr_text_recovery_services()['_recover_missing_ocr_text_line_from_geometry'](
        page, table,
    )




















def _merge_adjacent_header_fragments(
    headers: list[str],
    primary_words_by_column: list[list[dict[str, Any]]],
    primary_line: dict[str, Any],
    lines: list[dict[str, Any]],
    lane_boundaries: list[float],
    page_width: float,
) -> tuple[list[str], list[list[list[float]]]]:
    return _table_continuation_services()["_merge_adjacent_header_fragments"](
        headers, primary_words_by_column, primary_line, lines, lane_boundaries, page_width,
    )


def _extract_repeated_identifier_table(
    page: Any,
    lines: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, float | None]:
    return _table_continuation_services()["_extract_repeated_identifier_table"](page, lines)




























def _table_has_broken_numeric_row_sequence(table: dict[str, Any]) -> bool:
    return _table_continuation_services()["_table_has_broken_numeric_row_sequence"](table)






def _tables_share_recovered_row_geometry(
    existing: dict[str, Any],
    recovered: dict[str, Any],
    *,
    minimum_overlap: float = 0.55,
) -> bool:
    return _table_continuation_services()["_tables_share_recovered_row_geometry"](
        existing, recovered, minimum_overlap=minimum_overlap,
    )



























def extract_tables_from_page(
    page: Any,
    *,
    timing_metrics: dict[str, float] | None = None,
) -> PageExtractionResult:
    """Backward-compatible entry point for per-page table extraction.

    The implementation lives in ``table_extraction.pipeline``; helper names
    remain defined/imported in this module for existing call sites.
    """
    helpers = {name: globals()[name] for name in PAGE_PIPELINE_HELPER_NAMES}
    skipped: list[str] = []
    while True:
        try:
            result = run_page_extraction_pipeline(
                page, timing_metrics=timing_metrics, helpers=helpers,
            )
        except Exception as exc:
            # v2.32: one detection strategy that crashes on an unusual page
            # must not fail the whole page. The strategy that raised is
            # replaced by "found nothing" and the page is extracted again
            # with the others; anything else still raises as before.
            name = _failing_strategy(exc, helpers)
            if name is None or name in skipped or len(skipped) >= len(_STRATEGY_FALLBACKS):
                raise
            logger.exception(
                "Strategi ekstraksi %s gagal pada halaman ini; halaman diproses ulang tanpa strategi itu.",
                name,
            )
            helpers[name] = _STRATEGY_FALLBACKS[name]
            skipped.append(name)
            continue
        if skipped:
            result["skipped_strategies"] = list(skipped)
        return result


def _none(*_args: Any, **_kwargs: Any) -> None:
    return None


# Neutral "found nothing" results, by the shape each strategy returns.
_STRATEGY_FALLBACKS: dict[str, Any] = {
    "_extract_from_native_candidates": lambda *_a, **_k: ([], None),
    "_extract_geometry_tables": lambda *_a, **_k: ([], None),
    "_extract_ocr_raster_grid_tables": lambda *_a, **_k: [],
    "_extract_ocr_rows_by_dynamic_identifier_anchors": _none,
    "_extract_ocr_rows_by_horizontal_rules": _none,
    "_extract_ocr_rows_by_quantity_anchors": _none,
    "_extract_ocr_rows_by_repeated_numeric_lanes": _none,
    "_extract_ocr_rows_by_vertical_item_anchors": _none,
    "_extract_repeated_identifier_table": lambda *_a, **_k: (None, None),
    "_extract_ruled_header_only_tables": lambda *_a, **_k: [],
    "_attach_parent_item_context": _none,
    "_attach_pre_row_context": _none,
    "_annotate_colored_stamp_overlaps": _none,
    "_recover_missing_ocr_text_line_from_geometry": _none,
}


def _failing_strategy(exc: BaseException, helpers: dict[str, Any] | None = None) -> str | None:
    """Name of the strategy the page pipeline was running when ``exc`` arose."""
    codes: list[Any] = []
    tb = exc.__traceback__
    while tb is not None:
        codes.append(tb.tb_frame.f_code)
        tb = tb.tb_next
    by_code = {
        getattr(function, "__code__", None): name
        for name, function in (helpers or {}).items()
        if name in _STRATEGY_FALLBACKS
    }
    for index, code in enumerate(codes[:-1]):
        if code.co_name == "run_page_extraction_pipeline":
            called = codes[index + 1]
            name = by_code.get(called) or called.co_name
            return name if name in _STRATEGY_FALLBACKS else None
    return None
