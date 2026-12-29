"""Structural classification helpers for PDF table candidates.

These helpers classify candidate table shapes and filter duplicate/title-like
regions. They deliberately avoid supplier names, document templates, and fixed
field vocabularies. Source geometry is used only as supporting evidence.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any

from ..table_geometry import _bbox_overlap_ratio
from .text_utils import _clean_cell, _is_item_identifier, _is_numeric_token, numbers_covered


def _effective_candidate_column_count(candidate: dict[str, Any]) -> int:
    """Ignore only trailing columns that are empty in every source row.

    PDF table finders sometimes expose an extra terminal cell when a ruled
    region contains an unused border lane. Keeping that empty lane changes the
    row shape and can prevent recognition of the actual physical grid. Internal
    empty columns are never removed because they may represent real blank cells.
    """
    rows = candidate.get("rows") or []
    declared = int(candidate.get("column_count") or max((len(row) for row in rows), default=0))
    populated = max(
        (index + 1 for row in rows for index, value in enumerate(row) if _clean_cell(value)),
        default=0,
    )
    if 0 < populated < declared:
        return populated
    return declared


def _is_alternating_label_value_grid_candidate(candidate: dict[str, Any]) -> bool:
    """Recognize a physical key/value grid before generic header detection.

    The check relies on repeated alternating label/value lanes, their source
    rectangles, and the compact row count. It does not use field-name lists or
    document type names. Every physical row is retained as source data; no
    synthetic metadata table is created.
    """
    rows = candidate.get("rows") or []
    column_count = int(candidate.get("column_count") or max((len(row) for row in rows), default=0))
    if not (4 <= column_count <= 8 and column_count % 2 == 0 and 2 <= len(rows) <= 6):
        return False

    cell_boxes = candidate.get("cell_bboxes") or []
    if len(cell_boxes) < len(rows):
        return False

    paired_rows = 0
    label_widths: list[float] = []
    value_widths: list[float] = []
    for row_index, row in enumerate(rows):
        boxes = cell_boxes[row_index] if row_index < len(cell_boxes) else []
        valid_pairs = 0
        for label_index in range(0, column_count, 2):
            value_index = label_index + 1
            label = _clean_cell(row[label_index] if label_index < len(row) else "")
            value = _clean_cell(row[value_index] if value_index < len(row) else "")
            if not label or not value:
                continue
            words = re.findall(r"[A-Za-zÀ-ž0-9]+", label)
            if not words or len(label) > 48 or len(words) > 7:
                continue
            if _is_numeric_token(label):
                continue
            # A repeated label lane is made of short descriptive fields, while
            # the adjacent lane carries the corresponding value. The value may
            # be a code, date, person, status, or amount.
            if sum(char.isalpha() for char in label) < max(2, len(label) * 0.35):
                continue
            if label_index < len(boxes) and value_index < len(boxes):
                label_box, value_box = boxes[label_index], boxes[value_index]
                if label_box and value_box and len(label_box) == 4 and len(value_box) == 4:
                    label_width = float(label_box[2]) - float(label_box[0])
                    value_width = float(value_box[2]) - float(value_box[0])
                    if label_width > 0 and value_width > 0:
                        label_widths.append(label_width)
                        value_widths.append(value_width)
            valid_pairs += 1
        if valid_pairs >= column_count // 2:
            paired_rows += 1

    if paired_rows < max(2, int(len(rows) * 0.70)):
        return False
    if not label_widths or not value_widths:
        return False
    # Label lanes are consistently narrower than their neighbouring value
    # lanes. This spatial pattern distinguishes a form grid from an ordinary
    # four/eight-column data table with compact identifiers.
    return float(median(label_widths)) <= float(median(value_widths)) * 0.88


def _looks_like_label_value_region(table: dict[str, Any]) -> bool:
    """Identify compact alternating key/value panels by repeated cell structure.

    This is a layout classifier, not a vocabulary list. It is intentionally
    conservative: it requires multiple label/value pairs repeated across a
    short region, no repeated item-identifier lane, and value lanes that are
    consistently wider or more content-rich than their neighbouring label lanes.
    """
    headers = [_clean_cell(value).strip() for value in (table.get("headers") or [])]
    rows = table.get("rows") or []
    column_count = int(table.get("column_count") or len(headers))
    row_count = int(table.get("row_count") or len(rows))
    if column_count < 4 or column_count % 2 or row_count < 2 or row_count > 5:
        return False
    if not headers or len(headers) < column_count:
        return False

    matrix = [headers[:column_count]]
    matrix.extend(
        [
            [_clean_cell(value).strip() for value in list(row)[:column_count]]
            + [""] * max(0, column_count - len(row))
            for row in rows if isinstance(row, (list, tuple))
        ]
    )
    if len(matrix) < 3:
        return False

    def label_like(value: str) -> bool:
        value = value.strip()
        words = re.findall(r"[A-Za-zÀ-ž]+", value)
        if not value or len(value) > 34 or not 1 <= len(words) <= 4:
            return False
        if re.search(r"\d", value):
            return False
        alpha_chars = sum(character.isalpha() for character in value)
        return alpha_chars / max(1, len(value)) >= 0.68

    def informative_value(value: str) -> bool:
        value = value.strip()
        if not value:
            return False
        return (
            bool(re.search(r"\d", value))
            or len(value) >= 14
            or len(value.split()) >= 2
            or bool(re.search(r"[/@]", value))
        )

    label_values = [
        row[column]
        for row in matrix
        for column in range(0, column_count, 2)
        if row[column]
    ]
    value_values = [
        row[column]
        for row in matrix
        for column in range(1, column_count, 2)
        if row[column]
    ]
    if not label_values or not value_values:
        return False
    label_ratio = sum(label_like(value) for value in label_values) / len(label_values)
    value_ratio = sum(informative_value(value) for value in value_values) / len(value_values)
    if label_ratio < 0.78 or value_ratio < 0.45:
        return False

    # Data tables commonly have a repeated compact identifier in their first
    # column. That independent evidence overrides a form-like appearance.
    first_column_values = [row[0] for row in matrix[1:] if row and row[0]]
    if len(first_column_values) >= 2:
        compact_first_values = sum(
            bool(re.search(r"\d", value.strip()))
            or bool(re.fullmatch(r"[A-Z]{1,4}", value.strip()))
            or bool(re.fullmatch(r"[A-Z]{1,3}[-./][A-Z0-9]{1,12}", value.strip()))
            for value in first_column_values
        )
        if compact_first_values / len(first_column_values) >= 0.50:
            return False

    # Label/value panels normally repeat a narrow label lane beside a wider
    # value lane. Use observed header cell geometry when the parser supplies it.
    widths: dict[int, float] = {}
    for cell in table.get("header_cells") or []:
        if not isinstance(cell, dict):
            continue
        index = int(cell.get("column", -1))
        box = cell.get("source_bbox")
        if 0 <= index < column_count and isinstance(box, (list, tuple)) and len(box) == 4:
            try:
                width = float(box[2]) - float(box[0])
            except (TypeError, ValueError, OverflowError):
                continue
            if width > 0:
                widths[index] = width
    label_widths = [widths[index] for index in range(0, column_count, 2) if index in widths]
    value_widths = [widths[index] for index in range(1, column_count, 2) if index in widths]
    if label_widths and value_widths:
        if float(median(value_widths)) < float(median(label_widths)) * 1.05:
            return False

    return True


def _looks_like_sparse_form_band(headers: list[str], rows: list[list[str]], column_count: int) -> bool:
    """Recognize a single sparse, unheaded label band without calling it items.

    This intentionally uses only row shape and token characteristics. It does
    not depend on document vocabulary, supplier names, or fixed column labels.
    A genuine one-row item table with an identifier or numeric value is retained.
    """
    if headers or len(rows) != 1 or column_count < 3:
        return False
    row = [_clean_cell(value).strip() for value in rows[0]]
    populated = [value for value in row if value]
    if not 2 <= len(populated) <= min(3, column_count - 1):
        return False
    if any(re.search(r"\d", value) for value in populated):
        return False
    if any(len(value) > 44 or len(re.findall(r"[A-Za-zÀ-ž]+", value)) > 5 for value in populated):
        return False
    # Sparse labels should be separated by at least one empty lane; otherwise
    # this could simply be a compact two-cell, one-row transaction.
    occupied = [index for index, value in enumerate(row) if value]
    return len(occupied) >= 2 and any(
        right - left > 1 for left, right in zip(occupied, occupied[1:])
    )


def _table_box_is_valid(table: dict[str, Any]) -> bool:
    box = table.get("source_bbox")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    try:
        x0, y0, x1, y1 = (float(value) for value in box)
    except (TypeError, ValueError, OverflowError):
        return False
    return all(map(lambda value: value == value and abs(value) != float("inf"), (x0, y0, x1, y1))) and x1 > x0 and y1 > y0


def _looks_like_unheaded_metadata_pairs(rows: list[list[str]], column_count: int) -> bool:
    """Detect compact label/value prose panels without using field vocabularies.

    This does not reject a physically identified ``source_grid``: that case is
    handled by the caller before this heuristic. The heuristic targets ordinary
    positioned text that has been split into apparent columns but lacks repeated
    item identifiers, numeric lanes, or a detected header/data relationship.
    """
    if not (2 <= column_count <= 4 and 2 <= len(rows) <= 6):
        return False
    if not rows or any(len(row) < 2 for row in rows):
        return False

    def label_like(value: str) -> bool:
        value = value.strip().rstrip(":：")
        words = re.findall(r"[A-Za-zÀ-ž]+", value)
        if not value or len(value) > 42 or not 1 <= len(words) <= 5:
            return False
        alpha_share = sum(char.isalpha() for char in value) / max(1, len(value))
        return alpha_share >= 0.65 and not re.search(r"\d", value)

    def identifier_or_number(value: str) -> bool:
        compact = re.sub(r"\s+", "", value)
        return bool(
            re.fullmatch(r"(?:\d{1,5}[.)]?|[A-Z]{1,4}[-./][A-Z0-9._/-]{1,18}|[A-Z0-9._/-]{2,18}\d[A-Z0-9._/-]*)", compact)
            or _is_numeric_token(value)
        )

    first_values = [row[0].strip() for row in rows if row[0].strip()]
    if len(first_values) < 2:
        return False
    label_ratio = sum(label_like(value) for value in first_values) / len(first_values)
    identifier_ratio = sum(identifier_or_number(value) for value in first_values) / len(first_values)
    occupied = [sum(bool(value.strip()) for value in row[:column_count]) for row in rows]
    dense_pair_rows = sum(count >= 2 for count in occupied) / len(rows)
    right_values = [row[1].strip() for row in rows if len(row) > 1 and row[1].strip()]
    value_prose_ratio = (
        sum(len(value) >= 28 or len(value.split()) >= 4 for value in right_values)
        / max(1, len(right_values))
    )
    return label_ratio >= 0.70 and identifier_ratio < 0.35 and dense_pair_rows >= 0.75 and value_prose_ratio >= 0.35


def _looks_like_two_column_metadata_form(table: dict[str, Any]) -> bool:
    """Recognize two-column information panels without discarding item tables.

    Headerless panels need repeated short label/value rows. A headed panel is
    rejected only when it has one row of substantial prose in both cells, which
    is characteristic of a pair of information blocks rather than item records.
    """
    if not isinstance(table, dict):
        return False
    headers = [
        _clean_cell(value).strip()
        for value in (table.get("headers") or [])
    ]
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    if table.get("header_detected") or headers:
        # A boxed address/reference panel can be emitted as a two-column
        # header plus one prose-heavy row. Unlike an item table, each cell is
        # a multi-line information block and there is no repeated record lane.
        # Require both cells to contain substantial prose and source geometry;
        # short/numeric one-row tables remain eligible as physical tables.
        if len(headers) != 2 or len(rows) != 1 or not isinstance(rows[0], (list, tuple)) or len(rows[0]) < 2:
            return False
        heading_words = [re.findall(r"[A-Za-zÀ-ž]+", value) for value in headers]
        values = [_clean_cell(value).strip() for value in rows[0][:2]]
        if any(not words or len(words) < 2 for words in heading_words):
            return False
        if any(not value or len(value) < 35 or len(value.split()) < 5 for value in values):
            return False
        if not table.get("source_bbox") or not (table.get("row_source_bboxes") or table.get("cell_source_bboxes")):
            return False
        return True
    if not 2 <= len(rows) <= 8:
        return False
    try:
        column_count = int(table.get("column_count") or max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0))
    except (TypeError, ValueError, OverflowError):
        return False
    if column_count != 2:
        return False

    normalized: list[list[str]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            return False
        normalized.append([_clean_cell(row[0]).strip(), _clean_cell(row[1]).strip()])
    populated = [row for row in normalized if row[0] and row[1]]
    if len(populated) < max(2, int(len(normalized) * 0.75)):
        return False

    labels = [row[0] for row in populated]
    values = [row[1] for row in populated]

    def short_label(value: str) -> bool:
        words = re.findall(r"[A-Za-zÀ-ž]+", value)
        if not value or len(value) > 48 or not 1 <= len(words) <= 5:
            return False
        if re.search(r"\d", value):
            return False
        return sum(char.isalpha() for char in value) / max(1, len(value)) >= 0.62

    label_share = sum(short_label(value) for value in labels) / len(labels)
    unique_share = len({re.sub(r"\s+", " ", value.casefold()) for value in labels}) / len(labels)
    numeric_share = sum(_is_numeric_token(value) for value in values) / len(values)
    descriptive_share = sum(
        len(value) >= 9 or len(value.split()) >= 2 or bool(re.search(r"[/@-]", value))
        for value in values
    ) / len(values)

    # Repeated compact identifiers/numeric values are positive item-table
    # evidence; do not reclassify those rows as a form.
    identifier_share = sum(
        _is_item_identifier(value) or bool(re.search(r"\d", value))
        for value in labels
    ) / len(labels)
    if identifier_share >= 0.35:
        return False

    has_source_geometry = bool(table.get("source_bbox") and (
        table.get("row_source_bboxes") or table.get("cell_source_bboxes")
    ))
    return bool(
        has_source_geometry
        and label_share >= 0.80
        and unique_share >= 0.70
        and numeric_share < 0.35
        and descriptive_share >= 0.50
    )


def _publishable_physical_table(table: dict[str, Any]) -> bool:
    """Require source-backed grid/row evidence before publishing a table.

    This is the common fail-closed publication gate used after candidate
    reconciliation. It deliberately does not require a header or a fixed row
    count: headerless continuations, sparse one-row ruled tables, and borderless
    repeated-lane tables remain eligible when their source evidence supports
    a real row/column structure.
    """
    if not isinstance(table, dict) or table.get("is_source_table") is False:
        return False

    layout = str(table.get("layout_type") or "").casefold()
    role = str(table.get("table_role") or "").casefold()
    source_grid_kind = str(table.get("source_grid_kind") or "").casefold()
    if (
        layout in {"key_value_group", "document_metadata", "document_form", "borderless_summary"}
        or role in {"key_value_group", "document_metadata", "document_header", "document_form", "summary"}
        or source_grid_kind == "alternating_label_value"
        or _looks_like_two_column_metadata_form(table)
    ):
        return False

    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    headers = table.get("headers") if isinstance(table.get("headers"), list) else []
    try:
        declared_columns = int(table.get("column_count") or 0)
    except (TypeError, ValueError, OverflowError):
        declared_columns = 0
    column_count = max(
        declared_columns,
        len(headers),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    if column_count < 2:
        return False

    strategy = str(table.get("detection_strategy") or table.get("row_recovery_strategy") or table.get("recovery_strategy") or "").casefold()
    grid_evidence = str(table.get("source_grid_evidence") or "").casefold()
    explicit_ruled = (
        strategy in {"lines", "native_ruled_header_only", "ocr_raster_grid"}
        or layout == "source_grid"
        or role == "source_grid"
        or "vector_line" in grid_evidence
        or "raster_line" in grid_evidence
        or "slanet_cell_geometry" in grid_evidence
    )
    trusted_borderless = strategy in {
        "geometry_header_anchored",
        "ocr_repeated_numeric_lanes",
        "ocr_repeated_row_geometry",
        "ocr_horizontal_rule_row_bands",
        "ocr_quantity_anchor_bands",
        "ocr_vertical_item_anchor_bands",
        "rapid_table_structure_fallback",
    } or str(table.get("row_recovery_strategy") or "").casefold() in {
        "ocr_repeated_numeric_lanes",
        "ocr_repeated_identifier",
        "ocr_quantity_anchor_bands",
        "ocr_horizontal_rule_row_bands",
        "ocr_vertical_item_anchor_bands",
    }

    # Header-only regions are valid only when the detector explicitly found
    # the two physical horizontal rules that bound a continuation header.
    if not rows:
        return bool(
            strategy == "native_ruled_header_only"
            and table.get("header_detected")
            and len([value for value in headers if _clean_cell(value)]) >= 2
            and _table_box_is_valid(table)
            and table.get("header_source_bbox")
        )

    normalized_rows: list[list[str]] = []
    for row in rows:
        if isinstance(row, dict):
            values = list(row.values())
        elif isinstance(row, (list, tuple)):
            values = list(row)
        else:
            continue
        normalized_rows.append([_clean_cell(value) for value in values[:column_count]])
    if not normalized_rows:
        return False

    populated_counts = [sum(bool(value) for value in row) for row in normalized_rows]
    populated_rows = sum(count >= 2 for count in populated_counts)
    header_detected = bool(table.get("header_detected") or any(_clean_cell(value) for value in headers))
    has_row_geometry = bool(table.get("row_source_bboxes") or table.get("cell_source_bboxes"))
    has_bbox = _table_box_is_valid(table)

    # A detector must provide either physical cell boundaries or independent
    # repeated row/lane evidence. Text being split into columns by itself is
    # never sufficient.
    if has_bbox and table.get("continues_previous_row") and header_detected:
        # v2.42: a sheet with the item header and only the end of the last
        # description. One filled cell is all it has, and it is real text.
        return True
    if explicit_ruled:
        if not has_bbox or max(populated_counts, default=0) < 2:
            return False
        # A ruled single-row table is legitimate when at least two source cells
        # contain data; do not impose a multi-row minimum on physical grids.
        return True

    if not has_bbox or not has_row_geometry:
        return False

    if not explicit_ruled and not trusted_borderless and not header_detected and _looks_like_unheaded_metadata_pairs(normalized_rows, column_count):
        return False

    if trusted_borderless:
        if len(normalized_rows) < 2 or populated_rows < 2:
            # Header + one data row is allowed only with a real header and
            # separate source cell/row geometry.
            if not (
                header_detected
                and len(normalized_rows) == 1
                and populated_counts[0] >= 2
                and (table.get("cell_source_bboxes") or table.get("row_source_bboxes"))
            ):
                return False
        active_columns = [
            column for column in range(column_count)
            if sum(bool(row[column]) if column < len(row) else False for row in normalized_rows) >= 2
        ]
        if len(active_columns) < 2 and len(normalized_rows) > 1:
            return False
        return True

    # Generic candidates without a recognized detector provenance need a
    # conservative structure proof: a detected header plus positioned cells,
    # or multiple repeated populated rows with stable width.
    header_cell_boxes = [
        cell.get("source_bbox")
        for cell in (table.get("header_cells") or [])
        if isinstance(cell, dict) and isinstance(cell.get("source_bbox"), (list, tuple)) and len(cell.get("source_bbox")) == 4
    ]
    if header_detected and populated_rows >= 1 and (table.get("cell_source_bboxes") or len(header_cell_boxes) >= 2):
        return True
    if len(normalized_rows) >= 2 and populated_rows >= 2 and has_row_geometry:
        stable_rows = sum(1 for row in normalized_rows if len(row) >= column_count and sum(bool(value) for value in row) >= 2)
        return stable_rows / len(normalized_rows) >= 0.60
    return False


def _candidate_reuses_peer_rows_as_header_and_body(
    candidate: dict[str, Any],
    peer: dict[str, Any],
) -> bool:
    """Detect a geometry candidate that re-labels rows of an existing table.

    A false candidate can arise when a wide/irregular page region is interpreted
    as a header above a body, while both its header band and body row actually
    overlap two different rows of an already-supported physical table. This is
    stronger evidence than ordinary bbox overlap: the candidate is reusing the
    peer's source row bands as its own header and data.

    The rule is based only on source geometry and detector provenance. It does
    not inspect supplier names, field labels, or document-specific values.
    """
    strategy = str(candidate.get("detection_strategy") or "").casefold()
    if strategy in {"lines", "native_ruled_header_only", "ocr_raster_grid"}:
        return False

    peer_rows = []
    for raw in peer.get("row_source_bboxes") or []:
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            continue
        try:
            box = tuple(float(value) for value in raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if box[2] > box[0] and box[3] > box[1]:
            peer_rows.append(box)
    if len(peer_rows) < 2:
        return False

    raw_header = candidate.get("header_source_bbox")
    if not (isinstance(raw_header, (list, tuple)) and len(raw_header) == 4):
        header_boxes = [
            item.get("source_bbox")
            for item in (candidate.get("header_cells") or [])
            if isinstance(item, dict)
            and isinstance(item.get("source_bbox"), (list, tuple))
            and len(item.get("source_bbox")) == 4
        ]
        if not header_boxes:
            header_boxes = [
                item for item in (candidate.get("header_source_bboxes") or [])
                if isinstance(item, (list, tuple)) and len(item) == 4
            ]
        if not header_boxes:
            return False
        try:
            raw_header = [
                min(float(item[0]) for item in header_boxes),
                min(float(item[1]) for item in header_boxes),
                max(float(item[2]) for item in header_boxes),
                max(float(item[3]) for item in header_boxes),
            ]
        except (TypeError, ValueError, OverflowError):
            return False

    try:
        header = tuple(float(value) for value in raw_header)
    except (TypeError, ValueError, OverflowError):
        return False
    if header[2] <= header[0] or header[3] <= header[1]:
        return False

    candidate_rows = []
    for raw in candidate.get("row_source_bboxes") or []:
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            continue
        try:
            box = tuple(float(value) for value in raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if box[2] > box[0] and box[3] > box[1]:
            candidate_rows.append(box)
    if not candidate_rows:
        return False

    def overlap_ratio(a: tuple[float, ...], b: tuple[float, ...], axis: str) -> float:
        if axis == "x":
            overlap = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
            denominator = min(a[2] - a[0], b[2] - b[0])
        else:
            overlap = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
            denominator = min(a[3] - a[1], b[3] - b[1])
        return overlap / denominator if denominator > 0 else 0.0

    header_matches = [
        index for index, peer_row in enumerate(peer_rows)
        if overlap_ratio(header, peer_row, "y") >= 0.65
        and overlap_ratio(header, peer_row, "x") >= 0.55
    ]
    if not header_matches:
        return False

    # At least one candidate body row must reuse a *different* peer row band.
    # This avoids suppressing a legitimate alternate interpretation of one
    # physical row and requires the candidate's header/body split to be false.
    for candidate_row in candidate_rows:
        if overlap_ratio(candidate_row, header, "y") >= 0.50:
            continue
        for peer_index, peer_row in enumerate(peer_rows):
            if peer_index in header_matches:
                continue
            if (
                overlap_ratio(candidate_row, peer_row, "y") >= 0.65
                and overlap_ratio(candidate_row, peer_row, "x") >= 0.55
            ):
                return True
    return False


def filter_non_data_table_regions(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove header-only and title-like singleton regions from data-table output.

    This is a structural filter, not a document/vendor vocabulary rule. A
    single headerless row made of short heading-style labels is not sufficient
    evidence of a data table. Multi-row headerless tables and one-row tables
    with actual values remain eligible.
    """
    # The publication gate is applied after all candidate producers have been
    # reconciled. Every detector (native, borderless, OCR raster, SLANet, and
    # PDF.js) therefore shares the same minimum evidence standard.
    raw_candidates = [table for table in (tables or []) if isinstance(table, dict)]
    publishable_candidates = [
        table for table in raw_candidates if _publishable_physical_table(table)
    ]
    reused_candidate_ids = {
        id(candidate)
        for candidate in publishable_candidates
        if any(
            peer is not candidate
            and _publishable_physical_table(peer)
            and _candidate_reuses_peer_rows_as_header_and_body(candidate, peer)
            for peer in publishable_candidates
        )
    }
    candidates = [
        table for table in publishable_candidates if id(table) not in reused_candidate_ids
    ]
    if not candidates:
        return []

    def normalized_rows(table: dict[str, Any]) -> list[list[str]]:
        normalized: list[list[str]] = []
        for row in (table.get("rows") or []):
            if isinstance(row, dict):
                values = list(row.values())
            elif isinstance(row, (list, tuple)):
                values = list(row)
            else:
                continue
            normalized.append([_clean_cell(value) for value in values])
        return normalized

    def row_values(table: dict[str, Any]) -> list[str]:
        rows = normalized_rows(table)
        if len(rows) != 1:
            return []
        return [value for value in rows[0] if value]

    def heading_like(value: str) -> bool:
        if not value or len(value) > 44 or re.search(r"\d", value):
            return False
        words = re.findall(r"[A-Za-zÀ-ž]+", value)
        if not words or len(words) > 6:
            return False
        letters = "".join(words)
        if len(letters) < 3:
            return False
        uppercase_ratio = sum(char.isupper() for char in letters) / len(letters)
        title_case_ratio = sum(
            word[0].isupper() and (word[1:].islower() or word[1:].isupper())
            for word in words
        ) / len(words)
        return uppercase_ratio >= 0.72 or title_case_ratio >= 0.80

    substantive_tables = [
        item for item in candidates
        if int(item.get("row_count") or len(item.get("rows") or [])) >= 2
        and (
            bool(item.get("header_detected"))
            or int(item.get("row_count") or len(item.get("rows") or [])) >= 3
        )
    ]

    def overlaps_same_source_region(left: dict[str, Any], right: dict[str, Any]) -> bool:
        left_bbox, right_bbox = left.get("source_bbox"), right.get("source_bbox")
        if not all(isinstance(value, (list, tuple)) and len(value) == 4 for value in (left_bbox, right_bbox)):
            return False
        try:
            return _bbox_overlap_ratio(
                tuple(float(value) for value in left_bbox),
                tuple(float(value) for value in right_bbox),
            ) >= 0.35
        except (TypeError, ValueError, OverflowError):
            return False

    kept: list[dict[str, Any]] = []
    for table in candidates:
        rows = table.get("rows") or []
        row_count = int(table.get("row_count") or len(rows))
        # A header-only candidate is a fragment only when it occupies the same
        # source region as a row-backed table. A separate ruled table on this
        # page remains a distinct result even when another table has body rows.
        if row_count <= 0:
            if any(overlaps_same_source_region(table, other) for other in substantive_tables):
                continue
            kept.append(table)
            continue

        values = row_values(table)
        column_count = int(table.get("column_count") or len(table.get("headers") or []))
        has_overlapping_data_region = any(
            other is not table and overlaps_same_source_region(table, other)
            and int(other.get("row_count") or len(other.get("rows") or [])) >= 2
            for other in substantive_tables
        )
        is_singleton_label_strip = (
            row_count == 1
            and not bool(table.get("header_detected"))
            and 2 <= column_count <= 3
            and 2 <= len(values) <= 3
            and all(heading_like(value) for value in values)
            and has_overlapping_data_region
        )

        # A compact, unheaded two-column panel can be returned by a PDF table
        # detector even though its cells are narrative fields rather than a
        # repeated data grid. Detect this from row structure only: a heading-
        # like first row followed by a small number of prose-heavy rows. A
        # multi-row table with concise values, identifiers, or numeric lanes is
        # retained, regardless of its document type or column labels.
        rows = normalized_rows(table)
        first_row_is_labels = (
            not bool(table.get("header_detected"))
            and 2 <= column_count <= 3
            and len(rows) >= 2
            and 2 <= len([value for value in rows[0] if value]) <= 3
            and all(heading_like(value) for value in rows[0] if value)
        )
        following_rows = rows[1:]
        prose_cells = [
            value for row in following_rows for value in row
            if value and (len(value) >= 52 or value.count("\n") >= 1)
        ]
        numeric_only_cells = [
            value for row in following_rows for value in row
            if value and re.fullmatch(r"\s*[-+]?[$€£₹]?\s*\d[\d,]*(?:\.\d+)?%?\s*", value)
        ]
        compact_panel = (
            first_row_is_labels
            and row_count <= 3
            and len(prose_cells) >= 2
            and not numeric_only_cells
            and has_overlapping_data_region
        )
        if is_singleton_label_strip or compact_panel:
            continue
        kept.append(table)

    return _one_table_per_region(kept)


def _values_per_cell(table: dict[str, Any]) -> float:
    """Average count of numbers in the cells that hold any (1.0 is ideal)."""
    counts = [
        len(re.findall(r"\d+(?:[.,]\d+)*", str(value or "")))
        for row in table.get("rows") or [] if isinstance(row, (list, tuple)) for value in row
    ]
    counts = [count for count in counts if count]
    return sum(counts) / len(counts) if counts else 0.0


def _one_table_per_region(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Never publish the same printed area twice (v2.42).

    Two detectors can read one table in different ways: one row that holds
    every item, and the items one by one. Both used to appear, on screen and
    in Excel. When both hold the same numbers, the reading with one value per
    cell stays. When they differ, nothing is dropped and the crowded one asks
    for a check.
    """
    def box_of(table: dict[str, Any]) -> tuple[float, ...] | None:
        return tuple(float(value) for value in table["source_bbox"]) if _table_box_is_valid(table) else None

    dropped: set[int] = set()
    for index, first in enumerate(tables):
        for second in tables[index + 1:]:
            if id(first) in dropped or id(second) in dropped:
                continue
            a, b = box_of(first), box_of(second)
            if a is None or b is None:
                continue
            shared = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
            smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
            if smaller <= 0 or shared / smaller < 0.75:
                continue
            crowded, tidy = sorted(
                (first, second), key=lambda table: (_values_per_cell(table), -len(table.get("rows") or [])), reverse=True,
            )
            if _values_per_cell(crowded) < _values_per_cell(tidy) + 0.5:
                continue
            if numbers_covered(crowded, tidy) >= 0.90:
                dropped.add(id(crowded))
            elif numbers_covered(tidy, crowded) >= 0.90:
                issues = crowded.setdefault("review_issues", [])
                if isinstance(issues, list) and not any(
                    isinstance(issue, dict) and issue.get("code") == "region_read_twice" for issue in issues
                ):
                    issues.append({
                        "code": "region_read_twice",
                        "message": "Area ini terbaca dua kali dengan susunan berbeda. Pakai tabel yang barisnya sesuai halaman sumber.",
                        "source_bbox": list(crowded["source_bbox"]),
                    })
                crowded["review_required"] = True
    return [table for table in tables if id(table) not in dropped]


def classify_table_regions(tables: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify source-region candidates without silently losing uncertainty.

    ``filter_non_data_table_regions`` remains the publication gate for backward
    compatibility.  This companion function explains its decisions and keeps
    compact, value-free diagnostics for candidates that are not published.

    The four outcomes have distinct meanings:

    * ``physical_table``: passes the existing source-backed publication gate;
    * ``document_form``: structurally resembles a metadata/form region that is
      deliberately outside the line-item table output contract;
    * ``non_table``: has explicit non-source/summary semantics or no usable
      table content;
    * ``needs_review``: contains candidate content but lacks enough evidence
      to safely publish or reject it.

    The function never mutates candidate dictionaries and never copies cell
    text into the diagnostic result.  Reviewers can use the source bounding box
    and candidate index to inspect the original PDF region.
    """
    candidates = [item for item in (tables or []) if isinstance(item, dict)]
    physical_tables = filter_non_data_table_regions(candidates)

    def valid_box(candidate: dict[str, Any]) -> tuple[float, float, float, float] | None:
        box = candidate.get("source_bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            return None
        try:
            x0, y0, x1, y1 = (float(value) for value in box)
        except (TypeError, ValueError, OverflowError):
            return None
        if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
            return None
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1

    def intersection_ratio(
        left: tuple[float, float, float, float],
        right: tuple[float, float, float, float],
        *,
        axis: str,
    ) -> float:
        if axis == "x":
            overlap = max(0.0, min(left[2], right[2]) - max(left[0], right[0]))
            denominator = min(left[2] - left[0], right[2] - right[0])
        else:
            overlap = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
            denominator = min(left[3] - left[1], right[3] - right[1])
        return overlap / denominator if denominator > 0 else 0.0

    def row_boxes(candidate: dict[str, Any]) -> list[tuple[float, float, float, float]]:
        boxes: list[tuple[float, float, float, float]] = []
        for item in candidate.get("row_source_bboxes") or []:
            if not isinstance(item, (list, tuple)) or len(item) != 4:
                continue
            try:
                box = tuple(float(value) for value in item)
            except (TypeError, ValueError, OverflowError):
                continue
            if box[2] > box[0] and box[3] > box[1]:
                boxes.append(box)  # type: ignore[arg-type]
        return boxes

    def rows_align(left: dict[str, Any], right: dict[str, Any]) -> bool:
        left_rows, right_rows = row_boxes(left), row_boxes(right)
        if not left_rows or not right_rows:
            return False
        if abs(len(left_rows) - len(right_rows)) > 1:
            return False
        matched = 0
        for left_row in left_rows:
            if any(
                intersection_ratio(left_row, right_row, axis="y") >= 0.50
                or abs(
                    ((left_row[1] + left_row[3]) / 2.0)
                    - ((right_row[1] + right_row[3]) / 2.0)
                ) <= max(4.0, min(left_row[3] - left_row[1], right_row[3] - right_row[1]) * 0.40)
                for right_row in right_rows
            ):
                matched += 1
        return matched / max(1, len(left_rows)) >= 0.75

    def header_coverage(candidate: dict[str, Any], peer: dict[str, Any]) -> float:
        candidate_headers = {
            re.sub(r"[^a-z0-9]+", "", _clean_cell(value).casefold())
            for value in (candidate.get("headers") or [])
            if _clean_cell(value).strip()
        }
        peer_headers = [
            re.sub(r"[^a-z0-9]+", "", _clean_cell(value).casefold())
            for value in (peer.get("headers") or [])
            if _clean_cell(value).strip()
        ]
        peer_headers = [value for value in peer_headers if value]
        if not candidate_headers or not peer_headers:
            return 0.0
        matched = sum(value in candidate_headers for value in peer_headers)
        return matched / len(peer_headers)

    def is_composite_geometry_candidate(candidate: dict[str, Any]) -> bool:
        """Reject a broad geometry interpretation spanning separate ruled grids.

        A geometry candidate is considered composite only when two independent
        ruled candidates are both substantially contained by it, occupy
        horizontally disjoint regions on the same row bands, and their rows
        align. Overlap alone is not sufficient.
        """
        strategy = str(candidate.get("detection_strategy") or "").casefold()
        if strategy in {"lines", "native_ruled_header_only", "ocr_raster_grid"}:
            return False
        container = valid_box(candidate)
        if container is None:
            return False
        candidate_rows = row_boxes(candidate)
        if len(candidate_rows) < 2:
            return False

        anchors: list[dict[str, Any]] = []
        for peer in candidates:
            if peer is candidate:
                continue
            peer_strategy = str(peer.get("detection_strategy") or "").casefold()
            if peer_strategy not in {"lines", "ocr_raster_grid"}:
                continue
            peer_box = valid_box(peer)
            peer_row_count = int(peer.get("row_count") or len(peer.get("rows") or []))
            if peer_box is None or peer_row_count < 2:
                continue
            if (
                intersection_ratio(container, peer_box, axis="x") < 0.78
                or intersection_ratio(container, peer_box, axis="y") < 0.65
            ):
                continue
            if not rows_align(candidate, peer):
                continue
            # The broad candidate must visibly concatenate the ruled regions'
            # own header labels. This is stronger evidence than bbox overlap
            # and avoids rejecting a legitimate wide table because of layout
            # proximity alone.
            if header_coverage(candidate, peer) < 0.66:
                continue
            # Each row of the broad candidate must materially cover the
            # ruled region's horizontal extent. This rejects mere bbox
            # proximity or a shared page-wide container.
            peer_rows = row_boxes(peer)
            covered_rows = 0
            for peer_row in peer_rows:
                if any(
                    max(0.0, min(candidate_row[2], peer_row[2]) - max(candidate_row[0], peer_row[0]))
                    / max(1.0, peer_row[2] - peer_row[0]) >= 0.70
                    and intersection_ratio(candidate_row, peer_row, axis="y") >= 0.35
                    for candidate_row in candidate_rows
                ):
                    covered_rows += 1
            if covered_rows / max(1, len(peer_rows)) < 0.70:
                continue
            anchors.append(peer)

        for index, left in enumerate(anchors):
            left_box = valid_box(left)
            if left_box is None:
                continue
            for right in anchors[index + 1:]:
                right_box = valid_box(right)
                if right_box is None:
                    continue
                if intersection_ratio(left_box, right_box, axis="x") <= 0.10:
                    if intersection_ratio(left_box, right_box, axis="y") >= 0.65:
                        return True
        return False

    composite_ids = {
        id(candidate)
        for candidate in candidates
        if is_composite_geometry_candidate(candidate)
    }
    reused_row_candidate_ids = {
        id(candidate)
        for candidate in candidates
        if any(
            peer is not candidate
            and id(peer) in {id(item) for item in physical_tables}
            and _candidate_reuses_peer_rows_as_header_and_body(candidate, peer)
            for peer in candidates
        )
    }
    if composite_ids or reused_row_candidate_ids:
        physical_tables = [
            item for item in physical_tables
            if id(item) not in composite_ids and id(item) not in reused_row_candidate_ids
        ]
    physical_ids = {id(item) for item in physical_tables}

    document_form_layouts = {
        "document_form",
        "document_metadata",
        "key_value_group",
    }
    document_form_roles = {
        "document_header",
        "document_metadata",
        "key_value_group",
    }
    non_table_layouts = {"borderless_summary", "summary"}
    non_table_roles = {"summary"}

    regions: list[dict[str, Any]] = []
    document_form_regions: list[dict[str, Any]] = []
    non_table_regions: list[dict[str, Any]] = []
    review_candidates: list[dict[str, Any]] = []

    for candidate_index, candidate in enumerate(candidates):
        headers = candidate.get("headers") if isinstance(candidate.get("headers"), list) else []
        rows = candidate.get("rows") if isinstance(candidate.get("rows"), list) else []
        row_count = int(candidate.get("row_count") or len(rows))
        column_count = int(
            candidate.get("column_count")
            or max(
                len(headers),
                max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
            )
        )
        layout = str(candidate.get("layout_type") or "").casefold()
        role = str(candidate.get("table_role") or "").casefold()
        grid_kind = str(candidate.get("source_grid_kind") or "").casefold()
        strategy = str(
            candidate.get("detection_strategy")
            or candidate.get("row_recovery_strategy")
            or candidate.get("recovery_strategy")
            or ""
        ).casefold()
        source_bbox = candidate.get("source_bbox")
        has_source_bbox = _table_box_is_valid(candidate)
        has_row_geometry = bool(candidate.get("row_source_bboxes"))
        has_cell_geometry = bool(candidate.get("cell_source_bboxes") or candidate.get("cell_bboxes"))
        has_text = any(
            _clean_cell(value).strip()
            for row in rows if isinstance(row, (list, tuple))
            for value in row
        ) or any(_clean_cell(value).strip() for value in headers)

        evidence = {
            "row_count": row_count,
            "column_count": column_count,
            "header_detected": bool(candidate.get("header_detected") or headers),
            "has_source_bbox": has_source_bbox,
            "has_row_geometry": has_row_geometry,
            "has_cell_geometry": has_cell_geometry,
            "detection_strategy": strategy or None,
            "layout_type": layout or None,
            "table_role": role or None,
            "source_grid_kind": grid_kind or None,
        }

        reasons: list[str] = []
        if candidate.get("is_source_table") is False:
            classification = "non_table"
            reasons.append("explicitly_not_a_source_table")
        elif layout in document_form_layouts or role in document_form_roles or grid_kind == "alternating_label_value":
            classification = "document_form"
            reasons.append("explicit_document_form_or_metadata_role")
        elif layout in non_table_layouts or role in non_table_roles:
            classification = "non_table"
            reasons.append("summary_region_outside_table_output_contract")
        elif (
            _is_alternating_label_value_grid_candidate(candidate)
            or _looks_like_label_value_region(candidate)
            or _looks_like_two_column_metadata_form(candidate)
            or _looks_like_sparse_form_band(headers, rows, column_count)
        ):
            classification = "document_form"
            reasons.append("repeated_label_value_or_form_layout")
        elif id(candidate) in reused_row_candidate_ids:
            classification = "non_table"
            reasons.append("candidate_reuses_existing_table_rows_as_header_and_body")
        elif id(candidate) in composite_ids:
            classification = "non_table"
            reasons.append("composite_candidate_spans_multiple_ruled_regions")
        elif id(candidate) in physical_ids:
            classification = "physical_table"
            reasons.append("passes_source_backed_publication_gate")
        elif not has_text:
            classification = "non_table"
            reasons.append("empty_region_candidate")
        else:
            classification = "needs_review"
            reasons.append("insufficient_physical_table_evidence")
            if not has_source_bbox:
                reasons.append("missing_or_invalid_source_bbox")
            if not (has_row_geometry or has_cell_geometry):
                reasons.append("missing_row_or_cell_geometry")
            if row_count <= 0:
                reasons.append("no_data_rows_detected")

        summary = {
            "candidate_index": candidate_index,
            "classification": classification,
            "reason_codes": reasons,
            "source_bbox": (
                [float(value) for value in source_bbox]
                if has_source_bbox and isinstance(source_bbox, (list, tuple))
                else None
            ),
            "evidence": evidence,
        }
        regions.append(summary)
        if classification == "document_form":
            document_form_regions.append(summary)
        elif classification == "non_table":
            non_table_regions.append(summary)
        elif classification == "needs_review":
            review_candidates.append(summary)

    summary = {
        "candidate_count": len(candidates),
        "physical_table_count": len(physical_tables),
        "document_form_region_count": len(document_form_regions),
        "non_table_region_count": len(non_table_regions),
        "review_candidate_count": len(review_candidates),
    }
    return {
        "physical_tables": physical_tables,
        "regions": regions,
        "document_form_regions": document_form_regions,
        "non_table_regions": non_table_regions,
        "review_candidates": review_candidates,
        "summary": summary,
    }
