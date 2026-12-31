"""OCR evidence collection and non-destructive table quality validation."""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

from .models import CellOCREvidence, TableResult, ValidationFinding
from .text_utils import _NUMERIC_TOKEN_RE, _clean_cell, _is_numeric_token


# Item numbers missing between two rows are named one by one up to here.
_LONGEST_SEQUENCE_GAP = 200


# "1.250.000", "Rp 1.250.000,-", "(1,250,000.00)": thousands set apart.
_GROUPED_AMOUNT = re.compile(r"(?:rp\.?|idr)?[(+\-−]?\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?\)?(?:[.,]?-)?", re.I)


# "850,00", "47.5", "120": an amount too small to have thousands.
_SMALL_AMOUNT = re.compile(r"(?:rp\.?|idr)?[(+\-−]?(?:0|[1-9]\d{0,2})(?:[.,]\d{1,2})?\)?(?:[.,]?-)?", re.I)


def _is_grouped_amount(value: str) -> bool:
    return bool(_GROUPED_AMOUNT.fullmatch(re.sub(r"\s*([.,])\s*", r"\1", value).replace("Rp ", "Rp").strip()))


def _ocr_confidence_for_bbox(page: Any, bbox: Any) -> float | None:
    """Average confidences of OCR word boxes intersecting a source region."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None

    confidences: list[float] = []
    for item in getattr(page, "items", []):
        confidence = item.get("confidence") if isinstance(item, dict) else None
        if confidence is None:
            continue
        try:
            confidence = float(confidence)
            ix0, iy0 = float(item["x0"]), float(item["y0"])
            ix1, iy1 = float(item["x1"]), float(item["y1"])
        except (KeyError, TypeError, ValueError):
            continue
        if min(x1, ix1) > max(x0, ix0) and min(y1, iy1) > max(y0, iy0):
            confidences.append(max(0.0, min(1.0, confidence)))
    return round(sum(confidences) / len(confidences), 4) if confidences else None

def _has_ocr_text_in_bbox(page: Any, bbox: Any, *, centered: bool = False) -> bool:
    """Whether OCR actually returned a non-empty word inside a source cell.

    ``centered`` (v2.47) asks for a word whose middle lies in the cell. Pen
    writing is taller than its line, and the boxes of a tilted page overlap a
    little: a word of the row above is not text missing from this cell.
    """
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return False
    if x1 <= x0 or y1 <= y0:
        return False
    for item in getattr(page, "items", []):
        if not isinstance(item, dict) or not str(item.get("text", "")).strip():
            continue
        try:
            ix0, iy0 = float(item["x0"]), float(item["y0"])
            ix1, iy1 = float(item["x1"]), float(item["y1"])
        except (KeyError, TypeError, ValueError):
            continue
        if centered:
            if x0 <= (ix0 + ix1) / 2.0 <= x1 and y0 <= (iy0 + iy1) / 2.0 <= y1:
                return True
        elif min(x1, ix1) > max(x0, ix0) and min(y1, iy1) > max(y0, iy0):
            return True
    return False

def _annotate_ocr_table_review(page: Any, table: TableResult) -> None:
    """Attach source-linked review flags without inventing rows or values."""
    rows = table.get("rows")
    if not isinstance(rows, list):
        return
    column_count = max(
        int(table.get("column_count") or 0),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    row_flags = list(table.get("rows_need_review") or [])
    row_reasons = list(table.get("row_review_reasons") or [])
    while len(row_flags) < len(rows):
        row_flags.append(False)
    while len(row_reasons) < len(rows):
        row_reasons.append([])
    cell_flags: list[list[bool]] = []
    row_confidences: list[float | None] = []
    cell_confidences: list[list[float | None]] = []
    issues: list[dict[str, Any]] = []
    row_bboxes = table.get("row_source_bboxes") or []
    cell_bboxes = table.get("cell_source_bboxes") or []

    numeric_lane_columns: set[int] = set()
    amount_columns: set[int] = set()
    for column_index in range(column_count):
        column_values = [
            _clean_cell(row[column_index])
            for row in rows
            if isinstance(row, (list, tuple))
            and column_index < len(row)
            and _clean_cell(row[column_index])
        ]
        numeric_count = sum(_is_numeric_token(value) for value in column_values)
        if (
            len(column_values) >= 5
            and numeric_count >= 4
            and numeric_count / len(column_values) >= 0.70
        ):
            numeric_lane_columns.add(column_index)
            continue
        # v2.47: a column of amounts written "1.250.000" is not seen as numbers
        # above, so a misread amount ("2.400. C00") passed without a mark.
        grouped = sum(_is_grouped_amount(value) for value in column_values)
        if len(column_values) >= 5 and grouped / len(column_values) >= 0.60:
            amount_columns.add(column_index)

    if table.get("header_source") == "partial_observed_labels":
        # A partially labelled source grid is not the same as OCR failing to
        # read a known header. Keep unlabelled columns empty; do not infer names
        # from cell contents or run blind crops over source areas with no header
        # text evidence. The lower-confidence row reconstruction remains under
        # review through its own row-level reasons.
        table["header_completeness"] = "partial"
        table["header_label_coverage"] = round(
            sum(bool(_clean_cell(value)) for value in (table.get("headers") or []))
            / max(1, len(table.get("headers") or [])),
            4,
        )
        issues.append({
            "code": "partial_header_labels_observed",
            "message": (
                "Sebagian label header terdeteksi dari sumber. Kolom tanpa bukti label "
                "tetap kosong dan tidak diberi nama hasil tebakan."
            ),
            "source_bbox": table.get("source_bbox"),
            "observed_header_columns": [
                index for index, value in enumerate(table.get("headers") or [])
                if _clean_cell(value)
            ],
            "unlabeled_header_columns": [
                index for index, value in enumerate(table.get("headers") or [])
                if not _clean_cell(value)
            ],
        })
    elif not table.get("header_detected"):
        for row_index in range(len(rows)):
            row_flags[row_index] = True
            if "header_not_detected" not in row_reasons[row_index]:
                row_reasons[row_index].append("header_not_detected")
        issues.append({
            "code": "header_not_detected",
            "message": (
                "Header kolom tidak berhasil dikenali. Susunan kolom dibentuk dari posisi isi OCR dan "
                "semua baris ditandai untuk diperiksa; cocokkan label serta posisi nilainya dengan PDF sumber."
            ),
            "source_bbox": table.get("source_bbox"),
        })

    for row_index, reasons in enumerate(row_reasons):
        if "identifier_not_read" in reasons:
            issues.append({
                "code": "identifier_not_read",
                "message": (
                    "Nomor item baris ini tidak terbaca OCR. Baris tetap dipisah karena kolom lainnya "
                    "lengkap; isi nomornya dari PDF sumber."
                ),
                "row_index": row_index,
                "source_bbox": row_bboxes[row_index] if row_index < len(row_bboxes) else None,
            })
        if "row_alignment_uncertain" in reasons:
            issues.append({
                "code": "row_alignment_uncertain",
                "message": "Baris kandidat dipertahankan meski alignment-nya menyimpang; periksa posisi sel pada sumber.",
                "row_index": row_index,
                "source_bbox": row_bboxes[row_index] if row_index < len(row_bboxes) else None,
            })

    for row_index, row in enumerate(rows):
        values = list(row) if isinstance(row, (list, tuple)) else []
        flags = [False] * column_count
        confidences: list[float | None] = []
        for column_index in range(column_count):
            value = _clean_cell(values[column_index]) if column_index < len(values) else ""
            bbox = (
                cell_bboxes[row_index][column_index]
                if row_index < len(cell_bboxes)
                and column_index < len(cell_bboxes[row_index])
                else None
            )
            confidence = _ocr_confidence_for_bbox(page, bbox)
            confidences.append(confidence)
            if not value and _has_ocr_text_in_bbox(page, bbox, centered=bool(table.get("faint_rules"))):
                flags[column_index] = True
                row_flags[row_index] = True
                if "ocr_text_not_assigned_to_cell" not in row_reasons[row_index]:
                    row_reasons[row_index].append("ocr_text_not_assigned_to_cell")
                issues.append({
                    "code": "ocr_text_not_assigned_to_cell",
                    "message": (
                        "Teks OCR terdeteksi di area sel ini, tetapi nilai hasil ekstraksi kosong; "
                        "periksa apakah nilai terlewat atau bergeser."
                    ),
                    "row_index": row_index,
                    "column_index": column_index,
                    "source_bbox": bbox,
                })
            elif not value and column_index in numeric_lane_columns:
                # A blank in a lane that is numeric in the overwhelming
                # majority of neighboring rows is a possible missed OCR cell.
                # Keep it blank unless an independent repeated relationship
                # can recover it; always expose the uncertainty for review.
                flags[column_index] = True
                row_flags[row_index] = True
                if "possible_missing_numeric_cell" not in row_reasons[row_index]:
                    row_reasons[row_index].append("possible_missing_numeric_cell")
                issues.append({
                    "code": "possible_missing_numeric_cell",
                    "message": "Sel kosong berada pada kolom yang umumnya berisi angka; cocokkan dengan PDF sumber.",
                    "row_index": row_index,
                    "column_index": column_index,
                    "source_bbox": bbox or (row_bboxes[row_index] if row_index < len(row_bboxes) else None),
                })
            elif value and column_index in numeric_lane_columns:
                numeric_tokens = _NUMERIC_TOKEN_RE.findall(value)
                has_letters = bool(re.search(r"[A-Za-zÀ-ž]", value))
                if has_letters or len(numeric_tokens) > 1:
                    flags[column_index] = True
                    row_flags[row_index] = True
                    if "unexpected_text_in_numeric_lane" not in row_reasons[row_index]:
                        row_reasons[row_index].append("unexpected_text_in_numeric_lane")
                    issues.append({
                        "code": "unexpected_text_in_numeric_lane",
                        "message": (
                            "Sel berada pada kolom yang biasanya berisi satu angka, tetapi OCR menghasilkan "
                            "teks atau beberapa angka; periksa kemungkinan nilai bergeser atau tergabung."
                        ),
                        "row_index": row_index,
                        "column_index": column_index,
                        "value": value,
                        "source_bbox": bbox or (row_bboxes[row_index] if row_index < len(row_bboxes) else None),
                    })
            elif value and column_index in amount_columns and not (
                _is_grouped_amount(value) or _SMALL_AMOUNT.fullmatch(value.replace("Rp ", "Rp").strip()) or value.isdigit()
            ):
                flags[column_index] = True
                row_flags[row_index] = True
                if "unexpected_text_in_numeric_lane" not in row_reasons[row_index]:
                    row_reasons[row_index].append("unexpected_text_in_numeric_lane")
                issues.append({
                    "code": "unexpected_text_in_numeric_lane",
                    "message": (
                        f'"{value}" bukan nominal yang utuh, padahal kolom ini berisi nominal; '
                        "cocokkan dengan PDF sumber."
                    ),
                    "row_index": row_index,
                    "column_index": column_index,
                    "value": value,
                    "source_bbox": bbox or (row_bboxes[row_index] if row_index < len(row_bboxes) else None),
                })
            elif confidence is not None and confidence < 0.75:
                flags[column_index] = True
                row_flags[row_index] = True
                if "low_ocr_confidence" not in row_reasons[row_index]:
                    row_reasons[row_index].append("low_ocr_confidence")
                issues.append({
                    "code": "low_ocr_confidence",
                    "message": f"Confidence OCR sel ini {confidence:.0%}; cocokkan teks dengan PDF sumber.",
                    "row_index": row_index,
                    "column_index": column_index,
                    "confidence": confidence,
                    "source_bbox": bbox or (row_bboxes[row_index] if row_index < len(row_bboxes) else None),
                })
        cell_flags.append(flags)
        cell_confidences.append(confidences)

        row_bbox = row_bboxes[row_index] if row_index < len(row_bboxes) else None
        row_confidence = _ocr_confidence_for_bbox(page, row_bbox)
        row_confidences.append(row_confidence)
        if row_confidence is not None and row_confidence < 0.75:
            row_flags[row_index] = True
            if "low_ocr_confidence" not in row_reasons[row_index]:
                row_reasons[row_index].append("low_ocr_confidence")

        if len(values) != column_count:
            row_flags[row_index] = True
            if "column_count_mismatch" not in row_reasons[row_index]:
                row_reasons[row_index].append("column_count_mismatch")
            issues.append({
                "code": "column_count_mismatch",
                "message": (
                    f"Baris ini berisi {len(values)} sel, sedangkan struktur tabel memiliki "
                    f"{column_count} kolom; periksa kemungkinan sel bergeser atau terlewat."
                ),
                "row_index": row_index,
                "source_bbox": row_bbox,
            })

    identifiers: list[tuple[int, int]] = []
    for row_index, row in enumerate(rows):
        first_value = _clean_cell(row[0]) if isinstance(row, (list, tuple)) and row else ""
        if re.fullmatch(r"\d+", first_value):
            identifiers.append((row_index, int(first_value)))
    positions_by_id: dict[int, list[int]] = {}
    for row_index, identifier in identifiers:
        positions_by_id.setdefault(identifier, []).append(row_index)
    for identifier, positions in positions_by_id.items():
        if len(positions) < 2:
            continue
        for row_index in positions:
            row_flags[row_index] = True
            if "duplicate_identifier" not in row_reasons[row_index]:
                row_reasons[row_index].append("duplicate_identifier")
        issues.append({
            "code": "duplicate_identifier",
            "message": f"Nomor item {identifier} muncul lebih dari sekali.",
            "identifier": str(identifier),
            "row_indices": positions,
            "source_bbox": [row_bboxes[index] for index in positions if index < len(row_bboxes)],
        })

    numeric_ids = [identifier for _, identifier in identifiers]
    deltas = [right - left for left, right in zip(numeric_ids, numeric_ids[1:])]
    positive_deltas = [delta for delta in deltas if delta > 0]
    sequential_ratio = (
        sum(delta == 1 for delta in positive_deltas) / len(positive_deltas)
        if positive_deltas else 0.0
    )
    if len(set(numeric_ids)) >= 5 and sequential_ratio >= 0.75:
        for left, right in zip(identifiers, identifiers[1:]):
            left_row, left_id = left
            right_row, right_id = right
            if right_id <= left_id + 1:
                continue
            if right_id - left_id > _LONGEST_SEQUENCE_GAP:
                # v2.47: not the next item number but another kind of number, for
                # example a date read as "15040126" under the numbers 1 to 9.
                # Listing every number in between used up all memory.
                continue
            suspected = list(range(left_id + 1, right_id))
            for row_index in (left_row, right_row):
                row_flags[row_index] = True
                if "possible_sequence_gap" not in row_reasons[row_index]:
                    row_reasons[row_index].append("possible_sequence_gap")
            previous_bbox = row_bboxes[left_row] if left_row < len(row_bboxes) else None
            next_bbox = row_bboxes[right_row] if right_row < len(row_bboxes) else None
            gap_bbox = None
            if previous_bbox and next_bbox:
                gap_bbox = [
                    min(float(previous_bbox[0]), float(next_bbox[0])),
                    min(float(previous_bbox[3]), float(next_bbox[1])),
                    max(float(previous_bbox[2]), float(next_bbox[2])),
                    max(float(previous_bbox[3]), float(next_bbox[1])),
                ]
            issues.append({
                "code": "possible_sequence_gap",
                "message": (
                    f"Nomor item {', '.join(map(str, suspected))} tidak ada di hasil. "
                    "Ini petunjuk untuk diperiksa, bukan bukti bahwa baris tersebut ada di sumber."
                ),
                "identifiers": [str(value) for value in suspected],
                "row_indices": [left_row, right_row],
                "source_bbox": gap_bbox,
            })

    table["rows_need_review"] = row_flags
    table["row_review_reasons"] = row_reasons
    table["cell_review_flags"] = cell_flags
    table["row_confidence"] = row_confidences
    table["cell_confidence"] = cell_confidences
    table["review_issues"] = issues
    table["review_required"] = bool(issues or any(row_flags))
    table["validation_status"] = "needs_review" if table["review_required"] else "no_detected_anomalies"

def _attach_ocr_cell_evidence(page: Any, table: TableResult) -> None:
    """Attach raw OCR provenance after all table value recovery/validation."""
    rows = table.get("rows")
    if not isinstance(rows, list):
        return
    count = max(
        int(table.get("column_count") or 0),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    boxes = table.get("cell_source_bboxes") or []
    evidence: list[list[dict[str, Any]]] = []
    for row_index, row in enumerate(rows):
        values = list(row) if isinstance(row, (list, tuple)) else []
        cell_boxes = boxes[row_index] if row_index < len(boxes) else []
        evidence.append([
            _ocr_cell_evidence(
                page,
                cell_boxes[column_index] if column_index < len(cell_boxes) else None,
                values[column_index] if column_index < len(values) else "",
            )
            for column_index in range(count)
        ])
    table["cell_ocr_data"] = evidence
    table["cell_word_evidence"] = evidence

def _attach_native_cell_evidence(page: Any, table: TableResult) -> None:
    """Attach native PDF word text and geometry using unambiguous cell assignment.

    Native words deliberately carry confidence=None: PDF text extraction is not
    an OCR confidence measurement. A word is assigned to one cell only when its
    geometric overlap is clear; ambiguous or unpositioned words are omitted.
    """
    rows = table.get("rows")
    boxes = table.get("cell_source_bboxes") or []
    if not isinstance(rows, list) or not isinstance(boxes, list):
        return
    try:
        native_words = page.get_text("words", sort=True) or []
    except Exception:
        native_words = []
    cells: list[tuple[int, int, list[float]]] = []
    for row_index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)):
            continue
        cell_boxes = boxes[row_index] if row_index < len(boxes) and isinstance(boxes[row_index], list) else []
        for column_index in range(max(len(row), len(cell_boxes))):
            raw_box = cell_boxes[column_index] if column_index < len(cell_boxes) else None
            try:
                box = [float(value) for value in raw_box]
            except (TypeError, ValueError, OverflowError):
                continue
            if len(box) == 4 and box[2] > box[0] and box[3] > box[1]:
                cells.append((row_index, column_index, box))

    assignments: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in native_words:
        if not isinstance(item, (list, tuple)) or len(item) < 5:
            continue
        try:
            x0, y0, x1, y1 = (float(value) for value in item[:4])
        except (TypeError, ValueError, OverflowError):
            continue
        text = str(item[4] or "").strip()
        word_area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
        if not text or word_area <= 0:
            continue
        ranked: list[tuple[float, float, tuple[int, int], list[float]]] = []
        for row_index, column_index, box in cells:
            ix0, iy0 = max(x0, box[0]), max(y0, box[1])
            ix1, iy1 = min(x1, box[2]), min(y1, box[3])
            intersection = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
            ratio = intersection / word_area
            center_inside = box[0] <= (x0 + x1) / 2 <= box[2] and box[1] <= (y0 + y1) / 2 <= box[3]
            if ratio >= 0.45 or center_inside:
                ranked.append((ratio, 1.0 if center_inside else 0.0, (row_index, column_index), box))
        ranked.sort(key=lambda value: (value[0], value[1]), reverse=True)
        if not ranked or ranked[0][0] < 0.25:
            continue
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.12:
            continue
        best = ranked[0]
        assignments.setdefault(best[2], []).append({
            "text": text,
            "confidence": None,
            "source_bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
            "source_method": "native_pdf",
            "page_number": int(getattr(page, "number", 0)) + 1,
            "_order": ((y0 + y1) / 2.0, x0),
        })

    evidence: list[list[dict[str, Any]]] = []
    column_count = max(int(table.get("column_count") or 0), max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0))
    for row_index, row in enumerate(rows):
        values = list(row) if isinstance(row, (list, tuple)) else []
        cell_boxes = boxes[row_index] if row_index < len(boxes) and isinstance(boxes[row_index], list) else []
        output_row: list[dict[str, Any]] = []
        for column_index in range(column_count):
            raw_words = assignments.get((row_index, column_index), [])
            raw_words.sort(key=lambda word: word["_order"])
            for word in raw_words:
                word.pop("_order", None)
            raw_text = " ".join(word["text"] for word in raw_words)
            raw_box = cell_boxes[column_index] if column_index < len(cell_boxes) else None
            try:
                cell_box = [round(float(value), 2) for value in raw_box]
                if len(cell_box) != 4 or cell_box[2] <= cell_box[0] or cell_box[3] <= cell_box[1]:
                    cell_box = None
            except (TypeError, ValueError, OverflowError):
                cell_box = None
            final_text = _clean_cell(values[column_index] if column_index < len(values) else "")
            if cell_box is None:
                status = "bbox_unavailable"
            elif not raw_text and not final_text:
                status = "no_text_detected"
            elif not raw_text:
                status = "no_direct_source_word"
            elif not final_text:
                status = "source_text_not_assigned"
            elif _clean_cell(raw_text) != final_text:
                status = "final_value_differs_from_source_text"
            else:
                status = "recognized"
            output_row.append({
                "raw_text": raw_text,
                "words": raw_words,
                "confidence": None,
                "status": status,
                "source_bbox": cell_box,
                "source_method": "native_pdf",
                "page_number": int(getattr(page, "number", 0)) + 1,
                "final_value": final_text,
                "blankness": "unknown" if not final_text else None,
            })
        evidence.append(output_row)
    table["cell_word_evidence"] = evidence
    # Legacy frontend/API consumers still read this field; retain it as an
    # identical provenance alias while the canonical contract is migrated.
    table["cell_ocr_data"] = evidence

def _ocr_cell_evidence(page: Any, bbox: Any, final_value: Any) -> CellOCREvidence:
    """Keep the OCR words and confidence associated with one extracted cell.

    This is provenance only: the OCR text is never substituted into the final
    table value here.  In particular, punctuation-only OCR tokens are retained
    and an empty OCR region is reported as ``no_text_detected`` rather than
    being presented as proof that the source cell is physically blank.
    """
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
    except (TypeError, ValueError):
        x0 = y0 = x1 = y1 = 0.0
    valid_bbox = x1 > x0 and y1 > y0
    raw_words: list[dict[str, Any]] = []
    if valid_bbox:
        for item in getattr(page, "items", []):
            if not isinstance(item, dict):
                continue
            text = str(item.get("raw_text", item.get("text", "")))
            if not text.strip():
                continue
            try:
                ix0, iy0 = float(item["x0"]), float(item["y0"])
                ix1, iy1 = float(item["x1"]), float(item["y1"])
            except (KeyError, TypeError, ValueError):
                continue
            if min(x1, ix1) <= max(x0, ix0) or min(y1, iy1) <= max(y0, iy0):
                continue
            raw_words.append({
                "text": text,
                "confidence": item.get("confidence"),
                "source_bbox": [round(ix0, 2), round(iy0, 2), round(ix1, 2), round(iy1, 2)],
                "source_method": "rapidocr",
                "page_number": int(getattr(page, "number", 0)) + 1,
                "_order": ((iy0 + iy1) / 2.0, ix0),
            })
    raw_words.sort(key=lambda word: word["_order"])
    for word in raw_words:
        word.pop("_order", None)

    raw_text = " ".join(word["text"] for word in raw_words)
    confidences: list[float] = []
    for word in raw_words:
        try:
            confidence = float(word["confidence"])
        except (TypeError, ValueError):
            continue
        if math.isfinite(confidence):
            confidences.append(max(0.0, min(1.0, confidence)))
    mean_confidence = (
        round(sum(confidences) / len(confidences), 4) if confidences else None
    )
    final_text = _clean_cell(final_value)
    raw_present = bool(raw_text.strip())
    final_present = bool(final_text)
    if not valid_bbox:
        status = "bbox_unavailable"
    elif not raw_present and not final_present:
        status = "no_text_detected"
    elif not raw_present:
        status = "no_direct_ocr_word"
    elif not final_present:
        status = "ocr_text_not_assigned"
    elif _clean_cell(raw_text) != final_text:
        status = "final_value_differs_from_raw_ocr"
    else:
        status = "recognized"
    return {
        "raw_text": raw_text,
        "words": raw_words,
        "confidence": mean_confidence,
        "status": status,
        "source_method": "rapidocr",
        "page_number": int(getattr(page, "number", 0)) + 1,
        "source_bbox": [round(value, 2) for value in (x0, y0, x1, y1)] if valid_bbox else None,
        "final_value": final_text,
        # OCR absence cannot prove a physically empty source cell. Keep that
        # distinction explicit so callers do not mistake missing recognition
        # for a verified blank.
        "blankness": "unknown" if not final_present else None,
    }


def validate_table_structure(table: Mapping[str, Any]) -> list[ValidationFinding]:
    """Return structural diagnostics without changing extracted table data.

    This validator is deliberately conservative: blank cells and missing
    headers are not treated as structural corruption because headerless
    continuation tables and genuinely empty source cells are valid cases.
    It only reports contradictions between explicit dimensions and supplied
    rows/geometry. It does not invent, pad, truncate, or reorder values.
    """
    findings: list[ValidationFinding] = []
    rows = table.get("rows")
    if rows is not None and not isinstance(rows, list):
        findings.append({
            "code": "rows_not_a_list",
            "message": "Field 'rows' harus berupa list.",
            "path": "rows",
        })
        return findings

    if not isinstance(rows, list):
        rows = []

    headers = table.get("headers")
    if headers is not None and not isinstance(headers, list):
        findings.append({
            "code": "headers_not_a_list",
            "message": "Field 'headers' harus berupa list.",
            "path": "headers",
        })
        headers = []
    if not isinstance(headers, list):
        headers = []

    declared_columns = table.get("column_count")
    try:
        column_count = int(declared_columns) if declared_columns is not None else 0
    except (TypeError, ValueError):
        column_count = -1
    if column_count < 0:
        findings.append({
            "code": "invalid_column_count",
            "message": "Field 'column_count' harus berupa bilangan bulat non-negatif.",
            "path": "column_count",
        })
        column_count = 0

    effective_columns = column_count or max(
        len(headers),
        max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
    )
    if column_count and headers and len(headers) != column_count:
        findings.append({
            "code": "header_column_count_mismatch",
            "message": (
                f"Jumlah header ({len(headers)}) berbeda dari column_count "
                f"({column_count})."
            ),
            "path": "headers",
        })

    for row_index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)):
            findings.append({
                "code": "row_not_a_sequence",
                "message": "Setiap baris harus berupa list atau tuple.",
                "path": f"rows[{row_index}]",
            })
            continue
        if effective_columns and len(row) != effective_columns:
            findings.append({
                "code": "row_width_mismatch",
                "message": (
                    f"Baris memiliki {len(row)} sel, sedangkan struktur tabel "
                    f"memiliki {effective_columns} kolom."
                ),
                "path": f"rows[{row_index}]",
            })

    declared_rows = table.get("row_count")
    if declared_rows is not None:
        try:
            row_count = int(declared_rows)
        except (TypeError, ValueError):
            row_count = -1
        if row_count != len(rows):
            findings.append({
                "code": "row_count_mismatch",
                "message": (
                    f"row_count ({declared_rows}) berbeda dari jumlah rows "
                    f"({len(rows)})."
                ),
                "path": "row_count",
            })

    for field in ("row_source_bboxes", "cell_source_bboxes", "row_review_reasons", "rows_need_review"):
        value = table.get(field)
        if value is not None and isinstance(value, list) and len(value) != len(rows):
            findings.append({
                "code": "row_metadata_length_mismatch",
                "message": (
                    f"Panjang {field} ({len(value)}) berbeda dari jumlah rows "
                    f"({len(rows)})."
                ),
                "path": field,
            })

    return findings
