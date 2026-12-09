"""Geometry-guided recovery of OCR headers and text lines missed inside tables.

The recovery logic uses header/row geometry, observed neighboring column lanes,
continuation text, and confidence-gated OCR crops. The module receives the
facade's live primitives through dependency injection, preserving established
compatibility and test monkeypatch points during this structural move.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any, Callable, Mapping


def build_ocr_text_recovery(helpers: Mapping[str, Any]) -> dict[str, Callable[..., Any]]:
    """Bind live geometry/text primitives to OCR text-line recovery."""
    _bbox_overlap_ratio = helpers['_bbox_overlap_ratio']
    _clean_cell = helpers['_clean_cell']
    _is_numeric_token = helpers['_is_numeric_token']
    # Optional injection keeps this module independently testable and avoids
    # coupling recovery tests to a live ONNX model. Production uses the adapter.
    injected_crop_reader = helpers.get('recognize_ocr_text_line_crop')
    injected_header_crop_reader = helpers.get('recognize_ocr_header_crop')

    def _valid_box(box: Any) -> tuple[float, float, float, float] | None:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            return None
        try:
            values = tuple(float(value) for value in box)
        except (TypeError, ValueError, OverflowError):
            return None
        if not all(math.isfinite(value) for value in values):
            return None
        x0, y0, x1, y1 = values
        if x1 <= x0 or y1 <= y0:
            return None
        return values  # type: ignore[return-value]

    def _read_ocr_crop(page: Any, bbox: list[float]) -> Any:
        reader = injected_crop_reader
        if not callable(reader):
            try:
                from backend.engine.ocr_adapter import recognize_ocr_text_line_crop
                reader = recognize_ocr_text_line_crop
            except Exception:
                return None
        try:
            return reader(page, bbox)
        except Exception:
            return None

    def _read_ocr_header_crop(
        page: Any, bbox: list[float], *, fast_accept: bool = False,
        expected_text: str | None = None,
    ) -> Any:
        """Use the header-specific multi-variant recognizer when available."""
        reader = injected_header_crop_reader
        use_native_reader = False
        if not callable(reader) and callable(injected_crop_reader):
            # Existing tests and integrations may inject the established crop
            # reader. Honour that explicit dependency rather than loading a model.
            reader = injected_crop_reader
        if not callable(reader):
            try:
                from backend.engine.ocr_adapter import recognize_ocr_header_crop
                reader = recognize_ocr_header_crop
                use_native_reader = True
            except Exception:
                # Compatibility with deployments that have not yet replaced the
                # adapter; the specialized V3 helper is installed with this patch.
                reader = None
        if not callable(reader):
            return _read_ocr_crop(page, bbox)
        try:
            if use_native_reader:
                return reader(
                    page, bbox, fast_accept=fast_accept,
                    expected_text=expected_text,
                )
            return reader(page, bbox)
        except Exception:
            return None

    def _select_header_candidate(reading: Any) -> tuple[str, float, int, bool]:
        """Accept strong single reads or corroborated agreement across variants.

        Agreement is evaluated without a header dictionary or expected-label
        vocabulary. The selected spelling always comes from an OCR result.
        """
        if not isinstance(reading, dict):
            return "", float("nan"), 0, False
        try:
            confidence = float(reading.get("confidence"))
        except (TypeError, ValueError, OverflowError):
            confidence = float("nan")
        text_value = _clean_cell(reading.get("text"))
        variants = reading.get("variant_readings")
        valid_variants: list[tuple[str, str, float]] = []
        if isinstance(variants, list):
            for variant in variants:
                if not isinstance(variant, dict):
                    continue
                text = _clean_cell(variant.get("text"))
                try:
                    score = float(variant.get("confidence"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if (
                    not text or not math.isfinite(score)
                    or not 0.0 <= score <= 1.0
                ):
                    continue
                normalized = re.sub(r"[^a-z0-9]+", "", text.casefold())
                if normalized:
                    valid_variants.append((normalized, text, score))
        if not text_value or not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            return "", confidence, 0, False
        groups: dict[str, list[tuple[str, float]]] = {}
        for normalized, text, score in valid_variants:
            groups.setdefault(normalized, []).append((text, score))
        best_group = max(
            groups.values(),
            key=lambda group: (len(group), sum(score for _, score in group) / len(group)),
        ) if groups else []
        top_normalized = re.sub(r"[^a-z0-9]+", "", text_value.casefold())
        top_group = groups.get(top_normalized, [])
        agreement_count = max(1, len(top_group)) if text_value else 0
        if confidence >= 0.90:
            return text_value, confidence, agreement_count, True
        if best_group:
            group_scores = [score for _, score in best_group]
            mean_score = sum(group_scores) / len(group_scores)
            if (
                len(best_group) >= 2
                and min(group_scores) >= 0.70
                and max(group_scores) >= 0.82
                and mean_score >= 0.78
            ):
                selected_text = max(best_group, key=lambda item: item[1])[0]
                return selected_text, max(group_scores), len(best_group), True
        return text_value, confidence, len(best_group), False

    def _recover_missing_ocr_header_from_geometry(page: Any, table: dict[str, Any]) -> None:
        """Recover blank headers and cautiously recheck weak raster-grid labels.

        The recovery requires an OCR page, a single header band, and populated
        data beneath the same column. It prefers the exact header-cell bbox. For
        raster-grid tables only, it can recover even when upstream omitted the
        blank structured header-cell record, using stable body-cell column
        boundaries plus the independently detected header-row band. Existing
        labels are revisited only when their source OCR confidence is low and a
        stronger crop result is corroborated. Labels are never inferred from
        neighboring header text.
        """
        if not getattr(page, "ocr_word_count", 0):
            return
        if table.get("table_role") not in (None, "line_items"):
            return
        if table.get("layout_type") in {"document_form", "document_metadata", "summary"}:
            return

        headers = table.get("headers")
        rows = table.get("rows")
        header_cells = table.get("header_cells")
        header_rows = table.get("header_rows")
        if not isinstance(headers, list) or not isinstance(rows, list):
            return
        if not headers or not rows:
            return
        # Empty physical header lanes may be absent from structured header_cells
        # because upstream serializers emit only text-bearing cells. Raster-grid
        # recovery can still use the indexed body-cell lanes plus header band.
        if not isinstance(header_cells, list):
            header_cells = []
            if table.get("detection_strategy") == "ocr_raster_grid":
                table["header_cells"] = header_cells
            else:
                return
        missing_header_indexes = [
            index for index, value in enumerate(headers) if not _clean_cell(value)
        ]
        raster_grid_candidate = table.get("detection_strategy") == "ocr_raster_grid"
        if not missing_header_indexes and not raster_grid_candidate:
            return
        diagnostics = table.setdefault("header_ocr_diagnostics", [])
        if not isinstance(diagnostics, list):
            diagnostics = []
            table["header_ocr_diagnostics"] = diagnostics
        if table.get("header_source") == "partial_observed_labels":
            # The source detector found label text in only part of the header
            # band. Do not invent labels or spend OCR passes over blank lanes;
            # body geometry can still locate and preserve every observed cell.
            for column_index in missing_header_indexes:
                if not any(
                    isinstance(item, dict)
                    and item.get("column_index") == column_index
                    and item.get("status") == "no_source_label_observed"
                    for item in diagnostics
                ):
                    diagnostics.append({
                        "column_index": column_index,
                        "status": "no_source_label_observed",
                        "recovery_policy": "preserve_blank_no_inference",
                    })
            table["header_completeness"] = "partial"
            table["header_recovery_policy"] = "preserve_unlabelled_source_columns"
            return
        # A blank slot in a multi-level header may be an intentional group/child
        # placeholder. Until the parent-child cell mapping is explicit, do not
        # rewrite that structure based on a single crop.
        if isinstance(header_rows, list) and len(header_rows) > 1:
            return

        header_band_boxes = table.get("header_source_bboxes") or []
        single_header_band = _valid_box(table.get("header_source_bbox"))
        if single_header_band is not None:
            header_band_boxes = [single_header_band]
        valid_header_bands = [box for box in (_valid_box(item) for item in header_band_boxes) if box]

        # Build a strict lookup for any explicit header-cell geometry. A missing
        # record is handled only by the constrained raster-grid fallback below;
        # no bbox is inferred from neighboring header text.
        cells_by_column: dict[int, dict[str, Any]] = {}
        for cell in header_cells:
            if not isinstance(cell, dict):
                continue
            try:
                cell_row = int(cell.get("row", 0))
                column = int(cell.get("column"))
                colspan = int(cell.get("colspan", 1) or 1)
                rowspan = int(cell.get("rowspan", 1) or 1)
            except (TypeError, ValueError, OverflowError):
                continue
            if cell_row == 0 and colspan == 1 and rowspan == 1 and 0 <= column < len(headers):
                cells_by_column[column] = cell

        existing_issues = table.get("review_issues")
        if not isinstance(existing_issues, list):
            existing_issues = []

        page_rect = getattr(page, "rect", None)
        page_box = _valid_box((
            getattr(page_rect, "x0", 0.0), getattr(page_rect, "y0", 0.0),
            getattr(page_rect, "x1", getattr(page_rect, "width", 0.0)),
            getattr(page_rect, "y1", getattr(page_rect, "height", 0.0)),
        ))

        def _original_header_confidence(box: tuple[float, float, float, float]) -> float | None:
            """Median confidence of OCR word boxes physically inside this header lane."""
            items = getattr(page, "items", None)
            if not isinstance(items, list):
                return None
            x0, y0, x1, y1 = box
            scores: list[float] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                item_box = _valid_box((
                    item.get("x0"), item.get("y0"), item.get("x1"), item.get("y1")
                ))
                if item_box is None:
                    continue
                center_x = (item_box[0] + item_box[2]) / 2.0
                center_y = (item_box[1] + item_box[3]) / 2.0
                if not (x0 <= center_x <= x1 and y0 <= center_y <= y1):
                    continue
                try:
                    score = float(item.get("confidence"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(score) and 0.0 <= score <= 1.0:
                    scores.append(score)
            return float(median(scores)) if scores else None

        def _body_geometry_header_box(column_index: int) -> tuple[float, float, float, float] | None:
            """Build a header crop box from stable raster-grid body lanes.

            Body cells provide only the vertical column boundaries; the y-range
            comes exclusively from the detected header band. This fallback is
            intentionally disabled for native text/line candidates, where cell
            boxes may describe text bounds rather than physical table columns.
            """
            if table.get("detection_strategy") != "ocr_raster_grid":
                return None
            if not valid_header_bands:
                return None
            body_cell_rows = table.get("cell_source_bboxes")
            if not isinstance(body_cell_rows, list):
                return None
            lane_boxes: list[tuple[float, float, float, float]] = []
            for body_row in body_cell_rows:
                if not isinstance(body_row, (list, tuple)) or column_index >= len(body_row):
                    continue
                candidate_box = _valid_box(body_row[column_index])
                if candidate_box is not None:
                    lane_boxes.append(candidate_box)
            # Two or more independent body rows are required to establish stable
            # physical column edges; the row-population check below is separate.
            if len(lane_boxes) < 2:
                return None
            left_edges = [box[0] for box in lane_boxes]
            right_edges = [box[2] for box in lane_boxes]
            x0 = float(median(left_edges))
            x1 = float(median(right_edges))
            width = x1 - x0
            if width < 20.0:
                return None
            edge_tolerance = max(2.0, width * 0.03)
            if max(abs(value - x0) for value in left_edges) > edge_tolerance:
                return None
            if max(abs(value - x1) for value in right_edges) > edge_tolerance:
                return None

            # A single-level table has one header band. Use its vertical extent,
            # not the body cell's y coordinates, to keep the crop on the header.
            band_y_ranges = [(band[1], band[3]) for band in valid_header_bands]
            y0 = float(min(item[0] for item in band_y_ranges))
            y1 = float(max(item[1] for item in band_y_ranges))
            if y1 - y0 < 5.0:
                return None
            return (x0, y0, x1, y1)

        for column_index, header in enumerate(headers):
            existing_header = _clean_cell(header)
            is_blank_header = not bool(existing_header)
            if not is_blank_header and not raster_grid_candidate:
                continue
            cell = cells_by_column.get(column_index)
            direct_cell_box = _valid_box(cell.get("source_bbox")) if cell else None
            cell_box = direct_cell_box
            geometry_source = "header_cell_source_bbox"
            if cell_box is None:
                cell_box = _body_geometry_header_box(column_index)
                geometry_source = "body_column_cells_plus_header_band"
            if cell_box is None:
                diagnostics.append({
                    "column_index": column_index,
                    "status": "skipped_no_usable_geometry",
                    "has_header_cell_record": cell is not None,
                    "detection_strategy": table.get("detection_strategy"),
                    "has_header_band": bool(valid_header_bands),
                })
                continue
            x0, y0, x1, y1 = cell_box
            width, height = x1 - x0, y1 - y0
            if width < 20.0 or height < 5.0:
                continue
            if page_box is not None:
                px0, py0, px1, py1 = page_box
                if x0 < px0 - 1.0 or y0 < py0 - 1.0 or x1 > px1 + 1.0 or y1 > py1 + 1.0:
                    continue
            if valid_header_bands:
                cell_area = max(1.0, width * height)
                overlap_area = 0.0
                for band in valid_header_bands:
                    bx0, by0, bx1, by1 = band
                    overlap_area = max(
                        overlap_area,
                        max(0.0, min(x1, bx1) - max(x0, bx0))
                        * max(0.0, min(y1, by1) - max(y0, by0)),
                    )
                overlap_ratio = overlap_area / cell_area
                if overlap_ratio < 0.70:
                    diagnostics.append({
                        "column_index": column_index,
                        "status": "skipped_header_band_overlap",
                        "overlap_ratio": round(overlap_ratio, 3),
                        "geometry_bbox": [round(value, 3) for value in cell_box],
                    })
                    continue

            original_header_confidence = None
            if not is_blank_header:
                original_header_confidence = _original_header_confidence(cell_box)
                if original_header_confidence is None:
                    diagnostics.append({
                        "column_index": column_index,
                        "status": "skipped_no_source_header_confidence",
                        "geometry_source": geometry_source,
                        "geometry_bbox": [round(value, 3) for value in cell_box],
                    })
                    continue
                if original_header_confidence >= 0.95:
                    diagnostics.append({
                        "column_index": column_index,
                        "status": "skipped_source_confidence_sufficient",
                        "source_confidence": round(original_header_confidence, 4),
                    })
                    continue

            # Require evidence that this is an active data column, not an
            # intentionally blank structural lane or a merged-cell placeholder.
            populated = sum(
                1 for row in rows
                if isinstance(row, (list, tuple))
                and column_index < len(row)
                and _clean_cell(row[column_index])
            )
            required_population = 1 if len(rows) == 1 else 2
            if populated < required_population:
                diagnostics.append({
                    "column_index": column_index,
                    "status": "skipped_insufficient_body_evidence",
                    "populated_rows": populated,
                    "required_rows": required_population,
                })
                continue

            # The adapter's line recognizer accepts crops up to 36 page points
            # high. Keep the crop within the header cell and remove border pixels.
            x_margin = min(1.25, max(0.35, width * 0.02))
            y_margin = min(1.25, max(0.35, height * 0.025))
            crop_x0 = x0 + x_margin
            crop_x1 = x1 - x_margin
            crop_y0 = y0 + y_margin
            crop_y1 = y1 - y_margin
            crop_height = crop_y1 - crop_y0
            if crop_height > 34.0:
                center_y = (crop_y0 + crop_y1) / 2.0
                crop_y0 = center_y - 17.0
                crop_y1 = center_y + 17.0
            if crop_x1 - crop_x0 < 20.0 or crop_x1 - crop_x0 > 800.0 or crop_y1 - crop_y0 < 5.0:
                continue
            crop_box = [round(value, 3) for value in (crop_x0, crop_y0, crop_x1, crop_y1)]

            # Avoid repeating an unsuccessful expensive crop if the same table
            # passes through more than one compatible validation stage.
            handled_codes = {
                "possible_missing_ocr_header",
                "possible_low_confidence_ocr_header",
                "ocr_header_corrected_from_crop",
            }
            already_attempted = any(
                isinstance(issue, dict)
                and issue.get("code") in handled_codes
                and issue.get("column_index") == column_index
                for issue in existing_issues
            )
            existing_evidence = table.get("header_ocr_data")
            if (
                not already_attempted
                and isinstance(existing_evidence, list)
                and column_index < len(existing_evidence)
                and isinstance(existing_evidence[column_index], dict)
                and existing_evidence[column_index].get("status") in {
                    "recovered_from_header_crop",
                    "source_header_verified_by_crop",
                    "rechecked_low_confidence_header",
                }
            ):
                already_attempted = True
            if already_attempted:
                diagnostics.append({
                    "column_index": column_index,
                    "status": "skipped_previous_low_confidence_attempt",
                })
                continue

            # Do not mutate tables until a geometrically supported header crop is eligible.
            review_flags = table.get("header_review_flags")
            if not isinstance(review_flags, list):
                review_flags = [False] * len(headers)
                table["header_review_flags"] = review_flags
            while len(review_flags) < len(headers):
                review_flags.append(False)
            issues = table.get("review_issues")
            if not isinstance(issues, list):
                issues = []
                table["review_issues"] = issues
            evidence = table.get("header_ocr_data")
            if not isinstance(evidence, list):
                evidence = [None] * len(headers)
                table["header_ocr_data"] = evidence
            while len(evidence) < len(headers):
                evidence.append(None)

            reading = _read_ocr_header_crop(
                page, crop_box, fast_accept=is_blank_header,
                expected_text=existing_header if not is_blank_header else None,
            )
            recovered, confidence, agreement_count, accepted = _select_header_candidate(reading)
            valid_confidence = math.isfinite(confidence) and 0.0 <= confidence <= 1.0
            variant_readings = (
                reading.get("variant_readings")
                if isinstance(reading, dict) and isinstance(reading.get("variant_readings"), list)
                else []
            )
            reader_status = reading.get("status") if isinstance(reading, dict) else None
            reader_error_type = reading.get("error_type") if isinstance(reading, dict) else None
            candidate_normalized = re.sub(r"[^a-z0-9]+", "", recovered.casefold())
            current_normalized = re.sub(r"[^a-z0-9]+", "", existing_header.casefold())
            candidate_matches_existing = bool(
                not is_blank_header and candidate_normalized
                and candidate_normalized == current_normalized
            )
            # Existing labels require stricter corroboration than empty labels:
            # do not overwrite a populated value based on a single merely-good
            # read. Require a very strong single read or three agreeing variants.
            strong_correction_evidence = bool(
                confidence >= 0.97 or (agreement_count >= 3 and confidence >= 0.86)
            )
            if not is_blank_header and candidate_matches_existing and accepted:
                evidence[column_index] = {
                    "raw_text": existing_header,
                    "recovered_text": recovered,
                    "confidence": confidence if valid_confidence else None,
                    "source_confidence": original_header_confidence,
                    "variant_readings": variant_readings,
                    "agreement_count": agreement_count,
                    "reader_status": reader_status,
                    "status": "source_header_verified_by_crop",
                    "crop_bbox": crop_box,
                }
                diagnostics.append({
                    "column_index": column_index,
                    "status": "verified_existing_header",
                    "current_text": existing_header,
                    "confidence": confidence if valid_confidence else None,
                    "source_confidence": original_header_confidence,
                    "agreement_count": agreement_count,
                    "variant_readings": variant_readings,
                    "crop_bbox": crop_box,
                })
                continue
            if not is_blank_header:
                accepted = bool(accepted and strong_correction_evidence)

            if accepted:
                previous_header = existing_header
                headers[column_index] = recovered
                if not isinstance(header_rows, list):
                    header_rows = []
                    table["header_rows"] = header_rows
                if not header_rows:
                    header_rows.append(list(headers))
                elif isinstance(header_rows[0], list):
                    while len(header_rows[0]) <= column_index:
                        header_rows[0].append("")
                    header_rows[0][column_index] = recovered
                if cell is None:
                    cell = {
                        "row": 0,
                        "column": column_index,
                        "text": recovered,
                        "rowspan": 1,
                        "colspan": 1,
                        "source_bbox": None,
                    }
                    header_cells.append(cell)
                    header_cells.sort(key=lambda item: (
                        int(item.get("row", 0)) if isinstance(item, dict) else 0,
                        int(item.get("column", 0)) if isinstance(item, dict) else 0,
                    ))
                    cells_by_column[column_index] = cell
                else:
                    cell["text"] = recovered
                cell["geometry_bbox"] = [round(value, 3) for value in cell_box]
                cell["geometry_source"] = geometry_source
                review_flags[column_index] = True
                evidence[column_index] = {
                    "raw_text": previous_header,
                    "recovered_text": recovered,
                    "confidence": confidence,
                    "source_confidence": original_header_confidence,
                    "source_bbox": [round(value, 3) for value in direct_cell_box] if direct_cell_box else None,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "geometry_source": geometry_source,
                    "crop_bbox": crop_box,
                    "variant_readings": variant_readings,
                    "agreement_count": agreement_count,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                    "status": "recovered_from_header_crop",
                }
                diagnostics.append({
                    "column_index": column_index,
                    "status": "recovered" if is_blank_header else "corrected_low_confidence_header",
                    "previous_text": previous_header or None,
                    "recovered_text": recovered,
                    "confidence": confidence,
                    "source_confidence": original_header_confidence,
                    "agreement_count": agreement_count,
                    "geometry_source": geometry_source,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "crop_bbox": crop_box,
                    "variant_readings": variant_readings,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                })
                issues.append({
                    "code": "ocr_header_recovered" if is_blank_header else "ocr_header_corrected_from_crop",
                    "message": (
                        f"Header dibaca ulang dari crop sel sumber "
                        f"(confidence {confidence:.0%}); cocokkan dengan PDF asli."
                    ),
                    "column_index": column_index,
                    "raw_ocr_value": previous_header,
                    "recovered_value": recovered,
                    "source_confidence": original_header_confidence,
                    "confidence": confidence,
                    "agreement_count": agreement_count,
                    "variant_readings": variant_readings,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                    "source_bbox": [round(value, 3) for value in direct_cell_box] if direct_cell_box else None,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "geometry_source": geometry_source,
                    "crop_bbox": crop_box,
                })
            else:
                review_flags[column_index] = True
                evidence[column_index] = {
                    "raw_text": existing_header,
                    "recovered_text": recovered or None,
                    "confidence": confidence if valid_confidence else None,
                    "source_confidence": original_header_confidence,
                    "source_bbox": [round(value, 3) for value in direct_cell_box] if direct_cell_box else None,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "geometry_source": geometry_source,
                    "crop_bbox": crop_box,
                    "variant_readings": variant_readings,
                    "agreement_count": agreement_count,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                    "status": "recovery_not_confident",
                }
                diagnostics.append({
                    "column_index": column_index,
                    "status": "ocr_not_confident_or_no_text" if is_blank_header else "retained_low_confidence_header",
                    "current_text": existing_header or None,
                    "candidate_text": recovered or None,
                    "confidence": confidence if valid_confidence else None,
                    "source_confidence": original_header_confidence,
                    "agreement_count": agreement_count,
                    "geometry_source": geometry_source,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "crop_bbox": crop_box,
                    "variant_readings": variant_readings,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                })
                issues.append({
                    "code": "possible_missing_ocr_header" if is_blank_header else "possible_low_confidence_ocr_header",
                    "message": (
                        "Geometri menunjukkan header pada sel ini, tetapi OCR crop "
                        "tidak cukup yakin; nilai header dipertahankan untuk pemeriksaan."
                    ),
                    "column_index": column_index,
                    "raw_ocr_value": existing_header,
                    "recovered_candidate": recovered or None,
                    "source_confidence": original_header_confidence,
                    "confidence": confidence if valid_confidence else None,
                    "agreement_count": agreement_count,
                    "source_bbox": [round(value, 3) for value in direct_cell_box] if direct_cell_box else None,
                    "geometry_bbox": [round(value, 3) for value in cell_box],
                    "geometry_source": geometry_source,
                    "crop_bbox": crop_box,
                    "variant_readings": variant_readings,
                    "reader_status": reader_status,
                    "reader_error_type": reader_error_type,
                })
            table["review_required"] = True
            table["validation_status"] = "needs_review"

    def _recover_missing_ocr_text_line_from_geometry(page: Any, table: dict[str, Any]) -> None:
        """Recover header labels first, then recover missed body text lines.

        Header recovery uses explicit header-cell geometry or stable raster-grid
        body-cell boundaries paired with the detected header band. The existing
        body-line recovery retains its original geometry/density gates and
        acceptance behavior.
        """
        _recover_missing_ocr_header_from_geometry(page, table)
        rows = table.get("rows")
        items = getattr(page, "items", None)
        row_boxes = table.get("row_source_bboxes") or []
        if not isinstance(rows, list) or not isinstance(items, list) or len(rows) < 3:
            return
        column_count = max(
            int(table.get("column_count") or 0),
            max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0),
        )
        if column_count < 3:
            return

        def valid_box(box: Any) -> bool:
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                return False
            try:
                x0, y0, x1, y1 = (float(value) for value in box)
            except (TypeError, ValueError):
                return False
            return x1 > x0 and y1 > y0

        def box_of(item: Any) -> tuple[float, float, float, float] | None:
            try:
                box = tuple(float(item[key]) for key in ("x0", "y0", "x1", "y1"))
            except (KeyError, TypeError, ValueError):
                return None
            return box if box[2] > box[0] and box[3] > box[1] else None

        def compact(value: Any) -> str:
            return "".join(re.findall(r"[a-z0-9]+", _clean_cell(value).casefold()))

        def token_set(value: Any) -> set[str]:
            return set(re.findall(r"[a-z0-9]+", _clean_cell(value).casefold()))

        def cell_token_count(value: Any) -> int:
            return len(re.findall(r"\S+", _clean_cell(value)))

        items_by_row: list[list[tuple[tuple[float, ...], Any]]] = []
        for row_index in range(len(rows)):
            row_items: list[tuple[tuple[float, ...], Any]] = []
            row_box = row_boxes[row_index] if row_index < len(row_boxes) else None
            if valid_box(row_box):
                normalized_row_box = tuple(float(value) for value in row_box)
                for item in items:
                    box = box_of(item)
                    if box is not None and _bbox_overlap_ratio(box, normalized_row_box) >= 0.10:
                        row_items.append((box, item))
            items_by_row.append(row_items)

        # Long, repeated cell text is inferred from the extracted rows themselves.
        # If multiple columns are similarly text-dense, the geometry is ambiguous.
        density: list[tuple[float, float, int]] = []
        for column_index in range(column_count):
            counts = [
                cell_token_count(row[column_index])
                for row in rows
                if isinstance(row, (list, tuple)) and column_index < len(row)
                and _clean_cell(row[column_index])
            ]
            if counts:
                density.append((sum(counts) / len(counts), float(median(counts)), column_index))
        density.sort(reverse=True)
        if not density:
            return
        mean_density, median_density, text_column = density[0]
        runner_up = density[1][0] if len(density) > 1 else 0.0
        if median_density < 3 or mean_density < max(3.0, runner_up * 1.5):
            return
        if text_column == 0 or text_column == column_count - 1:
            return

        numeric_lane_columns: set[int] = set()
        for column_index in range(text_column + 1, column_count):
            values = [
                _clean_cell(row[column_index])
                for row in rows
                if isinstance(row, (list, tuple)) and column_index < len(row)
                and _clean_cell(row[column_index])
            ]
            numeric_count = sum(_is_numeric_token(value) for value in values)
            if len(values) >= 5 and numeric_count >= 4 and numeric_count / len(values) >= 0.70:
                numeric_lane_columns.add(column_index)

        header_centers: dict[int, float] = {}
        header_boxes = table.get("header_source_bboxes") or []
        if not header_boxes and valid_box(table.get("header_source_bbox")):
            header_boxes = [table["header_source_bbox"]]
        for column_index, header in enumerate(table.get("headers") or []):
            header_tokens = token_set(header)
            if not header_tokens:
                continue
            matched: list[float] = []
            for item in items:
                item_tokens = token_set(item.get("text", ""))
                box = box_of(item)
                if not box or not (header_tokens & item_tokens):
                    continue
                if any(
                    valid_box(header_box)
                    and box[1] <= float(header_box[3]) + 2.0
                    and box[3] >= float(header_box[1]) - 2.0
                    for header_box in header_boxes
                ):
                    matched.append((box[0] + box[2]) / 2.0)
            if matched:
                header_centers[column_index] = float(median(matched))

        observed_lanes: dict[int, dict[int, tuple[float, ...]]] = {}
        for column_index in (text_column - 1, text_column + 1):
            lane_matches: dict[int, tuple[float, ...]] = {}
            for other_index, row in enumerate(rows):
                if (
                    other_index >= len(row_boxes)
                    or not valid_box(row_boxes[other_index])
                    or not isinstance(row, (list, tuple)) or column_index >= len(row)
                ):
                    continue
                expected = compact(row[column_index])
                if not expected:
                    continue
                row_box = tuple(float(value) for value in row_boxes[other_index])
                candidates: list[tuple[float, float, tuple[float, ...]]] = []
                for box, item in items_by_row[other_index]:
                    if compact(item.get("text", "")) != expected:
                        continue
                    center_x = (box[0] + box[2]) / 2.0
                    header_center = header_centers.get(column_index)
                    distance = abs(center_x - header_center) if header_center is not None else 0.0
                    candidates.append((distance, box[0], box))
                if candidates:
                    lane_matches[other_index] = min(candidates, key=lambda candidate: candidate[0])[2]
            observed_lanes[column_index] = lane_matches

        row_flags = table.setdefault("rows_need_review", [False] * len(rows))
        row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
        cell_flags = table.setdefault(
            "cell_review_flags", [[False] * column_count for _ in rows]
        )
        issues = table.setdefault("review_issues", [])
        changed = False

        for row_index, row in enumerate(rows):
            if (
                not isinstance(row, list) or text_column >= len(row)
                or row_index >= len(row_boxes) or not valid_box(row_boxes[row_index])
            ):
                continue
            existing_text = _clean_cell(row[text_column])
            existing_tokens = token_set(existing_text)
            if len(existing_tokens) < 2:
                continue

            left_boxes = [
                box for other_index, box in observed_lanes.get(text_column - 1, {}).items()
                if other_index != row_index
            ]
            right_boxes = [
                box for other_index, box in observed_lanes.get(text_column + 1, {}).items()
                if other_index != row_index
            ]
            if len(left_boxes) < 2 or len(right_boxes) < 2:
                continue
            left_edge = float(median(box[2] for box in left_boxes))
            right_edge = float(median(box[0] for box in right_boxes))
            if right_edge - left_edge < 40.0:
                continue
            # A small geometry margin avoids clipping glyph edges while staying
            # outside the neighboring observed lanes.
            margin = min(3.0, max(1.0, (right_edge - left_edge) * 0.005))
            text_left, text_right = left_edge + margin, right_edge - margin

            row_box = tuple(float(value) for value in row_boxes[row_index])
            row_items = items_by_row[row_index]
            if len(row_items) < 3:
                continue

            # Cluster observed words by baseline center, retaining boxes for a
            # tight local crop. OCR boxes from a single line may vary slightly in y.
            baselines: list[list[tuple[tuple[float, ...], Any]]] = []
            for entry in sorted(row_items, key=lambda pair: (pair[0][1] + pair[0][3]) / 2.0):
                center_y = (entry[0][1] + entry[0][3]) / 2.0
                if baselines:
                    prior_y = median((box[1] + box[3]) / 2.0 for box, _ in baselines[-1])
                else:
                    prior_y = None
                if prior_y is None or abs(center_y - prior_y) > 3.5:
                    baselines.append([entry])
                else:
                    baselines[-1].append(entry)

            for baseline_index, baseline in enumerate(baselines):
                centers = [(box[0] + box[2]) / 2.0 for box, _ in baseline]
                left_anchors = [entry for entry in baseline if (entry[0][0] + entry[0][2]) / 2.0 < text_left]
                right_anchors = [entry for entry in baseline if (entry[0][0] + entry[0][2]) / 2.0 > text_right]
                text_words = [
                    entry for entry in baseline
                    if text_left <= (entry[0][0] + entry[0][2]) / 2.0 <= text_right
                ]
                if len(centers) < 3 or not left_anchors or not right_anchors or text_words:
                    continue

                baseline_y = median((box[1] + box[3]) / 2.0 for box, _ in baseline)
                continuation_tokens: set[str] = set()
                for later_baseline in baselines[baseline_index + 1:]:
                    later_y = median((box[1] + box[3]) / 2.0 for box, _ in later_baseline)
                    if later_y <= baseline_y + 4.0:
                        continue
                    for box, item in later_baseline:
                        center_x = (box[0] + box[2]) / 2.0
                        if text_left <= center_x <= text_right:
                            continuation_tokens.update(token_set(item.get("text", "")))
                if len(existing_tokens & continuation_tokens) < min(2, len(existing_tokens)):
                    continue

                anchor_boxes = [box for box, _ in baseline]
                crop_box = [
                    round(text_left, 3),
                    max(row_box[1], min(box[1] for box in anchor_boxes) - 0.5),
                    round(text_right, 3),
                    min(row_box[3], max(box[3] for box in anchor_boxes) + 0.5),
                ]
                if crop_box[3] - crop_box[1] < 5.0:
                    continue

                try:
                    from backend.engine.ocr_adapter import recognize_ocr_text_line_crop

                    reading = recognize_ocr_text_line_crop(page, crop_box)
                except Exception:
                    reading = None
                recovered_line = _clean_cell(reading.get("text")) if isinstance(reading, dict) else ""
                try:
                    confidence = float(reading.get("confidence")) if isinstance(reading, dict) else 0.0
                except (TypeError, ValueError):
                    confidence = 0.0
                recovered_tokens = token_set(recovered_line)
                duplicate_ratio = (
                    len(recovered_tokens & existing_tokens) / len(recovered_tokens)
                    if recovered_tokens else 1.0
                )
                # v2.24: the same words read without their spaces
                # ("ROLLEDOATS" for "ROLLED OATS") are the existing line,
                # not a missed one.
                recovered_compact = compact(recovered_line)
                already_present = bool(recovered_compact) and recovered_compact in compact(existing_text)
                accepted = bool(
                    recovered_line and confidence >= 0.90 and duplicate_ratio < 0.70
                    and not already_present
                )
                raw_text = row[text_column]
                if accepted:
                    row[text_column] = _clean_cell(f"{recovered_line} {existing_text}")
                    changed = True

                    # The same missed baseline can also hide a value in a numeric
                    # lane next to the text column. Probe only blank, statistically
                    # numeric lanes whose x-position is independently observed in
                    # neighboring rows, and accept only a clean high-confidence
                    # single-number reading.
                    for numeric_column in sorted(numeric_lane_columns):
                        if numeric_column >= len(row) or _clean_cell(row[numeric_column]):
                            continue
                        numeric_lane = observed_lanes.get(numeric_column)
                        if not numeric_lane or len(numeric_lane) < 2:
                            continue
                        lane_boxes = list(numeric_lane.values())
                        lane_left = float(median(box[0] for box in lane_boxes))
                        lane_right = float(median(box[2] for box in lane_boxes))
                        if lane_right <= lane_left:
                            continue
                        lane_padding = min(1.5, max(0.5, (lane_right - lane_left) * 0.04))
                        numeric_crop = [
                            max(float(getattr(getattr(page, "rect", None), "x0", 0.0)), lane_left - lane_padding),
                            crop_box[1],
                            min(float(getattr(getattr(page, "rect", None), "x1", lane_right)), lane_right + lane_padding),
                            crop_box[3],
                        ]
                        try:
                            numeric_reading = recognize_ocr_text_line_crop(page, numeric_crop)
                        except Exception:
                            numeric_reading = None
                        if not isinstance(numeric_reading, dict):
                            continue
                        numeric_text = _clean_cell(numeric_reading.get("text"))
                        try:
                            numeric_confidence = float(numeric_reading.get("confidence"))
                        except (TypeError, ValueError):
                            continue
                        numeric_tokens = re.findall(
                            r"(?<![A-Za-z0-9])[-+]?\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9])",
                            numeric_text,
                        )
                        remainder = numeric_text
                        if len(numeric_tokens) == 1:
                            remainder = remainder.replace(numeric_tokens[0], "", 1)
                        if (
                            len(numeric_tokens) != 1 or numeric_confidence < 0.95
                            or re.search(r"[A-Za-z0-9]", remainder)
                            or not _is_numeric_token(numeric_tokens[0])
                        ):
                            continue
                        row[numeric_column] = numeric_tokens[0]
                        cell_flags[row_index][numeric_column] = True
                        numeric_reason = "ocr_numeric_cell_recovered"
                        if numeric_reason not in row_reasons[row_index]:
                            row_reasons[row_index].append(numeric_reason)
                        issues.append({
                            "code": numeric_reason,
                            "message": (
                                f"Nilai numerik kosong dibaca ulang dari crop kolom yang teramati "
                                f"(confidence {numeric_confidence:.0%}); cocokkan dengan PDF asli."
                            ),
                            "row_index": row_index,
                            "column_index": numeric_column,
                            "raw_ocr_value": "",
                            "recovered_value": numeric_tokens[0],
                            "confidence": numeric_confidence,
                            "source_bbox": row_box,
                            "crop_bbox": numeric_crop,
                        })
                        table["review_required"] = True
                        table["validation_status"] = "needs_review"

                while row_index >= len(cell_flags):
                    cell_flags.append([False] * column_count)
                while len(cell_flags[row_index]) < column_count:
                    cell_flags[row_index].append(False)
                row_flags[row_index] = True
                cell_flags[row_index][text_column] = True
                reason = "ocr_text_line_recovered" if accepted else "possible_missing_ocr_text_line"
                if reason not in row_reasons[row_index]:
                    row_reasons[row_index].append(reason)
                issues.append({
                    "code": reason,
                    "message": (
                        f"Baris teks yang terlewat dibaca ulang dari crop sumber (confidence {confidence:.0%}); "
                        "cocokkan dengan PDF asli."
                        if accepted else
                        "Geometri menunjukkan kemungkinan baris teks terlewat, tetapi crop OCR tidak cukup yakin; "
                        "teks yang sudah terbaca dipertahankan dan baris perlu diperiksa."
                    ),
                    "row_index": row_index,
                    "column_index": text_column,
                    "raw_ocr_value": raw_text,
                    "recovered_line": recovered_line or None,
                    "confidence": confidence if reading else None,
                    "source_bbox": row_box,
                    "crop_bbox": crop_box,
                })
                table["review_required"] = True
                table["validation_status"] = "needs_review"
                break

        if changed:
            table["row_count"] = len(rows)

    return {
        '_recover_missing_ocr_header_from_geometry': _recover_missing_ocr_header_from_geometry,
        '_recover_missing_ocr_text_line_from_geometry': _recover_missing_ocr_text_line_from_geometry,
    }
