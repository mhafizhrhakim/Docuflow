"""Per-page table extraction orchestration.

The public compatibility entry point remains in ``table_extractor``. This
module owns the extraction sequence and receives its detector/reconstruction
services explicitly, keeping orchestration independent from their definitions.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

from .column_split import split_label_packed_columns, split_merged_columns
from .column_vocabulary import correct_ocr_column_vocabulary
from .occlusion_repair import (
    merge_complementary_fragments,
    remove_words_crossing_rules,
    space_after_label_colons,
    split_rows_with_two_item_numbers,
)
from .parent_child import _infer_context_column_index, drop_parent_context_duplicating_a_row
from .scan_cell_repairs import (
    normalize_dimension_marks,
    normalize_inch_marks,
    normalize_number_separators,
    split_glued_row_numbers,
)
from .consistency_checks import check_column_patterns, check_line_arithmetic, check_repeated_codes, check_text_crossing_ruled_columns
from .models import PageExtractionResult
from .open_rows import split_open_rows
from .table_classifier import _looks_like_two_column_metadata_form
from .structural_recognition import annotate_table_structure, build_document_header_regions
from .signature_cells import mark_signature_cells
from .smart_review import build_smart_review_summary
from .table_titles import assign_table_titles
from .native_cell_reconstruction import reconstruct_native_table_cells_from_spans
from ..ocr_adapter import get_page_stamp_regions

logger = logging.getLogger(__name__)


def _spans_independent_horizontal_regions(
    tables: list[dict[str, Any]],
    *,
    minimum_horizontal_overlap: float = 0.25,
) -> bool:
    """Return whether candidates occupy separate side-by-side page regions.

    A page-wide OCR fallback can overlap several partial candidates from the
    same physical table. Their table bboxes may be vertically disjoint (for
    example, separate row fragments), making two-dimensional area overlap an
    unreliable independence test. This guard is specifically for horizontally
    independent regions: compare overlap along X, not total 2D bbox area.
    """
    valid_boxes: list[tuple[float, float]] = []
    for table in tables:
        bbox = table.get("source_bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        try:
            left, _top, right, _bottom = (float(value) for value in bbox)
        except (TypeError, ValueError, OverflowError):
            continue
        if right <= left:
            continue
        valid_boxes.append((left, right))

    for index, (left_a, right_a) in enumerate(valid_boxes):
        width_a = right_a - left_a
        for left_b, right_b in valid_boxes[index + 1:]:
            width_b = right_b - left_b
            overlap = max(0.0, min(right_a, right_b) - max(left_a, left_b))
            overlap_ratio = overlap / max(1.0, min(width_a, width_b))
            if overlap_ratio < minimum_horizontal_overlap:
                return True
    return False


PAGE_PIPELINE_HELPER_NAMES: tuple[str, ...] = (
    '_annotate_colored_stamp_overlaps',
    '_annotate_ocr_table_review',
    '_append_source_continuations_to_rows',
    '_attach_ocr_cell_evidence',
    '_attach_native_cell_evidence',
    '_attach_parent_item_context',
    '_attach_pre_row_context',
    '_bbox_overlap_ratio',
    '_clean_cell',
    '_clear_non_numeric_text_from_ocr_numeric_lanes',
    '_compact_identifier_lane_profile',
    '_detach_ocr_summary_candidates_from_item_rows',
    '_extract_from_native_candidates',
    '_extract_geometry_tables',
    '_extract_ocr_raster_grid_tables',
    '_extract_ocr_rows_by_dynamic_identifier_anchors',
    '_extract_ocr_rows_by_horizontal_rules',
    '_extract_ocr_rows_by_quantity_anchors',
    '_extract_ocr_rows_by_repeated_numeric_lanes',
    '_extract_ocr_rows_by_vertical_item_anchors',
    '_extract_repeated_identifier_table',
    '_extract_ruled_header_only_tables',
    '_find_header_index',
    '_find_summary_candidates',
    '_is_item_identifier',
    '_merge_native_row_fragments',
    '_merge_ocr_raster_grid_tables',
    '_native_table_candidates',
    '_normalize_confusable_numeric_ocr_cells',
    '_reconcile_overlapping_row_fragments',
    '_recover_missing_numeric_cells_from_repeated_table_arithmetic',
    '_recover_missing_ocr_text_line_from_geometry',
    '_repeated_identifier_table_is_structurally_better',
    '_split_merged_identifier_description_table',
    '_split_repeated_quantity_measure',
    '_suppress_duplicate_ocr_header_rows',
    '_table_has_broken_numeric_row_sequence',
    '_tables_share_recovered_row_geometry',
    '_without_browser_print_footer_lines',
    '_word_runs_on_visual_baselines',
    'classify_table_regions',
    'filter_non_data_table_regions',
)


def _build_document_value_evidence(
    page: Any,
    candidates: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep positioned amount candidates while separating row amounts from totals.

    Row bounding boxes can extend a few points below the actual text baseline.
    A candidate is therefore treated as a post-row document value only when its
    vertical center is clearly below the last data-row center. Overlap alone is
    retained as evidence, but never promotes an item-row amount to a financial
    summary. No candidate text or amount is rewritten.
    """
    result: list[dict[str, Any]] = []
    page_number = int(getattr(page, "number", 0)) + 1
    financial_label = re.compile(
        r"\b(?:total|grand\s+total|subtotal|sub\s+total|less|discount|tax|gst|vat|amount|balance|"
        r"c\s*/\s*f|b\s*/\s*f|carry(?:ing)?\s+forward|brought\s+forward|"
        r"invoice\s+total|net\s+amount|due|rounding|down\s+payment|"
        r"ppn|pph|pajak|dpp|diskon|potongan|jumlah|uang\s+muka|pembulatan|sisa|tagihan|meterai|materai)\b",
        re.IGNORECASE,
    )
    measurement_unit = re.compile(r"\b(?:kg|kgs|kilograms?|cbm|m[³3])\b", re.IGNORECASE)

    table_rows: list[dict[str, Any]] = []
    for table_index, table in enumerate(tables, start=1):
        valid_rows: list[tuple[int, list[float]]] = []
        for row_index, raw_row_box in enumerate(table.get("row_source_bboxes") or []):
            if not isinstance(raw_row_box, (list, tuple)) or len(raw_row_box) != 4:
                continue
            try:
                row_box = [float(item) for item in raw_row_box]
            except (TypeError, ValueError, OverflowError):
                continue
            if row_box[2] <= row_box[0] or row_box[3] <= row_box[1]:
                continue
            valid_rows.append((row_index, row_box))
        if valid_rows:
            centers = [(box[1] + box[3]) / 2.0 for _, box in valid_rows]
            heights = [max(1.0, box[3] - box[1]) for _, box in valid_rows]
            table_rows.append({
                "table_index": table.get("table_index", table_index),
                "rows": valid_rows,
                "last_row_center": max(centers),
                "median_row_height": float(sorted(heights)[len(heights) // 2]),
            })

    for index, candidate in enumerate(candidates or [], start=1):
        if not isinstance(candidate, dict):
            continue
        label = str(candidate.get("label") or "").strip()
        value = str(candidate.get("value") or "").strip()
        bbox = candidate.get("source_bbox")
        if not label or not value or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        try:
            box = [float(item) for item in bbox]
        except (TypeError, ValueError, OverflowError):
            continue
        if box[2] <= box[0] or box[3] <= box[1]:
            continue

        candidate_center = (box[1] + box[3]) / 2.0
        overlapping_rows: list[dict[str, Any]] = []
        below_data_rows = False
        for table_info in table_rows:
            last_center = table_info["last_row_center"]
            baseline_clearance = max(2.0, table_info["median_row_height"] * 0.40)
            clearly_below = candidate_center > last_center + baseline_clearance
            if clearly_below:
                below_data_rows = True
                continue
            for row_index, row_box in table_info["rows"]:
                overlap_w = max(0.0, min(box[2], row_box[2]) - max(box[0], row_box[0]))
                overlap_h = max(0.0, min(box[3], row_box[3]) - max(box[1], row_box[1]))
                intersection = overlap_w * overlap_h
                smaller = min(
                    max(1.0, (box[2] - box[0]) * (box[3] - box[1])),
                    max(1.0, (row_box[2] - row_box[0]) * (row_box[3] - row_box[1])),
                )
                if intersection / smaller >= 0.15:
                    record = {
                        "table_index": table_info["table_index"],
                        "row_index": row_index,
                        "row_number": row_index + 1,
                    }
                    if record not in overlapping_rows:
                        overlapping_rows.append(record)

        is_metric_pair = bool(measurement_unit.search(f"{label} {value}"))
        is_financial_label = bool(financial_label.search(label)) and not is_metric_pair
        if is_metric_pair:
            # Measurements are returned through document_metric_evidence so
            # callers do not receive the same source line as a financial value.
            continue
        elif is_financial_label and not overlapping_rows:
            # Below an item table and not inside any other table's data row.
            # A "Subtotal" row of a separate summary table printed under the
            # items is that table's own row; it must not also be copied onto
            # the item table as a footer.
            classification = "financial_summary_candidate"
            eligible_for_summary = True
        elif overlapping_rows:
            classification = "inside_or_overlapping_data_row"
            eligible_for_summary = False
        else:
            classification = "unclassified_document_value"
            eligible_for_summary = False

        relation = (
            "below_data_rows" if below_data_rows else
            "overlaps_data_row" if overlapping_rows else
            "outside_data_rows"
        )
        result.append({
            "evidence_id": f"p{page_number}-value-{index}",
            "kind": "document_value_candidate",
            "label": label,
            "source_label": str(candidate.get("source_label") or label),
            "value": value,
            "source_page": page_number,
            "source_bbox": [round(item, 2) for item in box],
            "verification_status": "source_positioned_candidate",
            "classification": classification,
            "eligible_for_financial_summary": eligible_for_summary,
            "table_relation": relation,
            "overlapping_rows": overlapping_rows,
        })
    _extend_financial_summary_blocks(result)
    return result


def _extend_financial_summary_blocks(evidence: list[dict[str, Any]]) -> None:
    """Include every label/value line of a totals block, whatever its label.

    A totals block (Subtotal / tax / Total Due ...) is recognised by at least
    one known summary label. Its other lines sit directly above or below with
    the value right-aligned to the same edge, below the data rows. Those lines
    belong to the same block even when their label is not in any word list
    (e.g. "PPN (11%)", "Biaya kirim", a vendor-specific fee). The label list is
    only the anchor; position and alignment decide membership.
    """
    def box(item: dict[str, Any]) -> list[float] | None:
        raw = item.get("source_bbox")
        if isinstance(raw, (list, tuple)) and len(raw) == 4:
            try:
                return [float(v) for v in raw]
            except (TypeError, ValueError):
                return None
        return None

    changed = True
    while changed:
        changed = False
        anchors = [(item, box(item)) for item in evidence if item.get("eligible_for_financial_summary")]
        anchors = [(item, b) for item, b in anchors if b]
        for item in evidence:
            if item.get("eligible_for_financial_summary"):
                continue
            if item.get("table_relation") != "below_data_rows" or item.get("classification") != "unclassified_document_value":
                continue
            own = box(item)
            if not own:
                continue
            height = max(1.0, own[3] - own[1])
            center = (own[1] + own[3]) / 2.0
            for _anchor, other in anchors:
                other_center = (other[1] + other[3]) / 2.0
                same_right_edge = abs(other[2] - own[2]) <= max(6.0, height * 0.6)
                adjacent = abs(other_center - center) <= max(height, other[3] - other[1]) * 2.6
                if same_right_edge and adjacent:
                    item["eligible_for_financial_summary"] = True
                    item["classification"] = "financial_summary_block_member"
                    changed = True
                    break


def _attach_financial_summaries_to_tables(
    page: Any,
    evidence_items: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> None:
    """Attach positioned financial summaries to the nearest physical table.

    C/F, B/F, totals and similar source-positioned values are not item rows and
    never create a new table. They are attached as footer metadata only when
    their bbox is horizontally aligned and vertically close to a table.
    """
    for table in tables:
        table["financial_summary_items"] = []

    page_height = float(getattr(getattr(page, "rect", None), "height", 800.0) or 800.0)
    carry_pattern = re.compile(
        r"\b(?:c\s*/\s*f|b\s*/\s*f|carry(?:ing)?\s+forward|brought\s+forward)\b",
        re.IGNORECASE,
    )
    def evidence_top(item: Any) -> float:
        raw = item.get("source_bbox") if isinstance(item, dict) else None
        try:
            return float(raw[1]) if isinstance(raw, (list, tuple)) and len(raw) == 4 else 0.0
        except (TypeError, ValueError, OverflowError):
            return 0.0

    # v2.24: a footer block (Subtotal, VAT, Total) is read top-down and each
    # line may be measured from the footer line above it, so a "Total" printed
    # a little lower than the subtotal still belongs to the same table.
    footer_bottoms: dict[int, float] = {}
    for evidence in sorted(evidence_items, key=evidence_top):
        if not isinstance(evidence, dict) or not evidence.get("eligible_for_financial_summary"):
            continue
        source_box = evidence.get("source_bbox")
        if not isinstance(source_box, (list, tuple)) or len(source_box) != 4:
            continue
        try:
            value_box = [float(value) for value in source_box]
        except (TypeError, ValueError, OverflowError):
            continue
        label = str(evidence.get("label") or "").strip()
        value = str(evidence.get("value") or "").strip()
        if not label or not value:
            continue

        matches: list[tuple[float, float, int, dict[str, Any]]] = []
        for table_index, table in enumerate(tables):
            table_box = table.get("source_bbox")
            if not isinstance(table_box, (list, tuple)) or len(table_box) != 4:
                continue
            try:
                left, _top, right, bottom = [float(item) for item in table_box]
            except (TypeError, ValueError, OverflowError):
                continue
            horizontal_overlap = max(0.0, min(right, value_box[2]) - max(left, value_box[0]))
            overlap_ratio = horizontal_overlap / max(1.0, value_box[2] - value_box[0])
            row_heights = []
            for row_box in table.get("row_source_bboxes") or []:
                if isinstance(row_box, (list, tuple)) and len(row_box) == 4:
                    try:
                        row_heights.append(max(1.0, float(row_box[3]) - float(row_box[1])))
                    except (TypeError, ValueError, OverflowError):
                        continue
            row_heights.sort()
            median_row_height = row_heights[len(row_heights) // 2] if row_heights else 12.0
            max_gap = max(42.0, min(page_height * 0.14, median_row_height * 5.0))
            min_gap = -max(8.0, median_row_height * 0.5)
            vertical_gap = value_box[1] - bottom
            near_table = min_gap <= vertical_gap <= max_gap
            footer_bottom = footer_bottoms.get(table_index)
            if not near_table and footer_bottom is not None and footer_bottom > bottom:
                footer_gap = value_box[1] - footer_bottom
                if min_gap <= footer_gap <= max_gap:
                    near_table = True
                    vertical_gap = footer_gap
            if overlap_ratio < 0.25 or not near_table:
                continue
            matches.append((abs(vertical_gap), -overlap_ratio, table_index, table))

        if not matches:
            continue
        _distance, _overlap, table_index, target = min(matches, key=lambda item: (item[0], item[1]))
        summary = {
            "label": label,
            "value": value,
            "source_page": evidence.get("source_page"),
            "source_bbox": list(value_box),
            "evidence_id": evidence.get("evidence_id"),
            "association_status": "source_positioned_attached",
            "placement": "table_footer",
        }
        source_label = str(evidence.get("source_label") or "").strip()
        if source_label and source_label != label:
            # Printed wording differs from the normalised label
            # ("Total Discount : DKK" vs "Total Discount (DKK)"); keep both.
            summary["source_label"] = source_label
        target.setdefault("financial_summary_items", []).append(summary)
        footer_bottoms[table_index] = max(footer_bottoms.get(table_index, value_box[3]), value_box[3])
        evidence["associated_table_index"] = target.get("table_index", table_index + 1)
        evidence["association_status"] = "attached_to_table_footer"


def _build_document_metric_evidence(
    page: Any,
    visual_lines: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract positioned measurements outside item rows without treating them as money."""
    metric_pattern = re.compile(
        r"(?P<number>[-+]?\d+(?:[.,]\d{3})*(?:[.,]\d+)?)\s*"
        r"(?P<unit>kg|kgs|kilograms?|cbm|m[³3])\.?"
        r"(?:\s+(?P<descriptor>gross|nett|net|volume))?(?=$|\s|[^A-Za-z])",
        re.IGNORECASE,
    )
    page_number = int(getattr(page, "number", 0)) + 1
    row_boxes: list[list[float]] = []
    for table in tables:
        for raw_box in table.get("row_source_bboxes") or []:
            if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
                continue
            try:
                box = [float(value) for value in raw_box]
            except (TypeError, ValueError, OverflowError):
                continue
            if box[2] > box[0] and box[3] > box[1]:
                row_boxes.append(box)

    result: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[float, ...]]] = set()
    for line in visual_lines or []:
        for run in line.get("runs") or []:
            text = re.sub(r"\s+", " ", str(run.get("text") or "")).strip()
            if not text:
                continue
            try:
                bbox = [float(run[key]) for key in ("x0", "y0", "x1", "y1")]
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                continue
            # A measurement embedded in a line item (for example a product's
            # net weight) remains part of its description, not document packing.
            overlaps_item = False
            for row_box in row_boxes:
                overlap_w = max(0.0, min(bbox[2], row_box[2]) - max(bbox[0], row_box[0]))
                overlap_h = max(0.0, min(bbox[3], row_box[3]) - max(bbox[1], row_box[1]))
                area = max(1.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
                if overlap_w * overlap_h / area >= 0.10:
                    overlaps_item = True
                    break
            if overlaps_item:
                continue

            for match in metric_pattern.finditer(text):
                amount = match.group("number")
                unit = match.group("unit")
                descriptor = (match.group("descriptor") or "").strip()
                unit_norm = unit.casefold()
                descriptor_norm = descriptor.casefold()
                if descriptor_norm == "gross":
                    metric_name, metric_kind = "Gross Weight", "weight"
                elif descriptor_norm in {"net", "nett"}:
                    metric_name, metric_kind = "Net Weight", "weight"
                elif descriptor_norm == "volume" or unit_norm in {"cbm", "m3", "m³"}:
                    metric_name, metric_kind = "Volume", "volume"
                else:
                    metric_name, metric_kind = "Weight", "weight"
                key = (text.casefold(), tuple(round(value, 1) for value in bbox))
                if key in seen:
                    continue
                seen.add(key)
                result.append({
                    "evidence_id": f"p{page_number}-metric-{len(result) + 1}",
                    "kind": "document_metric_candidate",
                    "metric_name": metric_name,
                    "metric_kind": metric_kind,
                    "value": f"{amount} {unit}",
                    "unit": unit,
                    "source_text": text,
                    "source_page": page_number,
                    "source_bbox": [round(value, 2) for value in bbox],
                    "verification_status": "source_positioned_candidate",
                })
    return result


def _attach_post_table_context(
    page: Any,
    table: dict[str, Any],
    visual_lines: list[dict[str, Any]],
    summary_candidates: list[dict[str, Any]],
) -> None:
    """Retain nearby source text following the last data row as document context.

    Context is kept outside ``rows``. Positioned summaries and detected stamp
    regions are excluded so financial totals and stamp text are not absorbed as
    product attributes. The bounded proximity test is geometry-based.
    """
    row_boxes = [
        tuple(float(value) for value in item)
        for item in (table.get("row_source_bboxes") or [])
        if isinstance(item, (list, tuple)) and len(item) == 4
    ]
    if not row_boxes:
        return
    table_box = table.get("source_bbox")
    if not isinstance(table_box, (list, tuple)) or len(table_box) != 4:
        return
    x0, y0, x1, _y1 = (float(value) for value in table_box)
    bottom = max(box[3] for box in row_boxes)
    if table.get("grid_bottom"):
        # v2.42: the printed form goes on below its last item.
        bottom = max(bottom, float(table["grid_bottom"]))
    try:
        page_height = float(page.rect.height)
    except Exception:
        page_height = 842.0
    max_gap = max(48.0, min(96.0, page_height * 0.12))

    summary_boxes = [
        [float(value) for value in item.get("source_bbox", [])]
        for item in summary_candidates or []
        if isinstance(item, dict)
        and isinstance(item.get("source_bbox"), (list, tuple))
        and len(item.get("source_bbox")) == 4
    ]
    stamp_boxes: list[list[float]] = []
    try:
        raw_stamp_boxes = get_page_stamp_regions(page)
        raw_stamp_boxes = [
            [float(value) for value in item]
            for item in (raw_stamp_boxes or [])
            if isinstance(item, (list, tuple)) and len(item) == 4
            and float(item[2]) > float(item[0]) and float(item[3]) > float(item[1])
        ]
        # Colored-stamp segmentation may return duplicate components for
        # the same physical seal. Collapse only near-identical geometry.
        for candidate_box in raw_stamp_boxes:
            duplicate = False
            for existing_box in stamp_boxes:
                iw = max(0.0, min(candidate_box[2], existing_box[2]) - max(candidate_box[0], existing_box[0]))
                ih = max(0.0, min(candidate_box[3], existing_box[3]) - max(candidate_box[1], existing_box[1]))
                intersection = iw * ih
                smaller = min(
                    max(1.0, (candidate_box[2] - candidate_box[0]) * (candidate_box[3] - candidate_box[1])),
                    max(1.0, (existing_box[2] - existing_box[0]) * (existing_box[3] - existing_box[1])),
                )
                if intersection / smaller >= 0.85:
                    duplicate = True
                    break
            if not duplicate:
                stamp_boxes.append(candidate_box)
    except Exception:
        stamp_boxes = []

    existing = list(table.get("context_rows") or [])
    seen = {
        re.sub(r"\s+", " ", str(item.get("text") or "")).strip().casefold()
        for item in existing if isinstance(item, dict)
    }
    additions: list[dict[str, Any]] = []
    for line in visual_lines or []:
        line_y = float(line.get("y", 0.0))
        if not (bottom + 1.0 < line_y <= bottom + max_gap):
            continue
        runs = [
            run for run in (line.get("runs") or [])
            if float(run.get("x1", 0.0)) > x0 - 55.0
            and float(run.get("x0", 0.0)) < x1 + 8.0
        ]
        if not runs:
            continue
        text = " ".join(str(run.get("text") or "").strip() for run in runs).strip()
        text = re.sub(r"\s+", " ", text)
        if len(re.findall(r"[A-Za-zÀ-ž]", text)) < 3:
            continue
        if text.casefold() in seen:
            continue
        bbox = [
            min(float(run["x0"]) for run in runs),
            min(float(run["y0"]) for run in runs),
            max(float(run["x1"]) for run in runs),
            max(float(run["y1"]) for run in runs),
        ]
        def overlap_ratio(other: list[float]) -> float:
            overlap_w = max(0.0, min(bbox[2], other[2]) - max(bbox[0], other[0]))
            overlap_h = max(0.0, min(bbox[3], other[3]) - max(bbox[1], other[1]))
            area = max(1.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
            return overlap_w * overlap_h / area
        if any(overlap_ratio(other) >= 0.12 for other in summary_boxes):
            continue

        matched_stamp_box: list[float] | None = None
        for stamp_box in stamp_boxes:
            expanded = [
                stamp_box[0] - max(10.0, (stamp_box[2] - stamp_box[0]) * 0.18),
                stamp_box[1] - max(16.0, (stamp_box[3] - stamp_box[1]) * 0.35),
                stamp_box[2] + max(10.0, (stamp_box[2] - stamp_box[0]) * 0.18),
                stamp_box[3] + max(16.0, (stamp_box[3] - stamp_box[1]) * 0.35),
            ]
            if overlap_ratio(expanded) >= 0.12:
                matched_stamp_box = stamp_box
                break
        if matched_stamp_box is not None:
            excluded = table.setdefault("excluded_context_evidence", [])
            evidence = {
                "type": "possible_stamp_or_handwriting",
                "text": text,
                "source_bbox": [round(value, 2) for value in bbox],
                "stamp_bbox": [round(value, 2) for value in matched_stamp_box],
                "region_bbox": [round(value, 2) for value in matched_stamp_box],
                "location_status": "available",
                "classification_status": "needs_review",
                "reason": "Text is spatially associated with a detected colored stamp region; it is not promoted to document context.",
            }
            if not any(
                isinstance(item, dict)
                and item.get("text", "").casefold() == text.casefold()
                and item.get("source_bbox") == evidence["source_bbox"]
                for item in excluded
            ):
                excluded.append(evidence)
                issues = table.setdefault("review_issues", [])
                if not any(
                    isinstance(issue, dict)
                    and issue.get("code") == "possible_stamp_or_handwriting_context"
                    and issue.get("source_bbox") == evidence["source_bbox"]
                    for issue in issues
                ):
                    issues.append({
                        "code": "possible_stamp_or_handwriting_context",
                        "message": "Teks berada di sekitar area cap berwarna dan dipisahkan dari konteks dokumen; verifikasi apakah berasal dari cap atau tulisan tangan.",
                        "value": text,
                        "source_bbox": evidence["source_bbox"],
                        "stamp_bbox": evidence["stamp_bbox"],
                        "region_bbox": evidence["region_bbox"],
                        "location_status": "available",
                        "location_source": "colored_ink_region_overlap",
                    })
                table["review_required"] = True
                table["validation_status"] = "needs_review"
            continue

        additions.append({
            "type": "post_table_context",
            "text": text,
            "source_bbox": [round(value, 2) for value in bbox],
        })
        seen.add(text.casefold())

    if additions:
        table["context_rows"] = existing + additions


def _page_word_boxes_for_visual_review(page: Any) -> list[dict[str, Any]]:
    """Read text boxes from either OCRPageProxy or a native PyMuPDF page."""
    direct_items = getattr(page, "items", None)
    if isinstance(direct_items, list):
        result = []
        for item in direct_items:
            if not isinstance(item, Mapping):
                continue
            try:
                box = [float(item[key]) for key in ("x0", "y0", "x1", "y1")]
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
            if text and box[2] > box[0] and box[3] > box[1]:
                result.append({"text": text, "bbox": box})
        if result:
            return result
    get_text = getattr(page, "get_text", None)
    if not callable(get_text):
        return []
    try:
        words = get_text("words") or []
    except Exception:
        return []
    result = []
    for word in words:
        try:
            if isinstance(word, Mapping):
                box = [float(word[key]) for key in ("x0", "y0", "x1", "y1")]
                text = str(word.get("text") or "").strip()
            else:
                box = [float(word[index]) for index in range(4)]
                text = str(word[4] if len(word) > 4 else "").strip()
        except (KeyError, IndexError, TypeError, ValueError, OverflowError):
            continue
        if text and box[2] > box[0] and box[3] > box[1]:
            result.append({"text": re.sub(r"\s+", " ", text), "bbox": box})
    return result


def _build_page_visual_review_issues(
    page: Any,
    stamp_regions: list[list[float]],
    tables: list[dict[str, Any]],
    *,
    include_unmatched: bool = False,
) -> list[dict[str, Any]]:
    """Create source-positioned page warnings for colored regions with text.

    The detector output is deliberately treated as a candidate, not proof of a
    stamp. A reviewer must confirm the nature of each region. Existing
    table-level findings are deduplicated by region overlap.
    """
    if not stamp_regions:
        return []
    words = _page_word_boxes_for_visual_review(page)
    table_boxes = [
        [float(value) for value in table.get("source_bbox", [])]
        for table in tables
        if isinstance(table, Mapping)
        and isinstance(table.get("source_bbox"), (list, tuple))
        and len(table.get("source_bbox")) == 4
    ]
    existing_regions = []
    for table in tables:
        for issue in table.get("review_issues", []) if isinstance(table, Mapping) else []:
            if isinstance(issue, Mapping):
                box = issue.get("stamp_bbox") or issue.get("region_bbox")
                if isinstance(box, (list, tuple)) and len(box) == 4:
                    existing_regions.append([float(value) for value in box])

    def intersection_ratio(a: list[float], b: list[float]) -> float:
        iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        intersection = iw * ih
        smaller = min(
            max(1.0, (a[2] - a[0]) * (a[3] - a[1])),
            max(1.0, (b[2] - b[0]) * (b[3] - b[1])),
        )
        return intersection / smaller

    findings: list[dict[str, Any]] = []
    seen: set[tuple[float, ...]] = set()
    page_number = int(getattr(page, "number", 0)) + 1
    for raw_box in stamp_regions:
        if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
            continue
        try:
            region = [float(value) for value in raw_box]
        except (TypeError, ValueError, OverflowError):
            continue
        if region[2] <= region[0] or region[3] <= region[1]:
            continue
        fingerprint = tuple(round(value, 1) for value in region)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        matched_words = [
            item for item in words
            if intersection_ratio(region, item["bbox"]) >= 0.12
        ]
        overlaps_table = any(intersection_ratio(region, box) >= 0.08 for box in table_boxes)
        if not matched_words and not overlaps_table and not include_unmatched:
            continue
        if any(intersection_ratio(region, prior) >= 0.65 for prior in existing_regions):
            continue
        text_bbox = None
        if matched_words:
            text_bbox = [
                min(item["bbox"][0] for item in matched_words),
                min(item["bbox"][1] for item in matched_words),
                max(item["bbox"][2] for item in matched_words),
                max(item["bbox"][3] for item in matched_words),
            ]
        matched_text = " ".join(item["text"] for item in matched_words)[:500]
        findings.append({
            "code": "possible_visual_annotation_region",
            "category": "visual_annotation",
            "message": (
                "Area berwarna pada halaman beririsan dengan teks atau tabel. "
                "Pastikan apakah area tersebut cap, anotasi, logo, atau elemen visual lain."
            ),
            "page_number": page_number,
            "source_bbox": [round(value, 2) for value in (text_bbox or region)],
            "region_bbox": [round(value, 2) for value in region],
            "stamp_bbox": [round(value, 2) for value in region],
            "location_status": "available",
            "location_source": "page_render_colored_ink_detection",
            "matched_text": matched_text or None,
            "classification_status": "needs_review",
            "requires_source_verification": True,
        })
    return findings


def _build_region_review_issues(
    page: Any, candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Promote ambiguous source-region classifications into review findings."""
    issues: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    page_number = int(getattr(page, "number", 0)) + 1
    for candidate in candidates or []:
        if not isinstance(candidate, Mapping):
            continue
        bbox = candidate.get("source_bbox")
        valid_bbox = None
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            try:
                values = [float(value) for value in bbox]
                if values[2] > values[0] and values[3] > values[1]:
                    valid_bbox = [round(value, 2) for value in values]
            except (TypeError, ValueError, OverflowError):
                valid_bbox = None
        candidate_index = candidate.get("candidate_index")
        reason_codes = [str(value) for value in candidate.get("reason_codes", [])]
        fingerprint = (tuple(valid_bbox or []), tuple(reason_codes))
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        issues.append({
            "code": "source_region_requires_review",
            "category": "geometry",
            "message": (
                "Satu kandidat region sumber belum memenuhi bukti yang cukup untuk "
                "diklasifikasikan sebagai tabel fisik atau region non-tabel. Periksa area sumber."
            ),
            "page_number": page_number,
            "source_bbox": valid_bbox,
            "region_bbox": valid_bbox,
            "location_status": "available" if valid_bbox else "unresolved",
            "location_source": "table_region_classification",
            "candidate_index": candidate_index,
            "reason_codes": reason_codes,
            "classification_status": "needs_review",
            "requires_source_verification": True,
        })
    return issues


def _give_items_their_own_rows(page: Any, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split the tall rows of grids that rule only their columns (v2.42)."""
    if not candidates:
        return candidates
    try:
        words = page.get_text("words")
        return [split_open_rows(candidate, words) or candidate for candidate in candidates]
    except Exception:
        logger.exception("Pemisahan item di tabel tanpa garis baris dilewati")
        return candidates


def run_page_extraction_pipeline(
    page: Any,
    *,
    timing_metrics: dict[str, float] | None = None,
    helpers: Mapping[str, Callable[..., Any]],
) -> PageExtractionResult:
    """Run the existing per-page extraction flow using injected services.

    Dependency injection keeps the pipeline module independent from concrete
    detector implementations while the legacy facade supplies the same helper
    functions used before this extraction.
    """
    missing = [name for name in PAGE_PIPELINE_HELPER_NAMES if name not in helpers]
    if missing:
        raise ValueError(
            "Missing page extraction dependencies: " + ", ".join(missing)
        )
    _annotate_colored_stamp_overlaps = helpers['_annotate_colored_stamp_overlaps']
    _annotate_ocr_table_review = helpers['_annotate_ocr_table_review']
    _append_source_continuations_to_rows = helpers['_append_source_continuations_to_rows']
    _attach_ocr_cell_evidence = helpers['_attach_ocr_cell_evidence']
    _attach_native_cell_evidence = helpers['_attach_native_cell_evidence']
    _attach_parent_item_context = helpers['_attach_parent_item_context']
    _attach_pre_row_context = helpers['_attach_pre_row_context']
    _bbox_overlap_ratio = helpers['_bbox_overlap_ratio']
    _clean_cell = helpers['_clean_cell']
    _clear_non_numeric_text_from_ocr_numeric_lanes = helpers['_clear_non_numeric_text_from_ocr_numeric_lanes']
    classify_table_regions = helpers['classify_table_regions']
    _compact_identifier_lane_profile = helpers['_compact_identifier_lane_profile']
    _detach_ocr_summary_candidates_from_item_rows = helpers['_detach_ocr_summary_candidates_from_item_rows']
    _extract_from_native_candidates = helpers['_extract_from_native_candidates']
    _extract_geometry_tables = helpers['_extract_geometry_tables']
    _extract_ocr_raster_grid_tables = helpers['_extract_ocr_raster_grid_tables']
    _extract_ocr_rows_by_dynamic_identifier_anchors = helpers['_extract_ocr_rows_by_dynamic_identifier_anchors']
    _extract_ocr_rows_by_horizontal_rules = helpers['_extract_ocr_rows_by_horizontal_rules']
    _extract_ocr_rows_by_quantity_anchors = helpers['_extract_ocr_rows_by_quantity_anchors']
    _extract_ocr_rows_by_repeated_numeric_lanes = helpers['_extract_ocr_rows_by_repeated_numeric_lanes']
    _extract_ocr_rows_by_vertical_item_anchors = helpers['_extract_ocr_rows_by_vertical_item_anchors']
    _extract_repeated_identifier_table = helpers['_extract_repeated_identifier_table']
    _extract_ruled_header_only_tables = helpers['_extract_ruled_header_only_tables']
    _find_header_index = helpers['_find_header_index']
    _find_summary_candidates = helpers['_find_summary_candidates']
    _is_item_identifier = helpers['_is_item_identifier']
    _merge_native_row_fragments = helpers['_merge_native_row_fragments']
    _merge_ocr_raster_grid_tables = helpers['_merge_ocr_raster_grid_tables']
    _native_table_candidates = helpers['_native_table_candidates']
    _normalize_confusable_numeric_ocr_cells = helpers['_normalize_confusable_numeric_ocr_cells']
    _reconcile_overlapping_row_fragments = helpers['_reconcile_overlapping_row_fragments']
    _recover_missing_numeric_cells_from_repeated_table_arithmetic = helpers['_recover_missing_numeric_cells_from_repeated_table_arithmetic']
    _recover_missing_ocr_text_line_from_geometry = helpers['_recover_missing_ocr_text_line_from_geometry']
    _repeated_identifier_table_is_structurally_better = helpers['_repeated_identifier_table_is_structurally_better']
    _split_merged_identifier_description_table = helpers['_split_merged_identifier_description_table']
    _split_repeated_quantity_measure = helpers['_split_repeated_quantity_measure']
    _suppress_duplicate_ocr_header_rows = helpers['_suppress_duplicate_ocr_header_rows']
    _table_has_broken_numeric_row_sequence = helpers['_table_has_broken_numeric_row_sequence']
    _tables_share_recovered_row_geometry = helpers['_tables_share_recovered_row_geometry']
    _without_browser_print_footer_lines = helpers['_without_browser_print_footer_lines']
    _word_runs_on_visual_baselines = helpers['_word_runs_on_visual_baselines']
    filter_non_data_table_regions = helpers['filter_non_data_table_regions']

    methods_attempted: list[str] = []
    methods_failed: list[str] = []
    detection_started = time.perf_counter()
    candidates = _native_table_candidates(
        page, methods_attempted, methods_failed, strategies=("lines",)
    )
    if timing_metrics is not None:
        timing_metrics["native_table_detection_seconds"] = time.perf_counter() - detection_started
    reconstruction_started = time.perf_counter()

    stage_started = time.perf_counter()
    line_candidates = [candidate for candidate in candidates if candidate["strategy"] == "lines"]
    line_candidates = _give_items_their_own_rows(page, line_candidates)
    source_tables, data_bottom = _extract_from_native_candidates(line_candidates)
    if timing_metrics is not None:
        timing_metrics["native_candidate_reconstruction_seconds"] = time.perf_counter() - stage_started

    stage_started = time.perf_counter()
    visual_lines = _word_runs_on_visual_baselines(page)
    if getattr(page, "ocr_word_count", 0):
        visual_lines = _without_browser_print_footer_lines(
            visual_lines, float(page.rect.height)
        )
    if timing_metrics is not None:
        timing_metrics["visual_line_analysis_seconds"] = time.perf_counter() - stage_started

    stage_started = time.perf_counter()
    positioned_summary_candidates: list[dict[str, Any]] | None = _find_summary_candidates(page, visual_lines)
    if timing_metrics is not None:
        timing_metrics["summary_candidate_detection_seconds"] = time.perf_counter() - stage_started

    # Native ruled-table detection and borderless geometry detection are
    # complementary. Always evaluate geometry candidates so a ruled table in
    # one region cannot suppress a second borderless table elsewhere on the page.
    geometry_started = time.perf_counter()
    geometry_tables, geometry_bottom = _extract_geometry_tables(
        page, visual_lines, positioned_summary_candidates,
    )
    if timing_metrics is not None:
        timing_metrics["geometry_table_reconstruction_seconds"] = time.perf_counter() - geometry_started
    for geometry_table in geometry_tables:
        geometry_bbox = geometry_table.get("source_bbox")
        if not isinstance(geometry_bbox, (list, tuple)) or len(geometry_bbox) != 4:
            continue
        geometry_box = tuple(float(value) for value in geometry_bbox)
        overlaps: list[tuple[float, int]] = []
        overlaps_document_form = False
        for index, existing in enumerate(source_tables):
            existing_bbox = existing.get("source_bbox")
            if not isinstance(existing_bbox, (list, tuple)) or len(existing_bbox) != 4:
                continue
            overlap = _bbox_overlap_ratio(
                geometry_box, tuple(float(value) for value in existing_bbox)
            )
            if existing.get("table_role") == "document_header":
                if overlap >= 0.35:
                    overlaps_document_form = True
                continue
            if overlap >= 0.50:
                overlaps.append((overlap, index))

        # A geometry interpretation of the same form prefix is not a second
        # source table. The native form/table split remains authoritative here.
        if overlaps_document_form and not overlaps:
            continue

        if not overlaps:
            source_tables.append(geometry_table)
            data_bottom = max(float(data_bottom or 0.0), float(geometry_bottom or 0.0))
            if "geometry_header_anchored" not in methods_attempted:
                methods_attempted.append("geometry_header_anchored")
            continue

        # Recovered geometry may replace a weak native fragment only in the
        # same physical region. Do not compare it against the largest table on
        # the page: independent regions must be judged locally.
        _overlap, target_index = max(overlaps, key=lambda item: item[0])
        existing = source_tables[target_index]
        existing_rows = int(existing.get("row_count") or len(existing.get("rows") or []))
        recovered_rows = int(geometry_table.get("row_count") or len(geometry_table.get("rows") or []))
        existing_columns = int(existing.get("column_count") or len(existing.get("headers") or []))
        recovered_columns = int(geometry_table.get("column_count") or len(geometry_table.get("headers") or []))
        geometry_is_stronger = bool(geometry_table.get("header_detected")) and (
            (not existing.get("header_detected") and recovered_rows >= existing_rows)
            or (recovered_rows > existing_rows and recovered_columns >= existing_columns)
            or (recovered_columns > existing_columns and recovered_rows >= max(2, int(existing_rows * 0.9)))
        )
        if geometry_is_stronger:
            # Keep both source interpretations until row-level reconciliation.
            # Replacing a one-row native fragment here can discard the only
            # precise column grid for that physical row. The final reconciler
            # will merge true duplicates and retain independent table regions.
            source_tables.append(geometry_table)
            data_bottom = max(float(data_bottom or 0.0), float(geometry_bottom or 0.0))
            if "geometry_header_anchored" not in methods_attempted:
                methods_attempted.append("geometry_header_anchored")

    # A page may contain a clearly ruled table header but no item rows (for
    # example, a continuation or intentionally empty order page). Preserve the
    # source headings only when the geometry itself brackets that header.
    # Existing row-backed native and geometry extraction always takes priority.
    header_only_started = time.perf_counter()
    header_only_tables = _extract_ruled_header_only_tables(
        page, visual_lines, source_tables,
    )
    if timing_metrics is not None:
        timing_metrics["ruled_header_only_detection_seconds"] = time.perf_counter() - header_only_started
    if header_only_tables:
        source_tables.extend(header_only_tables)
        data_bottom = max(
            [float(data_bottom or 0.0)]
            + [float(table["source_bbox"][3]) for table in header_only_tables]
        )
        methods_attempted.append("native_ruled_header_only")

    # OCR word boxes can fragment a true column heading or fail to retain its
    # baseline. In that case reconstruct the item rows from repeated, aligned
    # identifiers and the rightmost numeric lane, then use the nearby source
    # header labels. Prefer it over a weak header-anchored candidate when it
    # yields more rows or a header much closer to the first detected item row.
    # OCR-only fallback. Do not run this on native digital PDF pages: their
    # ruled-table extraction can already provide all columns, while this
    # heuristic may collapse several right-side columns into one quantity lane.
    repeated_table = None
    repeated_bottom = None
    if getattr(page, "ocr_word_count", 0):
        repeated_table, repeated_bottom = _extract_repeated_identifier_table(page, visual_lines)
    if repeated_table:
        # Compare the OCR recovery only with source tables occupying the same
        # page region. A page can contain several independent tables; replacing
        # the entire list here would silently discard every unrelated table.
        repeated_bbox = repeated_table.get("source_bbox")
        overlapping_indexes: list[tuple[float, int]] = []
        if isinstance(repeated_bbox, (list, tuple)) and len(repeated_bbox) == 4:
            try:
                repeated_box = tuple(float(value) for value in repeated_bbox)
                for index, candidate in enumerate(source_tables):
                    if candidate.get("table_role") == "document_header":
                        continue
                    candidate_bbox = candidate.get("source_bbox")
                    if not isinstance(candidate_bbox, (list, tuple)) or len(candidate_bbox) != 4:
                        continue
                    candidate_box = tuple(float(value) for value in candidate_bbox)
                    overlap = _bbox_overlap_ratio(repeated_box, candidate_box)
                    if overlap >= 0.50:
                        overlapping_indexes.append((overlap, index))
            except (TypeError, ValueError):
                overlapping_indexes = []

        # A recovered table can cover only its child rows while an existing
        # candidate's overall bbox is dominated by a parent-text region or a
        # narrow header fragment. Compare source row boxes as a second matching
        # signal before treating the recovery as a separate table.
        existing_match_indexes = {index for _score, index in overlapping_indexes}
        for index, candidate in enumerate(source_tables):
            if index in existing_match_indexes or candidate.get("table_role") == "document_header":
                continue
            if _tables_share_recovered_row_geometry(candidate, repeated_table):
                overlapping_indexes.append((0.50, index))

        # The repeated-identifier fallback is page-wide. On pages with several
        # independent physical tables, its broad bbox can overlap multiple
        # smaller regions and its leftmost-ID/rightmost-number heuristic may
        # combine cells from those unrelated tables. Do not replace one local
        # candidate with that cross-region interpretation. Region-local
        # geometry/raster candidates remain authoritative; the fallback is
        # retained only when its matches describe one physical region.
        matched_region_tables = [
            source_tables[index]
            for _overlap, index in overlapping_indexes
            if 0 <= index < len(source_tables)
        ]
        spans_independent_regions = _spans_independent_horizontal_regions(
            matched_region_tables,
        )

        if spans_independent_regions:
            repeated_table = None

        repeated_gap = repeated_table.pop("_header_distance", None) if repeated_table else None
        if repeated_table is None:
            # A page-wide fallback that spans multiple independent source
            # regions is not a publishable table candidate.
            pass
        elif not overlapping_indexes:
            # No existing table occupies this region: retain this as an
            # additional table instead of treating it as a replacement.
            source_tables.append(repeated_table)
            data_bottom = max(float(data_bottom or 0.0), float(repeated_bottom or 0.0))
            methods_attempted.append("ocr_repeated_row_geometry")
        else:
            # If several candidates overlap, compare against the one with the
            # strongest geometric overlap and replace only that candidate.
            _, target_index = max(overlapping_indexes, key=lambda item: item[0])
            existing = source_tables[target_index]
            existing_rows = int(existing.get("row_count", 0))
            existing_header = existing.get("header_source_bbox")
            existing_first_row = (existing.get("row_source_bboxes") or [None])[0]
            existing_gap = None
            if (
                existing_header and existing_first_row
                and len(existing_header) == 4 and len(existing_first_row) == 4
            ):
                existing_gap = float(existing_first_row[1]) - float(existing_header[3])
            repeated_better_header = (
                bool(repeated_table.get("header_detected"))
                and repeated_gap is not None
                and (existing_gap is None or existing_gap - repeated_gap >= 8.0)
                # v2.42: on a page that starts with the rest of the previous
                # item the first row stands far below its header. A smaller
                # reading that took its "header" out of the items is no gain.
                and not (
                    existing.get("header_detected")
                    and int(repeated_table["row_count"]) < existing_rows
                    and int(repeated_table.get("column_count") or 0) <= int(existing.get("column_count") or 0)
                )
            )
            repeated_wider_with_row_support = (
                int(repeated_table.get("column_count") or 0)
                > int(existing.get("column_count") or len(existing.get("headers", [])))
                and int(repeated_table["row_count"]) >= max(2, int(existing_rows * 0.9))
            )
            repeated_structurally_better = _repeated_identifier_table_is_structurally_better(
                existing, repeated_table,
            )
            repeated_is_better = (
                int(repeated_table["row_count"]) > existing_rows
                or repeated_better_header
                or repeated_wider_with_row_support
                or repeated_structurally_better
            )
            if repeated_is_better:
                source_tables[target_index] = repeated_table
                data_bottom = max(float(data_bottom or 0.0), float(repeated_bottom or 0.0))
                methods_attempted.append("ocr_repeated_row_geometry")

    if not source_tables:
        # PyMuPDF's text strategy may partition prose into false tables. Use it
        # only after the line and geometry paths failed, and only when a compact
        # header has repeated, credible item identifiers. Previously this finder
        # ran on every page even though its results were discarded whenever an
        # earlier path found a table.
        text_detection_started = time.perf_counter()
        text_candidates = _native_table_candidates(
            page, methods_attempted, methods_failed, strategies=("text",)
        )
        candidates.extend(text_candidates)
        if timing_metrics is not None:
            timing_metrics["native_table_detection_seconds"] = (
                timing_metrics.get("native_table_detection_seconds", 0.0)
                + time.perf_counter() - text_detection_started
            )
        text_candidates = []
        for candidate in candidates:
            if candidate["strategy"] != "text":
                continue
            rows = candidate["rows"]
            header_index = _find_header_index(rows)
            if header_index is None or header_index >= len(rows) - 1:
                continue
            data_rows = rows[header_index + 1:]
            credible_rows = [
                row for row in data_rows
                if sum(bool(_clean_cell(cell)) for cell in row) >= 2
                and not any(len(_clean_cell(cell)) > 80 for cell in row if cell)
            ]
            indexed_rows = [
                row for row in credible_rows
                if row and _is_item_identifier(_clean_cell(row[0]))
            ]
            if len(indexed_rows) >= 2:
                text_candidates.append(candidate)
        source_tables, data_bottom = _extract_from_native_candidates(text_candidates)

    fragment_merge_started = time.perf_counter()
    source_tables = _merge_native_row_fragments(source_tables)
    if timing_metrics is not None:
        timing_metrics["native_fragment_merge_seconds"] = time.perf_counter() - fragment_merge_started

    # Some scanned tables expose the first two source headers as one geometry
    # column (for example, "Line No. Item") even though item identifiers are
    # visible as a compact prefix in each extracted row. Split that merged
    # source-derived header and prefix into separate columns when the evidence
    # is consistent; do not force this transformation on unrelated tables.
    for table in source_tables:
        _split_merged_identifier_description_table(table)

    # When the existing OCR reconstruction has merged neighbouring items, use
    # the page's own header runs and repeated identifier lane to rebuild the
    # complete dynamic row shape. Replace only when the source anchors recover
    # strictly more rows than the current candidate.
    if getattr(page, "ocr_word_count", 0):
        current_table = next((table for table in source_tables if table.get("table_role", "line_items") != "document_header"), None)
        dynamic_recovery = _extract_ocr_rows_by_dynamic_identifier_anchors(
            page, visual_lines, list(current_table.get("headers", [])) if current_table else None,
        )
        if dynamic_recovery:
            target = next((table for table in source_tables if table.get("table_role", "line_items") != "document_header"), None)
            if (
                target is not None
                and _table_has_broken_numeric_row_sequence(target)
                and int(dynamic_recovery["row_count"]) > int(target.get("row_count") or len(target.get("rows", [])))
            ):
                target["headers"] = dynamic_recovery["headers"]
                target["header_rows"] = dynamic_recovery["header_rows"]
                target["header_cells"] = dynamic_recovery["header_cells"]
                target["header_detected"] = True
                target["header_source"] = "detected_from_source_header_geometry"
                target["rows"] = dynamic_recovery["rows"]
                target["row_count"] = dynamic_recovery["row_count"]
                target["column_count"] = len(dynamic_recovery["headers"])
                target["row_source_bboxes"] = dynamic_recovery["row_bboxes"]
                target["source_bbox"] = dynamic_recovery["source_bbox"]
                target["header_source_bbox"] = dynamic_recovery["header_source_bbox"]
                target["row_recovery_strategy"] = dynamic_recovery["row_recovery_strategy"]
                target["rows_need_review"] = dynamic_recovery["rows_need_review"]
                target["detection_confidence"] = max(
                    float(target.get("detection_confidence") or 0.0),
                    float(dynamic_recovery["detection_confidence"]),
                )
                data_bottom = max(float(data_bottom or 0.0), float(dynamic_recovery["source_bbox"][3]))

    # On OCR-backed scans, row numbers are vertically centered inside their
    # table cells while item descriptions may occupy several baselines. Repair
    # merged neighbouring descriptions using item-number row bands, but keep the
    # detected dynamic headers and accept the repair only when enough rows and
    # descriptions have been recovered. Native digital-page extraction is untouched.
    if getattr(page, "ocr_word_count", 0):
        for table in source_tables:
            headers = [_clean_cell(value) for value in table.get("headers", [])]
            if (
                table.get("table_role", "line_items") == "document_header"
                or len(headers) < 3
                or not re.search(r"\b(?:qty|quantity)\b", headers[-1], flags=re.IGNORECASE)
            ):
                continue
            recovered = _extract_ocr_rows_by_vertical_item_anchors(page)
            if not recovered:
                continue
            current_width = int(table.get("column_count") or len(headers))
            recovered_width = max((len(row) for row in recovered.get("rows", [])), default=0)
            if recovered_width < current_width:
                continue
            current_count = int(table.get("row_count") or len(table.get("rows", [])))
            if recovered["row_count"] < current_count:
                continue
            if recovered["row_count"] < max(4, current_count):
                continue
            table["rows"] = recovered["rows"]
            table["row_count"] = recovered["row_count"]
            table["column_count"] = len(headers)
            table["row_source_bboxes"] = recovered["row_bboxes"]
            table["source_bbox"] = recovered["source_bbox"]
            table["row_recovery_strategy"] = recovered["recovery_strategy"]
            table["detection_confidence"] = max(
                float(table.get("detection_confidence") or 0.0),
                recovered["detection_confidence"],
            )
            table["rows_recovered_by_vertical_anchors"] = True
            break

        # Prefer right-column quantity anchors as a second recovery strategy.
        # Unlike line-number anchors, they can retain a row when the item number
        # is crossed out or missed by OCR. This runs after the first fallback so
        # it can replace a weak result with a larger, better-partitioned table.
        for table in source_tables:
            headers = [_clean_cell(value) for value in table.get("headers", [])]
            if (
                table.get("table_role", "line_items") == "document_header"
                or len(headers) < 3
                or not re.search(r"\b(?:qty|quantity)\b", headers[-1], flags=re.IGNORECASE)
            ):
                continue
            recovered = _extract_ocr_rows_by_quantity_anchors(page, table)
            if not recovered:
                continue
            current_width = int(table.get("column_count") or len(headers))
            recovered_width = max((len(row) for row in recovered.get("rows", [])), default=0)
            if recovered_width < current_width:
                continue
            current_count = int(table.get("row_count") or len(table.get("rows", [])))
            if recovered["row_count"] < current_count:
                continue
            table["rows"] = recovered["rows"]
            table["row_count"] = recovered["row_count"]
            table["column_count"] = len(headers)
            table["row_source_bboxes"] = recovered["row_bboxes"]
            table["source_bbox"] = recovered["source_bbox"]
            table["row_recovery_strategy"] = recovered["recovery_strategy"]
            table["skew_slope_correction"] = recovered["skew_slope_correction"]
            table["rows_recovered_by_quantity_anchors"] = True
            table["detection_confidence"] = max(
                float(table.get("detection_confidence") or 0.0),
                recovered["detection_confidence"],
            )
            break

        # Final OCR fallback: use the actual horizontal table rules to create
        # one row per physical cell band. This supersedes anchor-only rows when
        # it recovers at least as many rows and contains enough description text.
        for table in source_tables:
            if table.get("table_role", "line_items") == "document_header":
                continue
            recovered = _extract_ocr_rows_by_horizontal_rules(page, table)
            if not recovered:
                continue
            current_width = int(table.get("column_count") or len(table.get("headers", [])))
            recovered_width = max((len(row) for row in recovered.get("rows", [])), default=0)
            if recovered_width < current_width:
                continue
            current_count = int(table.get("row_count") or len(table.get("rows", [])))
            recovered_described = sum(bool(row[1]) for row in recovered["rows"])
            if recovered["row_count"] < current_count:
                continue
            if recovered_described < max(3, int(recovered["row_count"] * 0.70)):
                continue
            table["rows"] = recovered["rows"]
            table["row_count"] = recovered["row_count"]
            table["column_count"] = len(table.get("headers", [])) or 3
            table["row_source_bboxes"] = recovered["row_bboxes"]
            table["row_band_bboxes"] = recovered["row_band_bboxes"]
            table["rows_need_review"] = recovered["rows_need_review"]
            table["source_bbox"] = recovered["source_bbox"]
            table["row_recovery_strategy"] = recovered["recovery_strategy"]
            table["horizontal_rule_count"] = recovered["horizontal_rule_count"]
            table["detected_page_slope"] = recovered["detected_page_slope"]
            table["rows_recovered_by_horizontal_rules"] = True
            table["detection_confidence"] = recovered["detection_confidence"]
            data_bottom = max(float(data_bottom or 0.0), float(recovered["source_bbox"][3]))
            break

        # Last-resort recovery for source rows that have no item number and no
        # complete header. Only accept a repeated, closely spaced geometry with
        # at least three numeric lanes aligned across multiple descriptions.
        line_item_tables = [
            table for table in source_tables
            if table.get("table_role") != "document_header"
        ]
        current = max(
            line_item_tables,
            key=lambda table: int(table.get("row_count") or 0),
            default=None,
        )
        current_count = int(current.get("row_count") or 0) if current else 0
        if current is None or current_count < 2 or not current.get("header_detected"):
            current_bbox = current.get("source_bbox") if current else None
            after_y = float(current_bbox[3]) if current_bbox and len(current_bbox) == 4 else 0.0
            repeated_measure_table = _extract_ocr_rows_by_repeated_numeric_lanes(
                page, visual_lines, after_y=after_y,
            )
            if repeated_measure_table and int(repeated_measure_table["row_count"]) > current_count:
                if current is not None:
                    old_rows = current.get("rows") or []
                    old_bbox = current.get("source_bbox")
                    if old_rows:
                        parent_row = old_rows[0]
                        parent_text = " ".join(_clean_cell(value) for value in parent_row if _clean_cell(value))
                        identifier_match = re.fullmatch(r"\s*(\d{1,4})[.)]?\s*", _clean_cell(parent_row[0]))
                        description = " ".join(_clean_cell(value) for value in parent_row[1:] if _clean_cell(value))
                        parent_bbox = old_bbox if old_bbox and len(old_bbox) == 4 else None
                        repeated_measure_table["context_rows"] = [{
                            "type": "possible_section_heading",
                            "text": parent_text,
                            "source_bbox": parent_bbox,
                        }]
                        repeated_measure_table["parent_item_context"] = {
                            "identifier": identifier_match.group(1) if identifier_match else None,
                            "description": description,
                            "source_bbox": parent_bbox,
                            "child_item_ids": [],
                            "source_page": int(getattr(page, "number", 0)) + 1,
                            "identifier_needs_review": identifier_match is None,
                        }
                    source_tables[source_tables.index(current)] = repeated_measure_table
                else:
                    source_tables.append(repeated_measure_table)
                data_bottom = max(float(data_bottom or 0.0), float(repeated_measure_table["source_bbox"][3]))
                methods_attempted.append("ocr_repeated_numeric_lanes")

    if getattr(page, "ocr_word_count", 0):
        line_item_tables = [
            table for table in source_tables
            if table.get("table_role") != "document_header"
        ]
        # RapidTable returns a page-level structure, not a region-local patch.
        # Do not let it replace a credible geometry/repeated-ID reconstruction
        # merely because another weak fragment also exists elsewhere on the page.
        # It is a last resort only when no source table has a coherent row shape.
        has_credible_geometry = any(
            int(table.get("row_count") or len(table.get("rows") or [])) >= 2
            and int(table.get("column_count") or len(table.get("headers", []))) >= 3
            and (
                bool(table.get("header_detected"))
                or (
                    _compact_identifier_lane_profile(table)[0] >= 0.80
                    and _compact_identifier_lane_profile(table)[1] >= 2
                )
            )
            for table in line_item_tables
        )
        weak_geometry = not line_item_tables or (
            not has_credible_geometry
            and any(
                int(table.get("row_count") or 0) < 2
                or int(table.get("column_count") or len(table.get("headers", []))) < 2
                or (
                    not table.get("header_detected")
                    and table.get("row_recovery_strategy") != "ocr_repeated_numeric_lanes"
                )
                for table in line_item_tables
            )
        )
        if weak_geometry:
            try:
                from backend.engine.rapid_table_fallback import extract_rapid_table_fallback

                structure_table = extract_rapid_table_fallback(page)
            except Exception:  # optional fallback must not affect the geometry result
                logger.debug("RapidTable fallback could not be loaded", exc_info=True)
                structure_table = None
            if structure_table:
                structure_table["is_source_table"] = True
                structure_table["table_role"] = "line_items"
                current = max(
                    line_item_tables,
                    key=lambda table: int(table.get("row_count") or 0),
                    default=None,
                )
                stronger = current is None or (
                    int(structure_table["column_count"]) >= int(
                        current.get("column_count") or len(current.get("headers", []))
                    )
                    and int(structure_table["row_count"]) >= int(current.get("row_count") or 0)
                    and (
                        int(structure_table["column_count"]) > int(
                            current.get("column_count") or len(current.get("headers", []))
                        )
                        or int(structure_table["row_count"]) > int(current.get("row_count") or 0)
                        or not current.get("header_detected")
                    )
                )
                if stronger:
                    if current is None:
                        source_tables.append(structure_table)
                    else:
                        source_tables[source_tables.index(current)] = structure_table
                    data_bottom = max(
                        float(data_bottom or 0.0), float(structure_table["source_bbox"][3])
                    )
                    methods_attempted.append("rapid_table_structure_fallback")

    for table in source_tables:
        _split_repeated_quantity_measure(table)

    raw_summaries = (
        positioned_summary_candidates
        if positioned_summary_candidates is not None
        else _find_summary_candidates(page, visual_lines)
    )
    if getattr(page, "ocr_word_count", 0) and raw_summaries:
        data_bottom = _detach_ocr_summary_candidates_from_item_rows(
            page, source_tables, raw_summaries, data_bottom,
        )

    # Normalize roles for every source-derived table. These are region types,
    # not vendor names or predefined invoice-column schemas.
    if timing_metrics is not None:
        timing_metrics["table_reconstruction_seconds"] = time.perf_counter() - reconstruction_started
    validation_started = time.perf_counter()
    if getattr(page, "ocr_word_count", 0):
        raster_tables = _extract_ocr_raster_grid_tables(page)
        if raster_tables:
            source_tables = _merge_ocr_raster_grid_tables(source_tables, raster_tables)
            methods_attempted.append("ocr_raster_grid_regions")

    # Preserve a value-free classification snapshot before the publication
    # policy removes document forms. This makes the exclusion auditable without
    # publishing metadata/form content as a line-item table.
    pre_publication_classification = classify_table_regions(source_tables)
    document_header_regions = build_document_header_regions(source_tables)
    # Physically ruled info boxes (invoice number/date grids, addressee boxes)
    # are not data tables, but users read them. Keep their cell grid for a
    # separate "document information" view instead of silently dropping them.
    ruled_info_box_candidates = _ruled_info_box_candidates(
        source_tables, pre_publication_classification,
    )

    # Document forms and label/value panels are outside this product's output
    # contract. Drop them; DocuFlow publishes tables only, never document info.
    source_tables = [
        table for table in source_tables
        if not (
            str(table.get("layout_type") or "").casefold() == "document_form"
            or str(table.get("table_role") or "").casefold() == "document_header"
            or str(table.get("source_grid_kind") or "").casefold() == "alternating_label_value"
            or _looks_like_two_column_metadata_form(table)
        )
    ]

    for table in source_tables:
        table["is_source_table"] = True
        table.setdefault("table_role", "line_items")
        table.setdefault("layout_type", "item_table")
        if getattr(page, "ocr_word_count", 0):
            _suppress_duplicate_ocr_header_rows(table)
            _annotate_ocr_table_review(page, table)
            _recover_missing_ocr_text_line_from_geometry(page, table)
            _normalize_confusable_numeric_ocr_cells(page, table)
            _clear_non_numeric_text_from_ocr_numeric_lanes(table)
            _recover_missing_numeric_cells_from_repeated_table_arithmetic(table)
            correct_ocr_column_vocabulary(table)
            _attach_ocr_cell_evidence(page, table)
        # Context and parent/child inference must use the same source-geometry
        # path for digital and scanned pages. OCR-only cleanup remains above;
        # these two structural passes are intentionally shared.
        _attach_pre_row_context(page, table, visual_lines)
        _attach_parent_item_context(page, table, visual_lines)
        _attach_post_table_context(page, table, visual_lines, raw_summaries)
        if not getattr(page, "ocr_word_count", 0):
            leftover = _leftover_text(table)
            new_columns = reconstruct_native_table_cells_from_spans(page, table)
            if new_columns and leftover:
                _keep_leftover_text_whole(table, *leftover)
            from .native_cell_reconstruction import attach_native_cell_geometry_from_words
            attach_native_cell_geometry_from_words(page, table)
            _attach_native_cell_evidence(page, table)
            if new_columns:
                _refresh_contexts_for_new_columns(table)
        # v2.34: a signature column shows ✓ / empty instead of OCR letters.
        mark_signature_cells(page, table, ocr_page=bool(getattr(page, "ocr_word_count", 0)))
        # Colored-ink review runs after each route has its best available cell
        # geometry. Native digital values are never rewritten by this pass.
        _annotate_colored_stamp_overlaps(page, table)
    if timing_metrics is not None:
        timing_metrics["validation_seconds"] = time.perf_counter() - validation_started

    # Keep physically ruled source grids even when their cells alternate
    # labels and values. Only synthesized/free-form metadata and document-form
    # prefixes inferred from mixed regions are excluded from public tables.
    result_tables = [
        table for table in source_tables
        if table.get("is_source_table") is not False
        and table.get("layout_type") not in {"document_metadata", "document_form", "borderless_summary"}
        and table.get("table_role") not in {"document_metadata", "document_header", "summary"}
    ]
    result_tables = _reconcile_overlapping_row_fragments(result_tables, page, visual_lines)
    # Continuation attachment is a normalization step for every selected table,
    # not a side effect of merging two or more candidates. This keeps single-
    # candidate native/scan tables on the same structural path.
    for table in result_tables:
        _append_source_continuations_to_rows(
            page,
            table,
            visual_lines,
            total_source_bboxes=[
                [float(value) for value in candidate["source_bbox"]]
                for candidate in raw_summaries
                if isinstance(candidate, dict)
                and isinstance(candidate.get("source_bbox"), (list, tuple))
                and len(candidate["source_bbox"]) == 4
            ],
            excluded_source_bboxes=[
                [float(value) for value in candidate.get("source_bbox", [])]
                for candidate in raw_summaries
                if isinstance(candidate, dict)
                and isinstance(candidate.get("source_bbox"), (list, tuple))
                and len(candidate.get("source_bbox")) == 4
            ] + [
                [float(value) for value in context.get("source_bbox", [])]
                for context in (table.get("context_rows") or [])
                if isinstance(context, dict)
                # Every physical source row already recognised as a structure
                # of its own (repeated header, section banner, stacked totals)
                # is not free text to glue onto the item above it.
                and (
                    context.get("type") in _STRUCTURAL_CONTEXT_TYPES
                    # v2.24: a section line between two items ("Type:
                    # Freight") is its own row, not an attribute of the
                    # item above it.
                    or context.get("section_between_items")
                )
                and isinstance(context.get("source_bbox"), (list, tuple))
                and len(context.get("source_bbox")) == 4
            ],
        )
    final_region_classification = classify_table_regions(result_tables)
    result_tables = final_region_classification['physical_tables']
    region_review_candidates = final_region_classification['review_candidates']

    # Columns merged by text grouping (adjacent cells whose words nearly touch)
    # are split when the header and every data row share the same word
    # boundary. Runs on the final tables so candidate selection is unaffected.
    scanned = bool(getattr(page, "ocr_word_count", 0))
    for table in result_tables:
        # v2.31.1: every step below only refines a table that already
        # exists. A fault in one of them is logged and that step is skipped;
        # it never turns the whole page into "OCR gagal".
        _refine(table, "split_merged_columns", split_merged_columns, page, table)
        _refine(table, "split_label_packed_columns", split_label_packed_columns, table)  # v2.30
        _refine(table, "promote_visual_header_row", _promote_visual_header_row, page, table)
        _refine(table, "compact_header_layout", _compact_header_layout, table)
        _refine(table, "apply_source_line_breaks", _apply_source_line_breaks, table)
        # v2.29: a stamp or hand note over a ruled scan table: its text is
        # taken out of the cells, and an item merged into the row above is
        # given its own row again and read from the image.
        _refine(table, "remove_words_crossing_rules", remove_words_crossing_rules, table)
        _refine(table, "merge_complementary_fragments", merge_complementary_fragments, table)
        _refine(
            table, "split_rows_with_two_item_numbers",
            split_rows_with_two_item_numbers, page, table, _read_cell_text,
        )
        if scanned:
            _refine(table, "space_after_label_colons", space_after_label_colons, table)
            # v2.31: "1 31000000012" read as one word on a dark copy,
            # "40× 30× 25" for "40 x 30 x 25", "1/2°" for 1/2" and
            # "3.290.40" for 3,290.40.
            _refine(table, "split_glued_row_numbers", split_glued_row_numbers, table)
            _refine(table, "normalize_dimension_marks", normalize_dimension_marks, table)
            _refine(table, "normalize_inch_marks", normalize_inch_marks, table)
            _refine(table, "normalize_number_separators", normalize_number_separators, table)
        _refine(table, "recover_empty_cells_by_crop", _recover_empty_cells_by_crop, page, table)
        # v2.27: cross-checks on the finished values. A plausible-looking
        # wrong value is marked for review instead of passing silently.
        _refine(table, "check_line_arithmetic", check_line_arithmetic, table, scanned=scanned)
        _refine(table, "check_column_patterns", check_column_patterns, table)
        _refine(table, "check_text_crossing_ruled_columns", check_text_crossing_ruled_columns, table)
        _refine(table, "check_repeated_codes", check_repeated_codes, table)
        # v2.31.2: an item shown a second time as a bold "parent" heading.
        _refine(
            table, "drop_parent_context_duplicating_a_row",
            drop_parent_context_duplicating_a_row, table,
        )

    # Only physical/source-backed tables receive public table indices.
    # No key/value panel, document-form, metadata, or free-form summary
    # extraction is part of the result contract.
    result_tables.sort(
        key=lambda table: (
            float((table.get("source_bbox") or [0.0, 0.0])[1]),
            float((table.get("source_bbox") or [0.0, 0.0])[0]),
        )
    )

    # Number only the real data tables, in their source order on this page.
    for source_index, table in enumerate(result_tables, start=1):
        table["table_index"] = source_index
        table.setdefault("source_page", int(getattr(page, "number", 0)) + 1)
        if (
            not (table.get("rows") or [])
            and str(table.get("detection_strategy") or "").casefold() == "native_ruled_header_only"
        ):
            # Preserve the physical header as evidence while distinguishing it
            # from a populated line-item table for downstream consumers.
            table["table_role"] = "repeated_header_evidence"
            table["is_data_table"] = False
            table["header_only_evidence"] = True
        else:
            table.setdefault("is_data_table", bool(table.get("rows")))
        annotate_table_structure(table)

    # Resolve source-positioned value/measurement evidence only after row
    # geometry and table membership are finalized. This avoids classifying
    # row-boundary bleed as a document-level financial total.
    document_value_evidence = _build_document_value_evidence(page, raw_summaries, result_tables)
    _attach_financial_summaries_to_tables(page, document_value_evidence, result_tables)
    document_metric_evidence = _build_document_metric_evidence(page, visual_lines, result_tables)

    status = "table_found" if result_tables else "no_table_detected"
    if not result_tables and methods_attempted and len(methods_failed) == len(methods_attempted):
        status = "detection_error"

    # Inspect every successfully analyzed page, including pages with no physical
    # table. Native/digital pages are raster-checked here through the same
    # colored-region detector used by OCRPageProxy for scanned pages.
    page_stamp_regions = get_page_stamp_regions(page)
    page_visual_review_issues = _build_page_visual_review_issues(
        page, page_stamp_regions, result_tables,
    )
    all_region_review_candidates = (
        list(pre_publication_classification.get("review_candidates") or [])
        + list(final_region_classification.get("review_candidates") or [])
    )
    page_review_issues = page_visual_review_issues + _build_region_review_issues(
        page, all_region_review_candidates,
    )

    document_info_boxes = _finalize_info_boxes(ruled_info_box_candidates, result_tables)
    # A ruled grid is a table on the page, so it is published as a table
    # (never merged into a data table). A totals block with two or more lines
    # is shown as its own table below the item table it belongs to.
    for box in document_info_boxes:
        if not box.get("has_header_row") and _first_row_header_cue(page, box):
            box["has_header_row"] = True
    # v2.42: on a scan the empty item grid arrives here as a ruled box.
    empty_grids = line_candidates + [
        {"bbox": box["source_bbox"], "rows": box.get("rows")} for box in document_info_boxes
    ] + _grids_under_bare_headers(visual_lines, result_tables, float(page.rect.width))
    totals_only = _totals_of_empty_item_grids(
        empty_grids, document_value_evidence, visual_lines, result_tables,
    )
    if totals_only:
        status = "table_found"
        used = [table["summary_of_bbox"] for table in totals_only]
        document_info_boxes = [
            box for box in document_info_boxes
            if not any(_overlap_of_smaller(box["source_bbox"], other) > 0.9 for other in used)
        ]
    promoted = [_info_box_as_table(box) for box in document_info_boxes]
    promoted += _summary_blocks_as_tables(result_tables)
    promoted += totals_only
    if promoted:
        result_tables.extend(promoted)
        result_tables.sort(key=_reading_order_key)
        for source_index, table in enumerate(result_tables, start=1):
            table["table_index"] = source_index
            table.setdefault("source_page", int(getattr(page, "number", 0)) + 1)
    document_info_boxes = []
    _flag_cells_under_visual_findings(result_tables, page_visual_review_issues)
    # Caption/heading printed right above each table, if any (never invented).
    is_bold = _line_weight_lookup(page)
    assign_table_titles(result_tables, visual_lines, is_bold=is_bold)
    _mark_bold_lines_as_headings(result_tables, is_bold)

    return {
        "status": status,
        "tables": result_tables,
        "document_info_boxes": document_info_boxes,
        "source_table_count": len(result_tables),
        "data_table_count": sum(
            1 for table in result_tables
            if table.get("is_data_table") is not False and int(table.get("row_count") or 0) > 0
        ),
        "region_classification": {
            "candidate_count": final_region_classification['summary']['candidate_count'],
            "physical_table_count": len(result_tables),
            "document_form_region_count": pre_publication_classification['summary']['document_form_region_count'],
            "non_table_region_count": final_region_classification['summary']['non_table_region_count'],
            "review_candidate_count": len(region_review_candidates),
        },
        "region_review_candidates": region_review_candidates,
        "region_document_forms": pre_publication_classification['document_form_regions'],
        "region_non_table_candidates": final_region_classification['non_table_regions'],
        "document_header_regions": document_header_regions,
        "document_value_evidence": document_value_evidence,
        "document_metric_evidence": document_metric_evidence,
        "repeated_header_evidence": [
            {
                "page_number": int(getattr(page, "number", 0)) + 1,
                "table_index": table.get("table_index"),
                "headers": list(table.get("headers") or []),
                "column_count": int(table.get("column_count") or 0),
                "source_bbox": table.get("source_bbox"),
                "header_source_bboxes": table.get("header_source_bboxes") or [],
                "evidence_type": "physical_header_without_data_rows",
            }
            for table in result_tables if table.get("header_only_evidence")
        ],
        "page_visual_regions": page_stamp_regions,
        "page_review_issues": page_review_issues,
        "smart_review_summary": build_smart_review_summary(
            result_tables, page_review_issues=page_review_issues,
        ),
        # Legacy fields remain empty for clients from earlier versions. The
        # extractor no longer builds or publishes document information panels.
        "key_value_group_count": 0,
        "metadata_groups": [],
        "metadata_items": [],
        "document_metadata_table": None,
        "summary_items": [],
        "methods_attempted": methods_attempted,
        "methods_failed": methods_failed,
    }


_RULED_STRATEGIES = {"lines", "ocr_raster_grid", "native_ruled_form_prefix"}


def _box4(value: Any) -> list[float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            box = [float(v) for v in value]
        except (TypeError, ValueError):
            return None
        if box[2] > box[0] and box[3] > box[1]:
            return box
    return None


def _overlap_of_smaller(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (ix * iy) / smaller if smaller > 0 else 0.0


def _ruled_info_box_candidates(
    source_tables: list[dict[str, Any]], classification: dict[str, Any],
) -> list[dict[str, Any]]:
    """Grid content of form regions that come from physical ruling lines."""
    form_indexes = {
        int(region.get("candidate_index"))
        for region in classification.get("document_form_regions") or []
        if isinstance(region.get("candidate_index"), int)
    }
    boxes: list[dict[str, Any]] = []
    for index, table in enumerate(source_tables):
        is_form = (
            index in form_indexes
            or str(table.get("layout_type") or "").casefold() == "document_form"
            or str(table.get("table_role") or "").casefold() == "document_header"
            or _looks_like_two_column_metadata_form(table)
        )
        strategy = str(table.get("detection_strategy") or "").casefold()
        bbox = _box4(table.get("source_bbox"))
        if not is_form or strategy not in _RULED_STRATEGIES or bbox is None:
            continue
        width = int(table.get("column_count") or 0)
        grid: list[list[str]] = []
        source_has_header = False
        form_rows = table.get("form_rows")
        if isinstance(form_rows, list) and form_rows:
            width = max([width] + [
                int(cell.get("column", 0)) + 1
                for row in form_rows if isinstance(row, list)
                for cell in row if isinstance(cell, dict)
            ])
            for row in form_rows:
                values = [""] * max(1, width)
                for cell in row if isinstance(row, list) else []:
                    if isinstance(cell, dict):
                        column = max(0, min(width - 1, int(cell.get("column", 0) or 0)))
                        values[column] = str(cell.get("text") or "")
                grid.append(values)
        else:
            headers = [str(h or "") for h in table.get("headers") or []]
            rows = [[str(v or "") for v in row] for row in table.get("rows") or [] if isinstance(row, list)]
            source_has_header = any(h.strip() for h in headers)
            if source_has_header:
                grid.append(headers)
            grid.extend(rows)
            width = max([width] + [len(r) for r in grid])
            grid = [r + [""] * (width - len(r)) for r in grid]
        if not any(any(v.strip() for v in row) for row in grid):
            continue
        positioned: list[dict[str, Any]] = []
        if isinstance(form_rows, list) and form_rows:
            for row in form_rows:
                for cell in row if isinstance(row, list) else []:
                    box = _box4(cell.get("source_bbox")) if isinstance(cell, dict) else None
                    if box and str(cell.get("text") or "").strip():
                        positioned.append({"text": str(cell.get("text")), "bbox": box})
        else:
            cell_grid = table.get("cell_source_bboxes") or table.get("cell_bboxes") or []
            data_rows = [[str(v or "") for v in row] for row in table.get("rows") or [] if isinstance(row, list)]
            for row_values, row_boxes in zip(data_rows, cell_grid if isinstance(cell_grid, list) else []):
                for value, raw_box in zip(row_values, row_boxes if isinstance(row_boxes, list) else []):
                    box = _box4(raw_box)
                    if box:
                        positioned.append({"text": value, "bbox": box})
        boxes.append({
            "cells": positioned,
            "has_header_row": bool(not (isinstance(form_rows, list) and form_rows) and source_has_header),
            "kind": "ruled_info_box",
            "rows": grid,
            "column_count": width,
            "source_bbox": [round(v, 2) for v in bbox],
            "detection_strategy": strategy,
            "column_source_bounds": table.get("column_source_bounds"),
            "row_source_bboxes": table.get("row_source_bboxes"),
            "is_data_table": False,
        })
    return boxes


def _finalize_info_boxes(
    candidates: list[dict[str, Any]], data_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop info boxes duplicated by each other or by a published data table."""
    data_boxes = [b for b in (_box4(t.get("source_bbox")) for t in data_tables) if b]
    kept: list[dict[str, Any]] = []
    for box in sorted(candidates, key=lambda item: -len(item["rows"])):
        bbox = box["source_bbox"]
        if any(_overlap_of_smaller(bbox, data) > 0.5 for data in data_boxes):
            continue
        if any(_overlap_of_smaller(bbox, other["source_bbox"]) > 0.7 for other in kept):
            continue
        kept.append(box)
    # Reading order: boxes whose tops lie within ~1 text line of each other
    # are one visual band (scan skew moves tops by a few points), left first.
    kept.sort(key=lambda item: (item["source_bbox"][1], item["source_bbox"][0]))
    bands: list[list[dict[str, Any]]] = []
    for item in kept:
        if bands and item["source_bbox"][1] - bands[-1][0]["source_bbox"][1] <= 12.0:
            bands[-1].append(item)
        else:
            bands.append([item])
    kept = [item for band in bands for item in sorted(band, key=lambda b: b["source_bbox"][0])]
    for number, box in enumerate(kept, start=1):
        box["info_box_index"] = number
    return kept


def _reading_order_key(table: dict[str, Any]) -> tuple[float, float]:
    box = _box4(table.get("source_bbox")) or [0.0, 0.0, 0.0, 0.0]
    if table.get("table_role") == "summary":
        # A summary block stays directly after the table it totals.
        parent = table.get("summary_of_bbox")
        if isinstance(parent, (list, tuple)) and len(parent) == 4:
            return (float(parent[1]), float(parent[0]) + 0.001)
    return (round(box[1] / 12.0), box[0])


def _flag_cells_under_visual_findings(
    tables: list[dict[str, Any]], findings: list[dict[str, Any]],
) -> None:
    """Mark the extracted cells that a page-level visual finding points at.

    The page panel lists coloured regions (stamp, logo, annotation) that touch
    text. The same cells are flagged yellow in every published table, digital
    or scan, and the finding records where it was marked. Cell text is never
    changed. A finding whose text lies outside every table stays page-level.
    """
    for finding in findings:
        if not isinstance(finding, dict) or finding.get("category") != "visual_annotation":
            continue
        region = _box4(finding.get("region_bbox"))
        if not region:
            continue
        linked: list[dict[str, int]] = []
        for table in tables:
            rows = table.get("rows")
            boxes = table.get("cell_source_bboxes") or []
            if not isinstance(rows, list) or not rows:
                continue
            width = max([int(table.get("column_count") or 0)] + [len(row) for row in rows if isinstance(row, list)])
            flags = table.get("cell_review_flags")
            if not isinstance(flags, list) or len(flags) != len(rows):
                flags = [[False] * width for _ in rows]
            flags = [list(row) + [False] * (width - len(row)) for row in flags]
            row_flags = table.get("rows_need_review")
            if not isinstance(row_flags, list) or len(row_flags) != len(rows):
                row_flags = [False] * len(rows)
            reasons = table.get("row_review_reasons")
            if not isinstance(reasons, list) or len(reasons) != len(rows):
                reasons = [[] for _ in rows]
            hit = False
            for row_index, row in enumerate(rows):
                if not isinstance(row, list) or row_index >= len(boxes) or not isinstance(boxes[row_index], list):
                    continue
                for column_index, value in enumerate(row):
                    cell_box = _box4(boxes[row_index][column_index]) if column_index < len(boxes[row_index]) else None
                    if not cell_box or not str(value or "").strip():
                        continue
                    if _overlap_of_smaller(cell_box, region) < 0.12:
                        continue
                    flags[row_index][column_index] = True
                    row_flags[row_index] = True
                    if "visual_annotation_overlap" not in reasons[row_index]:
                        reasons[row_index].append("visual_annotation_overlap")
                    linked.append({"table_index": int(table.get("table_index") or 0), "row_index": row_index, "column_index": column_index})
                    hit = True
            if hit:
                table["cell_review_flags"] = flags
                table["rows_need_review"] = row_flags
                table["row_review_reasons"] = reasons
                table["review_required"] = True
                table["validation_status"] = "needs_review"
        finding["linked_cells"] = linked


def _info_box_as_table(box: dict[str, Any]) -> dict[str, Any]:
    rows = [list(map(str, row)) for row in box.get("rows") or []]
    width = max([int(box.get("column_count") or 0)] + [len(row) for row in rows] + [1])
    rows = [row + [""] * (width - len(row)) for row in rows]
    # Keep a header row that the source table really has (e.g. "Field |
    # Ship From"); key/value grids without one stay headerless.
    # Source box per grid cell, matched by text in reading order, so review
    # findings (e.g. a coloured stamp over an address) can mark the cell.
    available: dict[str, list[list[float]]] = {}
    for cell in box.get("cells") or []:
        cell_box = _box4(cell.get("bbox")) if isinstance(cell, dict) else None
        if cell_box:
            available.setdefault(re.sub(r"\s+", " ", str(cell.get("text") or "")).strip(), []).append(cell_box)
    cell_boxes = [
        [
            (available.get(re.sub(r"\s+", " ", value).strip()) or [None]).pop(0)
            if value.strip() else None
            for value in row
        ]
        for row in rows
    ]
    has_header = bool(box.get("has_header_row") and len(rows) > 1)
    headers: list[str] = rows.pop(0) if has_header else []
    if has_header:
        cell_boxes.pop(0)
    row_boxes = list(box.get("row_source_bboxes") or [])
    return {
        "cell_source_bboxes": cell_boxes,
        "headers": headers,
        "header_rows": [headers] if headers else [],
        "rows": rows,
        "row_count": len(rows),
        "column_count": width,
        "source_bbox": box.get("source_bbox"),
        "row_source_bboxes": row_boxes,
        "column_source_bounds": box.get("column_source_bounds"),
        "detection_strategy": box.get("detection_strategy"),
        "table_role": "document_info",
        "layout_type": "info_grid",
        "multiline_cells": any("\n" in str(value) for row in rows for value in row),
        "is_data_table": True,
        "is_source_table": True,
        "has_header_row": bool(headers),
    }


def _summary_blocks_as_tables(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []
    for table in tables:
        items = [item for item in table.get("financial_summary_items") or [] if isinstance(item, dict)]
        if len(items) < 2 or str(table.get("table_role") or "") in {"summary", "document_info"}:
            continue
        # Lines already printed inside another published table (e.g. an
        # "Indikator | Nilai" grid) are not repeated as a second table.
        other_boxes = [b for b in (_box4(t.get("source_bbox")) for t in tables if t is not table) if b]
        items = [
            item for item in items
            if not any(_overlap_of_smaller(_box4(item.get("source_bbox")) or [0, 0, 0, 0], other) > 0.5
                       for other in other_boxes)
        ]
        # Footer rows that are another table's own rows are not shown twice.
        table["financial_summary_items"] = items
        if len(items) < 2:
            continue
        boxes = [_box4(item.get("source_bbox")) for item in items]
        ordered = sorted(zip(items, boxes), key=lambda pair: (pair[1] or [0, 0])[1])
        valid = [b for b in boxes if b]
        if not valid:
            continue
        created.append({
            "headers": [],
            "header_rows": [],
            "rows": [[str(item.get("source_label") or item.get("label") or "").strip(" :"),
                      str(item.get("value") or "")] for item, _b in ordered],
            "row_count": len(ordered),
            "column_count": 2,
            "source_bbox": [min(b[0] for b in valid), min(b[1] for b in valid),
                            max(b[2] for b in valid), max(b[3] for b in valid)],
            "row_source_bboxes": [b for _item, b in ordered if b],
            "detection_strategy": "financial_summary_block",
            "table_role": "summary",
            "layout_type": "summary_table",
            "summary_of_bbox": table.get("source_bbox"),
            "is_data_table": True,
            "is_source_table": True,
            "has_header_row": False,
        })
        # The lines now live in their own table; keep the evidence, stop
        # rendering them a second time as footer rows of the item table.
        table["financial_summary_evidence"] = items
        table["financial_summary_items"] = []
        table["financial_summary_table"] = True
    return created


def _line_weight_lookup(page: Any):
    """``box -> True/False/None``: is the digital text inside ``box`` bold?

    None for OCR pages (no font information) and for boxes without text.
    """
    if getattr(page, "ocr_word_count", 0):
        return None
    try:
        blocks = page.get_text("dict").get("blocks", [])
    except Exception:
        return None
    spans = [
        span for block in blocks for line in block.get("lines", []) for span in line.get("spans", [])
        if str(span.get("text") or "").strip()
    ]
    if not spans:
        return None

    def is_bold(box: tuple[float, float, float, float]) -> bool | None:
        inside = []
        for span in spans:
            x0, y0, x1, y1 = span.get("bbox", (0, 0, 0, 0))
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if box[0] - 1 <= cx <= box[2] + 1 and box[1] - 1 <= cy <= box[3] + 1:
                inside.append(span)
        if not inside:
            return None
        return all(
            (int(span.get("flags") or 0) & 16) or "bold" in str(span.get("font") or "").lower()
            for span in inside
        )

    return is_bold


def _refresh_contexts_for_new_columns(table: dict[str, Any]) -> None:
    """Lines around the item, seen again with the better columns (v2.42).

    With two labels read as one, a wrapped line looked like it started in the
    number column and was noted as a heading. The rebuilt row holds that line,
    so the note goes, and loose text gets the column it stands in.
    """
    def plain(value: Any) -> str:
        return re.sub(r"\s+", "", str(value or "")).casefold()

    held = [plain(value) for row in table.get("rows") or [] for value in row]
    contexts = []
    for context in table.get("context_rows") or []:
        text = plain(context.get("text"))
        if context.get("type") == "possible_section_heading" and text and any(text in value for value in held):
            continue
        if context.get("column_index") is not None and _box4(context.get("source_bbox")):
            context["column_index"] = _infer_context_column_index(table, context["source_bbox"])
        contexts.append(context)
    table["context_rows"] = contexts


def _leftover_text(table: dict[str, Any]) -> tuple[str, list[float]] | None:
    """Text and box of a sheet that only holds the end of a description (v2.42)."""
    if not table.get("needs_previous_page"):
        return None
    text = next((str(value) for value in table["rows"][0] if str(value or "").strip()), "")
    box = _box4((table.get("row_source_bboxes") or [None])[0])
    return (text, box) if text and box else None


def _keep_leftover_text_whole(table: dict[str, Any], text: str, box: list[float]) -> None:
    """The labels were read better from the spans; the text stays one cell."""
    count = len(table["headers"])
    column = next((index for index, value in enumerate(table["rows"][0]) if str(value or "").strip()), 0)
    table["rows"] = [[text if index == column else "" for index in range(count)]]
    table["row_count"] = 1
    table["row_source_bboxes"] = [list(box)]
    table["cell_source_bboxes"] = [[list(box) if index == column else None for index in range(count)]]


def _mark_bold_lines_as_headings(tables: list[dict[str, Any]], is_bold: Any) -> None:
    """A bold line above the first item of a list in regular type is a heading (v2.42).

    Without this it could be taken for the last line of the description that
    was carried over from the previous page.
    """
    if is_bold is None:
        return
    for table in tables:
        boxes = table.get("cell_source_bboxes") or []
        for context in table.get("context_rows") or []:
            if not isinstance(context, dict) or not (
                context.get("type") == "text_above_first_item" or context.get("above_first_item")
            ):
                continue
            column = context.get("column_index")
            box = _box4(context.get("source_bbox"))
            if not box or not isinstance(column, int) or is_bold(tuple(box)) is not True:
                continue
            cells = [_box4(row[column]) for row in boxes[:6] if column < len(row)]
            if any(cell and is_bold(tuple(cell)) is False for cell in cells):
                context["stands_apart"] = True


def _first_row_is_bold_header(page: Any, box: dict[str, Any]) -> bool:
    """True when only the first row of a ruled grid is set in bold type.

    That is how a header row looks on a digital page ("Field | Ship From").
    Key/value grids whose labels are bold on every row are not affected, and
    OCR pages (no font information) never promote a header this way.
    """
    row_boxes = [_box4(item) for item in box.get("row_source_bboxes") or []]
    row_boxes = [item for item in row_boxes if item]
    if len(row_boxes) < 2:
        return False
    if getattr(page, "ocr_word_count", 0):
        # A scan has no font flags. Measured stroke width on 150-200 DPI scans
        # separates bold and regular rows by only ~9% amid scan noise, too
        # weak to promote a header without risking data rows (v2.15 audit).
        return False
    try:
        blocks = page.get_text("dict").get("blocks", [])
    except Exception:
        return False
    spans = [
        span for block in blocks for line in block.get("lines", []) for span in line.get("spans", [])
        if str(span.get("text") or "").strip()
    ]

    def row_is_bold(row_box: list[float]) -> bool | None:
        inside = []
        for span in spans:
            x0, y0, x1, y1 = span.get("bbox", (0, 0, 0, 0))
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            if row_box[0] <= cx <= row_box[2] and row_box[1] <= cy <= row_box[3]:
                inside.append(span)
        if not inside:
            return None
        return all(
            (int(span.get("flags") or 0) & 16) or "bold" in str(span.get("font") or "").lower()
            for span in inside
        )

    first = row_is_bold(row_boxes[0])
    rest = [row_is_bold(item) for item in row_boxes[1:]]
    rest = [value for value in rest if value is not None]
    return bool(first) and bool(rest) and sum(rest) / len(rest) <= 0.34


def _row_band_background(page: Any, row_boxes: list[list[float]]) -> list[float] | None:
    """Median grey level (0 black .. 255 white) of each row band.

    The median ignores the minority of dark text pixels, so it measures the
    cell background: a shaded or coloured header bar is clearly darker than
    white body rows. Works on scans (OCR raster) and digital pages alike.
    """
    try:
        import numpy as np
        rect = page.rect
        getter = getattr(page, "get_table_image_bytes", None)
        # Use the proxy getter: on an OCR cache hit the raster is rendered
        # lazily and the private attribute is still empty.
        image_bytes = getter() if callable(getter) else getattr(page, "_table_image_bytes", None)
        if image_bytes:
            import cv2
            gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if gray is None:
                return None
            sx = gray.shape[1] / max(1.0, float(rect.width))
            sy = gray.shape[0] / max(1.0, float(rect.height))
            ox, oy = float(rect.x0), float(rect.y0)
        else:
            import pymupdf
            union = pymupdf.Rect(
                min(b[0] for b in row_boxes), min(b[1] for b in row_boxes),
                max(b[2] for b in row_boxes), max(b[3] for b in row_boxes),
            )
            pix = page.get_pixmap(clip=union, dpi=72, colorspace=pymupdf.csGRAY)
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            sx = sy = 1.0
            ox, oy = float(union.x0), float(union.y0)
        levels: list[float] = []
        for box in row_boxes:
            x0 = int((box[0] - ox) * sx) + 2
            x1 = int((box[2] - ox) * sx) - 2
            y0 = int((box[1] - oy) * sy) + 2
            y1 = int((box[3] - oy) * sy) - 2
            band = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
            if band.size < 20:
                return None
            levels.append(float(np.median(band)))
        return levels
    except Exception:
        return None


def _first_row_header_cue(page: Any, table: dict[str, Any]) -> bool:
    """True when the first row of a grid looks like a header bar.

    Either only the first row is shaded (scan or digital), or only the first
    row is set in bold (digital). Zebra-striped bodies and key/value grids
    with bold labels on every row do not qualify.
    """
    row_boxes = [b for b in (_box4(item) for item in table.get("row_source_bboxes") or []) if b]
    if len(row_boxes) < 2:
        return False
    levels = _row_band_background(page, row_boxes)
    if levels and len(levels) >= 2 and levels[0] <= min(levels[1:]) - 12.0:
        return True
    return _first_row_is_bold_header(page, {"row_source_bboxes": row_boxes})


_ROW_ALIGNED_KEYS = (
    "row_source_bboxes", "cell_source_bboxes", "rows_need_review", "row_review_reasons",
    "cell_review_flags", "row_continuations", "cell_word_evidence", "row_types",
)


def _promote_visual_header_row(page: Any, table: dict[str, Any]) -> None:
    """Use the first row as header when the source draws it as a header bar."""
    rows = table.get("rows") or []
    if any(str(h or "").strip() for h in table.get("headers") or []) or len(rows) < 2:
        return
    if str(table.get("table_role") or "") in {"summary", "document_info"}:
        return
    first = [str(value or "") for value in rows[0]]
    if sum(bool(value.strip()) for value in first) < 2 or any("\n" in value for value in first):
        return
    if not _first_row_header_cue(page, table):
        return
    count = len(rows)
    header_box = _box4((table.get("row_source_bboxes") or [None])[0])
    header_cell_boxes = (table.get("cell_source_bboxes") or [[]])[0] or []
    for key in _ROW_ALIGNED_KEYS:
        value = table.get(key)
        if isinstance(value, list) and len(value) == count:
            table[key] = value[1:]
    table["header_source_bbox"] = header_box
    table["header_source_bboxes"] = [header_box] if header_box else []
    table["headers"] = first
    table["header_rows"] = [first]
    table["rows"] = rows[1:]
    table["row_count"] = len(rows) - 1
    table["header_detected"] = True
    table["header_source"] = "visual_first_row_bar"
    table["header_cells"] = [
        {"row": 0, "column": index, "text": text, "rowspan": 1, "colspan": 1,
         "source_bbox": header_cell_boxes[index] if index < len(header_cell_boxes) else None}
        for index, text in enumerate(first)
    ]


_STRUCTURAL_CONTEXT_TYPES = frozenset({
    "post_table_context", "unclassified_context", "repeated_header",
    "possible_section_heading", "stacked_totals_context",
    "text_above_first_item", "table_footer_text",
})


_ITEM_HEADER_RE = re.compile(
    r"\b(?:no|nr|line|item|qty|q'?ty|quantity|description|desc|unit|uom|price|amount|total|"
    r"kode|code|part|barang|jumlah|harga|satuan|keterangan)\b",
    re.IGNORECASE,
)


def _grids_under_bare_headers(
    visual_lines: list[dict[str, Any]], tables: list[dict[str, Any]], page_width: float,
) -> list[dict[str, Any]]:
    """The area below a repeated item header that has no item lines (v2.42).

    The same last sheet of a long invoice without printed column lines: five
    or more labels side by side, then only lines with one to three phrases.
    """
    taken = [box for box in (_box4(table.get("source_bbox")) for table in tables) if box]
    found: list[dict[str, Any]] = []
    for index, line in enumerate(visual_lines):
        runs = sorted(
            (run for run in line.get("runs") or [] if str(run.get("text") or "").strip()), key=lambda run: float(run["x0"]),
        )
        labels = [str(run["text"]).strip() for run in runs]
        if len(labels) < 5 or any(
            re.search(r"\d", label) or len(label.split()) > 4 or not re.search(r"[A-Za-zÀ-ž]{2,}", label) for label in labels
        ):
            continue
        left, right = float(runs[0]["x0"]), float(runs[-1]["x1"])
        top = min(float(run["y0"]) for run in runs)
        if right - left < page_width * 0.5 or any(box[1] - 2 <= float(line["y"]) <= box[3] + 2 for box in taken):
            continue
        bottom, last_y = max(float(run["y1"]) for run in runs), float(line["y"])
        for below in visual_lines[index + 1:]:
            own = [run for run in below.get("runs") or [] if str(run.get("text") or "").strip()]
            y = float(below.get("y", 0.0))
            if len(own) > 3 or y - last_y > 90.0:
                break
            if own:
                bottom, last_y = max(bottom, *(float(run["y1"]) for run in own)), y
        margin = (right - left) * 0.12
        found.append({"bbox": [left - margin, top, right + margin, bottom], "rows": [labels]})
    return found


def _totals_of_empty_item_grids(
    grids: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
    visual_lines: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Totals printed in an item grid that has no items on this page (v2.42).

    The last sheet of a long invoice often repeats the ruled header and then
    prints only the totals below it. Totals are normally attached to the item
    table above them; without item rows there is no such table, and the grand
    total used to disappear without a word. The lines are published as the
    usual totals table instead. A total printed anywhere else on a page still
    never creates a table.
    """
    created: list[dict[str, Any]] = []
    loose = [
        item for item in evidence_items
        if item.get("eligible_for_financial_summary") and not item.get("association_status")
    ]
    if not loose:
        return created
    table_boxes = [box for box in (_box4(table.get("source_bbox")) for table in tables) if box]
    for grid in grids:
        box = _box4(grid.get("bbox"))
        rows = grid.get("rows") or []
        labels = [str(value or "").strip() for value in rows[0]] if rows else []
        if box is None or sum(bool(re.search(r"[A-Za-zÀ-ž]", label)) for label in labels) < 3:
            continue
        filled = [row for row in rows[1:] if any(str(value or "").strip() for value in row)]
        if len(filled) > 2:
            continue  # a ruled box with rows of its own, not an empty item grid
        if any(re.search(r"\d", label) for label in labels) or any(_overlap_of_smaller(box, other) > 0.3 for other in table_boxes):
            continue
        inside = []
        for item in loose:
            own = _box4(item.get("source_bbox"))
            if own and box[0] - 2 <= (own[0] + own[2]) / 2 <= box[2] + 2 and box[1] <= (own[1] + own[3]) / 2 <= box[3]:
                inside.append((item, own))
        if not inside:
            continue
        # A row with texts of its own is a row of a form or a list, whatever
        # word the row below it starts with ("Total Engine Overtime").
        total_labels = [str(item.get("source_label") or item.get("label") or "").strip(" :").casefold() for item, _own in inside]
        if any(
            sum(bool(str(value or "").strip()) for value in row) >= 2
            and not any(label and label in str(value or "").casefold() for value in row for label in total_labels)
            for row in filled
        ):
            continue
        inside.sort(key=lambda pair: pair[1][1])
        rows_out = [
            (own, [str(item.get("source_label") or item.get("label") or "").strip(" :"), str(item.get("value") or "")])
            for item, own in inside
        ]
        # A line of the same block whose amount is left empty ("ADD 0.0% VAT")
        # is printed there too; keep it with an empty value.
        top, bottom = inside[0][1][1], inside[-1][1][3]
        left = min(own[0] for _item, own in inside)
        middle = min((own[0] + own[2]) / 2 for _item, own in inside)
        for line in visual_lines:
            if not top < float(line.get("y", 0.0)) < bottom:
                continue
            runs = [
                run for run in line.get("runs") or []
                if str(run.get("text") or "").strip() and box[0] - 2 <= float(run["x0"]) and float(run["x1"]) <= box[2] + 2
            ]
            if not runs or abs(float(runs[0]["x0"]) - left) > 4.0 or float(runs[-1]["x0"]) > middle:
                continue
            text = " ".join(str(run["text"]).strip() for run in runs).strip(" :")
            if not re.search(r"[A-Za-zÀ-ž]{2,}", text):
                continue
            own = [
                min(float(run["x0"]) for run in runs), min(float(run["y0"]) for run in runs),
                max(float(run["x1"]) for run in runs), max(float(run["y1"]) for run in runs),
            ]
            if any(min(own[3], other[3]) - max(own[1], other[1]) > 0.5 * (own[3] - own[1]) for other, _row in rows_out):
                continue
            rows_out.append((own, [text, ""]))
        rows_out.sort(key=lambda pair: pair[0][1])
        for item, _own in inside:
            item["association_status"] = "published_as_totals_table"
            loose.remove(item)
        boxes = [own for own, _row in rows_out]
        created.append({
            "headers": [],
            "header_rows": [],
            "rows": [row for _own, row in rows_out],
            "row_count": len(rows_out),
            "column_count": 2,
            "source_bbox": [
                round(min(own[0] for own in boxes), 2), round(min(own[1] for own in boxes), 2),
                round(max(own[2] for own in boxes), 2), round(max(own[3] for own in boxes), 2),
            ],
            "row_source_bboxes": [[round(value, 2) for value in own] for own in boxes],
            "detection_strategy": "financial_summary_block",
            "table_role": "summary",
            "layout_type": "summary_table",
            "summary_of_bbox": [round(value, 2) for value in box],
            "is_data_table": True,
            "is_source_table": True,
            "has_header_row": False,
        })
    return created


def _looks_like_item_table(table: dict[str, Any]) -> bool:
    headers = " ".join(str(h or "") for h in table.get("headers") or [])
    if len(_ITEM_HEADER_RE.findall(headers)) >= 2:
        return True
    rows = [row for row in table.get("rows") or [] if isinstance(row, list) and row]
    if len(rows) >= 2:
        first = [str(row[0] or "").strip() for row in rows]
        numbered = sum(bool(re.fullmatch(r"\d{1,4}(?:[.,]\d{1,2})?\.?", value)) for value in first)
        if numbered / len(rows) >= 0.6:
            return True
    return False


def _flatten_cell_text(value: Any) -> str:
    from .text_utils import _clean_cell as clean

    return clean(value)


def _compact_header_layout(table: dict[str, Any]) -> None:
    """Lay a multi-row header out the way it is printed, without gaps.

    A scanned header can come out of the grid as three physical bands: group
    labels, a thin band holding the vertically centred labels, and the
    sub-labels. Empty slots in such bands are not cells in the source, but a
    browser or Excel would place the following labels into them and shift
    the header sideways. Each column's labels are stacked top-down instead;
    group cells keep their column span, and the last label of a column
    stretches down to the bottom header row. Flattened ``headers`` and every
    label text are unchanged. The layout is left alone when a group cell
    would not sit on one level across its columns.
    """
    cells = table.get("header_cells")
    headers = table.get("headers") or []
    count = len(headers)
    if not isinstance(cells, list) or not cells or count == 0:
        return
    try:
        physical_rows = max(int(cell.get("row", 0)) + int(cell.get("rowspan", 1) or 1) for cell in cells)
    except (TypeError, ValueError, AttributeError):
        return
    if physical_rows < 2:
        return
    ordered = sorted(
        (cell for cell in cells if isinstance(cell, dict) and str(cell.get("text") or "").strip()),
        key=lambda cell: (int(cell.get("row", 0)), int(cell.get("column", 0))),
    )
    stacks: list[list[dict[str, Any]]] = [[] for _ in range(count)]
    for cell in ordered:
        start = int(cell.get("column", 0))
        for column in range(start, min(count, start + max(1, int(cell.get("colspan", 1) or 1)))):
            if cell not in stacks[column]:
                stacks[column].append(cell)
    levels = max((len(stack) for stack in stacks), default=0)
    if levels == 0:
        return
    placement: dict[int, tuple[int, int]] = {}
    for stack in stacks:
        for position, cell in enumerate(stack):
            rowspan = levels - position if position == len(stack) - 1 else 1
            if placement.setdefault(id(cell), (position, rowspan)) != (position, rowspan):
                return  # a group cell would straddle levels: keep the source layout
    compacted: list[dict[str, Any]] = []
    rows = [["" for _ in range(count)] for _ in range(levels)]
    for column, stack in enumerate(stacks):
        if not stack:
            compacted.append({"row": 0, "column": column, "text": "", "rowspan": levels, "colspan": 1, "source_bbox": None})
            continue
        for cell in stack:
            if int(cell.get("column", 0)) != column:
                continue  # a group cell is emitted once, from its first column
            row, rowspan = placement[id(cell)]
            compacted.append(cell)
            cell_start = max(0, int(cell.get("column", 0)))
            for spanned in range(cell_start, min(count, cell_start + max(1, int(cell.get("colspan", 1) or 1)))):
                rows[row][spanned] = str(cell.get("text") or "")
    if levels == physical_rows and all(
        (int(cell.get("row", 0)), int(cell.get("rowspan", 1) or 1)) == placement.get(id(cell), (-1, -1))
        for cell in compacted if id(cell) in placement
    ) and len(compacted) == len(cells):
        return  # already compact (digital headers normally are)
    for cell in compacted:
        if id(cell) in placement:
            row, rowspan = placement[id(cell)]
            cell["row"], cell["rowspan"] = row, rowspan
    table["header_cells"] = sorted(compacted, key=lambda cell: (cell["row"], cell["column"]))
    table["header_rows"] = rows


def _apply_source_line_breaks(table: dict[str, Any]) -> None:
    """Restore printed line breaks for box/grid tables of free text.

    Only for tables that are not item tables and were not merged from
    fragments: an address or "Issue date / Valid until" box reads like the
    source with its lines kept, while item descriptions stay one line, as
    copy/Excel consumers of item tables expect.
    """
    mapping = table.pop("source_multiline_cells", None) or {}
    table.setdefault("multiline_cells", False)
    if not mapping or table.get("merged_fragment_count") or _looks_like_item_table(table):
        return
    if str(table.get("table_role") or "") == "summary":
        return
    changed = False
    for row in table.get("rows") or []:
        if not isinstance(row, list):
            continue
        for index, value in enumerate(row):
            restored = mapping.get(_flatten_cell_text(value)) if isinstance(value, str) else None
            if restored and restored != value:
                row[index] = restored
                changed = True
    table["multiline_cells"] = changed


_NUMERIC_CELL = re.compile(r"^[-+(]?\s*(?:rp\.?|idr|usd|\$)?\s*[\d][\d.,\s]*%?\)?$", re.IGNORECASE)


def _derived_cell_box(table: dict[str, Any], row_index: int, column: int, width: int) -> list[float] | None:
    """Cell box from the row band and the column's word extent (borderless tables)."""
    row_boxes = table.get("row_source_bboxes") or []
    row_box = _box4(row_boxes[row_index]) if row_index < len(row_boxes) else None
    table_box = _box4(table.get("source_bbox"))
    if not row_box or not table_box:
        return None
    bounds = table.get("column_source_bounds") or []
    if isinstance(bounds, list) and len(bounds) == width and column < len(bounds):
        item = bounds[column]
        try:
            left, right = float(item[0]), float(item[-1])
        except (TypeError, ValueError, IndexError):
            left = right = 0.0
        if right - left >= 4.0:
            return [left, row_box[1], right, row_box[3]]
    spans: list[list[float]] = [[] for _ in range(width)]
    for evidence_row in table.get("cell_word_evidence") or []:
        for index, cell in enumerate(evidence_row if isinstance(evidence_row, list) else []):
            if index >= width or not isinstance(cell, dict):
                continue
            for word in cell.get("words") or []:
                box = _box4(word.get("source_bbox")) if isinstance(word, dict) else None
                if box:
                    spans[index].extend((box[0], box[2]))
    for index, cell in enumerate(table.get("header_cells") or []):
        box = _box4(cell.get("source_bbox")) if isinstance(cell, dict) else None
        position = int(cell.get("column", index)) if isinstance(cell, dict) else index
        if box and 0 <= position < width and int(cell.get("colspan") or 1) == 1:
            spans[position].extend((box[0], box[2]))
    if not spans[column]:
        return None
    left_neighbour = max((max(spans[i]) for i in range(column) if spans[i]), default=table_box[0])
    right_neighbour = min((min(spans[i]) for i in range(column + 1, width) if spans[i]), default=table_box[2])
    left = (left_neighbour + min(spans[column])) / 2.0 if column else table_box[0]
    right = (max(spans[column]) + right_neighbour) / 2.0 if column < width - 1 else table_box[2]
    if right - left < 4.0:
        return None
    return [left, row_box[1], right, row_box[3]]


def _read_cell_text(page: Any, box: list[float], column: int) -> str:
    """v2.29: read the text lines inside one ruled cell from the page image.

    The cell is cut just inside its rules, split into text lines by its ink
    rows, and each line is read with stamp color removed. Only confident
    readings are kept; an empty string means nothing could be read.
    """
    try:
        import cv2
        import numpy as np
        from backend.engine.ocr_adapter import recognize_ocr_text_line_crop, render_source_crop
    except Exception:
        return ""
    cell = _box4(box)
    if not cell or cell[2] - cell[0] < 6.0 or cell[3] - cell[1] < 6.0:
        return ""
    inner = [cell[0] + 2.0, cell[1] + 1.5, cell[2] - 2.0, cell[3] - 1.5]
    scale = 150.0 / 72.0
    image = render_source_crop(page, inner, scale)
    if image is None or image.size == 0:
        return ""
    hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray[(hsv[..., 2] >= 95) & (hsv[..., 1] >= 30)] = 255
    ink = (gray < 140).astype(np.uint8)
    # Rule remnants at the crop edges are long horizontal runs; drop them.
    long_rows = ink.sum(axis=1) > 0.85 * ink.shape[1]
    ink[long_rows] = 0
    profile = ink.sum(axis=1) > max(1, int(0.004 * ink.shape[1]))
    bands: list[list[int]] = []
    for y, has_ink in enumerate(profile):
        if has_ink and bands and y - bands[-1][1] <= 2:
            bands[-1][1] = y
        elif has_ink:
            bands.append([y, y])
    texts: list[str] = []
    for top, bottom in bands:
        if (bottom - top + 1) / scale < 4.0:
            continue
        y0 = inner[1] + max(0, top - 3) / scale
        y1 = inner[1] + min(ink.shape[0], bottom + 4) / scale
        columns_with_ink = np.where(ink[top:bottom + 1].any(axis=0))[0]
        if columns_with_ink.size == 0:
            continue
        x0 = inner[0] + max(0, int(columns_with_ink[0]) - 4) / scale
        x1 = inner[0] + min(ink.shape[1], int(columns_with_ink[-1]) + 5) / scale
        if x1 - x0 < 20.0:
            middle = (x0 + x1) / 2.0
            x0, x1 = middle - 10.0, middle + 10.0
        reading = recognize_ocr_text_line_crop(page, [x0, y0, x1, y1], remove_colored_ink=True)
        text = str((reading or {}).get("text") or "").strip()
        confidence = float((reading or {}).get("confidence") or 0.0)
        alphanumeric = len(re.findall(r"[A-Za-z0-9]", text))
        if confidence >= 0.75 and (alphanumeric >= 2 or (alphanumeric == 1 and confidence >= 0.9)):
            texts.append(text)
    return " ".join(texts).strip()


def _recover_empty_cells_by_crop(page: Any, table: dict[str, Any]) -> None:
    """Re-read empty scan cells in columns that are otherwise filled.

    Full-page OCR sometimes misses one line or one short value (a lone "8").
    When a column is filled in at least 75% of the rows, an empty cell there is
    most likely a missed read, not an empty source cell. The cell is cropped
    from the page at high resolution and read again; borderless tables get the
    cell box from the row band and the column's words. A recovered value is
    always flagged for review with its reason; it is never presented as
    certain, and nothing is filled when the crop reads nothing confident.
    A single character is accepted only as a digit in a numeric column.
    An empty cell that stays empty in a numeric column is flagged for review,
    so a missed number is never silent.
    """
    if not getattr(page, "ocr_word_count", 0) or str(table.get("table_role") or "") != "line_items":
        return
    rows = table.get("rows") or []
    cell_boxes = table.get("cell_source_bboxes") or []
    if len(rows) < 2:
        return
    width = max(len(row) for row in rows)
    try:
        from backend.engine.ocr_adapter import recognize_ocr_text_line_crop
    except Exception:
        return
    recovered: list[dict[str, Any]] = []
    still_empty: list[tuple[int, int]] = []
    verified_blank: list[tuple[int, int]] = []
    stamp_boxes = _stamp_boxes_for_crops(page)
    for column in range(width):
        values = [str(row[column] if column < len(row) else "").strip() for row in rows]
        filled = [bool(value) for value in values]
        if all(filled) or not any(filled):
            continue
        # v2.25: a stamp already misread into one or two cells ("SEA LARK
        # CASE") must not stop the column from counting as numbers.
        present = [value for value in values if value]
        numeric = sum(1 for value in present if _NUMERIC_CELL.match(value)) >= 0.85 * len(present)
        # v2.31: a lone "0" or "2" is the value OCR misses most on a dark or
        # noisy copy; when it is missed in most rows the column no longer
        # looks filled. In a number column that still holds two values, an
        # empty cell with printed glyphs in it is read again (and marked).
        sparse = sum(filled) / len(rows) < 0.75
        if sparse and not (numeric and len(present) >= 2 and len(rows) >= 3):
            continue
        sequence = _is_row_number_sequence(present)
        faint = _faint_ink_level(page, table, column) if numeric else None
        for row_index, is_filled in enumerate(filled):
            if is_filled:
                continue
            boxes = cell_boxes[row_index] if row_index < len(cell_boxes) else None
            box = _box4(boxes[column]) if isinstance(boxes, list) and column < len(boxes) else None
            if not box:
                box = _derived_cell_box(table, row_index, column, width)
            text, confidence = "", 0.0
            if box:
                crop = _trim_dark_bands(page, [box[0] + 1.0, box[1] + 1.0, box[2] - 1.0, box[3] - 1.0])
                if crop is not None:
                    if crop[3] - crop[1] > 36.0:
                        # A tall cell: read its first text line band only.
                        crop[3] = crop[1] + 18.0
                    ink = _ink_extent(page, crop, faint)
                    if faint is not None and ink is not False and not _has_glyph_ink(page, crop, faint):
                        ink = False  # paper texture on a pale copy, no character
                    if ink is False:
                        if numeric and not sparse and _cell_is_blank_paper(page, crop):
                            verified_blank.append((row_index, column))
                        continue  # blank paper: the source cell is empty
                    if sparse and not _has_glyph_ink(page, crop, faint):
                        continue  # specks or a rule, no printed character
                    if isinstance(ink, list):
                        crop = ink  # a lone "8" reads far better without the empty margin
                    if crop[2] - crop[0] < 20.0:
                        # The line reader needs some width: widen around the
                        # centre (still inside the neighbouring gaps).
                        middle = (crop[0] + crop[2]) / 2.0
                        crop[0], crop[2] = middle - 10.0, middle + 10.0
                    if _crop_under_stamp(page, crop, stamp_boxes):
                        # v2.25: under a colored stamp the plain reader reads
                        # the stamp ("RECEIVED", the vessel name), not the
                        # cell. A number is read with the stamp color removed;
                        # text under a stamp is left for the reviewer.
                        reading = _read_number_under_stamp(page, crop) if numeric else None
                        if reading is None:
                            still_empty.append((row_index, column))
                            continue
                    else:
                        reading = recognize_ocr_text_line_crop(page, crop)
                    text = str((reading or {}).get("text") or "").strip()
                    confidence = float((reading or {}).get("confidence") or 0.0)
            alphanumeric = len(re.findall(r"[A-Za-z0-9]", text))
            accepted = confidence >= 0.75 and (
                alphanumeric >= 2
                or (numeric and re.fullmatch(r"\d", text) is not None and confidence >= 0.9)
            )
            if numeric and accepted and not _NUMERIC_CELL.match(text):
                accepted = False  # a numeric column only takes a number
            if accepted and sequence:
                # v2.31: a row number read from a crop must fit between its
                # neighbours. "231" for row 2 is the 2 plus the first digits of
                # the code printed next to it ("31000000027"): the crop took in
                # the next column. Only that exact case is trimmed.
                previous, following = _sequence_neighbours(values, row_index)
                if (
                    previous is not None and following is not None
                    and following - previous == 2
                    and column + 1 < len(rows[row_index])
                ):
                    expected = str(previous + 1)
                    neighbour = re.sub(r"\s+", "", str(rows[row_index][column + 1] or ""))
                    rest = text[len(expected):]
                    if text.startswith(expected) and rest and neighbour.startswith(rest):
                        text = expected
                number = int(text) if re.fullmatch(r"\d{1,4}", text) else None
                accepted = (
                    number is not None
                    and (previous is None or number > previous)
                    and (following is None or number < following)
                    and not (previous is not None and following is not None
                             and following - previous == 2 and number != previous + 1)
                )
            if not accepted:
                if numeric and (row_index, column) not in still_empty:
                    still_empty.append((row_index, column))
                continue
            rows[row_index][column] = text
            recovered.append({"row": row_index, "column": column, "confidence": round(confidence, 3)})
    if verified_blank:
        _clear_blank_numeric_cell_flags(table, verified_blank)
    if not recovered and not still_empty:
        return
    flags = table.get("cell_review_flags") or []
    flags = [list(row) + [False] * (width - len(row)) for row in flags] + [
        [False] * width for _ in range(len(rows) - len(flags))
    ]
    row_flags = list(table.get("rows_need_review") or []) + [False] * len(rows)
    for row_index, column in [(item["row"], item["column"]) for item in recovered] + still_empty:
        flags[row_index][column] = True
        row_flags[row_index] = True
    table["cell_review_flags"] = flags
    table["rows_need_review"] = row_flags[:len(rows)]
    if recovered:
        table["crop_recovered_cells"] = recovered
        # The cell holds a value now; the older "this cell is empty" hint
        # would contradict what the reviewer sees.
        refilled = {(item["row"], item["column"]) for item in recovered}
        table["review_issues"] = [
            issue for issue in table.get("review_issues") or []
            if not (
                isinstance(issue, dict) and issue.get("code") == "possible_missing_numeric_cell"
                and (issue.get("row_index"), issue.get("column_index")) in refilled
            )
        ]
        table.setdefault("review_issues", []).append({
            "code": "cell_recovered_by_crop_ocr",
            "message": (
                f"{len(recovered)} sel kosong dibaca ulang dari potongan gambar resolusi tinggi. "
                "Cocokkan dengan dokumen sumber."
            ),
            "cells": [[item["row"], item["column"]] for item in recovered],
        })
    if still_empty:
        table.setdefault("review_issues", []).append({
            "code": "empty_cell_in_numeric_column",
            "message": (
                f"{len(still_empty)} sel kosong di kolom angka yang baris lainnya terisi. "
                "Kemungkinan angka tidak terbaca OCR; periksa dokumen sumber."
            ),
            "cells": [[row_index, column] for row_index, column in still_empty],
        })
    table["review_required"] = True


def _page_shear_offset(page: Any, x: float) -> float:
    """Offset from the levelled OCR frame to the page image (0 when level)."""
    try:
        return float(getattr(page, "_shear_k", 0.0) or 0.0) * float(x)
    except (TypeError, ValueError):
        return 0.0


def _stamp_boxes_for_crops(page: Any) -> list[list[float]]:
    try:
        boxes = get_page_stamp_regions(page) or []
    except Exception:
        return []
    return [
        [float(value) for value in box] for box in boxes
        if isinstance(box, (list, tuple)) and len(box) == 4
        and float(box[2]) > float(box[0]) and float(box[3]) > float(box[1])
    ]


def _crop_under_stamp(page: Any, crop: list[float], stamp_boxes: list[list[float]]) -> bool:
    """True when a colored stamp covers a real part of the cell crop."""
    if not stamp_boxes:
        return False
    # Stamp regions are found on the page image; the crop is in the levelled
    # OCR frame (see _page_shear_offset).
    shift = _page_shear_offset(page, (float(crop[0]) + float(crop[2])) / 2.0)
    x0, y0, x1, y1 = float(crop[0]), float(crop[1]) + shift, float(crop[2]), float(crop[3]) + shift
    area = max(1.0, (x1 - x0) * (y1 - y0))
    for box in stamp_boxes:
        overlap_w = max(0.0, min(x1, box[2]) - max(x0, box[0]))
        overlap_h = max(0.0, min(y1, box[3]) - max(y0, box[1]))
        if overlap_w * overlap_h >= 0.15 * area:
            return True
    return False


def _read_number_under_stamp(page: Any, crop: list[float]) -> dict[str, Any] | None:
    """Read a number with the stamp's color removed; None unless it is a number."""
    try:
        from backend.engine.ocr_adapter import recognize_stamp_occluded_numeric_crop

        reading = recognize_stamp_occluded_numeric_crop(page, crop)
    except Exception:
        return None
    if not isinstance(reading, dict):
        return None
    text = str(reading.get("text") or "").strip()
    try:
        confidence = float(reading.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return None
    # Ink left over from a stamp reads as stray digits at middling
    # confidence; only a clear reading of a whole number is taken.
    if not _NUMERIC_CELL.match(text) or confidence < 0.92 or re.fullmatch(r"0+", text):
        return None
    return reading


def _refine(table: dict[str, Any], name: str, step: Any, *args: Any, **kwargs: Any) -> Any:
    """Run one refinement step; on a fault keep the table and note the step."""
    try:
        return step(*args, **kwargs)
    except Exception:  # pragma: no cover - exercised by the fault test
        logger.exception("Langkah tabel %s gagal; langkah ini dilewati.", name)
        table.setdefault("skipped_refinements", []).append(name)
        return None


def _is_row_number_sequence(present: list[str]) -> bool:
    """Values are small whole numbers that only increase (item numbers)."""
    if len(present) < 2 or not all(re.fullmatch(r"\d{1,4}", value) for value in present):
        return False
    numbers = [int(value) for value in present]
    return all(right > left for left, right in zip(numbers, numbers[1:]))


def _sequence_neighbours(values: list[str], index: int) -> tuple[int | None, int | None]:
    previous = next(
        (int(values[k]) for k in range(index - 1, -1, -1) if re.fullmatch(r"\d{1,4}", values[k] or "")), None
    )
    following = next(
        (int(values[k]) for k in range(index + 1, len(values)) if re.fullmatch(r"\d{1,4}", values[k] or "")), None
    )
    return previous, following


def _faint_ink_level(page: Any, table: dict[str, Any], column: int) -> tuple[int, int] | None:
    """(print level, paper level) in gray values, when the print itself is pale.

    v2.42: a dot-matrix or carbon copy scans as mid-gray characters. The fixed
    level for black print then calls a clearly readable "9" blank paper, and
    the missed number is neither re-read nor flagged. The words that were read
    in the same column (or table) show how dark this print is. None on a page
    with normal black print, where the fixed level stays in charge.
    """
    try:
        import cv2
        import numpy as np

        getter = getattr(page, "get_table_image_bytes", None)
        image_bytes = getter() if callable(getter) else None
        if not image_bytes:
            return None
        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return None
        sx = gray.shape[1] / max(1.0, float(page.rect.width))
        sy = gray.shape[0] / max(1.0, float(page.rect.height))

        def boxes(columns: set[int] | None) -> list[list[float]]:
            found = []
            for row in table.get("cell_word_evidence") or []:
                for index, cell in enumerate(row if isinstance(row, list) else []):
                    if columns is not None and index not in columns:
                        continue
                    for word in (cell.get("words") or []) if isinstance(cell, dict) else []:
                        box = _box4(word.get("source_bbox")) if isinstance(word, dict) else None
                        if box and box[2] - box[0] >= 3.0 and box[3] - box[1] >= 4.0:
                            found.append(box)
            return found

        samples = boxes({column})
        if len(samples) < 3:
            samples = boxes(None)
        darkest: list[float] = []
        paper: list[float] = []
        for box in samples[:40]:
            shift = _page_shear_offset(page, (box[0] + box[2]) / 2.0)
            band = gray[
                max(0, int((box[1] + shift) * sy)):max(0, int((box[3] + shift) * sy)),
                max(0, int(box[0] * sx)):max(0, int(box[2] * sx)),
            ]
            if band.size < 40:
                continue
            darkest.append(float(np.percentile(band, 8)))
            paper.append(float(np.percentile(band, 80)))
        if len(darkest) < 3:
            return None
        ink = float(np.median(darkest))
        background = float(np.median(paper))
        if ink < 105 or background - ink < 30:
            return None
        return int(min(background - 14, (ink + background) / 2.0)), int(background)
    except Exception:
        return None


def _ink_level_here(faint: tuple[int, int] | None, band: Any, fixed: int) -> int:
    """Print level for one crop; a shaded cell is darker paper, not print."""
    if faint is None:
        return fixed
    import numpy as np

    level, paper = faint
    here = float(np.percentile(band, 75))
    return max(fixed, int(level - max(0.0, paper - here)))


def _has_glyph_ink(page: Any, crop: list[float], faint: tuple[int, int] | None = None) -> bool:
    """True when the crop holds at least one character-sized mark.

    Scanner specks and dust are too small to count; a rule running through
    the whole crop height is not a character either.
    """
    try:
        import cv2
        import numpy as np

        getter = getattr(page, "get_table_image_bytes", None)
        image_bytes = getter() if callable(getter) else None
        if not image_bytes:
            return False
        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return False
        sx = gray.shape[1] / max(1.0, float(page.rect.width))
        sy = gray.shape[0] / max(1.0, float(page.rect.height))
        shift = _page_shear_offset(page, (float(crop[0]) + float(crop[2])) / 2.0)
        x0, x1 = int(crop[0] * sx), int(crop[2] * sx)
        y0, y1 = int((crop[1] + shift) * sy), int((crop[3] + shift) * sy)
        band = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if band.size == 0:
            return False
        # A thin stroke on a low-resolution or faint scan breaks into pieces;
        # joining pixels one step apart keeps the character whole.
        ink = cv2.dilate((band < _ink_level_here(faint, band, 150)).astype(np.uint8), np.ones((2, 2), np.uint8))
        count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(ink, connectivity=8)
        height = band.shape[0]
        for index in range(1, count):
            _x, top, w, h, _area = stats[index]
            if h < 3.0 * sy or h > 14.0 * sy or w < 0.6 * sx:
                continue
            if top <= 0 and top + h >= height:
                continue  # a rule through the whole crop
            return True
        return False
    except Exception:
        return False


def _cell_is_blank_paper(page: Any, crop: list[float]) -> bool:
    """True when the cell area holds no mark at all, not even faint print."""
    try:
        import cv2
        import numpy as np

        getter = getattr(page, "get_table_image_bytes", None)
        image_bytes = getter() if callable(getter) else None
        if not image_bytes:
            return False
        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return False
        sx = gray.shape[1] / max(1.0, float(page.rect.width))
        sy = gray.shape[0] / max(1.0, float(page.rect.height))
        shift = _page_shear_offset(page, (float(crop[0]) + float(crop[2])) / 2.0)
        x0, x1 = int(crop[0] * sx), int(crop[2] * sx)
        y0, y1 = int((crop[1] + shift) * sy), int((crop[3] + shift) * sy)
        band = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if band.size == 0:
            return False
        return int((band < 185).sum()) <= 4
    except Exception:
        return False


def _clear_blank_numeric_cell_flags(table: dict[str, Any], cells: list[tuple[int, int]]) -> None:
    """Drop the "possibly missing number" hint for cells shown blank on paper.

    Validation flags every blank cell in a mostly numeric column (v2.24).
    When the page image shows that cell is empty paper (a row without a
    discount, say), the hint is noise and is withdrawn; other reasons stay.
    """
    # Only rows that read cleanly otherwise: at least two other numbers in
    # the row show its band was located right, so the blank is real paper.
    rows = table.get("rows") or []
    blank = {
        (row_index, column) for row_index, column in cells
        if row_index < len(rows) and sum(
            1 for index, value in enumerate(rows[row_index])
            if index != column and _NUMERIC_CELL.match(str(value or "").strip())
        ) >= 2
    }
    if not blank:
        return
    issues = table.get("review_issues") or []
    kept = [
        issue for issue in issues
        if not (
            isinstance(issue, dict)
            and issue.get("code") == "possible_missing_numeric_cell"
            and (issue.get("row_index"), issue.get("column_index")) in blank
        )
    ]
    table["review_issues"] = kept
    still_missing_rows = {
        issue.get("row_index") for issue in kept
        if isinstance(issue, dict) and issue.get("code") == "possible_missing_numeric_cell"
    }
    flags = table.get("cell_review_flags") or []
    reasons = table.get("row_review_reasons") or []
    row_flags = table.get("rows_need_review") or []
    for row_index, column in blank:
        if row_index < len(flags) and column < len(flags[row_index]):
            flags[row_index][column] = False
        if row_index < len(reasons) and row_index not in still_missing_rows:
            reasons[row_index] = [
                reason for reason in reasons[row_index]
                if reason != "possible_missing_numeric_cell"
            ]
        if row_index < len(row_flags):
            has_flag = row_index < len(flags) and any(flags[row_index])
            has_reason = row_index < len(reasons) and bool(reasons[row_index])
            row_flags[row_index] = bool(has_flag or has_reason)
    table["review_required"] = bool(kept) or any(bool(flag) for flag in row_flags)
    if "validation_status" in table:
        table["validation_status"] = (
            "needs_review" if table["review_required"] else "no_detected_anomalies"
        )


def _ink_extent(page: Any, crop: list[float], faint: tuple[int, int] | None = None) -> list[float] | None | bool:
    """Horizontal extent of the ink inside ``crop`` on the scanned page.

    False: the area is blank paper (the source cell is really empty).
    None: the page image is unavailable (caller keeps the crop).
    Otherwise the crop narrowed to the ink, padded, at least 20 pt wide.
    """
    try:
        import cv2
        import numpy as np

        getter = getattr(page, "get_table_image_bytes", None)
        image_bytes = getter() if callable(getter) else None
        if not image_bytes:
            return None
        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return None
        sx = gray.shape[1] / max(1.0, float(page.rect.width))
        sy = gray.shape[0] / max(1.0, float(page.rect.height))
        # v2.24: OCR boxes of a skewed scan are levelled; the page image is not.
        shift = _page_shear_offset(page, (float(crop[0]) + float(crop[2])) / 2.0)
        x0, x1 = int(crop[0] * sx), int(crop[2] * sx)
        y0, y1 = int((crop[1] + shift) * sy), int((crop[3] + shift) * sy)
        band = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if band.size == 0:
            return None
        ink = band < _ink_level_here(faint, band, 140)
        if int(ink.sum()) < 12 or int(ink.any(axis=1).sum()) < 3:
            return False
        top_pt, bottom_pt = crop[1], crop[3]
        if faint is not None:
            # Pale print reads best without empty paper around it: keep the
            # first line of characters only.
            rows = np.flatnonzero(ink.sum(axis=1) >= 2)
            if rows.size:
                end = int(rows[0])
                for value in rows[1:]:
                    if int(value) - end > max(2, int(1.5 * sy)):
                        break
                    end = int(value)
                if end - int(rows[0]) >= 3.0 * sy:
                    ink = ink[int(rows[0]):end + 1]
                    top_pt = max(crop[1] - 2.0, (max(0, y0) + int(rows[0])) / sy - shift - 3.0)
                    bottom_pt = min(crop[3] + 2.0, (max(0, y0) + end + 1) / sy - shift + 3.0)
        columns = np.flatnonzero(ink.any(axis=0))
        left = (max(0, x0) + int(columns[0])) / sx - 6.0
        right = (max(0, x0) + int(columns[-1]) + 1) / sx + 6.0
        if right - left < 20.0:
            middle = (left + right) / 2.0
            left, right = middle - 10.0, middle + 10.0
        return [max(crop[0] - 4.0, left), top_pt, min(crop[2] + 4.0, right) if right - left >= 20.0 else right, bottom_pt]
    except Exception:
        return None


def _trim_dark_bands(page: Any, crop: list[float]) -> list[float] | None:
    """Cut dark header/fill bands off the top and bottom of a crop.

    A cell box that still includes a strip of a dark (inverted) header bar
    makes the line reader treat the bar as ink. Rows of pixels darker than
    mid-grey at the crop edges are removed; the remaining band is returned.
    """
    try:
        import cv2
        import numpy as np

        getter = getattr(page, "get_table_image_bytes", None)
        image_bytes = getter() if callable(getter) else None
        if not image_bytes:
            return crop
        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return crop
        sx = gray.shape[1] / max(1.0, float(page.rect.width))
        sy = gray.shape[0] / max(1.0, float(page.rect.height))
        shift = _page_shear_offset(page, (float(crop[0]) + float(crop[2])) / 2.0)
        x0, x1 = int(crop[0] * sx), int(crop[2] * sx)
        y0, y1 = int((crop[1] + shift) * sy), int((crop[3] + shift) * sy)
        band = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if band.size == 0:
            return None
        row_means = band.mean(axis=1)
        top, bottom = 0, len(row_means)
        while top < bottom and row_means[top] < 128:
            top += 1
        while bottom > top and row_means[bottom - 1] < 128:
            bottom -= 1
        if bottom - top < 4:
            return None
        return [crop[0], (y0 + top) / sy + 0.5 - shift, crop[2], (y0 + bottom) / sy - 0.5 - shift]
    except Exception:
        return crop
