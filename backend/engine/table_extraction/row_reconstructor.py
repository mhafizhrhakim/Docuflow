"""OCR row reconstruction strategies based on source geometry.

The functions in this module rebuild candidate item rows from OCR word boxes.
They do not decide whether a recovered candidate should replace the current
table; that acceptance policy remains in the page extraction orchestrator.
"""
from __future__ import annotations

from bisect import bisect_right
import logging
import re
from statistics import median
from typing import Any

from .text_utils import _clean_cell, _is_numeric_token

logger = logging.getLogger(__name__)


def _extract_ocr_rows_by_vertical_item_anchors(page: Any) -> dict[str, Any] | None:
    """Rebuild OCR item rows using vertically centered item-number anchors.

    On compact scanned tables, multiple wrapped description lines can share a
    visual baseline with text from the neighbouring row. This routine anchors
    each row to the numeric identifier in the left lane, uses the midpoints
    between adjacent identifiers as cell boundaries, then assigns each OCR
    word to the closest row band. It is only used for OCR-backed pages and is
    deliberately conservative: callers keep the current table if this returns
    too few rows or too little description text.
    """
    if not getattr(page, "ocr_word_count", 0):
        return None

    try:
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        raw_words = page.get_text("words", sort=True)
    except Exception:
        logger.exception("Unable to read OCR word anchors")
        return None

    if page_width <= 0 or page_height <= 0:
        return None

    words: list[dict[str, Any]] = []
    for raw in raw_words:
        if len(raw) < 5:
            continue
        text = _clean_cell(raw[4])
        if not text:
            continue
        try:
            x0, y0, x1, y1 = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        words.append({
            "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "cx": (x0 + x1) / 2.0, "cy": (y0 + y1) / 2.0,
            "text": text,
        })

    if len(words) < 12:
        return None

    # Numeric row identifiers in the left-side lane. The broad relative bounds
    # let page margins vary while avoiding digits inside the main description.
    id_pattern = re.compile(r"^(\d{1,3})[.)]?$")
    id_candidates: list[dict[str, Any]] = []
    for word in words:
        relative_x = word["cx"] / page_width
        relative_y = word["cy"] / page_height
        if not (0.10 <= relative_x <= 0.34 and 0.18 <= relative_y <= 0.91):
            continue
        match = id_pattern.fullmatch(word["text"].strip())
        if not match:
            continue
        copied = dict(word)
        copied["identifier"] = str(int(match.group(1)))
        id_candidates.append(copied)

    id_candidates.sort(key=lambda item: (item["cy"], item["x0"]))
    # Duplicate OCR boxes can occur around a printed digit. Collapse only boxes
    # at virtually the same vertical position, not separate repeated item IDs.
    identifiers: list[dict[str, Any]] = []
    for candidate in id_candidates:
        duplicate_index = next((
            i for i, previous in enumerate(identifiers)
            if abs(candidate["cy"] - previous["cy"]) <= max(3.0, page_height * 0.004)
            and abs(candidate["cx"] - previous["cx"]) <= page_width * 0.035
        ), None)
        if duplicate_index is None:
            identifiers.append(candidate)
        elif candidate["x1"] - candidate["x0"] > identifiers[duplicate_index]["x1"] - identifiers[duplicate_index]["x0"]:
            identifiers[duplicate_index] = candidate

    if len(identifiers) < 4:
        return None

    # Retain the largest cluster of vertically spaced identifiers. This drops
    # isolated digits in document metadata above or below the item table.
    max_gap = max(24.0, min(38.0, page_height * 0.045))
    clusters: list[list[dict[str, Any]]] = []
    for candidate in identifiers:
        if not clusters or candidate["cy"] - clusters[-1][-1]["cy"] > max_gap:
            clusters.append([candidate])
        else:
            clusters[-1].append(candidate)
    cluster = max(clusters, key=lambda group: (len(group), group[-1]["cy"] - group[0]["cy"]))
    if len(cluster) < 4:
        return None

    # Build row-cell vertical boundaries halfway between neighbouring item
    # numbers. This follows the scanned table's row rhythm, including wrapped
    # descriptions, instead of requiring a whole row to fit on one OCR baseline.
    centers = [float(item["cy"]) for item in cluster]
    if any(right <= left for left, right in zip(centers, centers[1:])):
        return None
    boundaries = [centers[0] - (centers[1] - centers[0]) / 2.0]
    boundaries.extend((left + right) / 2.0 for left, right in zip(centers, centers[1:]))
    boundaries.append(centers[-1] + (centers[-1] - centers[-2]) / 2.0)

    def is_qty_token(text: str) -> bool:
        clean = _clean_cell(text).strip()
        return bool(re.fullmatch(r"(?:\(?-?\d[\d,.]*\)?|[-–—])", clean))

    quantity_candidates = [
        word for word in words
        if word["x0"] >= page_width * 0.50
        and boundaries[0] <= word["cy"] <= boundaries[-1]
        and is_qty_token(word["text"])
    ]
    if len(quantity_candidates) < max(3, int(len(cluster) * 0.45)):
        return None

    # The rightmost repeated numeric lane is the quantity column for this
    # three-column OCR fallback. Only apply this helper when the detected
    # source header confirms a quantity-like final column (checked by caller).
    quantity_x = float(median(word["x0"] for word in quantity_candidates))
    identifier_right = float(median(item["x1"] for item in cluster))
    description_x_min = identifier_right + max(1.0, page_width * 0.004)
    description_x_max = quantity_x - max(2.0, page_width * 0.007)
    if description_x_max <= description_x_min:
        return None

    row_words: list[list[dict[str, Any]]] = [[] for _ in cluster]
    for word in words:
        if not (description_x_min <= word["x0"] < description_x_max):
            continue
        if not (boundaries[0] <= word["cy"] <= boundaries[-1]):
            continue
        row_index = bisect_right(boundaries, word["cy"]) - 1
        row_index = max(0, min(row_index, len(cluster) - 1))
        row_words[row_index].append(word)

    row_values: list[list[str]] = []
    row_bboxes: list[list[float]] = []
    for index, identifier in enumerate(cluster):
        # Sort by visual line, then left-to-right within each line.
        description_words = sorted(row_words[index], key=lambda item: (round(item["cy"], 1), item["x0"]))
        deduped: list[dict[str, Any]] = []
        for word in description_words:
            duplicate = any(
                word["text"].casefold() == previous["text"].casefold()
                and abs(word["cy"] - previous["cy"]) <= 2.0
                and abs(word["x0"] - previous["x0"]) <= 2.5
                for previous in deduped[-12:]
            )
            if not duplicate:
                deduped.append(word)
        description = re.sub(r"\s+", " ", " ".join(item["text"] for item in deduped)).strip()

        row_quantities = [
            word for word in quantity_candidates
            if boundaries[index] <= word["cy"] <= boundaries[index + 1]
        ]
        quantity = min(row_quantities, key=lambda item: abs(item["cy"] - centers[index])) if row_quantities else None
        quantity_text = _clean_cell(quantity["text"]) if quantity else ""
        row_values.append([identifier["identifier"], description, quantity_text])

        row_boxes = [identifier, *deduped]
        if quantity:
            row_boxes.append(quantity)
        row_bboxes.append([
            round(min(item["x0"] for item in row_boxes), 2),
            round(min(item["y0"] for item in row_boxes), 2),
            round(max(item["x1"] for item in row_boxes), 2),
            round(max(item["y1"] for item in row_boxes), 2),
        ])

    described_rows = sum(bool(row[1]) for row in row_values)
    if described_rows < max(3, int(len(row_values) * 0.70)):
        return None

    return {
        "rows": row_values,
        "row_bboxes": row_bboxes,
        "row_count": len(row_values),
        "source_bbox": [
            round(min(box[0] for box in row_bboxes), 2),
            round(min(box[1] for box in row_bboxes), 2),
            round(max(box[2] for box in row_bboxes), 2),
            round(max(box[3] for box in row_bboxes), 2),
        ],
        "recovery_strategy": "ocr_vertical_item_anchor_bands",
        "detection_confidence": round(min(0.90, 0.60 + len(row_values) * 0.012), 2),
    }



def _extract_ocr_rows_by_dynamic_identifier_anchors(
    page: Any,
    visual_lines: list[dict[str, Any]],
    current_headers: list[str] | None = None,
) -> dict[str, Any] | None:
    """Rebuild scan rows from a detected header line and a repeated ID lane.

    Unlike the legacy three-column recovery, this preserves every observed
    header lane. Row bands come from printed identifiers; text and values are
    assigned using their visual runs and the source header geometry.
    """
    try:
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        raw_words = page.get_text("words", sort=True)
    except Exception:
        logger.exception("Unable to read OCR words for dynamic identifier recovery")
        return None
    if page_width <= 0 or page_height <= 0:
        return None

    words: list[dict[str, Any]] = []
    for raw in raw_words:
        if len(raw) < 5:
            continue
        text = _clean_cell(raw[4]).strip()
        try:
            x0, y0, x1, y1 = (float(raw[i]) for i in range(4))
        except (TypeError, ValueError, OverflowError):
            continue
        if text and x1 > x0 and y1 > y0:
            words.append({"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "cy": (y0 + y1) / 2.0})
    if len(words) < 12:
        return None

    # Select the strongest numeric lane near the left side of the page, then
    # the largest vertically contiguous group in that lane. This is evidence
    # from the page, not a configured item-number column coordinate.
    numeric_id = re.compile(r"^(\d+)[.)]?$|^(\d+)$")
    candidates = [
        word for word in words
        if 0.015 <= word["x0"] / page_width <= 0.18
        and 0.12 <= word["cy"] / page_height <= 0.94
        and numeric_id.fullmatch(word["text"])
    ]
    if len(candidates) < 4:
        return None
    x_groups: list[list[dict[str, Any]]] = []
    for word in sorted(candidates, key=lambda item: item["x0"]):
        group = next((g for g in x_groups if abs(float(median(i["x0"] for i in g)) - word["x0"]) <= max(3.0, page_width * 0.015)), None)
        if group is None:
            x_groups.append([word])
        else:
            group.append(word)
    id_lane = max(x_groups, key=len)
    id_lane.sort(key=lambda item: item["cy"])
    y_clusters: list[list[dict[str, Any]]] = []
    row_gap_limit = max(26.0, min(58.0, page_height * 0.07))
    for word in id_lane:
        if not y_clusters or word["cy"] - y_clusters[-1][-1]["cy"] > row_gap_limit:
            y_clusters.append([word])
        else:
            y_clusters[-1].append(word)
    anchors = max(y_clusters, key=lambda group: (len(group), group[-1]["cy"] - group[0]["cy"]))
    deduped_anchors: list[dict[str, Any]] = []
    for word in anchors:
        if deduped_anchors and abs(word["cy"] - deduped_anchors[-1]["cy"]) <= max(3.0, page_height * 0.004):
            continue
        deduped_anchors.append(word)
    anchors = deduped_anchors
    if len(anchors) < 4:
        return None
    identifier_values = [
        int(re.fullmatch(r"(\d+)[.)]?", _clean_cell(item["text"])).group(1))
        for item in anchors
    ]
    identifier_steps = [right - left for left, right in zip(identifier_values, identifier_values[1:])]
    if (
        any(step <= 0 for step in identifier_steps)
        or sum(step in (1, 2) for step in identifier_steps) < max(3, int(len(identifier_steps) * 0.80))
    ):
        return None
    identifier_span = identifier_values[-1] - identifier_values[0] + 1
    if not (len(anchors) * 0.75 <= identifier_span <= len(anchors) * 1.5):
        return None

    first_y, last_y = anchors[0]["cy"], anchors[-1]["cy"]
    eligible_header_lines: list[dict[str, Any]] = []
    for line in visual_lines:
        distance = first_y - float(line["y"])
        if not (2.0 <= distance <= max(90.0, page_height * 0.16)):
            continue
        labels = [
            run for run in line.get("runs", [])
            if re.search(r"[A-Za-zÀ-ž]", _clean_cell(run.get("text", "")))
            and len(_clean_cell(run.get("text", ""))) <= 42
        ]
        if labels and len(labels) <= 16:
            eligible_header_lines.append({"line": line, "labels": labels, "distance": distance})
    header_candidates: list[tuple[float, list[dict[str, Any]]]] = []
    for entry in eligible_header_lines:
        nearby = [
            other for other in eligible_header_lines
            if abs(float(other["line"]["y"]) - float(entry["line"]["y"])) <= max(5.0, page_height * 0.01)
        ]
        combined: list[dict[str, Any]] = []
        for other in nearby:
            combined.extend(other["labels"])
        combined.sort(key=lambda run: float(run["x0"]))
        # A spaced or stacked header can split into separate OCR baselines;
        # merge only nearby runs above the first item anchor.
        deduped_runs: list[dict[str, Any]] = []
        for run in combined:
            if deduped_runs and abs(float(run["x0"]) - float(deduped_runs[-1]["x0"])) <= 2.5 and abs(float(run["y0"]) - float(deduped_runs[-1]["y0"])) <= max(5.0, page_height * 0.01):
                continue
            parts = run.get("words", [])
            header_tokens = _clean_cell(run.get("text", "")).split()
            current_header_tokens = {
                re.sub(r"[^a-z0-9]", "", _clean_cell(value).casefold())
                for value in (current_headers or []) if _clean_cell(value)
            }
            split_as_observed_columns = (
                len(header_tokens) >= 2
                and all(re.sub(r"[^a-z0-9]", "", token.casefold()) in current_header_tokens for token in header_tokens)
            )
            if split_as_observed_columns and len(parts) <= 1:
                # The OCR engine can return two adjacent, separately detected
                # header labels as one word box. Split the bbox proportionally
                # to the observed tokens; only do so when the existing
                # extraction independently detected each label as a column.
                x0, x1 = float(run["x0"]), float(run["x1"])
                total_chars = sum(len(token) for token in header_tokens)
                gap = max(1.0, (x1 - x0) * 0.15)
                usable = max(1.0, (x1 - x0) - gap * (len(header_tokens) - 1))
                cursor = x0
                parts = []
                for token in header_tokens:
                    width = usable * len(token) / max(1, total_chars)
                    parts.append({"text": token, "x0": cursor, "y0": float(run["y0"]), "x1": cursor + width, "y1": float(run["y1"])})
                    cursor += width + gap
            if split_as_observed_columns and len(parts) >= 2:
                deduped_runs.extend({
                    "text": _clean_cell(part["text"]), "x0": float(part["x0"]), "y0": float(part["y0"]),
                    "x1": float(part["x1"]), "y1": float(part["y1"]), "words": [part],
                } for part in parts)
            elif len(parts) > 1 and all(re.search(r"[A-Za-zÀ-ž]", _clean_cell(part.get("text", ""))) and len(_clean_cell(part.get("text", ""))) <= 24 for part in parts):
                deduped_runs.extend({
                    "text": _clean_cell(part["text"]), "x0": float(part["x0"]), "y0": float(part["y0"]),
                    "x1": float(part["x1"]), "y1": float(part["y1"]), "words": [part],
                } for part in parts)
            else:
                deduped_runs.append(run)
        if len(deduped_runs) < 3 or len(deduped_runs) > 16:
            continue
        score = len(deduped_runs) * 4.0 - float(entry["distance"]) * 0.025
        header_candidates.append((score, deduped_runs))
    if not header_candidates:
        return None
    _, header_runs = max(header_candidates, key=lambda item: item[0])
    header_runs = sorted(header_runs, key=lambda run: float(run["x0"]))
    headers = [re.sub(r"\s+", " ", _clean_cell(run["text"])).strip() for run in header_runs]
    lane_starts = [float(run["x0"]) for run in header_runs]
    if len(set(round(value, 1) for value in lane_starts)) != len(lane_starts):
        return None

    centers = [float(item["cy"]) for item in anchors]
    if any(right <= left for left, right in zip(centers, centers[1:])):
        return None
    anchor_heights = [max(1.0, float(item["y1"]) - float(item["y0"])) for item in anchors]
    anchor_line_y = [
        min((float(line["y"]) for line in visual_lines), key=lambda y: abs(y - center))
        for center in centers
    ]
    # Text between two identifier baselines is a continuation of the earlier
    # row. Use actual OCR baselines (rather than word-box centers) so the next
    # item's number and its description stay together.
    row_boundaries = [anchor_line_y[0] - max(2.0, anchor_heights[0] * 0.45)]
    row_boundaries.extend(anchor_line_y[1:])
    typical_gap = float(median([right - left for left, right in zip(anchor_line_y, anchor_line_y[1:])]))
    row_boundaries.append(anchor_line_y[-1] + max(anchor_heights[-1], typical_gap * 1.15))

    rows: list[list[str]] = []
    row_bboxes: list[list[float]] = []
    for row_index, anchor in enumerate(anchors):
        cells: list[list[str]] = [[] for _ in headers]
        used: list[dict[str, Any]] = []
        for line in visual_lines:
            for run in line.get("runs", []):
                run_words = [word for word in run.get("words", []) if word.get("text", "").strip()]
                if not run_words:
                    continue
                line_y = float(line["y"])
                text_column = min(range(len(lane_starts)), key=lambda col: abs(float(run["x0"]) - lane_starts[col]))
                if text_column <= 1:
                    if not (row_boundaries[row_index] <= line_y < row_boundaries[row_index + 1]):
                        continue
                else:
                    # Compact numeric/code/unit cells may be on a baseline
                    # slightly above or below the identifier/description.
                    # Assign those by nearest observed item baseline while
                    # keeping wrapped prose within the item-to-item band.
                    nearest_row = min(range(len(anchor_line_y)), key=lambda item: abs(line_y - anchor_line_y[item]))
                    if nearest_row != row_index or abs(line_y - anchor_line_y[row_index]) > max(10.0, typical_gap * 0.65):
                        continue
                combined_text = _clean_cell(run.get("text", "")).strip()
                quantity_column = next((
                    column for column, label in enumerate(headers)
                    if re.search(r"\b(?:qty|quantity)\b", re.sub(r"[^a-z]", "", label.casefold()))
                ), None)
                unit_column = next((
                    column for column, label in enumerate(headers)
                    if re.search(r"\b(?:unit|uom)\b", label, flags=re.IGNORECASE)
                ), None)
                combined_measure = re.fullmatch(r"([+-]?\d[\d,.]*)\s+([A-Za-zÀ-ž][A-Za-zÀ-ž0-9/.-]*)", combined_text)
                if (
                    combined_measure and quantity_column is not None and unit_column == quantity_column + 1
                    and float(run["x0"]) < lane_starts[unit_column] <= float(run["x1"]) + 1.0
                ):
                    cells[quantity_column].append(combined_measure.group(1))
                    cells[unit_column].append(combined_measure.group(2))
                    used.extend(run_words)
                    continue
                if len(run_words) == 1:
                    spaced = _clean_cell(run_words[0].get("text", "")).split()
                    if len(spaced) == 2 and _is_numeric_token(spaced[0]) and re.search(r"[A-Za-zÀ-ž]", spaced[1]):
                        source_word = run_words[0]
                        x0, x1 = float(source_word["x0"]), float(source_word["x1"])
                        geometrically_split = next((
                            column_index for column_index in range(len(lane_starts) - 1)
                            if lane_starts[column_index] <= x0 < lane_starts[column_index + 1] <= x1 + 1.0
                        ), None)
                        if geometrically_split is not None:
                            cells[geometrically_split].append(spaced[0])
                            cells[geometrically_split + 1].append(spaced[1])
                            used.append(source_word)
                            continue
                        gap = max(1.0, (x1 - x0) * 0.15)
                        part_width = max(1.0, (x1 - x0 - gap) / 2.0)
                        run_words = [
                            {"text": spaced[0], "x0": x0, "y0": float(source_word["y0"]), "x1": x0 + part_width, "y1": float(source_word["y1"])},
                            {"text": spaced[1], "x0": x0 + part_width + gap, "y0": float(source_word["y0"]), "x1": x1, "y1": float(source_word["y1"])},
                        ]
                column = text_column
                # A run can contain adjacent right-hand cells. Split it at
                # observed header lane starts only when its first token is
                # numeric and later token positions support separate lanes.
                for word in run_words:
                    word_cy = (float(word["y0"]) + float(word["y1"])) / 2.0
                    if abs(word_cy - float(anchor["cy"])) <= max(3.5, page_height * 0.004) and abs(float(word["x0"]) - float(anchor["x0"])) <= page_width * 0.025:
                        continue
                    word_column = column
                    nearest_column = min(range(len(lane_starts)), key=lambda col: abs(float(word["x0"]) - lane_starts[col]))
                    # Compact values from adjacent body lanes may be grouped
                    # into one OCR run, especially when a stamp or an over-wide
                    # neighboring word box touches them. Map a short token by
                    # its own x-position when it aligns with a non-description
                    # header lane; this applies to both numeric quantities and
                    # alphabetic units, while phrase-like description words stay
                    # attached to their parent run.
                    word_text = _clean_cell(word.get("text", "")).strip()
                    compact_lane_token = bool(
                        len(word_text) <= 12
                        and re.fullmatch(r"[A-Za-z0-9./%+_-]+", word_text)
                    )
                    if (
                        compact_lane_token
                        and nearest_column >= 2
                        and abs(float(word["x0"]) - lane_starts[nearest_column]) <= max(10.0, page_width * 0.025)
                    ):
                        word_column = nearest_column
                    cells[word_column].append(_clean_cell(word["text"]))
                    used.append(word)
        # The row identifier is taken from its own detected source token.
        identifier = _clean_cell(anchor["text"])
        cells[0].insert(0, identifier)
        row = [re.sub(r"\s+", " ", " ".join(cell)).strip() for cell in cells]
        rows.append(row)
        row_words = [anchor, *used]
        row_bboxes.append([
            round(min(float(word["x0"]) for word in row_words), 2),
            round(min(float(word["y0"]) for word in row_words), 2),
            round(max(float(word["x1"]) for word in row_words), 2),
            round(max(float(word["y1"]) for word in row_words), 2),
        ])

    described = sum(any(re.search(r"[A-Za-zÀ-ž]", value) for value in row[1:]) for row in rows)
    if described < max(3, int(len(rows) * 0.7)):
        return None
    header_bbox = [
        round(min(float(run["x0"]) for run in header_runs), 2),
        round(min(float(run["y0"]) for run in header_runs), 2),
        round(max(float(run["x1"]) for run in header_runs), 2),
        round(max(float(run["y1"]) for run in header_runs), 2),
    ]
    return {
        "headers": headers,
        "header_rows": [headers],
        "header_cells": [
            {"row": 0, "column": index, "text": label, "rowspan": 1, "colspan": 1,
             "source_bbox": [round(float(v), 2) for v in (run["x0"], run["y0"], run["x1"], run["y1"])]}
            for index, (label, run) in enumerate(zip(headers, header_runs))
        ],
        "rows": rows,
        "row_bboxes": row_bboxes,
        "row_count": len(rows),
        "source_bbox": [
            round(min(header_bbox[0], *(box[0] for box in row_bboxes)), 2),
            round(min(header_bbox[1], *(box[1] for box in row_bboxes)), 2),
            round(max(header_bbox[2], *(box[2] for box in row_bboxes)), 2),
            round(max(header_bbox[3], *(box[3] for box in row_bboxes)), 2),
        ],
        "header_source_bbox": header_bbox,
        "detection_confidence": 0.84,
        "row_recovery_strategy": "ocr_dynamic_identifier_header_lanes",
        "rows_need_review": [not any(re.search(r"[A-Za-zÀ-ž]", value) for value in row[1:]) for row in rows],
    }



_LEADING_ROW_NUMBER = re.compile(r"^\(?\d{1,3}[.)]?$")


def _leading_row_number_word(line: dict[str, Any]) -> dict[str, Any] | None:
    """Return the line's first word when it is a short item number.

    The number must come first on the line and be followed, after a clear
    gap, by text with letters; "2 sets" or "12.75 Bar" therefore never count.
    """
    words = sorted(
        (word for run in line.get("runs", []) for word in run.get("words", [])),
        key=lambda word: float(word.get("x0", 0.0)),
    )
    if len(words) < 2:
        return None
    first, following = words[0], words[1]
    if not _LEADING_ROW_NUMBER.match(str(first.get("text", "")).strip()):
        return None
    try:
        gap = float(following["x0"]) - float(first["x1"])
        height = max(1.0, float(first["y1"]) - float(first["y0"]))
    except (KeyError, TypeError, ValueError):
        return None
    if gap < 1.5 * height or not re.search(r"[A-Za-zÀ-ž]{2,}", str(following.get("text", ""))):
        return None
    return first


def _extract_ocr_rows_by_repeated_numeric_lanes(
    page: Any,
    visual_lines: list[dict[str, Any]],
    *,
    after_y: float = 0.0,
) -> dict[str, Any] | None:
    """Recover headerless OCR detail rows from repeated description/value lanes.

    This is a last-resort geometry path for pages where OCR sees the cells but
    neither item identifiers nor a usable header. It requires multiple nearby
    description lines and at least three numeric lanes repeated at the same x
    positions, which avoids treating isolated totals or metadata as item rows.
    """
    candidates: list[dict[str, Any]] = []
    for line in visual_lines:
        y = float(line.get("y", 0.0))
        if y <= after_y:
            continue
        words = [word for run in line.get("runs", []) for word in run.get("words", [])]
        # A short integer printed before the description ("1", "2.", "3)")
        # is the row's item number, not one of the value lanes. Counting it
        # as a value put it left of the description, so the whole row was
        # dropped (v2.38).
        row_number_word = _leading_row_number_word(line)
        numeric_words = [
            word for word in words
            if word is not row_number_word and _is_numeric_token(str(word.get("text", "")))
        ]
        if len(numeric_words) < 3:
            continue
        numeric_left = min(float(word["x0"]) for word in numeric_words)
        descriptions = [
            run for run in line.get("runs", [])
            if float(run.get("x0", 0.0)) < numeric_left
            and len(re.findall(r"[A-Za-zÀ-ž]+", str(run.get("text", "")))) >= 2
            and not _is_numeric_token(str(run.get("text", "")))
        ]
        if not descriptions:
            continue
        description = min(descriptions, key=lambda run: float(run["x0"]))
        if row_number_word is not None and float(row_number_word["x1"]) > float(description["x0"]):
            row_number_word = None
        candidates.append({
            "line": line,
            "description": description,
            "numeric_words": numeric_words,
            "row_number": row_number_word,
            "y": y,
        })

    if len(candidates) < 2:
        return None

    groups: list[list[dict[str, Any]]] = []
    for candidate in candidates:
        if groups:
            previous = groups[-1][-1]
            vertical_gap = candidate["y"] - previous["y"]
            same_description_lane = abs(
                float(candidate["description"]["x0"])
                - float(previous["description"]["x0"])
            ) <= 14.0
            if 0 < vertical_gap <= 34.0 and same_description_lane:
                groups[-1].append(candidate)
                continue
        groups.append([candidate])

    valid_groups: list[tuple[int, list[dict[str, Any]], list[float]]] = []
    for group in groups:
        if len(group) < 2:
            continue
        clusters: list[list[float]] = []
        for candidate in group:
            for word in sorted(candidate["numeric_words"], key=lambda item: float(item["x0"])):
                x = float(word["x0"])
                nearest = min(
                    range(len(clusters)),
                    key=lambda index: abs(median(clusters[index]) - x),
                    default=None,
                )
                if nearest is not None and abs(median(clusters[nearest]) - x) <= 12.0:
                    clusters[nearest].append(x)
                else:
                    clusters.append([x])
        lane_clusters = [
            cluster for cluster in clusters
            if len({
                index for index, candidate in enumerate(group)
                if any(abs(float(word["x0"]) - median(cluster)) <= 12.0
                       for word in candidate["numeric_words"])
            }) == len(group)
        ]
        lanes = sorted(float(median(cluster)) for cluster in lane_clusters)
        if len(lanes) < 3 or any(right - left < 18.0 for left, right in zip(lanes, lanes[1:])):
            continue
        if any(
            sum(
                min(abs(float(word["x0"]) - lane) for lane in lanes) <= 14.0
                for word in candidate["numeric_words"]
            ) < 3
            for candidate in group
        ):
            continue
        valid_groups.append((len(group), group, lanes))

    if not valid_groups:
        return None
    _count, group, lanes = max(valid_groups, key=lambda item: (item[0], len(item[2])))

    def lane_for(word: dict[str, Any]) -> int | None:
        index = min(range(len(lanes)), key=lambda value: abs(float(word["x0"]) - lanes[value]))
        return index if abs(float(word["x0"]) - lanes[index]) <= 14.0 else None

    boundaries = [(left + right) / 2.0 for left, right in zip(lanes, lanes[1:])]
    # Keep the item numbers as their own first column when most rows carry
    # one at the same x position.
    numbered = [candidate["row_number"] for candidate in group if candidate.get("row_number") is not None]
    number_lane: float | None = None
    if numbered and len(numbered) * 2 >= len(group):
        number_lane = float(median(float(word["x0"]) for word in numbered))
        if any(abs(float(word["x0"]) - number_lane) > 14.0 for word in numbered):
            number_lane = None
    lead = 1 if number_lane is not None else 0
    rows: list[list[str]] = []
    row_boxes: list[list[float]] = []
    cell_source_bboxes: list[list[list[float] | None]] = []

    def _words_bbox(words: list[dict[str, Any]]) -> list[float] | None:
        """Return the union of source OCR word boxes without widening by guesswork."""
        valid: list[dict[str, Any]] = []
        for word in words:
            try:
                x0, y0, x1, y1 = (
                    float(word["x0"]), float(word["y0"]),
                    float(word["x1"]), float(word["y1"]),
                )
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if x1 > x0 and y1 > y0:
                valid.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1})
        if not valid:
            return None
        return [
            min(word["x0"] for word in valid),
            min(word["y0"] for word in valid),
            max(word["x1"] for word in valid),
            max(word["y1"] for word in valid),
        ]

    for candidate in group:
        description = candidate["description"]
        values = [str(description.get("text", "")).strip()] + [""] * len(lanes)
        description_words = list(description.get("words", []))
        included = list(description_words)
        lane_words: list[list[dict[str, Any]]] = [[] for _ in lanes]
        for word in candidate["numeric_words"]:
            index = lane_for(word)
            if index is not None:
                lane_words[index].append(word)
        for index, words in enumerate(lane_words):
            if not words:
                continue
            numeric_text = " ".join(str(word["text"]).strip() for word in sorted(words, key=lambda item: float(item["x0"])))
            values[index + 1] = numeric_text
            included.extend(words)
            # Attach a nearby textual measure (e.g. "sets") to the first
            # numeric lane using its observed boundary, never a unit list.
            if index == 0:
                right_bound = boundaries[0] if boundaries else float(words[0]["x1"]) + 18.0
                measure_words = [
                    measure_word
                    for run in candidate["line"].get("runs", [])
                    for measure_word in run.get("words", [])
                    if not _is_numeric_token(str(measure_word.get("text", "")))
                    and float(words[0]["x1"]) <= float(measure_word["x0"]) < right_bound
                ]
                if measure_words:
                    suffix = " ".join(str(word["text"]).strip() for word in sorted(measure_words, key=lambda item: float(item["x0"])))
                    values[index + 1] = f"{numeric_text} {suffix}".strip()
                    lane_words[index].extend(measure_words)
                    included.extend(measure_words)
        if sum(bool(value) for value in values) < 4:
            return None
        number_word = candidate.get("row_number") if lead else None
        if lead:
            values = [str(number_word.get("text", "")).strip() if number_word is not None else ""] + values
        rows.append(values)
        cell_boxes = ([_words_bbox([number_word]) if number_word is not None else None] if lead else []) + [
            _words_bbox(description_words)
        ] + [
            _words_bbox(words) for words in lane_words
        ]
        cell_source_bboxes.append(cell_boxes)
        valid_cell_boxes = [box for box in cell_boxes if box is not None]
        if not valid_cell_boxes:
            return None
        row_boxes.append([
            min(box[0] for box in valid_cell_boxes),
            min(box[1] for box in valid_cell_boxes),
            max(box[2] for box in valid_cell_boxes),
            max(box[3] for box in valid_cell_boxes),
        ])

    first_y = min(box[1] for box in row_boxes)
    header_labels: list[tuple[int, dict[str, Any]]] = []
    for line in visual_lines:
        for run in line.get("runs", []):
            text = str(run.get("text", "")).strip()
            y = (float(run.get("y0", 0.0)) + float(run.get("y1", 0.0))) / 2.0
            if not (0 < first_y - y <= 30.0) or len(text) > 40:
                continue
            if not re.search(r"[A-Za-zÀ-ž]", text) or any(
                _is_numeric_token(str(word.get("text", ""))) for word in run.get("words", [])
            ):
                continue
            if number_lane is not None and abs(float(run.get("x0", 0.0)) - number_lane) <= 14.0:
                header_labels.append((-1 - lead, run))
                continue
            for lane_index, lane in enumerate(lanes):
                if abs(float(run.get("x0", 0.0)) - lane) <= 24.0:
                    header_labels.append((lane_index, run))
                    break

    headers = [""] * (len(lanes) + 1 + lead)
    header_cells: list[dict[str, Any]] = []
    for lane_index, run in header_labels:
        column = lane_index + 1 + lead
        text = str(run.get("text", "")).strip()
        if headers[column] and text not in headers[column]:
            headers[column] = f"{headers[column]} {text}".strip()
        else:
            headers[column] = text
    for column, text in enumerate(headers):
        if not text:
            continue
        runs = [run for lane_index, run in header_labels if lane_index + 1 + lead == column]
        header_cells.append({
            "row": 0, "column": column, "text": text,
            "rowspan": 1, "colspan": 1,
            "source_bbox": [
                min(float(run["x0"]) for run in runs),
                min(float(run["y0"]) for run in runs),
                max(float(run["x1"]) for run in runs),
                max(float(run["y1"]) for run in runs),
            ] if runs else None,
        })

    source_index = getattr(page, "number", 0)
    header_bbox = None
    if header_labels:
        label_runs = [run for _lane_index, run in header_labels]
        header_bbox = [
            min(float(run["x0"]) for run in label_runs),
            min(float(run["y0"]) for run in label_runs),
            max(float(run["x1"]) for run in label_runs),
            max(float(run["y1"]) for run in label_runs),
        ]
    if rows:
        source_box = [
            min(box[0] for box in row_boxes),
            min([box[1] for box in row_boxes] + ([header_bbox[1]] if header_bbox else [])),
            max(box[2] for box in row_boxes),
            max(box[3] for box in row_boxes),
        ]
    else:
        return None

    observed_header_label_count = sum(bool(value) for value in headers)
    header_completeness = (
        "complete" if observed_header_label_count == len(headers)
        else "partial" if observed_header_label_count
        else "absent"
    )
    header_source_status = (
        "partial_observed_labels" if header_completeness == "partial"
        else "detected_labels" if header_completeness == "complete"
        else "unavailable"
    )
    header_issue = (
        {
            "code": "partial_header_labels_observed",
            "message": (
                "Sebagian label header terdeteksi dari sumber. Kolom yang tidak memiliki "
                "bukti label dibiarkan kosong dan tidak diberi nama hasil tebakan."
            ),
            "source_bbox": source_box,
            "observed_header_columns": [index for index, value in enumerate(headers) if value],
            "unlabeled_header_columns": [index for index, value in enumerate(headers) if not value],
        }
        if header_completeness == "partial"
        else {
            "code": "header_not_detected",
            "message": "Baris tabel ditemukan dari lane OCR yang berulang; label header tidak tersedia dan perlu diperiksa.",
            "source_bbox": source_box,
        }
    )

    return {
        "table_index": 1,
        "source_page": int(source_index) + 1,
        "table_role": "line_items",
        "layout_type": "item_table",
        "is_source_table": True,
        "headers": headers,
        "header_rows": [headers] if any(headers) else [],
        "header_cells": header_cells,
        "header_detected": header_completeness == "complete",
        "header_source": header_source_status,
        "header_completeness": header_completeness,
        "header_label_coverage": round(observed_header_label_count / max(1, len(headers)), 4),
        "column_count": len(headers),
        "row_count": len(rows),
        "rows": rows,
        "source_bbox": source_box,
        "header_source_bbox": header_bbox,
        "header_source_bboxes": [header_bbox] if header_bbox else [],
        "row_source_bboxes": row_boxes,
        "cell_source_bboxes": cell_source_bboxes,
        "cell_assignment_source": "observed_ocr_word_geometry",
        "cell_geometry_evidence": {
            "source": "union_of_assigned_ocr_word_boxes",
            "row_count": len(cell_source_bboxes),
            "column_count": len(headers),
            "available_cells": sum(
                box is not None for row in cell_source_bboxes for box in row
            ),
            "row_values_modified": False,
        },
        "cell_review_flags": [[True] * len(headers) for _ in rows],
        "rows_need_review": [True] * len(rows),
        "row_review_reasons": [["headerless_repeated_numeric_lanes"] for _ in rows],
        "review_required": True,
        "review_issues": [header_issue],
        "detection_strategy": "ocr_repeated_numeric_lanes",
        "row_recovery_strategy": "ocr_repeated_numeric_lanes",
        "detection_confidence": 0.62,
        "context_rows": [],
        "parent_item_context": None,
        "row_parent_links": [],
    }



def _extract_ocr_rows_by_quantity_anchors(
    page: Any,
    table: dict[str, Any],
) -> dict[str, Any] | None:
    """Rebuild OCR table rows using the repeated quantity-column lane.

    The geometry-header extractor can produce an overly short source bounding
    box when wrapped descriptions merge into neighbours. Do not use that box to
    restrict OCR searches: detect the item-number lane across the page, select
    the strongest repeated numeric lane to its right, then recover row bands
    from the shared vertical rhythm. Text is preserved as recognized by OCR.
    """
    try:
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        raw_words = page.get_text("words", sort=True)
    except Exception:
        logger.exception("Unable to read OCR words for quantity-anchor recovery")
        return None
    if page_width <= 0 or page_height <= 0:
        return None

    words: list[dict[str, Any]] = []
    for raw in raw_words:
        if len(raw) < 5:
            continue
        text = _clean_cell(raw[4]).strip()
        if not text:
            continue
        try:
            x0, y0, x1, y1 = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        words.append({
            "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "cx": cx, "cy_raw": cy, "cy": cy, "text": text,
            "page_x": cx / page_width,
            "page_y": cy / page_height,
        })
    if len(words) < 12:
        return None

    id_re = re.compile(r"^(\d{1,3})[.)]?$|^[-–—]$")
    numeric_re = re.compile(r"^(?:\(?-?\d[\d,.]*\)?|[-–—])$")

    # Item numbers live in the leftmost table lane. Ignore the page header and
    # footer initially, then choose the strongest vertically contiguous cluster.
    id_candidates = [
        word for word in words
        if 0.12 <= word["page_x"] <= 0.29
        and 0.10 <= word["page_y"] <= 0.93
        and id_re.fullmatch(word["text"])
        and word["text"].strip(".)-–—").isdigit()
    ]
    id_candidates.sort(key=lambda word: (word["cy_raw"], word["x0"]))
    id_clusters: list[list[dict[str, Any]]] = []
    id_cluster_gap = max(30.0, min(44.0, page_height * 0.05))
    for word in id_candidates:
        if not id_clusters or word["cy_raw"] - id_clusters[-1][-1]["cy_raw"] > id_cluster_gap:
            id_clusters.append([word])
        else:
            id_clusters[-1].append(word)
    if not id_clusters:
        return None
    id_cluster = max(id_clusters, key=lambda group: (len(group), group[-1]["cy_raw"] - group[0]["cy_raw"]))
    if len(id_cluster) < 4:
        return None

    # Collapse duplicated boxes in the number lane without collapsing separate
    # rows that happen to share a digit (e.g. items 11 and 12).
    deduped_ids: list[dict[str, Any]] = []
    for candidate in id_cluster:
        match_index = next((
            index for index, previous in enumerate(deduped_ids)
            if abs(candidate["cy_raw"] - previous["cy_raw"]) <= 2.5
            and abs(candidate["cx"] - previous["cx"]) <= page_width * 0.025
        ), None)
        if match_index is None:
            copied = dict(candidate)
            stripped = candidate["text"].strip()
            copied["identifier"] = str(int(stripped.rstrip(".)")))
            deduped_ids.append(copied)
        elif candidate["x1"] - candidate["x0"] > deduped_ids[match_index]["x1"] - deduped_ids[match_index]["x0"]:
            copied = dict(candidate)
            copied["identifier"] = str(int(candidate["text"].strip().rstrip(".)")))
            deduped_ids[match_index] = copied
    id_cluster = sorted(deduped_ids, key=lambda word: word["cy_raw"])
    if len(id_cluster) < 4:
        return None

    id_centers_raw = [word["cy_raw"] for word in id_cluster]
    typical_id_gap = float(median([
        gap for gap in (right - left for left, right in zip(id_centers_raw, id_centers_raw[1:]))
        if 3.0 <= gap <= 55.0
    ] or [page_height * 0.02]))
    # Use the observed item-number range to exclude document header/footer digits.
    row_y_min = id_centers_raw[0] - max(5.0, typical_id_gap * 0.65)
    row_y_max = id_centers_raw[-1] + max(5.0, typical_id_gap * 0.65)

    # Candidate quantities are to the right of the item-number lane. Find the
    # densest compact x-cluster rather than trusting source_bbox, which is often
    # clipped when the first table pass has merged rows.
    numeric_candidates = [
        word for word in words
        if 0.48 <= word["page_x"] <= 0.92
        and row_y_min <= word["cy_raw"] <= row_y_max
        and numeric_re.fullmatch(word["text"])
    ]
    if len(numeric_candidates) < 4:
        return None
    numeric_candidates.sort(key=lambda word: word["cx"])
    x_window = max(10.0, page_width * 0.028)
    best_group: list[dict[str, Any]] = []
    right = 0
    for left in range(len(numeric_candidates)):
        while right < len(numeric_candidates) and numeric_candidates[right]["cx"] - numeric_candidates[left]["cx"] <= x_window:
            right += 1
        group = numeric_candidates[left:right]
        # Prefer many distinct vertical anchors, with modest preference for
        # compact x grouping; this separates a printed quantity column from a
        # handwritten date or stamp further to the right.
        distinct_y: list[float] = []
        for item in sorted(group, key=lambda token: token["cy_raw"]):
            if not distinct_y or abs(item["cy_raw"] - distinct_y[-1]) > 2.6:
                distinct_y.append(item["cy_raw"])
        if (len(distinct_y), -((group[-1]["cx"] - group[0]["cx"]) if group else 1e6)) > (
            len({round(item["cy_raw"] / 2.6) for item in best_group}),
            -((best_group[-1]["cx"] - best_group[0]["cx"]) if best_group else 1e6),
        ):
            best_group = group
    if len(best_group) < 4:
        return None
    quantity_x = float(median(word["cx"] for word in best_group))
    lane_tolerance = max(8.0, page_width * 0.022)
    quantity_candidates = [
        word for word in numeric_candidates
        if abs(word["cx"] - quantity_x) <= lane_tolerance
    ]
    quantity_candidates.sort(key=lambda word: (word["cy_raw"], word["x0"]))

    # Estimate page skew from paired left identifiers and right quantities.
    # This makes their row centers comparable on lightly rotated scans.
    pair_slopes: list[float] = []
    unused_quantities = set(range(len(quantity_candidates)))
    pair_tolerance = max(4.0, min(12.0, typical_id_gap * 0.55))
    for identifier in id_cluster:
        choices = [
            (abs(quantity_candidates[index]["cy_raw"] - identifier["cy_raw"]), index)
            for index in unused_quantities
        ]
        if not choices:
            break
        distance, index = min(choices)
        quantity = quantity_candidates[index]
        dx = quantity["cx"] - identifier["cx"]
        if distance <= pair_tolerance and dx >= page_width * 0.30:
            slope = (quantity["cy_raw"] - identifier["cy_raw"]) / dx
            if abs(slope) <= 0.05:
                pair_slopes.append(slope)
                unused_quantities.remove(index)
    skew_slope = float(median(pair_slopes)) if len(pair_slopes) >= 3 else 0.0
    for word in words:
        word["cy"] = word["cy_raw"] - skew_slope * word["cx"]
    for word in id_cluster + quantity_candidates:
        word["cy"] = word["cy_raw"] - skew_slope * word["cx"]

    # De-duplicate overlapping boxes for the same quantity token.
    quantities: list[dict[str, Any]] = []
    for candidate in sorted(quantity_candidates, key=lambda word: word["cy"]):
        duplicate = next((
            previous for previous in reversed(quantities[-3:])
            if abs(candidate["cy"] - previous["cy"]) <= 2.6
            and abs(candidate["cx"] - previous["cx"]) <= lane_tolerance
        ), None)
        if duplicate is None:
            quantities.append(candidate)
        elif len(candidate["text"]) > len(duplicate["text"]):
            quantities[quantities.index(duplicate)] = candidate
    if len(quantities) < 4:
        return None

    qty_centers = [float(word["cy"]) for word in quantities]
    gaps = [right - left for left, right in zip(qty_centers, qty_centers[1:]) if 2.5 <= right - left <= 55.0]
    typical_qty_gap = float(median(gaps or [typical_id_gap]))
    # Keep the contiguous run of item rows. A genuine table has a repeated row
    # rhythm; stray stamp digits/header numbers are separated by larger gaps.
    max_cluster_gap = max(typical_qty_gap * 2.4, min(45.0, typical_qty_gap + 18.0))
    qty_clusters: list[list[dict[str, Any]]] = []
    for quantity in quantities:
        if not qty_clusters or quantity["cy"] - qty_clusters[-1][-1]["cy"] > max_cluster_gap:
            qty_clusters.append([quantity])
        else:
            qty_clusters[-1].append(quantity)
    qty_cluster = max(qty_clusters, key=lambda group: (len(group), group[-1]["cy"] - group[0]["cy"]))
    if len(qty_cluster) < 4:
        return None

    centers = [float(item["cy"]) for item in qty_cluster]
    if any(right <= left for left, right in zip(centers, centers[1:])):
        return None
    boundaries = [centers[0] - (centers[1] - centers[0]) / 2.0]
    boundaries.extend((left + right) / 2.0 for left, right in zip(centers, centers[1:]))
    boundaries.append(centers[-1] + (centers[-1] - centers[-2]) / 2.0)

    id_x_max = float(median(word["x1"] for word in id_cluster)) + max(2.0, page_width * 0.006)
    desc_x_max = quantity_x - max(3.0, page_width * 0.008)
    if desc_x_max <= id_x_max:
        return None
    # Use closest row-number anchors only when a number is actually detected;
    # never invent missing sequential IDs because source documents may skip IDs.
    row_values: list[list[str]] = []
    row_bboxes: list[list[float]] = []
    for index, quantity in enumerate(qty_cluster):
        top, bottom = boundaries[index], boundaries[index + 1]
        row_ids = [word for word in id_cluster if top <= word["cy"] <= bottom]
        identifier = ""
        if row_ids:
            closest_id = min(row_ids, key=lambda word: abs(word["cy"] - quantity["cy"]))
            identifier = closest_id["identifier"]

        desc_words = [
            word for word in words
            if id_x_max <= word["x0"] < desc_x_max
            and top <= word["cy"] <= bottom
            and word not in id_cluster
            and word not in qty_cluster
        ]
        desc_words.sort(key=lambda word: (round(word["cy"], 1), word["x0"]))
        deduped: list[dict[str, Any]] = []
        for word in desc_words:
            if any(
                word["text"].casefold() == previous["text"].casefold()
                and abs(word["cy"] - previous["cy"]) <= 2.0
                and abs(word["x0"] - previous["x0"]) <= 2.5
                for previous in deduped[-15:]
            ):
                continue
            deduped.append(word)
        description = re.sub(r"\s+", " ", " ".join(word["text"] for word in deduped)).strip()
        quantity_text = _clean_cell(quantity["text"]).strip()
        if not (identifier or description) or not quantity_text:
            continue
        row_values.append([identifier, description, quantity_text])
        row_words = [*deduped, quantity]
        if row_ids:
            row_words.extend(row_ids)
        row_bboxes.append([
            round(min(word["x0"] for word in row_words), 2),
            round(min(word["y0"] for word in row_words), 2),
            round(max(word["x1"] for word in row_words), 2),
            round(max(word["y1"] for word in row_words), 2),
        ])

    if len(row_values) < 4:
        return None
    described_rows = sum(bool(row[1]) for row in row_values)
    if described_rows < max(3, int(len(row_values) * 0.70)):
        return None

    return {
        "rows": row_values,
        "row_bboxes": row_bboxes,
        "row_count": len(row_values),
        "source_bbox": [
            round(min(box[0] for box in row_bboxes), 2),
            round(min(box[1] for box in row_bboxes), 2),
            round(max(box[2] for box in row_bboxes), 2),
            round(max(box[3] for box in row_bboxes), 2),
        ],
        "recovery_strategy": "ocr_quantity_anchor_bands",
        "skew_slope_correction": round(skew_slope, 5),
        "detection_confidence": round(min(0.92, 0.58 + len(row_values) * 0.014), 2),
    }



def _extract_ocr_rows_by_horizontal_rules(
    page: Any,
    table: dict[str, Any],
) -> dict[str, Any] | None:
    """Rebuild a ruled OCR table using detected horizontal cell boundaries.

    This fallback is intentionally used only for OCR pages with an observed
    quantity heading and a strong set of nearly-horizontal rules. It assigns
    words to each physical row band before joining wrapped description lines,
    so text from adjacent products cannot be merged merely because the OCR
    baselines or quantity anchors were imperfect.
    """
    if not getattr(page, "ocr_word_count", 0):
        return None

    headers = [_clean_cell(value) for value in table.get("headers", [])]
    if len(headers) < 3 or not re.search(
        r"\b(?:qty|quantity)\b", headers[-1], flags=re.IGNORECASE
    ):
        return None

    try:
        import cv2
        import numpy as np
        import pymupdf

        from backend.engine.render_budget import bounded_scale

        page_rect = page.rect
        page_width = float(page_rect.width)
        page_height = float(page_rect.height)
        if page_width <= 0 or page_height <= 0:
            return None

        # OCRPageProxy forwards get_pixmap() to the original PDF page, letting
        # us inspect actual table rules while continuing to use OCR word boxes.
        # v2.32: bounded, so an oversized page cannot exhaust memory.
        rule_scale = bounded_scale(page_rect, 150 / 72)
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(rule_scale, rule_scale),
            alpha=False,
        )
        image_width = int(pixmap.width)
        image_height = int(pixmap.height)
        if image_width < 200 or image_height < 200:
            return None

        samples = np.frombuffer(pixmap.samples, dtype=np.uint8)
        samples = samples.reshape(image_height, image_width, pixmap.n)
        if pixmap.n == 1:
            gray = samples[:, :, 0]
        elif pixmap.n == 4:
            gray = cv2.cvtColor(samples, cv2.COLOR_RGBA2GRAY)
        else:
            gray = cv2.cvtColor(samples[:, :, :3], cv2.COLOR_RGB2GRAY)

        raw_words = page.get_text("words", sort=True)
    except Exception:
        # OpenCV is an optional enhancement. Keep the existing OCR fallback if
        # raster-line analysis is unavailable; do not fail document inspection.
        logger.debug("OCR horizontal-rule recovery unavailable", exc_info=True)
        return None

    if not raw_words:
        return None

    sx = image_width / page_width
    sy = image_height / page_height
    words: list[dict[str, Any]] = []
    for raw in raw_words:
        if len(raw) < 5:
            continue
        text = _clean_cell(raw[4])
        if not text:
            continue
        try:
            x0 = (float(raw[0]) - float(page_rect.x0)) * sx
            y0 = (float(raw[1]) - float(page_rect.y0)) * sy
            x1 = (float(raw[2]) - float(page_rect.x0)) * sx
            y1 = (float(raw[3]) - float(page_rect.y0)) * sy
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        words.append({
            "text": text,
            "x0": x0,
            "y0": y0,
            "x1": x1,
            "y1": y1,
            "cx": (x0 + x1) / 2.0,
            "cy": (y0 + y1) / 2.0,
        })
    if len(words) < 20:
        return None

    # Find the actual source word 'Quantity'/'Qty' near the top of the page.
    # Do not run this scan-specific fallback when the page has no printed
    # quantity heading (for example, the continuation page of the test PDF).
    quantity_headers = []
    for word in words:
        token = re.sub(r"[^a-z0-9]", "", word["text"].casefold())
        if not (token in {"qty", "qnty", "quantity", "quantities"} or token.startswith("quantit")):
            continue
        if word["cx"] < image_width * 0.40 or word["cy"] > image_height * 0.45:
            continue
        quantity_headers.append(word)
    if not quantity_headers:
        return None
    quantity_header = min(quantity_headers, key=lambda item: item["cy"])

    edges = cv2.Canny(gray, 30, 100, apertureSize=3)
    line_data = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180,
        threshold=max(45, int(image_width * 0.035)),
        minLineLength=max(50, int(image_width * 0.09)),
        maxLineGap=max(12, int(image_width * 0.045)),
    )
    segments: list[tuple[float, float, float, float, float, float]] = []
    # HoughLinesP returns (N, 1, 4) on most OpenCV builds but (N, 4) on others;
    # normalise the shape so both work.
    hough_rows = np.asarray(line_data).reshape(-1, 4) if line_data is not None else []
    for raw in hough_rows:
        x0, y0, x1, y1 = map(float, raw)
        if x1 < x0:
            x0, x1, y0, y1 = x1, x0, y1, y0
        dx = x1 - x0
        if dx < image_width * 0.08:
            continue
        slope = (y1 - y0) / max(dx, 1.0)
        if abs(slope) > 0.06:
            continue
        segments.append((slope, x0, x1, y0, y1, dx))

    long_slopes = [segment[0] for segment in segments if segment[5] >= image_width * 0.35]
    if len(long_slopes) < 4:
        return None
    page_slope = float(median(long_slopes))

    line_candidates: list[tuple[float, float, float]] = []
    for slope, x0, x1, y0, y1, dx in segments:
        if abs(slope - page_slope) > 0.025:
            continue
        # The visible rules must span the left side through the right side of
        # the same table. This excludes short text strokes and most stamp marks.
        if x0 > image_width * 0.30 or x1 < image_width * 0.60 or dx < image_width * 0.40:
            continue
        intercept = ((y0 + y1) / 2.0) - page_slope * ((x0 + x1) / 2.0)
        line_candidates.append((intercept, x0, x1))
    if len(line_candidates) < 8:
        return None
    line_candidates.sort(key=lambda item: item[0])

    grouped_lines: list[list[tuple[float, float, float]]] = []
    for line in line_candidates:
        if not grouped_lines or line[0] - median([entry[0] for entry in grouped_lines[-1]]) > 4.5:
            grouped_lines.append([line])
        else:
            grouped_lines[-1].append(line)

    rules: list[dict[str, float]] = []
    for group in grouped_lines:
        intervals = sorted((entry[1], entry[2]) for entry in group)
        if not intervals:
            continue
        covered = 0.0
        current_x0, current_x1 = intervals[0]
        for next_x0, next_x1 in intervals[1:]:
            if next_x0 <= current_x1 + 10.0:
                current_x1 = max(current_x1, next_x1)
            else:
                covered += current_x1 - current_x0
                current_x0, current_x1 = next_x0, next_x1
        covered += current_x1 - current_x0
        min_x = min(entry[1] for entry in group)
        max_x = max(entry[2] for entry in group)
        if covered < image_width * 0.40 or min_x > image_width * 0.25 or max_x < image_width * 0.60:
            continue
        rules.append({
            "y": float(median([entry[0] for entry in group])),
            "x0": min_x,
            "x1": max_x,
            "coverage": covered,
        })
    rules.sort(key=lambda item: item["y"])

    quantity_header_y = quantity_header["cy"]
    # The header word sits between two rules; the first rule below its centre
    # is the bottom of the header row and the top of the first data row.
    lower_header_rules = [rule for rule in rules if rule["y"] > quantity_header_y + 1.0]
    if not lower_header_rules:
        return None
    first_data_boundary = min(lower_header_rules, key=lambda item: item["y"])

    # Restrict recovery to the ruled table area. The footer/signature lies below
    # the row grid in the tested layout and must not become an item row.
    body_rules = [
        rule for rule in rules
        if rule["y"] >= first_data_boundary["y"] - 1.0
        and rule["y"] < image_height * 0.84
    ]
    if len(body_rules) < 6:
        return None

    normal_gaps = [
        right["y"] - left["y"]
        for left, right in zip(body_rules, body_rules[1:])
        if 18.0 <= right["y"] - left["y"] <= 90.0
    ]
    typical_gap = float(median(normal_gaps or [40.0]))
    near_rule_threshold = max(7.0, typical_gap * 0.45)
    rule_groups: list[list[dict[str, float]]] = []
    for rule in body_rules:
        if not rule_groups or rule["y"] - rule_groups[-1][-1]["y"] >= near_rule_threshold:
            rule_groups.append([rule])
        else:
            rule_groups[-1].append(rule)

    # A pen strike-through can create a second long line very close to a real
    # grid rule. Choose the member that makes the neighbouring row heights most
    # consistent, rather than choosing the visually strongest scribble.
    merged_rules: list[dict[str, float]] = []
    for group_index, group in enumerate(rule_groups):
        if len(group) == 1:
            merged_rules.append(group[0])
            continue
        previous_y = merged_rules[-1]["y"] if merged_rules else None
        next_y = rule_groups[group_index + 1][0]["y"] if group_index + 1 < len(rule_groups) else None

        def rule_score(rule: dict[str, float]) -> tuple[float, float]:
            if previous_y is not None and next_y is not None:
                balance = abs((rule["y"] - previous_y) - (next_y - rule["y"]))
            elif previous_y is not None:
                balance = abs((rule["y"] - previous_y) - typical_gap)
            elif next_y is not None:
                balance = abs((next_y - rule["y"]) - typical_gap)
            else:
                balance = 0.0
            return (balance, -rule["coverage"])

        merged_rules.append(min(group, key=rule_score))

    if len(merged_rules) < 6:
        return None

    # Use the observed first-column/quantity-header geometry rather than fixed
    # column labels or vendor coordinates.
    table_left = float(median([rule["x0"] for rule in merged_rules]))
    table_right = float(median([rule["x1"] for rule in merged_rules]))
    table_width = table_right - table_left
    if table_width < image_width * 0.30:
        return None
    id_cutoff = table_left + table_width * 0.11
    quantity_x = quantity_header["cx"]
    quantity_tolerance = max(image_width * 0.025, 18.0)
    description_x0 = id_cutoff + 1.0
    description_x1 = quantity_x - max(image_width * 0.032, 18.0)
    if description_x1 <= description_x0:
        return None

    # Row boundaries are in skew-corrected raster coordinates; OCRPageProxy
    # exposes word boxes corrected using the same page geometry and scaled here.
    row_values: list[list[str]] = []
    row_bboxes: list[list[float]] = []
    rows_need_review: list[bool] = []
    all_row_band_bboxes: list[list[float]] = []
    number_re = re.compile(r"^\d{1,3}[.)]?$")
    quantity_re = re.compile(r"^(?:\(?-?\d[\d,.]*\)?|[-–—])$")

    for top_rule, bottom_rule in zip(merged_rules, merged_rules[1:]):
        top_y, bottom_y = top_rule["y"], bottom_rule["y"]
        if bottom_y - top_y < 15.0:
            continue
        row_words = [
            word for word in words
            if top_y - 2.0 <= word["cy"] < bottom_y + 1.0
            and word["cx"] >= table_left - 5.0
            and word["cx"] <= table_right + 8.0
        ]

        identifiers = [
            word for word in row_words
            if word["cx"] <= id_cutoff and number_re.fullmatch(word["text"].strip())
        ]
        # Prefer a number near the centre of the detected identifier lane and
        # near the vertical centre of this particular physical row.
        identifier_word = min(
            identifiers,
            key=lambda word: (
                abs(word["cx"] - (table_left + table_width * 0.055)),
                abs(word["cy"] - (top_y + bottom_y) / 2.0),
            ),
            default=None,
        )
        identifier = _clean_cell(identifier_word["text"]).rstrip(".)") if identifier_word else ""

        quantity_words = [
            word for word in row_words
            if abs(word["cx"] - quantity_x) <= quantity_tolerance
            and quantity_re.fullmatch(word["text"].strip())
        ]
        quantity_word = min(
            quantity_words,
            key=lambda word: (
                abs(word["cx"] - quantity_x),
                abs(word["cy"] - (top_y + bottom_y) / 2.0),
            ),
            default=None,
        )
        quantity = _clean_cell(quantity_word["text"]).strip() if quantity_word else ""
        if quantity and re.fullmatch(r"\d+\.", quantity):
            quantity = quantity[:-1]

        description_words = [
            word for word in row_words
            if description_x0 <= word["cx"] < description_x1
            and word is not identifier_word
            and word is not quantity_word
        ]
        description_words.sort(key=lambda word: (word["cy"], word["x0"]))
        text_lines: list[dict[str, Any]] = []
        line_tolerance = 5.5
        for word in description_words:
            if not text_lines or abs(word["cy"] - text_lines[-1]["cy"]) > line_tolerance:
                text_lines.append({"cy": word["cy"], "words": [word]})
            else:
                text_lines[-1]["words"].append(word)
                text_lines[-1]["cy"] = float(median([item["cy"] for item in text_lines[-1]["words"]]))
        description_parts = [
            " ".join(_clean_cell(word["text"]) for word in sorted(line["words"], key=lambda item: item["x0"]))
            for line in text_lines
        ]
        description = re.sub(r"\s+", " ", " ".join(part for part in description_parts if part)).strip()

        # Every physical grid band represents one source row, even if OCR misses
        # its contents. Missing cells stay blank and receive a review flag; the
        # extractor never invents an item number or quantity.
        row_values.append([identifier, description, quantity])
        row_needs_review = not (identifier and description and quantity)
        rows_need_review.append(row_needs_review)

        contributing = [word for word in row_words if word is identifier_word or word is quantity_word or word in description_words]
        if contributing:
            bbox = [
                min(word["x0"] for word in contributing) / sx + float(page_rect.x0),
                min(word["y0"] for word in contributing) / sy + float(page_rect.y0),
                max(word["x1"] for word in contributing) / sx + float(page_rect.x0),
                max(word["y1"] for word in contributing) / sy + float(page_rect.y0),
            ]
        else:
            bbox = [
                table_left / sx + float(page_rect.x0),
                top_y / sy + float(page_rect.y0),
                table_right / sx + float(page_rect.x0),
                bottom_y / sy + float(page_rect.y0),
            ]
        row_bboxes.append([round(float(value), 2) for value in bbox])
        all_row_band_bboxes.append([
            round(table_left / sx + float(page_rect.x0), 2),
            round(top_y / sy + float(page_rect.y0), 2),
            round(table_right / sx + float(page_rect.x0), 2),
            round(bottom_y / sy + float(page_rect.y0), 2),
        ])

    if len(row_values) < 4:
        return None
    described = sum(bool(row[1]) for row in row_values)
    if described < max(3, int(len(row_values) * 0.70)):
        return None

    return {
        "rows": row_values,
        "row_bboxes": row_bboxes,
        "row_band_bboxes": all_row_band_bboxes,
        "rows_need_review": rows_need_review,
        "row_count": len(row_values),
        "source_bbox": [
            round(table_left / sx + float(page_rect.x0), 2),
            round(merged_rules[0]["y"] / sy + float(page_rect.y0), 2),
            round(table_right / sx + float(page_rect.x0), 2),
            round(merged_rules[-1]["y"] / sy + float(page_rect.y0), 2),
        ],
        "recovery_strategy": "ocr_horizontal_rule_row_bands",
        "horizontal_rule_count": len(merged_rules),
        "detected_page_slope": round(page_slope, 5),
        "detection_confidence": round(min(0.96, 0.72 + described / max(1, len(row_values)) * 0.20), 2),
    }
