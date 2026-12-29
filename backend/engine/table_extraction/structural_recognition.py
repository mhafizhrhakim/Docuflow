"""Explicit structural annotations for source-backed table extraction.

The extractor keeps its established ``headers`` / ``rows`` arrays for backward
compatibility.  This module adds a parallel, additive structure describing the
source roles of headers, data rows, context, and continuation fragments.
It never invents cell values or reorders the extracted rows.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .smart_review import build_smart_review_report

STRUCTURE_VERSION = 1

_CONTEXT_TYPE_MAP = {
    "section_context": "section_context",
    "possible_section_heading": "section_context",
    "parent_item_heading": "parent_item_context",
    "item_attribute_continuation": "continuation",
    "post_table_context": "document_context",
    # Recognised structurally (an exact repeat of the header; label lines
    # beside an equal number of amounts): not uncertain, so no review flag.
    "repeated_header": "repeated_header",
    "stacked_totals_context": "summary_context",
    # v2.42: text around the items of a grid without row rules. Its place is
    # known (above the first item, below the last one), so no review flag.
    "text_above_first_item": "section_context",
    "previous_page_continuation": "continued_text",
    "table_footer_text": "document_context",
    "unclassified_context": "needs_review",
}


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _as_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _normalized_row(row: Any) -> tuple[str, ...]:
    if not isinstance(row, (list, tuple)):
        return ()
    return tuple(_clean_text(value).casefold() for value in row)


def _valid_bbox(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        box = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(item) for item in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return [round(item, 2) for item in box]


def _header_rows(table: dict[str, Any]) -> list[list[str]]:
    result: list[list[str]] = []
    for row in table.get("header_rows") or []:
        if isinstance(row, (list, tuple)) and any(_clean_text(value) for value in row):
            result.append([_clean_text(value) for value in row])
    if not result and table.get("header_detected"):
        headers = table.get("headers") or []
        if isinstance(headers, (list, tuple)) and any(_clean_text(value) for value in headers):
            result.append([_clean_text(value) for value in headers])
    return result


def _source_document_header_regions(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return value-free descriptors for explicitly identified document headers."""
    regions: list[dict[str, Any]] = []
    seen: set[tuple[float, ...]] = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        role = _clean_text(candidate.get("table_role")).casefold()
        layout = _clean_text(candidate.get("layout_type")).casefold()
        if role != "document_header" and layout != "document_header":
            continue
        bbox = _valid_bbox(candidate.get("source_bbox"))
        key = tuple(bbox) if bbox else ()
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        regions.append({
            "type": "document_header",
            "source_bbox": bbox,
            "detection_strategy": candidate.get("detection_strategy"),
            "detection_confidence": candidate.get("detection_confidence"),
            "source_page": candidate.get("source_page"),
        })
    regions.sort(key=lambda item: (
        float((item.get("source_bbox") or [0.0, 0.0])[1]),
        float((item.get("source_bbox") or [0.0, 0.0])[0]),
    ))
    return regions


def _normalized_header_label(value: Any) -> str:
    text = _clean_text(value).casefold()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _identifier_column_index(table: dict[str, Any]) -> int | None:
    """Find an explicit item/line identifier column from source header labels.

    Do not infer an identifier from numeric-looking cell values alone: quantity,
    code, amount, and item number lanes can all contain digits.
    """
    headers = table.get("headers") or []
    if not isinstance(headers, (list, tuple)):
        return None
    accepted = {
        "no", "no item", "item no", "item number", "item",
        "line", "line no", "line number", "sequence", "seq",
        "ref", "reference", "row no", "row number",
    }
    for index, header in enumerate(headers):
        normalized = _normalized_header_label(header)
        if normalized in accepted:
            return index
    return None


def _annotate_review_issue_locations(table: dict[str, Any]) -> None:
    """Add stable, user-facing row/cell locations to review issues.

    Existing zero-based row_index/column_index fields remain unchanged for API
    compatibility. New row_number/column_number fields are one-based display
    positions within the extracted table. Item identifiers are emitted only
    when an explicit identifier header is available.
    """
    issues = table.get("review_issues")
    rows = table.get("rows")
    if not isinstance(issues, list) or not isinstance(rows, list):
        return

    headers = table.get("headers") or []
    if not isinstance(headers, (list, tuple)):
        headers = []
    row_boxes = table.get("row_source_bboxes") or []
    cell_boxes = table.get("cell_source_bboxes") or []
    cell_ocr = table.get("cell_ocr_data") or []
    identifier_column = _identifier_column_index(table)
    page_number = table.get("source_page") or table.get("page_number")
    table_index = table.get("table_index")

    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if page_number is not None:
            issue.setdefault("page_number", page_number)
        if table_index is not None:
            issue.setdefault("table_index", table_index)

        try:
            row_index = int(issue.get("row_index"))
        except (TypeError, ValueError):
            row_index = None
        try:
            column_index = int(issue.get("column_index"))
        except (TypeError, ValueError):
            column_index = None

        if row_index is not None and 0 <= row_index < len(rows):
            row = rows[row_index]
            values = list(row) if isinstance(row, (list, tuple)) else []
            issue.setdefault("row_number", row_index + 1)
            if identifier_column is not None and identifier_column < len(values):
                identifier = _clean_text(values[identifier_column])
                if identifier:
                    issue.setdefault("item_identifier", identifier)
                    issue.setdefault("item_identifier_column_index", identifier_column)
            if row_index < len(row_boxes):
                issue.setdefault("row_source_bbox", _valid_bbox(row_boxes[row_index]))

            if column_index is not None and column_index >= 0:
                issue.setdefault("column_number", column_index + 1)
                if column_index < len(headers):
                    header_name = _clean_text(headers[column_index])
                    if header_name:
                        issue.setdefault("column_name", header_name)
                if column_index < len(values):
                    issue.setdefault("cell_value", _clean_text(values[column_index]))
                cell_bbox = None
                if (
                    row_index < len(cell_boxes)
                    and isinstance(cell_boxes[row_index], (list, tuple))
                    and column_index < len(cell_boxes[row_index])
                ):
                    cell_bbox = _valid_bbox(cell_boxes[row_index][column_index])
                if (
                    row_index < len(cell_ocr)
                    and isinstance(cell_ocr[row_index], (list, tuple))
                    and column_index < len(cell_ocr[row_index])
                ):
                    evidence = cell_ocr[row_index][column_index]
                    if isinstance(evidence, dict):
                        if cell_bbox is None:
                            cell_bbox = _valid_bbox(evidence.get("source_bbox"))
                        words = evidence.get("words")
                        if isinstance(words, list):
                            issue.setdefault("ocr_words", [
                                {
                                    "text": _clean_text(word.get("text")),
                                    "confidence": word.get("confidence"),
                                    "source_bbox": _valid_bbox(word.get("source_bbox") or word.get("bbox")),
                                }
                                for word in words if isinstance(word, dict)
                            ])
                if cell_bbox is not None:
                    issue.setdefault("cell_source_bbox", cell_bbox)

        row_indices = issue.get("row_indices")
        if isinstance(row_indices, (list, tuple)):
            mapped_rows: list[dict[str, Any]] = []
            for raw_index in row_indices:
                try:
                    index = int(raw_index)
                except (TypeError, ValueError):
                    continue
                if not 0 <= index < len(rows):
                    continue
                row = rows[index]
                values = list(row) if isinstance(row, (list, tuple)) else []
                identifier = (
                    _clean_text(values[identifier_column])
                    if identifier_column is not None and identifier_column < len(values)
                    else None
                )
                mapped_rows.append({
                    "row_index": index,
                    "row_number": index + 1,
                    "item_identifier": identifier or None,
                    "source_bbox": _valid_bbox(row_boxes[index]) if index < len(row_boxes) else None,
                })
            issue.setdefault("affected_rows", mapped_rows)


_AMOUNT_RE = re.compile(r"\d[\d.,]*[.,]\d{2}(?!\d)")


def _is_clear_section_heading(context: dict[str, Any], table: dict[str, Any]) -> bool:
    """A heading line between item rows ("007 IMPA", "Chain Hoists Spur-gear").

    It is unambiguous when it spans the table, or when it is a short text
    without any amount: an item row always carries quantities/prices in other
    lanes, which would have kept it a data row. Text with an amount may be a
    misread item row and stays a review item.
    """
    text = _clean_text(context.get("text"))
    if not text or _AMOUNT_RE.search(text):
        return False
    return _spans_table_width(context, table) or len(text) <= 80


def _spans_table_width(context: dict[str, Any], table: dict[str, Any]) -> bool:
    """A section banner printed across (most of) the table is unambiguous."""
    box = _valid_bbox(context.get("source_bbox"))
    table_box = _valid_bbox(table.get("source_bbox"))
    if not box or not table_box:
        return False
    return (box[2] - box[0]) >= 0.60 * max(1.0, table_box[2] - table_box[0])


def annotate_table_structure(table: dict[str, Any]) -> dict[str, Any]:
    """Attach explicit structural roles without changing table cell content.

    ``row_classifications`` is aligned one-to-one with ``rows``. Header rows
    detected in the source are represented separately as ``table_header``.
    Continuation fragments refer to their owning row/column and retain source
    geometry where the extractor has it. Context rows preserve their original
    ``type`` in ``source_type`` while exposing a normalized structural type.
    """
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    headers = _header_rows(table)
    header_signatures = {signature for signature in map(_normalized_row, headers) if signature}
    raw_row_boxes = table.get("row_source_bboxes") or []
    raw_cell_boxes = table.get("cell_source_bboxes") or []
    raw_cell_ocr = table.get("cell_ocr_data") or []
    raw_continuations = table.get("row_continuations") or []
    # New provenance is parallel to, but deliberately separate from, the
    # legacy row_continuations field. Both sources feed the structural view.
    raw_continuation_evidence = table.get("row_continuation_evidence") or []
    parent_links = table.get("row_parent_links") or []

    parent_by_row: dict[int, list[dict[str, Any]]] = {}
    normalized_parent_links: list[dict[str, Any]] = []
    for link in parent_links:
        if not isinstance(link, dict):
            continue
        try:
            row_index = int(link.get("row_index"))
        except (TypeError, ValueError):
            normalized_parent_links.append({
                **dict(link),
                "link_status": "row_unresolved",
                "row_number": None,
                "review_required": True,
            })
            continue
        parent_identifier = _clean_text(link.get("parent_identifier")) or None
        child_identifier = _clean_text(link.get("child_identifier")) or None
        if not 0 <= row_index < len(rows):
            normalized_parent_links.append({
                **dict(link),
                "link_status": "row_out_of_range",
                "row_number": None,
                "review_required": True,
            })
            continue
        link_status = (
            "linked" if parent_identifier and child_identifier
            else "parent_identifier_unavailable" if not parent_identifier
            else "child_identifier_unavailable"
        )
        normalized_link = {
            **dict(link),
            "parent_identifier": parent_identifier,
            "child_identifier": child_identifier,
            "row_number": row_index + 1,
            "link_status": link_status,
            "review_required": link_status != "linked",
        }
        normalized_parent_links.append(normalized_link)
        parent_by_row.setdefault(row_index, []).append(normalized_link)

    row_classifications: list[dict[str, Any]] = []
    row_centers: list[tuple[int, float]] = []
    row_order_valid = True
    previous_center: float | None = None
    previous_top: float | None = None
    column_count = max(
        int(table.get("column_count") or 0),
        len(table.get("headers") or []),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )

    for row_index, row in enumerate(rows):
        values = list(row) if isinstance(row, (list, tuple)) else []
        signature = _normalized_row(values)
        is_repeated_header = bool(signature and signature in header_signatures)
        row_type = "table_header" if is_repeated_header else "data_row"
        row_bbox = _valid_bbox(
            raw_row_boxes[row_index] if row_index < len(raw_row_boxes) else None
        )
        if row_bbox:
            center_y = (row_bbox[1] + row_bbox[3]) / 2.0
            row_centers.append((row_index, center_y))
            # v2.42: a cell that spans several rows makes the first of them
            # tall and moves its middle below the next row. Rows are out of
            # order only when their top edge lies higher as well.
            if (
                previous_center is not None and previous_top is not None
                and center_y < previous_center - 1.5 and row_bbox[1] < previous_top - 1.5
            ):
                row_order_valid = False
            previous_center, previous_top = center_y, row_bbox[1]

        source_cells = raw_cell_boxes[row_index] if row_index < len(raw_cell_boxes) else []
        ocr_cells = raw_cell_ocr[row_index] if row_index < len(raw_cell_ocr) else []
        cells: list[dict[str, Any]] = []
        for column_index in range(max(column_count, len(values))):
            cell_box = (
                source_cells[column_index]
                if isinstance(source_cells, (list, tuple)) and column_index < len(source_cells)
                else None
            )
            ocr_evidence = (
                ocr_cells[column_index]
                if isinstance(ocr_cells, (list, tuple)) and column_index < len(ocr_cells)
                else None
            )
            if not isinstance(ocr_evidence, dict):
                ocr_evidence = {}
            evidence_words = ocr_evidence.get("words")
            canonical_value = _clean_text(values[column_index]) if column_index < len(values) else ""
            header_label = (
                _clean_text(table.get("headers", [])[column_index])
                if isinstance(table.get("headers"), (list, tuple))
                and column_index < len(table.get("headers", []))
                else None
            )
            source_cell_bbox = _valid_bbox(cell_box)
            bbox_source = "table_cell_geometry" if source_cell_bbox else None
            if source_cell_bbox is None:
                source_cell_bbox = _valid_bbox(ocr_evidence.get("source_bbox"))
                if source_cell_bbox:
                    bbox_source = "ocr_cell_evidence"
            ocr_word_records = []
            if isinstance(evidence_words, list):
                for word in evidence_words:
                    if not isinstance(word, dict) or not _clean_text(word.get("text")):
                        continue
                    ocr_word_records.append({
                        "text": _clean_text(word.get("text")),
                        "confidence": word.get("confidence"),
                        "source_bbox": _valid_bbox(word.get("source_bbox") or word.get("bbox")),
                    })
            cells.append({
                "type": "data_cell",
                "column_index": column_index,
                "column_name": header_label,
                "assignment_status": "mapped_by_header" if header_label else "column_unlabeled",
                "value": canonical_value,
                "value_present": bool(canonical_value),
                "source_bbox": source_cell_bbox,
                "bbox_source": bbox_source,
                "geometry_status": "available" if source_cell_bbox else "unavailable",
                "ocr_status": ocr_evidence.get("status"),
                "ocr_confidence": ocr_evidence.get("confidence"),
                "ocr_word_count": len(evidence_words) if isinstance(evidence_words, list) else None,
                "ocr_words": ocr_word_records,
            })

        row_parent_records = parent_by_row.get(row_index, [])
        distinct_parent_relations = {
            (link.get("parent_identifier"), link.get("child_identifier"))
            for link in row_parent_records
            if link.get("parent_identifier") or link.get("child_identifier")
        }
        parent = row_parent_records[0] if row_parent_records else None
        parent_conflict = len(distinct_parent_relations) > 1
        parent_needs_review = parent_conflict or any(
            bool(link.get("review_required")) for link in row_parent_records
        )
        if parent_conflict:
            parent = None
        row_classifications.append({
            "type": row_type,
            "row_index": row_index,
            "row_number": row_index + 1,
            "source_page": table.get("source_page") or table.get("page_number"),
            "source_order": row_index,
            "source_bbox": row_bbox,
            "cells": cells,
            "review_required": parent_needs_review or bool(
                row_index < len(table.get("rows_need_review") or [])
                and table["rows_need_review"][row_index]
            ),
            "parent_identifier": parent.get("parent_identifier") if parent else None,
            "child_identifier": parent.get("child_identifier") if parent else None,
            "parent_relation_status": "ambiguous" if parent_conflict else (
                parent.get("link_status") if parent else "unlinked"
            ),
        })

    # A partial set of row boxes can show a mismatch, but cannot prove the
    # complete source order. Report that distinction instead of treating
    # missing geometry as a verified order.
    valid_row_box_count = len(row_centers)
    row_order_coverage = (valid_row_box_count / len(rows)) if rows else 0.0
    if not rows or valid_row_box_count == 0:
        row_order_status = "unavailable"
    elif not row_order_valid:
        row_order_status = "mismatch"
    elif valid_row_box_count == len(rows):
        row_order_status = "verified"
    else:
        row_order_status = "partial"

    # Keep the physical row order exactly as extracted. A conflicting vertical
    # order becomes a review signal instead of silently sorting source data.
    if not row_order_valid:
        for record in row_classifications:
            record["source_order_consistent"] = False
        table["structural_review_required"] = True
        table["review_required"] = True
        table["validation_status"] = "needs_review"
        issues = table.get("review_issues")
        if not isinstance(issues, list):
            issues = list(issues) if isinstance(issues, tuple) else []
            table["review_issues"] = issues
        if not any(
            isinstance(issue, dict) and issue.get("code") == "source_row_order_mismatch"
            for issue in issues
        ):
            issues.append({
                "code": "source_row_order_mismatch",
                "message": "Urutan baris hasil ekstraksi tidak sesuai urutan vertikal sumber; baris dipertahankan dan perlu diperiksa.",
                "source_bbox": _valid_bbox(table.get("source_bbox")),
            })
    else:
        for record in row_classifications:
            record["source_order_consistent"] = (
                True if row_order_status == "verified" else None
            )

    header_elements = []
    header_bboxes = table.get("header_source_bboxes") or []
    single_header_box = table.get("header_source_bbox")
    raw_header_cells = table.get("header_cells") or []
    for index, header_row in enumerate(headers):
        bbox = _valid_bbox(header_bboxes[index] if index < len(header_bboxes) else None)
        if bbox is None and index == 0:
            bbox = _valid_bbox(single_header_box)

        header_cell_records: list[dict[str, Any]] = []
        for column, text in enumerate(header_row):
            matches: list[tuple[int, dict[str, Any]]] = []
            for candidate in raw_header_cells:
                if not isinstance(candidate, dict):
                    continue
                try:
                    candidate_row = int(candidate.get("row", 0))
                    candidate_column = int(candidate.get("column", 0))
                    candidate_colspan = max(1, int(candidate.get("colspan") or 1))
                except (TypeError, ValueError, OverflowError):
                    continue
                if candidate_row == index and candidate_column <= column < candidate_column + candidate_colspan:
                    # Prefer the narrowest source cell when a spanning parent
                    # header and a child header both overlap this column.
                    matches.append((candidate_colspan, candidate))
            matched = min(matches, key=lambda item: item[0])[1] if matches else {}
            cell_bbox = _valid_bbox(matched.get("source_bbox"))
            header_cell_records.append({
                "type": "header_cell",
                "column_index": column,
                "text": text,
                "rowspan": max(1, int(matched.get("rowspan") or 1)) if matched else 1,
                "colspan": max(1, int(matched.get("colspan") or 1)) if matched else 1,
                "source_bbox": cell_bbox,
                "geometry_status": "available" if cell_bbox else "unavailable",
            })
        header_elements.append({
            "type": "table_header",
            "header_row_index": index,
            "cells": header_cell_records,
            "source_bbox": bbox,
            "geometry_status": "available" if bbox else "unavailable",
        })

    context_elements: list[dict[str, Any]] = []
    continuation_segments: list[dict[str, Any]] = []
    continuation_sources: dict[
        tuple[int | None, int | None, str], list[list[float] | None]
    ] = {}

    def _same_continuation_geometry(
        left: list[float] | None, right: list[float] | None,
    ) -> bool:
        if left is None or right is None:
            # Missing geometry is not proof that two identical strings refer to
            # the same source fragment. Preserve both records rather than
            # deduplicating evidence without a source-position match.
            return False
        intersection_width = max(0.0, min(left[2], right[2]) - max(left[0], right[0]))
        intersection_height = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
        intersection = intersection_width * intersection_height
        left_area = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
        right_area = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
        smaller_area = min(left_area, right_area)
        return smaller_area > 0.0 and intersection / smaller_area >= 0.5

    def add_continuation(row_index: int | None, fragment: dict[str, Any]) -> None:
        try:
            column_index = int(fragment.get("column_index"))
        except (TypeError, ValueError):
            column_index = None
        text = _clean_text(fragment.get("text"))
        if not text:
            return
        # The same source line can be seen by both geometry reconstruction and
        # row-gap reconciliation. Deduplicate only when the same row/column/text
        # also points to overlapping source geometry. Repeated identical text at
        # distinct source positions must remain distinct evidence records.
        bbox = _valid_bbox(fragment.get("source_bbox"))
        row_is_valid = row_index is not None and 0 <= row_index < len(rows)
        column_count_for_continuation = max(
            int(table.get("column_count") or 0),
            len(table.get("headers") or []),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        column_is_valid = (
            column_index is not None
            and 0 <= column_index < column_count_for_continuation
        )
        attachment_status = (
            "attached" if row_is_valid and column_is_valid
            else "row_unresolved" if row_index is None
            else "row_out_of_range" if not row_is_valid
            else "column_unresolved" if column_index is None
            else "column_out_of_range"
        )
        normalized_row_index = row_index if row_is_valid else None
        normalized_column_index = column_index if column_is_valid else None
        key = (normalized_row_index, normalized_column_index, text.casefold())
        previous_boxes = continuation_sources.setdefault(key, [])
        if any(_same_continuation_geometry(existing, bbox) for existing in previous_boxes):
            return
        previous_boxes.append(bbox)
        continuation_segments.append({
            "type": "continuation",
            "row_index": normalized_row_index,
            "row_number": normalized_row_index + 1 if normalized_row_index is not None else None,
            "source_row_index": row_index if not row_is_valid else None,
            "column_index": normalized_column_index,
            "source_column_index": column_index if not column_is_valid else None,
            "column_name": (
                _clean_text(table.get("headers", [])[normalized_column_index])
                if normalized_column_index is not None
                and isinstance(table.get("headers"), (list, tuple))
                and normalized_column_index < len(table.get("headers", []))
                else None
            ),
            "text": text,
            "kind": fragment.get("kind") or "source_continuation",
            "marker": fragment.get("marker"),
            "source_bbox": bbox,
            "source_page": table.get("source_page") or table.get("page_number"),
            "attachment_status": attachment_status,
            "review_required": attachment_status != "attached",
        })
        segment = continuation_segments[-1]
        if normalized_row_index is not None and normalized_column_index is not None:
            row_values = rows[normalized_row_index]
            cell_value = (
                _clean_text(row_values[normalized_column_index])
                if isinstance(row_values, (list, tuple)) and normalized_column_index < len(row_values)
                else ""
            )
            normalized_cell = re.sub(r"\s+", " ", cell_value).casefold()
            normalized_fragment = re.sub(r"\s+", " ", text).casefold()
            if normalized_fragment and normalized_fragment in normalized_cell:
                segment["representation_status"] = "embedded_in_row_cell"
                segment["render_policy"] = "do_not_append"
            else:
                segment["representation_status"] = "separate_source_fragment"
                segment["render_policy"] = "append_as_continuation"
        else:
            segment["representation_status"] = "unresolved"
            segment["render_policy"] = "review_before_rendering"

    for source in (raw_continuations, raw_continuation_evidence):
        for row_index, fragments in enumerate(source):
            if isinstance(fragments, dict):
                fragments = [fragments]
            if not isinstance(fragments, (list, tuple)):
                continue
            for fragment in fragments:
                if isinstance(fragment, dict):
                    add_continuation(row_index, fragment)

    parent_context = table.get("parent_item_context")
    if isinstance(parent_context, dict):
        parent_description = _clean_text(parent_context.get("description"))
        parent_element = {
            "type": "parent_item_context",
            "source_type": "parent_item_context",
            "text": parent_description,
            "identifier": parent_context.get("identifier"),
            "detail_lines": [
                _clean_text(value) for value in parent_context.get("detail_lines", [])
                if _clean_text(value)
            ],
            "source_bbox": _valid_bbox(parent_context.get("source_bbox")),
            "description_source_bbox": _valid_bbox(parent_context.get("description_source_bbox")),
            "column_index": parent_context.get("column_index"),
            "identifier_column_index": parent_context.get("identifier_column_index"),
            "child_item_ids": list(parent_context.get("child_item_ids") or []),
            "source_page": parent_context.get("source_page"),
            "review_required": bool(parent_context.get("identifier_needs_review")),
        }
        context_elements.append(parent_element)

    for context in table.get("context_rows") or []:
        if not isinstance(context, dict):
            continue
        source_type = _clean_text(context.get("type")) or "unclassified_context"
        normalized_type = _CONTEXT_TYPE_MAP.get(source_type, "needs_review")
        context_row_index = _as_int(context.get("row_index"))
        context_row_valid = (
            context_row_index is not None and 0 <= context_row_index < len(rows)
        )
        context_column_index = _as_int(context.get("column_index"))
        context_column_valid = (
            context_column_index is not None
            and 0 <= context_column_index < column_count
        )
        element = {
            "type": normalized_type,
            "source_type": source_type,
            "text": _clean_text(context.get("text")),
            "source_bbox": _valid_bbox(context.get("source_bbox")),
            "row_index": context_row_index if context_row_valid else None,
            "row_number": context_row_index + 1 if context_row_valid else None,
            "source_row_index": context_row_index if not context_row_valid else None,
            "column_index": context_column_index if context_column_valid else None,
            "source_column_index": context_column_index if not context_column_valid else None,
            "review_required": (
                normalized_type == "needs_review"
                or (source_type == "possible_section_heading" and not _is_clear_section_heading(context, table))
                or (normalized_type == "continuation" and not context_row_valid)
                or (normalized_type == "continuation" and context.get("column_index") is not None and not context_column_valid)
            ),
        }
        context_elements.append(element)
        if element["review_required"]:
            context["review_required"] = True
        else:
            context.pop("review_required", None)
        if normalized_type == "continuation":
            context_row_index = _as_int(context.get("row_index"))
            add_continuation(context_row_index, {
                "column_index": context.get("column_index"),
                "text": context.get("text"),
                "kind": source_type,
                "source_bbox": context.get("source_bbox"),
            })

    counts = Counter(record["type"] for record in row_classifications)
    context_counts = Counter(record["type"] for record in context_elements)
    continuation_attachment_counts = Counter(
        segment.get("attachment_status") or "unknown"
        for segment in continuation_segments
    )
    parent_link_status_counts = Counter(
        link.get("link_status") or "unknown" for link in normalized_parent_links
    )
    parent_conflict_found = False
    for row_index, links in parent_by_row.items():
        distinct_parent_relations = {
            (link.get("parent_identifier"), link.get("child_identifier"))
            for link in links
            if link.get("parent_identifier") or link.get("child_identifier")
        }
        if len(distinct_parent_relations) > 1:
            parent_conflict_found = True
            issues = table.get("review_issues")
            if not isinstance(issues, list):
                issues = list(issues) if isinstance(issues, tuple) else []
                table["review_issues"] = issues
            if not any(
                isinstance(issue, dict)
                and issue.get("code") == "parent_child_link_conflict"
                and issue.get("row_index") == row_index
                for issue in issues
            ):
                issues.append({
                    "code": "parent_child_link_conflict",
                    "message": "Satu baris memiliki lebih dari satu kandidat relasi parent-child; relasi tidak dipilih otomatis.",
                    "row_index": row_index,
                    "source_bbox": _valid_bbox(raw_row_boxes[row_index]) if row_index < len(raw_row_boxes) else None,
                })
    parent_link_needs_review = any(
        status != "linked" for status in parent_link_status_counts if status != "unknown"
    )
    parent_context_needs_review = bool(
        isinstance(parent_context, dict) and parent_context.get("identifier_needs_review")
    )
    context_needs_review = any(bool(item.get("review_required")) for item in context_elements)
    structural_reasons: list[dict[str, Any]] = []
    for element in context_elements:
        if element.get("review_required"):
            structural_reasons.append({
                "code": "context_row_needs_review",
                "message": (
                    f"Teks \"{str(element.get('text') or '')[:80]}\" dibaca sebagai baris konteks "
                    "(judul seksi/keterangan), bukan baris item. Pastikan dengan PDF sumber."
                ),
                "source_bbox": element.get("source_bbox"),
                "row_index": element.get("row_index"),
            })
    if parent_link_needs_review or parent_conflict_found or parent_context_needs_review:
        structural_reasons.append({
            "code": "parent_child_relation_needs_review",
            "message": "Hubungan baris induk dan anak belum pasti. Periksa pengelompokan baris terhadap PDF sumber.",
        })
    if any(segment.get("review_required") for segment in continuation_segments):
        structural_reasons.append({
            "code": "continuation_not_attached",
            "message": "Ada teks lanjutan yang belum pasti milik baris mana. Periksa terhadap PDF sumber.",
        })
    if structural_reasons:
        table["structural_review_required"] = True
        table["review_required"] = True
        table["validation_status"] = "needs_review"
        issues = table.get("review_issues")
        if not isinstance(issues, list):
            issues = list(issues) if isinstance(issues, tuple) else []
            table["review_issues"] = issues
        for reason in structural_reasons:
            if not any(
                isinstance(issue, dict) and issue.get("code") == reason["code"]
                and issue.get("message") == reason["message"]
                for issue in issues
            ):
                issues.append(reason)

    # Review consumers need source locations that can be rendered directly.
    # Keep legacy zero-based indexes intact and add explicit one-based display
    # positions, item identifiers, and column labels where source headers prove them.
    _annotate_review_issue_locations(table)

    table["row_classifications"] = row_classifications
    table["continuation_segments"] = continuation_segments
    table["structural_recognition"] = {
        "version": STRUCTURE_VERSION,
        "header_elements": header_elements,
        "row_classifications": row_classifications,
        "context_elements": context_elements,
        "continuation_segments": continuation_segments,
        # Preserve the existing link list shape for consumers that already
        # depend on it; enriched row/status information is additive below.
        "parent_child_links": [dict(link) for link in parent_links if isinstance(link, dict)],
        "parent_child_link_evidence": normalized_parent_links,
        "parent_context": (
            {
                "identifier": _clean_text(parent_context.get("identifier")) or None,
                "description": _clean_text(parent_context.get("description")) or None,
                "source_bbox": _valid_bbox(parent_context.get("source_bbox")),
                "identifier_needs_review": bool(parent_context.get("identifier_needs_review")),
            }
            if isinstance(parent_context, dict) else None
        ),
        "summary": {
            "table_header_count": len(header_elements),
            "data_row_count": counts.get("data_row", 0),
            "repeated_header_row_count": counts.get("table_header", 0),
            "section_context_count": context_counts.get("section_context", 0),
            "continuation_count": len(continuation_segments),
            "continuation_attachment_status_counts": dict(sorted(continuation_attachment_counts.items())),
            "parent_child_link_count": len(normalized_parent_links),
            "parent_child_link_status_counts": dict(sorted(parent_link_status_counts.items())),
            "row_source_order_valid": (
                True if row_order_status == "verified"
                else False if row_order_status == "mismatch"
                else None
            ),
            "row_source_order_status": row_order_status,
            "row_source_order_coverage": round(row_order_coverage, 4),
            "cell_count": sum(len(record.get("cells") or []) for record in row_classifications),
            "cell_geometry_count": sum(
                1 for record in row_classifications for cell in record.get("cells", [])
                if cell.get("geometry_status") == "available"
            ),
        },
    }
    table["smart_review_report"] = build_smart_review_report(table)
    return table


def build_document_header_regions(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Public-safe page-level structural descriptors for document header regions."""
    return _source_document_header_regions(candidates)
