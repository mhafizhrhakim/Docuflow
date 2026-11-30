"""Repeated-identifier OCR reconstruction and table-continuation reconciliation.

This module owns the geometric fallback that reconstructs item tables from
repeated identifier-led rows, plus the row-geometry checks used to reconcile
recovered candidates with existing tables. All document/OCR helpers are
injected from the compatibility facade so legacy monkeypatch points remain
active and extraction behavior stays unchanged during this structural move.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from statistics import median
from typing import Any, Callable, Mapping


def build_table_continuation(helpers: Mapping[str, Any]) -> dict[str, Callable[..., Any]]:
    """Bind live facade helpers to repeated-identifier recovery operations."""
    _bbox_overlap_ratio = helpers['_bbox_overlap_ratio']
    _bbox_union = helpers['_bbox_union']
    _clean_cell = helpers['_clean_cell']
    _estimate_ocr_column_x_slope = helpers['_estimate_ocr_column_x_slope']
    _is_item_identifier = helpers['_is_item_identifier']
    _is_numeric_geometry_token = helpers['_is_numeric_geometry_token']
    _is_numeric_token = helpers['_is_numeric_token']
    _is_probable_column_header_line = helpers['_is_probable_column_header_line']
    _is_repeated_identifier_data_line = helpers['_is_repeated_identifier_data_line']
    _ocr_header_label_quality = helpers['_ocr_header_label_quality']
    _split_run_at_column_boundaries = helpers['_split_run_at_column_boundaries']
    _merge_adjacent_header_fragments = helpers['_merge_adjacent_header_fragments']

    def _merge_adjacent_header_fragments(
        headers: list[str],
        primary_words_by_column: list[list[dict[str, Any]]],
        primary_line: dict[str, Any],
        lines: list[dict[str, Any]],
        lane_boundaries: list[float],
        page_width: float,
    ) -> tuple[list[str], list[list[list[float]]]]:
        """Attach short, x-aligned header fragments from neighboring baselines."""
        merged = list(headers)
        attached_boxes: list[list[list[float]]] = [[] for _ in headers]
        primary_spans = [
            (
                min(float(word["x0"]) for word in words),
                max(float(word["x1"]) for word in words),
            ) if words else None
            for words in primary_words_by_column
        ]
        primary_y = float(primary_line["y"])
        for line in sorted(lines, key=lambda item: float(item["y"])):
            delta = float(line["y"]) - primary_y
            if delta == 0 or delta < -14.0 or delta > 15.0 or abs(delta) < 2.5:
                continue
            if _is_repeated_identifier_data_line(line, lines, page_width):
                continue
            for run in line.get("runs", []):
                words = list(run.get("words", [])) or [run]
                for word in words:
                    text = _clean_cell(word.get("text", "")).strip(" _-:()")
                    if not text or len(text) > 24 or not (
                        re.search(r"[A-Za-zÀ-ž]", text)
                        # A unit/currency sub-label such as "(%)" or "°C" names
                        # the column's unit even without letters.
                        or re.fullmatch(r"\(?\s*[%‰°$€£¥#№]+\s*\)?", text)
                    ):
                        continue
                    if _is_numeric_token(text):
                        continue
                    center = (float(word["x0"]) + float(word["x1"])) / 2.0
                    column = bisect_right(lane_boundaries, center)
                    if column >= len(merged) or not merged[column] or not primary_spans[column]:
                        continue
                    primary_x0, primary_x1 = primary_spans[column]
                    fragment_x0, fragment_x1 = float(word["x0"]), float(word["x1"])
                    overlap = max(0.0, min(primary_x1, fragment_x1) - max(primary_x0, fragment_x0))
                    smaller_width = min(primary_x1 - primary_x0, fragment_x1 - fragment_x0)
                    if smaller_width <= 0 or overlap / smaller_width < 0.35:
                        continue
                    if re.search(rf"(?<!\w){re.escape(text)}(?!\w)", merged[column], re.IGNORECASE):
                        continue
                    merged[column] = (
                        f"{text} {merged[column]}" if delta < 0
                        else f"{merged[column]} ({text})"
                    )
                    attached_boxes[column].append([
                        round(float(word["x0"]), 2),
                        round(float(word["y0"]), 2),
                        round(float(word["x1"]), 2),
                        round(float(word["y1"]), 2),
                    ])
        return merged, attached_boxes

    def _extract_repeated_identifier_table(
        page: Any,
        lines: list[dict[str, Any]],
    ) -> tuple[dict[str, Any] | None, float | None]:
        """Recover OCR tables from repeated item rows when header anchoring fails.

        The fallback is geometric rather than vendor/schema-specific: it looks for
        several aligned rows that begin with a compact identifier and end in a
        repeated right-side numeric lane. Header labels are copied from positioned
        text immediately above the detected rows whenever the page contains them.
        """
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        if not lines or page_width <= 0 or page_height <= 0:
            return None, None

        candidates: list[dict[str, Any]] = []
        for line in lines:
            runs = sorted(line.get("runs", []), key=lambda item: float(item.get("x0", 0)))
            if len(runs) < 3:
                continue
            # The row identifier needs to be a standalone, compact run in the
            # left portion of the page, with descriptive content to its right.
            identifier_index = next((
                index for index, run in enumerate(runs[:-2])
                if float(run["x0"]) <= page_width * 0.42
                and _is_item_identifier(str(run.get("text", "")))
            ), None)
            if identifier_index is None:
                continue
            identifier = runs[identifier_index]
            identifier_text = _clean_cell(identifier.get("text", ""))
            right_numeric = [
                (index, run) for index, run in enumerate(runs[identifier_index + 2:], identifier_index + 2)
                if _is_numeric_geometry_token(_clean_cell(run.get("text", "")))
                and float(run["x0"]) >= max(page_width * 0.54, float(identifier["x0"]) + page_width * 0.32)
            ]
            if not right_numeric:
                continue
            quantity_index, quantity = max(right_numeric, key=lambda entry: float(entry[1]["x0"]))
            description_runs = [
                run for run in runs[identifier_index + 1:quantity_index]
                if re.search(r"[A-Za-zÀ-ž]", _clean_cell(run.get("text", "")))
            ]
            description = " ".join(_clean_cell(run.get("text", "")) for run in description_runs).strip()
            quantity_text = _clean_cell(quantity.get("text", ""))
            if not description or not quantity_text:
                continue
            candidates.append({
                "y": float(line["y"]),
                "line": line,
                "identifier": identifier,
                "identifier_text": identifier_text,
                "description_runs": description_runs,
                "description": re.sub(r"\s+", " ", description),
                "quantity": quantity,
                "quantity_text": quantity_text,
                "id_x": float(identifier["x0"]),
                "description_x": float(description_runs[0]["x0"]),
                "quantity_x": float(quantity["x0"]),
                "runs": runs,
            })

        if len(candidates) < 2:
            return None, None
        candidates.sort(key=lambda item: item["y"])
        repeated_x_slope = _estimate_ocr_column_x_slope(lines, page_width)

        # Split rows into local vertical groups so unrelated page text cannot join
        # a table. Page-scale limits are used because scanned pages are normalized
        # to PDF points before entering this function.
        groups: list[list[dict[str, Any]]] = []
        max_vertical_gap = max(30.0, min(48.0, page_height * 0.055))
        for candidate in candidates:
            if not groups:
                groups.append([candidate])
                continue
            previous = groups[-1][-1]
            aligned = (
                abs(candidate["id_x"] - previous["id_x"]) <= 18.0
                and abs(candidate["quantity_x"] - previous["quantity_x"]) <= 28.0
            )
            if candidate["y"] - previous["y"] <= max_vertical_gap and aligned:
                groups[-1].append(candidate)
            else:
                groups.append([candidate])

        # A valid sequence should contain multiple separate row identifiers and
        # consistently aligned first/last columns. Prefer the largest such group.
        viable: list[tuple[list[dict[str, Any]], list[dict[str, Any]], set[int]]] = []
        for group in groups:
            if len(group) < 2:
                continue
            unique_ids = {item["identifier_text"].casefold() for item in group}
            if len(unique_ids) < 2:
                continue
            reference_y = float(median(item["y"] for item in group))
            aligned_id_x = [
                item["id_x"] - repeated_x_slope * (item["y"] - reference_y)
                for item in group
            ]
            aligned_qty_x = [
                item["quantity_x"] - repeated_x_slope * (item["y"] - reference_y)
                for item in group
            ]
            id_x = float(median(aligned_id_x))
            qty_x = float(median(aligned_qty_x))
            aligned_rows = [
                item for item in group
                if abs(item["id_x"] - repeated_x_slope * (item["y"] - reference_y) - id_x) <= 12.0
                and abs(item["quantity_x"] - repeated_x_slope * (item["y"] - reference_y) - qty_x) <= 22.0
            ]
            if len(aligned_rows) >= 2:
                viable.append((aligned_rows, group, {id(item) for item in aligned_rows}))
        if not viable:
            return None, None
        _, rows_found, aligned_row_ids = max(
            viable,
            key=lambda candidate: (
                len(candidate[0]),
                candidate[0][-1]["y"] - candidate[0][0]["y"],
            ),
        )

        id_x = float(median(item["id_x"] for item in rows_found))
        qty_x = float(median(item["quantity_x"] for item in rows_found))
        if not id_x < qty_x:
            return None, None

        # A missing header must not collapse every interior lane into the
        # description. Recover lane starts from repeated OCR run positions. First
        # compensate for page skew using the same repeated-ID evidence as the
        # header-anchored path, then retain only starts observed on multiple rows.
        reference_y = float(median(item["y"] for item in rows_found))
        x_slope = repeated_x_slope
        lane_observations: list[tuple[float, int]] = []
        adjacent_value_lanes: list[tuple[float, float, int]] = []
        for row_index, row in enumerate(rows_found):
            for run in row["runs"]:
                normalized_x = float(run["x0"]) - x_slope * (float(row["y"]) - reference_y)
                lane_observations.append((normalized_x, row_index))
                words = sorted(run.get("words", []), key=lambda word: float(word["x0"]))
                if len(words) != 2:
                    continue
                numeric_words = [word for word in words if _is_numeric_token(str(word.get("text", "")))]
                text_words = [word for word in words if not _is_numeric_token(str(word.get("text", "")))]
                if len(numeric_words) != 1 or len(text_words) != 1:
                    continue
                numeric_word, text_word = numeric_words[0], text_words[0]
                numeric_x = float(numeric_word["x0"]) - x_slope * (float(row["y"]) - reference_y)
                text_x = float(text_word["x0"]) - x_slope * (float(row["y"]) - reference_y)
                # A repeated numeric lane followed by a separate compact text box
                # is geometric evidence of adjacent value columns. Keep this scoped
                # to the detected right-side numeric lane so ordinary description
                # text such as sizes and model numbers cannot create new columns.
                if (
                    numeric_x >= qty_x - 24.0
                    and numeric_x < text_x
                    and text_x - numeric_x <= 36.0
                    and float(numeric_word["x1"]) <= float(text_word["x0"])
                ):
                    lane_observations.extend([(numeric_x, row_index), (text_x, row_index)])
                    adjacent_value_lanes.append((numeric_x, text_x, row_index))

        clusters: list[list[tuple[float, int]]] = []
        for observation in sorted(lane_observations):
            if clusters and abs(observation[0] - median(item[0] for item in clusters[-1])) <= 9.0:
                clusters[-1].append(observation)
            else:
                clusters.append([observation])
        minimum_lane_rows = max(2, int(len(rows_found) * 0.25 + 0.999))
        supported_lanes = sorted(
            (
                float(median(x for x, _ in cluster)),
                {row_index for _, row_index in cluster},
            )
            for cluster in clusters
            if len({row_index for _, row_index in cluster}) >= minimum_lane_rows
        )
        lane_starts = [value for value, _ in supported_lanes]
        lane_support_rows = [row_indexes for _, row_indexes in supported_lanes]
        # The repeated row anchors establish the outer ID and quantity lanes. Add
        # those medians explicitly in case OCR jitter split their observations.
        if not lane_starts or abs(lane_starts[0] - id_x) > 12.0:
            lane_starts.insert(0, id_x)
            lane_support_rows.insert(0, set())
        else:
            lane_starts[0] = id_x
        if abs(lane_starts[-1] - qty_x) > 22.0:
            lane_starts.append(qty_x)
            lane_support_rows.append(set())
        else:
            lane_starts[-1] = qty_x
        ordered_lanes = sorted(zip(lane_starts, lane_support_rows), key=lambda item: item[0])
        retained_lanes: list[tuple[float, set[int]]] = []
        for value, supporting_rows in ordered_lanes:
            if not retained_lanes or value - retained_lanes[-1][0] >= 12.0:
                retained_lanes.append((value, supporting_rows))
                continue
            previous = retained_lanes[-1][0]
            paired_rows = {
                row_index
                for left_x, right_x, row_index in adjacent_value_lanes
                if abs(left_x - previous) <= 9.0 and abs(right_x - value) <= 9.0
            }
            if len(paired_rows) >= minimum_lane_rows:
                retained_lanes.append((value, supporting_rows))
        lane_starts = [value for value, _ in retained_lanes]
        if len(lane_starts) < 3:
            return None, None
        lane_boundaries = [
            (left + right) / 2.0
            for left, right in zip(lane_starts, lane_starts[1:])
        ]

        # Discover labels from the closest source-text baseline above the first row.
        # Word boxes are assigned to the data lanes using positional midpoints; a
        # small left-column bias keeps split labels such as "Line No." together.
        first_y = float(rows_found[0]["y"])
        # Parent-item descriptions may sit between a table header and its child
        # rows. Search a bounded fraction of the page instead of a fixed 42-point
        # band, then require the header labels to align with the repeated row lanes.
        header_search_band = min(page_height * 0.30, max(42.0, page_height * 0.30))
        prior_lines = [
            line for line in lines
            if 1.0 <= first_y - float(line["y"]) <= header_search_band
            and float(line.get("x1", 0)) >= qty_x - page_width * 0.035
            and float(line.get("x0", page_width)) <= id_x + page_width * 0.12
            and _is_probable_column_header_line(line)
            and not _is_repeated_identifier_data_line(line, lines, page_width)
        ]
        header_line = max(prior_lines, key=lambda item: float(item["y"])) if prior_lines else None
        header_bbox: list[float] | None = None
        header_words: list[dict[str, Any]] = []
        for run in (header_line or {}).get("runs", []):
            words = list(run.get("words", []))
            if words:
                header_words.extend(words)
            else:
                header_words.append(run)

        # Map header words to observed body lanes first. Multiple OCR fragments can
        # belong to one logical header cell (e.g. "Requested" + "Qty"). Grouping by
        # body lane keeps those fragments together and keeps nearby real columns
        # distinct. Coordinates are deskew-normalized to the body reference baseline.
        original_lane_starts = list(lane_starts)
        original_lane_boundaries = list(lane_boundaries)
        mapped_header_words: dict[int, list[dict[str, Any]]] = {}
        if header_line is not None and _ocr_header_label_quality(header_line) >= 0.60:
            header_y = float(header_line["y"])
            for word in sorted(header_words, key=lambda item: float(item.get("x0", 0))):
                text = _clean_cell(word.get("text", ""))
                if not text or _is_numeric_token(text):
                    continue
                center_x = (float(word.get("x0", 0)) + float(word.get("x1", 0))) / 2.0
                center_x -= x_slope * (header_y - reference_y)
                body_lane_index = bisect_right(original_lane_boundaries, center_x)
                mapped_header_words.setdefault(body_lane_index, []).append(word)

        candidate_groups = [
            (lane_index, words)
            for lane_index, words in sorted(mapped_header_words.items())
            if words
        ]
        header_group_starts: list[float] = []
        if len(candidate_groups) >= 3:
            header_group_starts = [
                min(float(word.get("x0", 0)) for word in words)
                - x_slope * (float(header_line["y"]) - reference_y)
                for _lane_index, words in candidate_groups
            ]
            grouped_boundaries = [
                (left + right) / 2.0
                for left, right in zip(header_group_starts, header_group_starts[1:])
            ]
            if all(right - left >= 8.0 for left, right in zip(header_group_starts, header_group_starts[1:])):
                supported_rows = 0
                for row in rows_found:
                    occupied = {
                        bisect_right(
                            grouped_boundaries,
                            (float(run["x0"]) + float(run["x1"])) / 2.0
                            - x_slope * (float(row["y"]) - reference_y),
                        )
                        for run in row["runs"]
                    }
                    if len(occupied) >= min(3, len(header_group_starts)):
                        supported_rows += 1
                if supported_rows >= min(2, len(rows_found)):
                    lane_starts = header_group_starts
                    lane_boundaries = grouped_boundaries
                    header_words_by_column = [list(words) for _index, words in candidate_groups]
                else:
                    header_words_by_column = [[] for _ in lane_starts]
            else:
                header_words_by_column = [[] for _ in lane_starts]
        else:
            header_words_by_column = [[] for _ in lane_starts]

        if not any(header_words_by_column):
            # Fall back to observed body lanes when the header cannot be mapped
            # confidently. This retains columns even when a heading is unreadable.
            lane_starts = original_lane_starts
            lane_boundaries = original_lane_boundaries
            header_words_by_column = [[] for _ in lane_starts]
            for word in header_words:
                text = _clean_cell(word.get("text", ""))
                if not text or _is_numeric_token(text):
                    continue
                center_x = (float(word.get("x0", 0)) + float(word.get("x1", 0))) / 2.0
                if header_line is not None:
                    center_x -= x_slope * (float(header_line["y"]) - reference_y)
                column = bisect_right(lane_boundaries, center_x)
                header_words_by_column[column].append(word)

        headers = [
            re.sub(
                r"\s+", " ",
                " ".join(_clean_cell(word.get("text", "")) for word in words),
            ).strip(" _-:|")
            for words in header_words_by_column
        ]
        if header_line is not None:
            headers, stacked_header_boxes_by_column = _merge_adjacent_header_fragments(
                headers,
                header_words_by_column,
                header_line,
                lines,
                lane_boundaries,
                page_width,
            )
        else:
            stacked_header_boxes_by_column = [[] for _ in headers]
        if not any(headers):
            # Do not invent a fixed schema when the scan has no readable header.
            # The rows remain source-linked, and an empty header signals uncertainty.
            headers = [""] * len(lane_starts)

        row_values: list[list[str]] = []
        row_bboxes: list[list[float]] = []
        cell_bboxes: list[list[list[float] | None]] = []
        rows_need_review: list[bool] = []
        row_review_reasons: list[list[str]] = []
        for row in rows_found:
            spans = row["runs"]
            cells: list[list[str]] = [[] for _ in lane_starts]
            cell_spans: list[list[dict[str, Any]]] = [[] for _ in lane_starts]
            for run in row["runs"]:
                pieces = _split_run_at_column_boundaries(run, lane_boundaries)
                for piece, column in pieces:
                    if column is None:
                        x = float(piece["x0"]) - x_slope * (float(row["y"]) - reference_y)
                        column = bisect_right(lane_boundaries, x)
                    cells[column].append(_clean_cell(piece.get("text", "")))
                    cell_spans[column].append(piece)
            row_values.append([
                re.sub(r"\s+", " ", " ".join(cell)).strip()
                for cell in cells
            ])
            cell_bboxes.append([
                [
                    round(min(float(run["x0"]) for run in cell_runs), 2),
                    round(min(float(run["y0"]) for run in cell_runs), 2),
                    round(max(float(run["x1"]) for run in cell_runs), 2),
                    round(max(float(run["y1"]) for run in cell_runs), 2),
                ] if cell_runs else None
                for cell_runs in cell_spans
            ])
            row_bboxes.append([
                round(min(float(run["x0"]) for run in spans), 2),
                round(min(float(run["y0"]) for run in spans), 2),
                round(max(float(run["x1"]) for run in spans), 2),
                round(max(float(run["y1"]) for run in spans), 2),
            ])
            is_aligned = id(row) in aligned_row_ids
            rows_need_review.append(not is_aligned)
            row_review_reasons.append([] if is_aligned else ["row_alignment_uncertain"])

        source_bbox = [
            round(min(id_x, min(float(row["x0"]) for row in prior_lines) if prior_lines else id_x), 2),
            round(header_bbox[1] if header_bbox else row_bboxes[0][1], 2),
            round(max(float(row["quantity"]["x1"]) for row in rows_found), 2),
            round(max(bbox[3] for bbox in row_bboxes), 2),
        ]
        header_distance = first_y - float(header_line["y"]) if header_line else None
        payload = {
            "table_index": 1,
            "table_role": "line_items",
            "layout_type": "item_table",
            "is_source_table": True,
            "headers": headers,
            "header_rows": [headers] if any(headers) else [],
            "header_cells": [
                {
                    "row": 0,
                    "column": index,
                    "text": label,
                    "rowspan": 1,
                    "colspan": 1,
                    "source_bbox": _bbox_union([
                        [
                            min(float(word["x0"]) for word in words),
                            min(float(word["y0"]) for word in words),
                            max(float(word["x1"]) for word in words),
                            max(float(word["y1"]) for word in words),
                        ] for words in [header_words_by_column[index]] if words
                    ] + stacked_header_boxes_by_column[index]),
                }
                for index, label in enumerate(headers) if label
            ],
            "header_detected": bool(any(headers)),
            "header_source": "detected_from_repeated_row_geometry" if any(headers) else "not_detected",
            "column_count": len(lane_starts),
            "row_count": len(row_values),
            "rows": row_values,
            "source_bbox": source_bbox,
            "header_source_bbox": header_bbox,
            "header_source_bboxes": [header_bbox] if header_bbox else [],
            "row_source_bboxes": row_bboxes,
            "cell_source_bboxes": cell_bboxes,
            "rows_need_review": rows_need_review,
            "row_review_reasons": row_review_reasons,
            "detection_strategy": "ocr_repeated_row_geometry",
            "summary_items": [],
            "metadata_items": [],
            "detection_confidence": round(min(0.91, 0.58 + len(row_values) * 0.035 + (0.08 if any(headers) else 0.0)), 2),
            "_header_distance": header_distance,
        }
        return payload, float(source_bbox[3])

    def _table_has_broken_numeric_row_sequence(table: dict[str, Any]) -> bool:
        """Return whether current OCR rows show a merge/gap pattern worth recovery."""
        identifiers: list[int] = []
        for row in table.get("rows", []):
            if not row:
                continue
            match = re.match(r"\s*(\d+)[.)]?\b", _clean_cell(row[0]))
            if match:
                identifiers.append(int(match.group(1)))
        if len(identifiers) < 4:
            return False
        return any(right <= left or right - left > 2 for left, right in zip(identifiers, identifiers[1:]))

    def _tables_share_recovered_row_geometry(
        existing: dict[str, Any],
        recovered: dict[str, Any],
        *,
        minimum_overlap: float = 0.55,
    ) -> bool:
        """Match two table candidates by their physical data-row regions.

        A recovered OCR candidate may contain only child item rows while an earlier
        geometry candidate includes a tall parent-description block and a narrow or
        incomplete table bbox. In that case the overall table bboxes can have low
        overlap even though the actual data rows occupy the same source locations.
        Requiring at least two recovered row boxes to overlap existing row boxes
        prevents unrelated neighbouring tables from being merged by page position
        alone.
        """
        existing_boxes = [
            tuple(float(value) for value in box)
            for box in (existing.get("row_source_bboxes") or [])
            if isinstance(box, (list, tuple)) and len(box) == 4
        ]
        recovered_boxes = [
            tuple(float(value) for value in box)
            for box in (recovered.get("row_source_bboxes") or [])
            if isinstance(box, (list, tuple)) and len(box) == 4
        ]
        if len(existing_boxes) < 2 or len(recovered_boxes) < 2:
            return False

        matched_rows = 0
        for recovered_box in recovered_boxes:
            best_overlap = max(
                (_bbox_overlap_ratio(recovered_box, existing_box) for existing_box in existing_boxes),
                default=0.0,
            )
            if best_overlap >= minimum_overlap:
                matched_rows += 1
        return matched_rows >= min(2, len(recovered_boxes))

    return {
        '_merge_adjacent_header_fragments': _merge_adjacent_header_fragments,
        '_extract_repeated_identifier_table': _extract_repeated_identifier_table,
        '_table_has_broken_numeric_row_sequence': _table_has_broken_numeric_row_sequence,
        '_tables_share_recovered_row_geometry': _tables_share_recovered_row_geometry,
    }
