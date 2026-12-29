"""Structured, source-linked Smart Review report construction.

This module deliberately handles only extraction/geometric review findings.
OCR spelling suggestions are a separate workflow implemented by the OCR
correction subsystem and are never merged into these review cards.

The report is a derived, read-only view over existing table rows and
``review_issues``. It never changes a cell value, invents a missing value, or
marks a finding as resolved.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from typing import Any, Mapping

SMART_REVIEW_SCHEMA_VERSION = 2

_CATEGORY_BY_CODE = {
    "possible_missing_numeric_cell": "missing_value",
    "possible_missing_cell": "missing_value",
    "identifier_not_read": "missing_value",
    "possible_colored_stamp_overlap": "stamp_overlap",
    "possible_stamp_or_handwriting_context": "stamp_overlap",
    "possible_visual_annotation_region": "visual_annotation",
    "source_region_requires_review": "geometry",
    "row_alignment_uncertain": "row_alignment",
    "source_row_order_mismatch": "row_alignment",
    "region_read_twice": "geometry",
    "possible_sequence_gap": "sequence_gap",
    "parent_child_link_conflict": "structural_ambiguity",
    "parent_identifier_not_read": "structural_ambiguity",
    "unexpected_text_in_numeric_lane": "cell_assignment",
    "ocr_numeric_confusable_normalized": "cell_assignment",
    "line_arithmetic_mismatch": "cell_assignment",
    "cell_differs_from_column_pattern": "cell_assignment",
    "row_number_cell_has_two_items": "cell_assignment",
    "text_crosses_column_rule": "cell_assignment",
    "repeated_code_differs": "cell_assignment",
    "row_recovered_from_merged_number": "cell_assignment",
    "row_number_split_from_code": "cell_assignment",
    "number_separator_corrected": "cell_assignment",
}

_HIGH_PRIORITY = {"missing_value", "stamp_overlap"}
_MEDIUM_PRIORITY = {"row_alignment", "sequence_gap", "geometry", "cell_assignment"}


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _safe_bbox(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        box = [float(part) for part in value]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(part) for part in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return [round(part, 2) for part in box]


def _category(issue: Mapping[str, Any]) -> str:
    code = _clean(issue.get("code")).casefold()
    if code in _CATEGORY_BY_CODE:
        return _CATEGORY_BY_CODE[code]
    if "stamp" in code or "watermark" in code or "overlap" in code:
        return "stamp_overlap" if "stamp" in code or "watermark" in code else "geometry"
    if "missing" in code or "empty" in code:
        return "missing_value"
    if "order" in code or "alignment" in code or "sequence" in code:
        return "row_alignment" if "sequence" not in code else "sequence_gap"
    if "bbox" in code or "geometry" in code or "cell" in code:
        return "geometry"
    return "structural_ambiguity"


def _as_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _row_identifier(table: Mapping[str, Any], row_index: int) -> str | None:
    headers = table.get("headers") if isinstance(table.get("headers"), (list, tuple)) else []
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    identifier_labels = {
        "no", "no item", "item no", "item number", "item", "line", "line no",
        "line number", "sequence", "seq", "ref", "reference", "row no", "row number",
    }
    identifier_column = None
    for column_index, header in enumerate(headers):
        normalized = re.sub(r"[^a-z0-9]+", " ", _clean(header).casefold()).strip()
        if normalized in identifier_labels:
            identifier_column = column_index
            break
    if identifier_column is None or not 0 <= row_index < len(rows):
        return None
    row = rows[row_index]
    if not isinstance(row, (list, tuple)) or identifier_column >= len(row):
        return None
    return _clean(row[identifier_column]) or None


def _issue_targets(issue: Mapping[str, Any], rows: list[Any]) -> list[dict[str, Any] | None]:
    """Resolve explicit row references only; never infer rows from numeric text."""
    raw_row_index = _as_int(issue.get("row_index"))
    if raw_row_index is not None:
        if 0 <= raw_row_index < len(rows):
            return [{"row_index": raw_row_index}]
        return [None]

    affected = issue.get("affected_rows")
    if isinstance(affected, (list, tuple)) and affected:
        targets: list[dict[str, Any] | None] = []
        for item in affected:
            if not isinstance(item, Mapping):
                continue
            index = _as_int(item.get("row_index"))
            targets.append({"row_index": index} if index is not None and 0 <= index < len(rows) else None)
        return targets or [None]

    raw_indices = issue.get("row_indices")
    if isinstance(raw_indices, (list, tuple)) and raw_indices:
        targets = []
        for raw_index in raw_indices:
            index = _as_int(raw_index)
            targets.append({"row_index": index} if index is not None and 0 <= index < len(rows) else None)
        return targets or [None]

    return [None]


def _finding(issue: Mapping[str, Any]) -> dict[str, Any]:
    code = _clean(issue.get("code")) or "unspecified_review_issue"
    category = _category(issue)
    finding = {
        "code": code,
        "category": category,
        "message": _clean(issue.get("message")) or "Periksa nilai terhadap dokumen sumber.",
        "column_index": _as_int(issue.get("column_index")),
        "column_number": _as_int(issue.get("column_number")),
        "column_name": _clean(issue.get("column_name")) or None,
        "cell_value": _clean(issue.get("cell_value", issue.get("value"))) or None,
        "cell_source_bbox": _safe_bbox(issue.get("cell_source_bbox")),
        "row_source_bbox": _safe_bbox(issue.get("row_source_bbox")),
        "source_bbox": _safe_bbox(issue.get("source_bbox")),
        "stamp_bbox": _safe_bbox(issue.get("stamp_bbox")),
        "region_bbox": _safe_bbox(issue.get("region_bbox")),
        "location_source": _clean(issue.get("location_source")) or None,
        "ocr_words": [],
    }
    location_box = (
        finding["cell_source_bbox"]
        or finding["row_source_bbox"]
        or finding["region_bbox"]
        or finding["stamp_bbox"]
        or finding["source_bbox"]
    )
    finding["location_status"] = "available" if location_box else "unresolved"
    finding["location_bbox"] = location_box
    raw_words = issue.get("ocr_words")
    if isinstance(raw_words, (list, tuple)):
        for word in raw_words:
            if not isinstance(word, Mapping):
                continue
            text = _clean(word.get("text"))
            if not text:
                continue
            finding["ocr_words"].append({
                "text": text,
                "confidence": word.get("confidence"),
                "source_bbox": _safe_bbox(word.get("source_bbox") or word.get("bbox")),
            })
    return finding


def _stable_review_id(page_number: Any, table_index: Any, row_index: int | None, identifier: str | None, findings: list[dict[str, Any]]) -> str:
    codes = sorted({item["code"] for item in findings})
    payload = {
        "page": page_number,
        "table": table_index,
        "row": row_index,
        "identifier": identifier,
        "codes": codes,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sr-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def build_smart_review_report(table: Mapping[str, Any]) -> dict[str, Any]:
    """Build row-grouped Smart Review cards from explicit review findings.

    Multiple geometry findings for the same table row become one review card,
    while each underlying finding remains visible in the card. Multi-row issues
    are attached to each explicitly affected row. Findings without a proven row
    reference remain in an unresolved card and are never assigned by guesswork.
    """
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    issues = table.get("review_issues") if isinstance(table.get("review_issues"), list) else []
    page_number = table.get("source_page") or table.get("page_number")
    table_index = table.get("table_index")
    row_boxes = table.get("row_source_bboxes") or []

    grouped: dict[tuple[str, int | None], dict[str, Any]] = {}
    dedupe: set[tuple[Any, ...]] = set()

    for issue in issues:
        if not isinstance(issue, Mapping):
            continue
        finding = _finding(issue)
        targets = _issue_targets(issue, rows)
        for target in targets:
            row_index = target.get("row_index") if isinstance(target, Mapping) else None
            identifier = _row_identifier(table, row_index) if row_index is not None else None
            group_key = ("row", row_index) if row_index is not None else ("unresolved", None)
            # De-duplicate only the same source finding. A shared stamp/region
            # bbox is not a unique identity: several distinct OCR words can
            # legitimately overlap one colored stamp region. Include the
            # word/cell value and its own source bbox so each remains reviewable.
            fingerprint = (
                group_key[0],
                row_index,
                finding["code"],
                finding["column_index"],
                finding["message"],
                finding.get("cell_value"),
                tuple(finding.get("cell_source_bbox") or ()),
                tuple(finding.get("row_source_bbox") or ()),
                tuple(finding.get("source_bbox") or ()),
                tuple(finding.get("stamp_bbox") or ()),
                tuple(finding.get("region_bbox") or ()),
            )
            if fingerprint in dedupe:
                continue
            dedupe.add(fingerprint)

            card = grouped.setdefault(group_key, {
                "row_index": row_index,
                "row_number": row_index + 1 if row_index is not None else None,
                "item_identifier": identifier,
                "source_bbox": (
                    _safe_bbox(row_boxes[row_index])
                    if row_index is not None and row_index < len(row_boxes)
                    else None
                ),
                "findings": [],
                "categories": set(),
            })
            if card["source_bbox"] is None:
                card["source_bbox"] = (
                    finding["cell_source_bbox"]
                    or finding["row_source_bbox"]
                    or finding["region_bbox"]
                    or finding["stamp_bbox"]
                    or finding["source_bbox"]
                )
            card["findings"].append(finding)
            card["categories"].add(finding["category"])

    items: list[dict[str, Any]] = []
    for (_kind, row_index), card in grouped.items():
        findings = card["findings"]
        categories = sorted(card["categories"])
        if any(category in _HIGH_PRIORITY for category in categories):
            priority = "high"
        elif any(category in _MEDIUM_PRIORITY for category in categories):
            priority = "medium"
        else:
            priority = "normal"
        category = categories[0] if len(categories) == 1 else "multiple_findings"
        items.append({
            "review_id": _stable_review_id(page_number, table_index, row_index, card["item_identifier"], findings),
            "status": "pending",
            "priority": priority,
            "category": category,
            "categories": categories,
            "page_number": page_number,
            "table_index": table_index,
            "row_index": row_index,
            "row_number": card["row_number"],
            "item_identifier": card["item_identifier"],
            "source_bbox": card["source_bbox"],
            "location_status": (
                "available" if card["source_bbox"] or any(
                    finding.get("location_status") == "available" for finding in findings
                ) else "unresolved"
            ),
            "findings": findings,
            "requires_source_verification": True,
            "auto_corrected": False,
        })

    items.sort(key=lambda item: (
        item["row_number"] if item["row_number"] is not None else 10**9,
        item["review_id"],
    ))
    category_counts = Counter(
        category for item in items for category in item["categories"]
    )
    unresolved_location_count = sum(
        finding.get("location_status") != "available"
        for item in items for finding in item["findings"]
    )
    unresolved_row_count = sum(item["row_index"] is None for item in items)
    return {
        "schema_version": SMART_REVIEW_SCHEMA_VERSION,
        "source_page": page_number,
        "table_index": table_index,
        "items": items,
        "summary": {
            "review_item_count": len(items),
            "finding_count": sum(len(item["findings"]) for item in items),
            "pending_count": len(items),
            "unresolved_location_count": unresolved_location_count,
            "unresolved_row_association_count": unresolved_row_count,
            "category_counts": dict(sorted(category_counts.items())),
        },
    }


def build_smart_review_summary(
    tables: list[Mapping[str, Any]],
    *,
    page_review_issues: list[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Aggregate table findings and page-level visual warnings.

    Page-level findings are intentionally independent of published data tables,
    so a page with no physical table can still require source review.
    """
    category_counts: Counter[str] = Counter()
    review_item_count = finding_count = unresolved_count = unresolved_rows = table_count = 0
    for table in tables:
        if not isinstance(table, Mapping):
            continue
        report = table.get("smart_review_report")
        if not isinstance(report, Mapping):
            report = build_smart_review_report(table)
        summary = report.get("summary") if isinstance(report.get("summary"), Mapping) else {}
        review_item_count += int(summary.get("review_item_count") or 0)
        finding_count += int(summary.get("finding_count") or 0)
        unresolved_count += int(summary.get("unresolved_location_count") or 0)
        unresolved_rows += int(summary.get("unresolved_row_association_count") or 0)
        table_count += bool(summary.get("review_item_count"))
        categories = summary.get("category_counts")
        if isinstance(categories, Mapping):
            for category, count in categories.items():
                category_counts[str(category)] += int(count or 0)

    page_items = [item for item in (page_review_issues or []) if isinstance(item, Mapping)]
    page_item_count = len(page_items)
    review_item_count += page_item_count
    finding_count += page_item_count
    for issue in page_items:
        category = _category(issue)
        category_counts[category] += 1
        finding = _finding(issue)
        unresolved_count += finding.get("location_status") != "available"

    return {
        "schema_version": SMART_REVIEW_SCHEMA_VERSION,
        "review_item_count": review_item_count,
        "finding_count": finding_count,
        "pending_count": review_item_count,
        "unresolved_location_count": unresolved_count,
        "unresolved_row_association_count": unresolved_rows,
        "tables_with_review_items": table_count,
        "page_review_item_count": page_item_count,
        "category_counts": dict(sorted(category_counts.items())),
        "correction_suggestions_separate": True,
    }


def aggregate_smart_review_summaries(
    pages: list[Mapping[str, Any]],
) -> dict[str, Any]:
    """Aggregate page review summaries into one document-wide status."""
    totals = Counter()
    category_counts: Counter[str] = Counter()
    for page in pages:
        if not isinstance(page, Mapping):
            continue
        summary = page.get("smart_review_summary")
        if not isinstance(summary, Mapping):
            continue
        for key in (
            "review_item_count", "finding_count", "pending_count",
            "unresolved_location_count", "unresolved_row_association_count",
            "tables_with_review_items", "page_review_item_count",
        ):
            totals[key] += int(summary.get(key) or 0)
        categories = summary.get("category_counts")
        if isinstance(categories, Mapping):
            for category, count in categories.items():
                category_counts[str(category)] += int(count or 0)
    return {
        "schema_version": SMART_REVIEW_SCHEMA_VERSION,
        **{key: int(totals[key]) for key in (
            "review_item_count", "finding_count", "pending_count",
            "unresolved_location_count", "unresolved_row_association_count",
            "tables_with_review_items", "page_review_item_count",
        )},
        "category_counts": dict(sorted(category_counts.items())),
        "correction_suggestions_separate": True,
    }


__all__ = [
    "SMART_REVIEW_SCHEMA_VERSION",
    "build_smart_review_report",
    "build_smart_review_summary",
    "aggregate_smart_review_summaries",
]
