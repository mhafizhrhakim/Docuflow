"""Numeric OCR recovery, stamp-overlap handling, and numeric validation.

This module owns numeric-lane normalization, stamp-aware crop geometry and
re-reading, nonnumeric OCR cleanup in numeric lanes, and conservative
cross-row arithmetic recovery. The facade injects its live helpers so
legacy monkeypatch points and pipeline behavior remain compatible.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Any, Callable, Mapping

def build_numeric_recovery(helpers: Mapping[str, Any]) -> dict[str, Callable[..., Any]]:
    """Bind active facade helpers to numeric-recovery operations."""
    _OCR_NUMERIC_EDGE_QUOTES = helpers["_OCR_NUMERIC_EDGE_QUOTES"]
    _bbox_overlap_ratio = helpers["_bbox_overlap_ratio"]
    _clean_cell = helpers["_clean_cell"]
    _is_numeric_token = helpers["_is_numeric_token"]
    _ocr_confidence_for_bbox = helpers["_ocr_confidence_for_bbox"]
    _ocr_numeric_recovery_candidate = helpers["_ocr_numeric_recovery_candidate"]
    _stamp_numeric_crop_bbox_from_ocr_lanes = helpers["_stamp_numeric_crop_bbox_from_ocr_lanes"]
    _stamp_numeric_cell_crop_bbox = helpers["_stamp_numeric_cell_crop_bbox"]
    _read_stamp_occluded_numeric_value = helpers["_read_stamp_occluded_numeric_value"]
    _parse_arithmetic_numeric_cell = helpers["_parse_arithmetic_numeric_cell"]
    _format_recovered_decimal = helpers["_format_recovered_decimal"]

    def _normalize_confusable_numeric_ocr_cells(page: Any, table: dict[str, Any]) -> None:
        """Correct narrow OCR digit confusions only inside observed numeric columns.

        A candidate column must already contain several clearly numeric values and
        at least 70% of its non-empty cells must be numeric. Each changed value is
        retained verbatim in a source-linked review issue; no value is inferred from
        a document name, header template, or fixed column index.
        """
        if not getattr(page, "ocr_word_count", 0):
            return
        rows = table.get("rows")
        if not isinstance(rows, list) or len(rows) < 5:
            return
        column_count = max(
            int(table.get("column_count") or 0),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        cell_boxes = table.get("cell_source_bboxes") or []
        numeric_columns: set[int] = set()
        for column_index in range(column_count):
            values = [
                _clean_cell(row[column_index])
                for row in rows
                if isinstance(row, (list, tuple))
                and column_index < len(row)
                and _clean_cell(row[column_index])
            ]
            plain_numeric_count = sum(_is_numeric_token(value) for value in values)
            if len(values) >= 5 and plain_numeric_count >= 4 and plain_numeric_count / len(values) >= 0.70:
                numeric_columns.add(column_index)

        normalizations: list[dict[str, Any]] = []
        for row_index, row in enumerate(rows):
            if not isinstance(row, list):
                continue
            for column_index in numeric_columns:
                if column_index >= len(row):
                    continue
                original = _clean_cell(row[column_index])
                recovered = _ocr_numeric_recovery_candidate(original)
                if (
                    recovered is None
                    and original.strip(_OCR_NUMERIC_EDGE_QUOTES).casefold() == "s"
                ):
                    # A standalone OCR ``s`` is a common 5/S shape confusion. Only
                    # accept it here, after the surrounding column has independently
                    # met the numeric-lane threshold and a source cell bbox exists.
                    recovered = "5"
                if recovered is None:
                    continue
                bbox = (
                    cell_boxes[row_index][column_index]
                    if row_index < len(cell_boxes)
                    and column_index < len(cell_boxes[row_index])
                    else None
                )
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    continue
                row[column_index] = recovered
                normalizations.append({
                    "code": "ocr_numeric_confusable_normalized",
                    "message": (
                        f"Nilai OCR '{original}' dibaca sebagai '{recovered}' karena berada di kolom "
                        "yang dominan numerik; cocokkan perubahan ini dengan PDF sumber."
                    ),
                    "raw_text": original,
                    "normalized_text": recovered,
                    "row_index": row_index,
                    "column_index": column_index,
                    "source_bbox": [round(float(value), 2) for value in bbox],
                    "confidence": _ocr_confidence_for_bbox(page, bbox),
                })

        if not normalizations:
            return
        row_flags = table.setdefault("rows_need_review", [False] * len(rows))
        row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        cell_flags = table.setdefault(
            "cell_review_flags", [[False] * column_count for _ in rows]
        )
        while len(row_flags) < len(rows):
            row_flags.append(False)
        while len(row_reasons) < len(rows):
            row_reasons.append([])
        while len(cell_flags) < len(rows):
            cell_flags.append([False] * column_count)
        for item in normalizations:
            row_index, column_index = item["row_index"], item["column_index"]
            while len(cell_flags[row_index]) < column_count:
                cell_flags[row_index].append(False)
            cell_flags[row_index][column_index] = True
            row_flags[row_index] = True
            if "ocr_numeric_confusable_normalized" not in row_reasons[row_index]:
                row_reasons[row_index].append("ocr_numeric_confusable_normalized")
        issues = table.setdefault("review_issues", [])
        for item in normalizations:
            prior_unexpected_text = next((
                issue for issue in issues
                if issue.get("code") == "unexpected_text_in_numeric_lane"
                and issue.get("row_index") == item["row_index"]
                and issue.get("column_index") == item["column_index"]
            ), None)
            if prior_unexpected_text is not None:
                prior_unexpected_text.clear()
                prior_unexpected_text.update(item)
            else:
                issues.append(item)
        table["review_required"] = True
        table["validation_status"] = "needs_review"

    def _stamp_numeric_cell_crop_bbox(
        table: dict[str, Any], row_index: int, column_index: int, page: Any = None,
    ) -> list[float] | None:
        """Estimate the interior of a stamp-hit numeric cell from neighboring rows."""
        rows = table.get("rows") or []
        cell_boxes = table.get("cell_source_bboxes") or []
        row_boxes = table.get("row_source_bboxes") or []
        current_box = (
            cell_boxes[row_index][column_index]
            if row_index < len(cell_boxes)
            and column_index < len(cell_boxes[row_index])
            else None
        )

        def valid_box(box: Any) -> bool:
            return (
                isinstance(box, (list, tuple)) and len(box) == 4
                and float(box[2]) > float(box[0])
                and float(box[3]) > float(box[1])
            )

        if not valid_box(current_box):
            return _stamp_numeric_crop_bbox_from_ocr_lanes(
                page, table, row_index, column_index, valid_box
            )
        centers_by_column: dict[int, list[float]] = {}
        for column in (column_index - 1, column_index, column_index + 1):
            centers = []
            for other_row in range(len(rows)):
                if other_row == row_index or other_row >= len(cell_boxes):
                    continue
                if column >= len(cell_boxes[other_row]):
                    continue
                box = cell_boxes[other_row][column]
                if valid_box(box):
                    centers.append((float(box[0]) + float(box[2])) / 2.0)
            if centers:
                centers_by_column[column] = centers

        if column_index in centers_by_column:
            center_x = float(median(centers_by_column[column_index]))
        else:
            center_x = (float(current_box[0]) + float(current_box[2])) / 2.0
        left_neighbor = centers_by_column.get(column_index - 1, [])
        right_neighbor = centers_by_column.get(column_index + 1, [])
        left = (
            (float(median(left_neighbor)) + center_x) / 2.0
            if left_neighbor else float(current_box[0])
        )
        right = (
            (center_x + float(median(right_neighbor))) / 2.0
            if right_neighbor else float(current_box[2])
        )
        if right <= left:
            return None

        def vertical_center(box: Any) -> float:
            return (float(box[1]) + float(box[3])) / 2.0

        previous_centers = [
            vertical_center(cell_boxes[index][column_index])
            for index in range(min(row_index, len(cell_boxes)) - 1, -1, -1)
            if column_index < len(cell_boxes[index])
            and valid_box(cell_boxes[index][column_index])
        ]
        next_centers = [
            vertical_center(cell_boxes[index][column_index])
            for index in range(row_index + 1, len(cell_boxes))
            if column_index < len(cell_boxes[index])
            and valid_box(cell_boxes[index][column_index])
        ]
        if previous_centers and next_centers:
            previous_y, next_y = previous_centers[0], next_centers[0]
            current_y = (previous_y + next_y) / 2.0
            top = (previous_y + current_y) / 2.0 + 0.4
            bottom = (current_y + next_y) / 2.0 - 0.4
        else:
            row_box = row_boxes[row_index] if row_index < len(row_boxes) else current_box
            if not valid_box(row_box):
                row_box = current_box
            inset = min(2.0, max(0.5, (float(row_box[3]) - float(row_box[1])) * 0.12))
            top, bottom = float(row_box[1]) + inset, float(row_box[3]) - inset
        if bottom <= top:
            return None
        return [round(left, 3), round(top, 3), round(right, 3), round(bottom, 3)]

    def _stamp_numeric_crop_bbox_from_ocr_lanes(
        page: Any,
        table: dict[str, Any],
        row_index: int,
        column_index: int,
        valid_box: Callable[[Any], bool],
    ) -> list[float] | None:
        """Infer a missing cell box from repeated word positions in neighboring rows."""
        rows = table.get("rows") or []
        row_boxes = table.get("row_source_bboxes") or []
        items = getattr(page, "items", None)
        if (
            not isinstance(items, list) or row_index >= len(row_boxes)
            or not valid_box(row_boxes[row_index])
        ):
            return None

        def normalize(value: Any) -> str:
            return re.sub(r"\s+", "", _clean_cell(value)).casefold()

        def center_x(box: Any) -> float:
            return (float(box[0]) + float(box[2])) / 2.0

        def center_y(box: Any) -> float:
            return (float(box[1]) + float(box[3])) / 2.0

        headers = table.get("headers") or []
        header_boxes = table.get("header_source_bboxes") or []
        if not header_boxes and valid_box(table.get("header_source_bbox")):
            header_boxes = [table["header_source_bbox"]]
        header_centers: dict[int, float] = {}
        for lane, header in enumerate(headers):
            header_tokens = set(re.findall(r"[a-z0-9]+", _clean_cell(header).casefold()))
            if not header_tokens:
                continue
            matched_words: list[Any] = []
            for word in items:
                word_tokens = set(re.findall(r"[a-z0-9]+", str(word.get("text", "")).casefold()))
                if not (word_tokens & header_tokens):
                    continue
                try:
                    word_box = [float(word[key]) for key in ("x0", "y0", "x1", "y1")]
                except (KeyError, TypeError, ValueError):
                    continue
                if any(
                    valid_box(box)
                    and word_box[1] <= float(box[3]) + 2.0
                    and word_box[3] >= float(box[1]) - 2.0
                    for box in header_boxes
                ):
                    matched_words.append(word_box)
            if matched_words:
                header_centers[lane] = median(
                    (float(box[0]) + float(box[2])) / 2.0 for box in matched_words
                )

        lane_matches: dict[int, list[tuple[float, float, int, float]]] = {}
        for lane in (column_index - 1, column_index, column_index + 1):
            if lane < 0:
                continue
            matches: list[tuple[float, float, int, float]] = []
            for other_row, values in enumerate(rows):
                if (
                    other_row == row_index or other_row >= len(row_boxes)
                    or not valid_box(row_boxes[other_row])
                    or not isinstance(values, (list, tuple)) or lane >= len(values)
                ):
                    continue
                expected = normalize(values[lane])
                if not expected:
                    continue
                row_box = row_boxes[other_row]
                row_y = center_y(row_box)
                tolerance_y = max(5.0, (float(row_box[3]) - float(row_box[1])) * 0.60)
                candidates: list[tuple[float, float, float, float]] = []
                for word in items:
                    if normalize(word.get("text", "")) != expected:
                        continue
                    try:
                        word_box = [float(word[key]) for key in ("x0", "y0", "x1", "y1")]
                        confidence = float(word.get("confidence", 1.0))
                    except (KeyError, TypeError, ValueError):
                        continue
                    if (
                        word_box[2] <= word_box[0] or word_box[3] <= word_box[1]
                        or confidence < 0.75
                    ):
                        continue
                    word_y = center_y(word_box)
                    if abs(word_y - row_y) > tolerance_y:
                        continue
                    candidates.append((
                        abs(word_y - row_y), center_x(word_box),
                        word_box[2] - word_box[0], confidence,
                    ))
                if candidates:
                    # One reading per row prevents repeated tokens in a cell from
                    # giving a single row extra weight in the geometric lane.
                    lane_center = header_centers.get(lane)
                    if lane_center is None:
                        _, x, width, confidence = min(candidates, key=lambda value: value[0])
                    else:
                        _, x, width, confidence = min(
                            candidates,
                            key=lambda value: abs(value[1] - lane_center) * 4.0 + value[0],
                        )
                    matches.append((x, width, other_row, confidence))
            if not matches:
                continue

            tolerance_x = max(6.0, float(getattr(getattr(page, "rect", None), "width", 595.0)) * 0.012)
            clusters: list[list[tuple[float, float, int, float]]] = []
            for match in sorted(matches, key=lambda value: value[0]):
                if clusters and abs(match[0] - median(item[0] for item in clusters[-1])) <= tolerance_x:
                    clusters[-1].append(match)
                else:
                    clusters.append([match])
            best_cluster = max(
                clusters,
                key=lambda cluster: (len({item[2] for item in cluster}), sum(item[3] for item in cluster)),
            )
            if len({item[2] for item in best_cluster}) >= 2:
                lane_matches[lane] = best_cluster

        target_matches = lane_matches.get(column_index)
        if not target_matches:
            return None
        x_center = float(header_centers.get(
            column_index, median(item[0] for item in target_matches)
        ))
        median_width = float(median(item[1] for item in target_matches))
        left_matches = lane_matches.get(column_index - 1, [])
        right_matches = lane_matches.get(column_index + 1, [])
        if column_index in header_centers:
            lane_padding = max(3.0, median_width * 0.25)
            left, right = x_center - median_width / 2.0 - lane_padding, x_center + median_width / 2.0 + lane_padding
        elif left_matches:
            left = (float(median(item[0] for item in left_matches)) + x_center) / 2.0
        else:
            left = x_center - max(10.0, median_width * 1.5)
        if column_index in header_centers:
            pass
        elif right_matches:
            right = (x_center + float(median(item[0] for item in right_matches))) / 2.0
        else:
            right = x_center + max(10.0, median_width * 1.5)

        current_box = row_boxes[row_index]
        current_y = center_y(current_box)
        source_value = _clean_cell(rows[row_index][column_index]) if column_index < len(rows[row_index]) else ""
        source_tokens = set(re.findall(r"[a-z0-9]+", source_value.casefold()))
        target_words: list[tuple[tuple[float, ...], str, float]] = []
        lane_x_tolerance = max(24.0, median_width * 1.8)
        for word in items:
            word_tokens = set(re.findall(r"[a-z0-9]+", str(word.get("text", "")).casefold()))
            if not (word_tokens & source_tokens):
                continue
            try:
                word_box = tuple(float(word[key]) for key in ("x0", "y0", "x1", "y1"))
                confidence = float(word.get("confidence", 1.0))
            except (KeyError, TypeError, ValueError):
                continue
            if (
                word_box[2] <= word_box[0] or word_box[3] <= word_box[1]
                or abs(center_x(word_box) - x_center) > lane_x_tolerance
                or _bbox_overlap_ratio(word_box, tuple(float(value) for value in current_box)) < 0.10
            ):
                continue
            target_words.append((word_box, str(word.get("text", "")), confidence))
        target_word = max(
            target_words,
            key=lambda item: (
                bool(_is_numeric_token(item[1])), item[2],
                -abs(center_x(item[0]) - x_center), -center_y(item[0]),
            ),
            default=None,
        )
        if target_word is not None:
            target_box = target_word[0]
            target_y = center_y(target_box)
            y_padding = max(7.5, (float(target_box[3]) - float(target_box[1])) * 0.80)
            top, bottom = target_y - y_padding, target_y + y_padding
        else:
            previous = [center_y(box) for box in row_boxes[:row_index] if valid_box(box)]
            following = [center_y(box) for box in row_boxes[row_index + 1:] if valid_box(box)]
            if previous and following:
                top = (previous[-1] + current_y) / 2.0 + 0.25
                bottom = (current_y + following[0]) / 2.0 - 0.25
            else:
                inset = min(2.0, max(0.5, (float(current_box[3]) - float(current_box[1])) * 0.12))
                top, bottom = float(current_box[1]) + inset, float(current_box[3]) - inset

        rect = getattr(page, "rect", None)
        if rect is not None:
            left = max(float(getattr(rect, "x0", 0.0)), left)
            right = min(float(getattr(rect, "x1", getattr(rect, "width", right))), right)
            top = max(float(getattr(rect, "y0", 0.0)), top)
            bottom = min(float(getattr(rect, "y1", getattr(rect, "height", bottom))), bottom)
        if right <= left or bottom <= top or right - left > 160.0 or bottom - top > 45.0:
            return None
        return [round(left, 3), round(top, 3), round(right, 3), round(bottom, 3)]

    def _read_stamp_occluded_numeric_value(
        page: Any, table: dict[str, Any], row_index: int, column_index: int,
    ) -> dict[str, Any] | None:
        crop_bbox = _stamp_numeric_cell_crop_bbox(table, row_index, column_index, page)
        if crop_bbox is None:
            return None
        try:
            from backend.engine.ocr_adapter import recognize_stamp_occluded_numeric_crop

            reading = recognize_stamp_occluded_numeric_crop(page, crop_bbox)
        except Exception:
            return None
        if not isinstance(reading, dict):
            return None
        raw_text = _clean_cell(reading.get("text"))
        try:
            confidence = float(reading.get("confidence"))
        except (TypeError, ValueError):
            return None
        candidate = raw_text if _is_numeric_token(raw_text) else _ocr_numeric_recovery_candidate(raw_text)
        agreement_count = 1
        if candidate is None or confidence < 0.90:
            variant_candidates: dict[str, list[float]] = {}
            for variant in reading.get("variant_readings", []):
                if not isinstance(variant, dict):
                    continue
                variant_text = _clean_cell(variant.get("text"))
                variant_candidate = (
                    variant_text if _is_numeric_token(variant_text)
                    else _ocr_numeric_recovery_candidate(variant_text)
                )
                try:
                    variant_confidence = float(variant.get("confidence"))
                except (TypeError, ValueError):
                    continue
                if variant_candidate is not None and variant_confidence >= 0.55:
                    variant_candidates.setdefault(variant_candidate, []).append(variant_confidence)
            consensus = max(variant_candidates.items(), key=lambda item: len(item[1]), default=None)
            if consensus is None or len(consensus[1]) < 2:
                return None
            candidate = consensus[0]
            confidence = min(consensus[1])
            agreement_count = len(consensus[1])
        return {
            "text": candidate,
            "confidence": confidence,
            "crop_bbox": crop_bbox,
            "agreement_count": agreement_count,
        }

    def _annotate_colored_stamp_overlaps(page: Any, table: dict[str, Any]) -> None:
        """Flag source cells under possible colored seals on digital and OCR pages.

        Numeric crop re-reading and value clearing remain OCR-only. Native digital
        text is treated as authoritative and is never rewritten by this visual pass.
        """
        try:
            from backend.engine.ocr_adapter import get_page_stamp_regions
            stamp_regions = get_page_stamp_regions(page)
        except Exception:
            stamp_regions = []
        # OCRPageProxy exposes get_stamp_regions(); native PyMuPDF pages do not.
        # Test doubles may omit ocr_word_count while still modeling the OCR proxy
        # contract, so use the proxy capability rather than a numeric counter.
        is_ocr_page = callable(getattr(page, "get_stamp_regions", None))
        rows = table.get("rows")
        if not isinstance(rows, list) or not rows:
            return
        # Optional image analysis must never fail table extraction. Empty means
        # no candidate regions were found or rendering was unavailable.
        if not stamp_regions:
            return

        column_count = max(
            int(table.get("column_count") or 0),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        cell_boxes = table.get("cell_source_bboxes") or []
        row_boxes = table.get("row_source_bboxes") or []
        row_flags = table.setdefault("rows_need_review", [False] * len(rows))
        row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        cell_flags = table.setdefault(
            "cell_review_flags", [[False] * column_count for _ in rows]
        )
        issues = table.setdefault("review_issues", [])
        numeric_lane_columns: set[int] = set()
        for column_index in range(column_count):
            values = [
                _clean_cell(row[column_index])
                for row in rows
                if isinstance(row, (list, tuple))
                and column_index < len(row)
                and _clean_cell(row[column_index])
            ]
            numeric_count = sum(_is_numeric_token(value) for value in values)
            if len(values) >= 5 and numeric_count >= 4 and numeric_count / len(values) >= 0.70:
                numeric_lane_columns.add(column_index)

        for row_index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                continue
            for column_index in range(min(column_count, len(row))):
                cell_bbox = (
                    cell_boxes[row_index][column_index]
                    if row_index < len(cell_boxes)
                    and column_index < len(cell_boxes[row_index])
                    else None
                )
                if not isinstance(cell_bbox, (list, tuple)) or len(cell_bbox) != 4:
                    continue
                for stamp_bbox in stamp_regions:
                    try:
                        overlap = _bbox_overlap_ratio(
                            tuple(float(value) for value in cell_bbox),
                            tuple(float(value) for value in stamp_bbox),
                        )
                    except (TypeError, ValueError):
                        continue
                    if overlap < 0.20:
                        continue
                    raw_value = _clean_cell(row[column_index])
                    prior_numeric_recovery = next((
                        issue for issue in issues
                        if issue.get("code") == "ocr_numeric_confusable_normalized"
                        and issue.get("row_index") == row_index
                        and issue.get("column_index") == column_index
                    ), None)
                    prior_cell_issue = next((
                        issue for issue in issues
                        if issue.get("code") in {
                            "unexpected_text_in_numeric_lane",
                            "ocr_numeric_confusable_normalized",
                        }
                        and issue.get("row_index") == row_index
                        and issue.get("column_index") == column_index
                    ), None)
                    suspicious_text = (
                        bool(re.search(r"[A-Za-zÀ-ž]", raw_value))
                        or prior_numeric_recovery is not None
                    )
                    attempt_recovery = (
                        is_ocr_page
                        and column_index in numeric_lane_columns
                        and suspicious_text
                    )
                    recovered_reading = (
                        _read_stamp_occluded_numeric_value(page, table, row_index, column_index)
                        if attempt_recovery else None
                    )
                    cleared_value = attempt_recovery and recovered_reading is None
                    if attempt_recovery:
                        raw_value = str(
                            prior_numeric_recovery.get("raw_text")
                            if prior_numeric_recovery else raw_value
                        )
                        if isinstance(row, tuple):
                            row = list(row)
                            rows[row_index] = row
                        if recovered_reading is not None:
                            row[column_index] = recovered_reading["text"]
                        else:
                            row[column_index] = ""
                        if prior_numeric_recovery is not None and recovered_reading is None:
                            prior_numeric_recovery["superseded_by_stamp_review"] = True
                            prior_numeric_recovery["message"] = (
                                "Koreksi karakter OCR dibatalkan karena sel bertumpang-tindih dengan kemungkinan cap; "
                                "cocokkan nilai asli dengan PDF sumber."
                            )
                        elif prior_numeric_recovery is not None:
                            prior_numeric_recovery["superseded_by_stamp_reread"] = True
                            prior_numeric_recovery["message"] = (
                                f"Nilai terbaca ulang sebagai '{recovered_reading['text']}' setelah tinta cap dan garis "
                                "tabel ditekan; tetap cocokkan dengan PDF sumber."
                            )
                    while row_index >= len(cell_flags):
                        cell_flags.append([False] * column_count)
                    while len(cell_flags[row_index]) < column_count:
                        cell_flags[row_index].append(False)
                    cell_flags[row_index][column_index] = True
                    row_flags[row_index] = True
                    if "possible_colored_stamp_overlap" not in row_reasons[row_index]:
                        row_reasons[row_index].append("possible_colored_stamp_overlap")
                    stamp_issue = {
                        "code": "possible_colored_stamp_overlap",
                        "message": (
                            (
                                f"Kemungkinan cap menimpa sel. Crop sel dibaca ulang sebagai "
                                f"'{recovered_reading['text']}' (confidence {recovered_reading['confidence']:.0%}); "
                                f"OCR awal {raw_value!r} tetap tercatat. Cocokkan hasil dengan PDF sumber."
                            ) if recovered_reading is not None else
                            (
                                f"Kemungkinan cap berwarna menimpa sel pada lane angka; teks OCR {raw_value!r} "
                                "dikeluarkan dari nilai final dan disimpan di detail indikator. Cocokkan angka "
                                "asli dengan PDF sumber."
                            ) if cleared_value else
                            "Kemungkinan cap berwarna menimpa sel ini. Nilai OCR dipertahankan, tetapi cocokkan dengan PDF sumber."
                        ),
                        "row_index": row_index,
                        "column_index": column_index,
                        "value": raw_value,
                        "raw_ocr_value": raw_value,
                        "value_cleared": cleared_value,
                        "value_recovered": recovered_reading is not None,
                        "recovered_value": recovered_reading["text"] if recovered_reading else None,
                        "recovery_confidence": recovered_reading["confidence"] if recovered_reading else None,
                        "recovery_bbox": recovered_reading["crop_bbox"] if recovered_reading else None,
                        "source_bbox": list(cell_bbox),
                        "stamp_bbox": list(stamp_bbox),
                        "overlap_ratio": round(overlap, 4),
                    }
                    if attempt_recovery and prior_cell_issue is not None:
                        # The final cell value and its warning now describe the
                        # stamp-aware crop read. Replace the stale generic numeric
                        # lane warning so the UI does not imply that the recovered
                        # cell is still blank or still contains fused OCR text.
                        prior_cell_issue.clear()
                        prior_cell_issue.update(stamp_issue)
                        if not any(
                            issue.get("row_index") == row_index
                            and issue.get("code") == "unexpected_text_in_numeric_lane"
                            for issue in issues
                        ):
                            row_reasons[row_index] = [
                                reason for reason in row_reasons[row_index]
                                if reason != "unexpected_text_in_numeric_lane"
                            ]
                    else:
                        issues.append(stamp_issue)
                    break

            # Some OCR reconstruction strategies publish row boxes but no cell boxes.
            # In that case, use overlapping OCR words to associate a stamp with a
            # numeric-dominant output column instead of silently skipping the row.
            row_cell_boxes = cell_boxes[row_index] if row_index < len(cell_boxes) else []
            missing_cell_columns = {
                column_index
                for column_index in range(min(column_count, len(row)))
                if column_index >= len(row_cell_boxes)
                or not isinstance(row_cell_boxes[column_index], (list, tuple))
                or len(row_cell_boxes[column_index]) != 4
            }
            if not missing_cell_columns:
                continue
            row_bbox = row_boxes[row_index] if row_index < len(row_boxes) else None
            if not isinstance(row_bbox, (list, tuple)) or len(row_bbox) != 4:
                continue
            for stamp_bbox in stamp_regions:
                try:
                    row_overlap = _bbox_overlap_ratio(
                        tuple(float(value) for value in row_bbox),
                        tuple(float(value) for value in stamp_bbox),
                    )
                except (TypeError, ValueError):
                    continue
                if row_overlap < 0.20:
                    continue

                stamp_tokens: set[str] = set()
                page_items = getattr(page, "items", None)
                if not isinstance(page_items, list):
                    page_items = []
                    get_text = getattr(page, "get_text", None)
                    if callable(get_text):
                        try:
                            for word in get_text("words") or []:
                                if isinstance(word, (list, tuple)) and len(word) >= 5:
                                    page_items.append({
                                        "x0": word[0], "y0": word[1],
                                        "x1": word[2], "y1": word[3],
                                        "text": word[4],
                                    })
                        except Exception:
                            page_items = []
                for word in page_items:
                    try:
                        if isinstance(word, Mapping):
                            word_bbox = tuple(float(word[key]) for key in ("x0", "y0", "x1", "y1"))
                            word_text = str(word.get("text", "")).strip()
                        else:
                            continue
                        in_stamp = _bbox_overlap_ratio(word_bbox, tuple(stamp_bbox)) >= 0.15
                        in_row = _bbox_overlap_ratio(word_bbox, tuple(row_bbox)) >= 0.15
                    except (KeyError, TypeError, ValueError):
                        continue
                    if in_stamp and in_row:
                        stamp_tokens.update(re.findall(r"[a-z0-9]+", word_text.casefold()))

                row_flags[row_index] = True
                if "possible_colored_stamp_overlap" not in row_reasons[row_index]:
                    row_reasons[row_index].append("possible_colored_stamp_overlap")
                matched_columns: set[int] = set()
                for column_index in numeric_lane_columns & missing_cell_columns:
                    if column_index >= len(row):
                        continue
                    raw_value = _clean_cell(row[column_index])
                    value_tokens = re.findall(r"[a-z0-9]+", raw_value.casefold())
                    compact_value = "".join(value_tokens)
                    stamp_matched_tokens = {
                        value_token for value_token in value_tokens
                        if value_token in stamp_tokens
                    }
                    word_match = bool(stamp_matched_tokens)
                    if not word_match:
                        continue
                    # A row-only fallback has no cell geometry. It may flag a
                    # candidate cell when stamp OCR words are present, but must
                    # not erase the entire value unless every token in that
                    # value is supported by words physically overlapping the
                    # stamp. This prevents a stamp token from deleting valid
                    # neighboring content that was grouped into the same cell.
                    all_value_tokens_are_stamp = bool(value_tokens) and (
                        len(stamp_matched_tokens) == len(value_tokens)
                    )
                    matched_columns.add(column_index)
                    prior_numeric_recovery = next((
                        issue for issue in issues
                        if issue.get("code") == "ocr_numeric_confusable_normalized"
                        and issue.get("row_index") == row_index
                        and issue.get("column_index") == column_index
                    ), None)
                    suspicious_text = (
                        bool(re.search(r"[A-Za-zÀ-ž]", raw_value))
                        or prior_numeric_recovery is not None
                    )
                    recovered_reading = (
                        _read_stamp_occluded_numeric_value(page, table, row_index, column_index)
                        if is_ocr_page and suspicious_text and all_value_tokens_are_stamp else None
                    )
                    cleared_value = (
                        is_ocr_page
                        and suspicious_text
                        and recovered_reading is None
                        and all_value_tokens_are_stamp
                    )
                    prior_cell_issue = next((
                        issue for issue in issues
                        if issue.get("code") in {
                            "unexpected_text_in_numeric_lane",
                            "ocr_numeric_confusable_normalized",
                        }
                        and issue.get("row_index") == row_index
                        and issue.get("column_index") == column_index
                    ), None)
                    if suspicious_text:
                        raw_value = str(
                            prior_numeric_recovery.get("raw_text")
                            if prior_numeric_recovery else raw_value
                        )
                        if isinstance(row, tuple):
                            row = list(row)
                            rows[row_index] = row
                        if recovered_reading is not None:
                            row[column_index] = recovered_reading["text"]
                        elif cleared_value:
                            row[column_index] = ""
                        # If only some tokens overlap the stamp, preserve the
                        # original cell text and expose the ambiguity for review.
                        if prior_numeric_recovery is not None and (cleared_value or recovered_reading is not None):
                            prior_numeric_recovery["superseded_by_stamp_review"] = recovered_reading is None
                            prior_numeric_recovery["message"] = (
                                (
                                    f"Crop sel dibaca ulang sebagai '{recovered_reading['text']}'; cocokkan nilai "
                                    "dengan PDF sumber."
                                ) if recovered_reading else
                                "Koreksi karakter OCR dibatalkan karena kata sumber bertumpang-tindih dengan kemungkinan cap; "
                                "cocokkan nilai asli dengan PDF sumber."
                            )
                    while row_index >= len(cell_flags):
                        cell_flags.append([False] * column_count)
                    while len(cell_flags[row_index]) < column_count:
                        cell_flags[row_index].append(False)
                    cell_flags[row_index][column_index] = True
                    stamp_issue = {
                        "code": "possible_colored_stamp_overlap",
                        "message": (
                            (
                                f"Crop numerik dibaca ulang sebagai '{recovered_reading['text']}' "
                                f"(confidence {recovered_reading['confidence']:.0%}); OCR awal {raw_value!r} "
                                "tetap tersimpan. Cocokkan dengan PDF sumber."
                            ) if recovered_reading else
                            f"Kata OCR pada area cap cocok dengan sel lane angka ({raw_value!r}); "
                            + (
                                "seluruh token didukung oleh OCR di area cap sehingga nilai dikeluarkan dari hasil dan "
                                "dipertahankan pada indikator. "
                                if cleared_value else
                                "hanya sebagian token terbukti berada di area cap; nilai dipertahankan utuh untuk mencegah "
                                "kehilangan data dan perlu diperiksa. "
                            )
                            + "Geometri sel tidak tersedia, jadi posisi sel ditautkan melalui baris dan kata OCR sumber."
                        ),
                        "row_index": row_index,
                        "column_index": column_index,
                        "value": raw_value,
                        "raw_ocr_value": raw_value,
                        "value_cleared": cleared_value,
                        "value_recovered": recovered_reading is not None,
                        "recovered_value": recovered_reading["text"] if recovered_reading else None,
                        "recovery_confidence": recovered_reading["confidence"] if recovered_reading else None,
                        "recovery_agreement_count": recovered_reading.get("agreement_count") if recovered_reading else None,
                        "recovery_bbox": recovered_reading["crop_bbox"] if recovered_reading else None,
                        "source_bbox": list(row_bbox),
                        "stamp_bbox": list(stamp_bbox),
                        "geometry_fallback": "row_and_overlapping_words",
                        "overlap_ratio": round(row_overlap, 4),
                    }
                    if suspicious_text and prior_cell_issue is not None:
                        prior_cell_issue.clear()
                        prior_cell_issue.update(stamp_issue)
                        if not any(
                            issue.get("row_index") == row_index
                            and issue.get("code") == "unexpected_text_in_numeric_lane"
                            for issue in issues
                        ):
                            row_reasons[row_index] = [
                                reason for reason in row_reasons[row_index]
                                if reason != "unexpected_text_in_numeric_lane"
                            ]
                    else:
                        issues.append(stamp_issue)

                if not matched_columns:
                    issues.append({
                        "code": "possible_colored_stamp_overlap",
                        "message": (
                            "Kemungkinan cap berwarna menimpa baris ini, tetapi kotak sel tidak tersedia dan "
                            "teks cap tidak dapat dipasangkan dengan satu lane secara aman; periksa seluruh baris."
                        ),
                        "row_index": row_index,
                        "source_bbox": list(row_bbox),
                        "stamp_bbox": list(stamp_bbox),
                        "geometry_fallback": "row_only",
                        "overlap_ratio": round(row_overlap, 4),
                    })
                break

        if any(issue.get("code") == "possible_colored_stamp_overlap" for issue in issues):
            table["review_required"] = True
            table["validation_status"] = "needs_review"

    def _clear_non_numeric_text_from_ocr_numeric_lanes(table: dict[str, Any]) -> None:
        """Keep alphabetic-only OCR noise out of statistically numeric scan cells.

        Original OCR text remains attached to a review issue. This does not infer a
        replacement digit and does not use a header name or fixed column index.
        """
        rows = table.get("rows")
        if not isinstance(rows, list) or len(rows) < 5:
            return
        column_count = max(
            int(table.get("column_count") or 0),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        numeric_columns: set[int] = set()
        for column_index in range(column_count):
            values = [
                _clean_cell(row[column_index])
                for row in rows
                if isinstance(row, (list, tuple))
                and column_index < len(row)
                and _clean_cell(row[column_index])
            ]
            numeric_count = sum(_is_numeric_token(value) for value in values)
            if len(values) >= 5 and numeric_count >= 4 and numeric_count / len(values) >= 0.70:
                numeric_columns.add(column_index)
        if not numeric_columns:
            return

        row_flags = table.setdefault("rows_need_review", [False] * len(rows))
        row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        cell_flags = table.setdefault(
            "cell_review_flags", [[False] * column_count for _ in rows]
        )
        issues = table.setdefault("review_issues", [])
        cell_boxes = table.get("cell_source_bboxes") or []
        row_boxes = table.get("row_source_bboxes") or []
        changed = False
        for row_index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                continue
            for column_index in numeric_columns:
                if column_index >= len(row):
                    continue
                raw_value = _clean_cell(row[column_index])
                if not re.fullmatch(r"[A-Za-zÀ-ž]+", raw_value):
                    continue
                if any(
                    issue.get("row_index") == row_index
                    and issue.get("column_index") == column_index
                    and issue.get("code") == "possible_colored_stamp_overlap"
                    for issue in issues
                ):
                    continue
                if isinstance(row, tuple):
                    row = list(row)
                    rows[row_index] = row
                row[column_index] = ""
                row_flags[row_index] = True
                if "nonnumeric_text_cleared_from_numeric_lane" not in row_reasons[row_index]:
                    row_reasons[row_index].append("nonnumeric_text_cleared_from_numeric_lane")
                while row_index >= len(cell_flags):
                    cell_flags.append([False] * column_count)
                while len(cell_flags[row_index]) < column_count:
                    cell_flags[row_index].append(False)
                cell_flags[row_index][column_index] = True
                bbox = (
                    cell_boxes[row_index][column_index]
                    if row_index < len(cell_boxes)
                    and column_index < len(cell_boxes[row_index])
                    else row_boxes[row_index] if row_index < len(row_boxes) else None
                )
                issues.append({
                    "code": "nonnumeric_text_cleared_from_numeric_lane",
                    "message": (
                        f"Teks OCR {raw_value!r} bukan angka pada lane yang secara konsisten numerik. "
                        "Sel dikosongkan tanpa menebak digit; teks mentah tersedia untuk pemeriksaan sumber."
                    ),
                    "row_index": row_index,
                    "column_index": column_index,
                    "raw_ocr_value": raw_value,
                    "value_cleared": True,
                    "source_bbox": list(bbox) if isinstance(bbox, (list, tuple)) else None,
                })
                changed = True
        if changed:
            table["review_required"] = True
            table["validation_status"] = "needs_review"

    def _parse_arithmetic_numeric_cell(value: Any) -> Decimal | None:
        """Parse an unambiguous OCR number for cross-row consistency checks."""
        text = _clean_cell(value).replace("−", "-").replace(" ", "")
        if not text or not re.fullmatch(r"[()+\-]?[\d,.]+[)]?", text):
            return None
        negative = text.startswith("(") and text.endswith(")")
        text = text.strip("()")
        if "," in text and "." not in text:
            groups = text.lstrip("+-").split(",")
            if len(groups) > 1 and all(len(group) == 3 for group in groups[1:]):
                text = text.replace(",", "")
            else:
                # A comma can mean either a decimal marker or digit grouping.
                # Leave that locale-sensitive representation for human review.
                return None
        elif "," in text and "." in text:
            text = text.replace(",", "")
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
        if negative:
            number = -abs(number)
        return number if number.is_finite() else None

    def _format_recovered_decimal(value: Decimal) -> str:
        normalized = value.normalize()
        if normalized == normalized.to_integral_value():
            return str(normalized.quantize(Decimal("1")))
        return format(normalized, "f")

    def _recover_missing_numeric_cells_from_repeated_table_arithmetic(
        table: dict[str, Any],
    ) -> None:
        """Recover a missing numeric cell only when other rows prove a stable formula.

        This discovers numeric column relationships from the table body rather than
        relying on column names or fixed layouts. The recovered value remains marked
        for review and is never created without a matching OCR/geometry warning.
        """
        rows = table.get("rows")
        if not isinstance(rows, list) or len(rows) < 8:
            return
        column_count = max(
            int(table.get("column_count") or 0),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        values = [
            [
                _parse_arithmetic_numeric_cell(row[column]) if column < len(row) else None
                for column in range(column_count)
            ]
            for row in rows
        ]
        relationships: list[dict[str, Any]] = []
        for left_column in range(column_count):
            for right_column in range(left_column + 1, column_count):
                for product_column in range(column_count):
                    if product_column in {left_column, right_column}:
                        continue
                    complete = [
                        row_index for row_index, row_values in enumerate(values)
                        if row_values[left_column] is not None
                        and row_values[right_column] is not None
                        and row_values[product_column] is not None
                    ]
                    if len(complete) < 8:
                        continue
                    supported = []
                    for row_index in complete:
                        expected = values[row_index][left_column] * values[row_index][right_column]
                        actual = values[row_index][product_column]
                        tolerance = max(Decimal("0.02"), abs(actual) * Decimal("0.0005"))
                        if abs(expected - actual) <= tolerance:
                            supported.append(row_index)
                    support_ratio = len(supported) / len(complete)
                    if len(supported) >= 8 and support_ratio >= 0.95:
                        relationships.append({
                            "left": left_column,
                            "right": right_column,
                            "product": product_column,
                            "supporting_rows": supported,
                            "complete_rows": len(complete),
                            "support_ratio": support_ratio,
                        })
        if not relationships:
            return

        issues = table.setdefault("review_issues", [])
        row_flags = table.setdefault("rows_need_review", [False] * len(rows))
        row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        cell_flags = table.setdefault(
            "cell_review_flags", [[False] * column_count for _ in rows]
        )
        recovered_any = False
        for row_index, row in enumerate(rows):
            if not isinstance(row, list):
                continue
            for target_column in range(min(column_count, len(row))):
                if _clean_cell(row[target_column]):
                    continue
                cell_issues = [
                    issue for issue in issues
                    if issue.get("row_index") == row_index
                    and issue.get("column_index") == target_column
                    and issue.get("code") in {
                        "possible_colored_stamp_overlap",
                        "possible_missing_numeric_cell",
                        "unexpected_text_in_numeric_lane",
                        "nonnumeric_text_cleared_from_numeric_lane",
                        "ocr_numeric_confusable_normalized",
                        "ocr_text_not_assigned_to_cell",
                    }
                ]
                if not cell_issues:
                    continue
                candidates: dict[Decimal, list[dict[str, Any]]] = {}
                for relationship in relationships:
                    left_column = relationship["left"]
                    right_column = relationship["right"]
                    product_column = relationship["product"]
                    if target_column not in {left_column, right_column, product_column}:
                        continue
                    if target_column == product_column:
                        left_value = values[row_index][left_column]
                        right_value = values[row_index][right_column]
                        if left_value is None or right_value is None:
                            continue
                        recovered = left_value * right_value
                    elif target_column == left_column:
                        other_value = values[row_index][right_column]
                        product_value = values[row_index][product_column]
                        if other_value in {None, Decimal(0)} or product_value is None:
                            continue
                        recovered = product_value / other_value
                    else:
                        other_value = values[row_index][left_column]
                        product_value = values[row_index][product_column]
                        if other_value in {None, Decimal(0)} or product_value is None:
                            continue
                        recovered = product_value / other_value
                    candidates.setdefault(recovered, []).append(relationship)
                if len(candidates) != 1:
                    continue
                recovered_value, evidence = next(iter(candidates.items()))
                # Zero-valued amount cells are often represented by a dash or a
                # blank in the source. Arithmetic alone cannot distinguish those
                # conventions, so preserve the missing cell for manual review.
                if recovered_value == 0:
                    continue
                # The formula must independently predict the same target from at
                # least one pair of observed inputs in this row.
                relationship = max(
                    evidence,
                    key=lambda item: (item["support_ratio"], len(item["supporting_rows"])),
                )
                recovered_text = _format_recovered_decimal(recovered_value)
                row[target_column] = recovered_text
                values[row_index][target_column] = recovered_value
                while len(row_flags) <= row_index:
                    row_flags.append(False)
                while len(row_reasons) <= row_index:
                    row_reasons.append([])
                while len(cell_flags) <= row_index:
                    cell_flags.append([False] * column_count)
                while len(cell_flags[row_index]) < column_count:
                    cell_flags[row_index].append(False)
                row_flags[row_index] = True
                cell_flags[row_index][target_column] = True
                reason = "numeric_value_recovered_from_repeated_table_relation"
                if reason not in row_reasons[row_index]:
                    row_reasons[row_index].append(reason)

                stale_numeric_issues = [
                    issue for issue in cell_issues
                    if issue.get("code") != "possible_colored_stamp_overlap"
                ]
                issue = next(
                    (item for item in cell_issues if item.get("code") == "possible_colored_stamp_overlap"),
                    cell_issues[0],
                )
                issue.update({
                    "message": (
                        f"Nilai kosong dipulihkan sebagai '{recovered_text}' dari relasi numerik "
                        f"yang berulang pada {len(relationship['supporting_rows'])}/"
                        f"{relationship['complete_rows']} baris pembanding. Nilai tetap perlu "
                        "dicocokkan dengan PDF sumber."
                    ),
                    "value_recovered": True,
                    "recovered_value": recovered_text,
                    "value_cleared": False,
                    "recovery_method": "repeated_table_arithmetic",
                    "recovery_columns": [
                        relationship["left"], relationship["right"], relationship["product"],
                    ],
                    "supporting_rows": len(relationship["supporting_rows"]),
                    "complete_rows": relationship["complete_rows"],
                    "support_ratio": round(relationship["support_ratio"], 4),
                })
                if issue.get("code") != "possible_colored_stamp_overlap":
                    issue["code"] = "numeric_value_recovered_from_repeated_table_relation"
                issues[:] = [item for item in issues if item not in stale_numeric_issues]
                if not any(
                    item.get("row_index") == row_index
                    and item.get("code") == "unexpected_text_in_numeric_lane"
                    for item in issues
                ):
                    row_reasons[row_index] = [
                        reason for reason in row_reasons[row_index]
                        if reason != "unexpected_text_in_numeric_lane"
                    ]
                recovered_any = True

        if recovered_any:
            table["review_required"] = True
            table["validation_status"] = "needs_review"

    return {
        "_normalize_confusable_numeric_ocr_cells": _normalize_confusable_numeric_ocr_cells,
        "_stamp_numeric_cell_crop_bbox": _stamp_numeric_cell_crop_bbox,
        "_stamp_numeric_crop_bbox_from_ocr_lanes": _stamp_numeric_crop_bbox_from_ocr_lanes,
        "_read_stamp_occluded_numeric_value": _read_stamp_occluded_numeric_value,
        "_annotate_colored_stamp_overlaps": _annotate_colored_stamp_overlaps,
        "_clear_non_numeric_text_from_ocr_numeric_lanes": _clear_non_numeric_text_from_ocr_numeric_lanes,
        "_parse_arithmetic_numeric_cell": _parse_arithmetic_numeric_cell,
        "_format_recovered_decimal": _format_recovered_decimal,
        "_recover_missing_numeric_cells_from_repeated_table_arithmetic": _recover_missing_numeric_cells_from_repeated_table_arithmetic,
    }
