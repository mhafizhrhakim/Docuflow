"""Source-grounded extraction of bordered key/value panels.

This module detects heading panels that contain positioned text but are not
ordinary item tables. It preserves source wording and never invents field
names for unlabelled lines. Vector rectangle geometry is preferred on digital
PDFs; a conservative heading-lane fallback supports OCR pages without vector
borders.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any


def _valid_bbox(value: Any) -> tuple[float, float, float, float] | None:
    if all(hasattr(value, name) for name in ("x0", "y0", "x1", "y1")):
        parts = (value.x0, value.y0, value.x1, value.y1)
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        parts = value
    else:
        return None
    try:
        box = tuple(float(part) for part in parts)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(part) for part in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return box  # type: ignore[return-value]


def _line_words(line: dict[str, Any]) -> list[dict[str, Any]]:
    words = line.get("words")
    if isinstance(words, list) and words:
        valid = [word for word in words if isinstance(word, dict) and str(word.get("text", "")).strip()]
        if valid:
            return sorted(valid, key=lambda word: float(word.get("x0", 0.0)))
    output: list[dict[str, Any]] = []
    for run in line.get("runs", []) if isinstance(line.get("runs"), list) else []:
        if not isinstance(run, dict) or not str(run.get("text", "")).strip():
            continue
        box = _valid_bbox([run.get("x0"), run.get("y0"), run.get("x1"), run.get("y1")])
        if box is None:
            continue
        output.append({"text": str(run["text"]), "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3]})
    return sorted(output, key=lambda word: float(word.get("x0", 0.0)))


def _line_payload(
    line: dict[str, Any],
    *,
    x_range: tuple[float, float] | None = None,
) -> tuple[str, tuple[float, float, float, float] | None]:
    selected = []
    for word in _line_words(line):
        box = _valid_bbox([word.get("x0"), word.get("y0"), word.get("x1"), word.get("y1")])
        if box is None:
            continue
        if x_range is not None:
            center_x = (box[0] + box[2]) / 2.0
            if not (x_range[0] <= center_x <= x_range[1]):
                continue
        selected.append((word, box))
    if not selected:
        return "", None
    text = " ".join(str(word.get("text", "")).strip() for word, _box in selected).strip()
    box = (
        min(item[1][0] for item in selected),
        min(item[1][1] for item in selected),
        max(item[1][2] for item in selected),
        max(item[1][3] for item in selected),
    )
    return text, box


def _is_section_heading(text: str) -> bool:
    value = re.sub(r"\s+", " ", str(text or "")).strip(" \t:：–—-")
    if not value or len(value) > 48 or re.search(r"\d", value):
        return False
    words = re.findall(r"[A-Za-zÀ-ž]+", value)
    if not 1 <= len(words) <= 5:
        return False
    letters = "".join(words)
    if len(letters) < 3:
        return False
    uppercase_share = sum(character.isupper() for character in letters) / len(letters)
    title_case_share = sum(
        bool(word) and word[0].isupper() and (word[1:].islower() or word[1:].isupper())
        for word in words
    ) / len(words)
    return uppercase_share >= 0.72 or title_case_share >= 0.90


def _span_records(page: Any) -> list[dict[str, Any]]:
    """Return positioned native text spans with lightweight typography metadata."""
    try:
        payload = page.get_text("dict")
    except Exception:
        return []
    records: list[dict[str, Any]] = []
    for block in payload.get("blocks", []) if isinstance(payload, dict) else []:
        for line in block.get("lines", []) if isinstance(block, dict) else []:
            for span in line.get("spans", []) if isinstance(line, dict) else []:
                if not isinstance(span, dict) or not str(span.get("text", "")).strip():
                    continue
                box = _valid_bbox(span.get("bbox"))
                if box is None:
                    continue
                try:
                    size = float(span.get("size", 0.0))
                except (TypeError, ValueError, OverflowError):
                    size = 0.0
                if not math.isfinite(size) or size <= 0:
                    continue
                records.append({
                    "text": str(span.get("text", "")),
                    "bbox": box,
                    "size": size,
                    "font": str(span.get("font", "")),
                    "flags": int(span.get("flags", 0) or 0),
                })
    return records


def _bbox_intersection_share(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    width = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    area = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    return (width * height / area) if area > 0 else 0.0


def _is_panel_heading(
    page: Any,
    text: str,
    heading_bbox: tuple[float, float, float, float],
    panel_bbox: tuple[float, float, float, float] | None = None,
    *,
    spans: list[dict[str, Any]] | None = None,
) -> bool:
    """Distinguish section titles from ordinary title-case field labels.

    Uppercase headings are a strong, language-neutral visual cue. Title-case
    headings are accepted only when native PDF typography clearly elevates
    them above the text that follows. OCR-only pages use the uppercase cue
    because they do not preserve trustworthy source font metadata.
    """
    if not _is_section_heading(text):
        return False
    letters = [character for character in text if character.isalpha()]
    uppercase_share = (
        sum(character.isupper() for character in letters) / len(letters)
        if letters else 0.0
    )
    if uppercase_share >= 0.72:
        return True
    if getattr(page, "ocr_word_count", 0):
        return False

    records = spans if spans is not None else _span_records(page)
    heading_spans = [
        span for span in records
        if _bbox_intersection_share(span["bbox"], heading_bbox) >= 0.35
    ]
    if not heading_spans:
        return False
    heading_size = median([span["size"] for span in heading_spans])

    region = panel_bbox or (float(page.rect.x0), float(page.rect.y0), float(page.rect.x1), float(page.rect.y1))
    body_spans = [
        span for span in records
        if region[0] <= (span["bbox"][0] + span["bbox"][2]) / 2.0 <= region[2]
        and region[1] <= (span["bbox"][1] + span["bbox"][3]) / 2.0 <= region[3]
        and span["bbox"][1] >= heading_bbox[3] + 2.0
        and _bbox_intersection_share(span["bbox"], heading_bbox) < 0.35
    ]
    if len(body_spans) < 2:
        return False
    body_size = median([span["size"] for span in body_spans])
    heading_is_bold = any(
        "bold" in span["font"].casefold() or bool(span["flags"] & 16)
        for span in heading_spans
    )
    # A modest but clear hierarchy is required; bold alone is insufficient,
    # because invoice field labels are commonly bold at body-text size.
    return heading_size >= body_size * (1.22 if heading_is_bold else 1.30)


def _collapse_nested_rectangles(
    rectangles: list[tuple[float, float, float, float]],
    *,
    containment_threshold: float = 0.92,
) -> list[tuple[float, float, float, float]]:
    """Keep outer panel rectangles and discard fully contained cell rectangles."""
    ordered = sorted(
        rectangles,
        key=lambda box: (-(box[2] - box[0]) * (box[3] - box[1]), box[1], box[0]),
    )
    retained: list[tuple[float, float, float, float]] = []
    for candidate in ordered:
        if any(
            _overlap_share_of_first(candidate, parent) >= containment_threshold
            for parent in retained
        ):
            continue
        retained.append(candidate)
    return retained


def _heading_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" \t:：–—-")


def _split_field_value(text: str) -> tuple[str, str]:
    """Split only explicit source label/value text; otherwise preserve a note."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if not value:
        return "", ""
    match = re.match(r"^(?P<label>[^:：]{1,64})\s*[:：]\s*(?P<value>.+)$", value)
    if match:
        label = match.group("label").strip(" \t-–—")
        field_value = match.group("value").strip()
        words = re.findall(r"[A-Za-zÀ-ž0-9]+", label)
        alpha_share = sum(character.isalpha() for character in label) / max(1, len(label))
        if 1 <= len(words) <= 8 and alpha_share >= 0.45 and field_value:
            return label, field_value
    return "", value


def _table_box(table: dict[str, Any]) -> tuple[float, float, float, float] | None:
    return _valid_bbox(table.get("source_bbox"))


def _overlap_share_of_first(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    """Return intersection area as a share of the first rectangle's area."""
    overlap_width = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    overlap_height = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    first_area = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    if first_area <= 0.0:
        return 0.0
    return (overlap_width * overlap_height) / first_area


def _is_inside_existing_table_panel(
    panel_box: tuple[float, float, float, float],
    existing_tables: list[dict[str, Any]],
) -> bool:
    """Reject rectangle candidates that substantially belong to a known grid.

    Some PDFs draw every ruled table cell as a vector rectangle. Those cell
    rectangles can look like information panels, especially on header-only
    pages. A key/value panel must be spatially distinct from an already
    detected source table; its nearby text is not enough to reclassify the grid.
    """
    center_x = (panel_box[0] + panel_box[2]) / 2.0
    center_y = (panel_box[1] + panel_box[3]) / 2.0
    for table in existing_tables:
        table_box = _table_box(table)
        if table_box is None:
            continue
        center_inside = (
            table_box[0] <= center_x <= table_box[2]
            and table_box[1] <= center_y <= table_box[3]
        )
        # Use the panel's share rather than the table's share: a small cell or
        # header rectangle contained in a larger table must be rejected too.
        if center_inside or _overlap_share_of_first(panel_box, table_box) >= 0.20:
            return True
    return False


def _overlaps_x(box: tuple[float, float, float, float], x0: float, x1: float) -> bool:
    overlap = max(0.0, min(box[2], x1) - max(box[0], x0))
    return overlap / max(1.0, min(box[2] - box[0], x1 - x0)) >= 0.12


def _nearest_following_table_top(
    title_box: tuple[float, float, float, float],
    x0: float,
    x1: float,
    tables: list[dict[str, Any]],
    default_bottom: float,
) -> float:
    candidates: list[float] = []
    for table in tables:
        box = _table_box(table)
        if box is None or not _overlaps_x(box, x0, x1):
            continue
        if box[1] > title_box[3] + 4.0:
            candidates.append(box[1])
    return min(candidates, default=default_bottom)


def _build_group(
    *,
    title: str,
    title_bbox: tuple[float, float, float, float],
    body_lines: list[tuple[str, tuple[float, float, float, float]]],
    page_number: int,
    extraction_method: str,
    confidence: float,
) -> dict[str, Any] | None:
    deduped: list[tuple[str, tuple[float, float, float, float]]] = []
    seen: set[str] = set()
    for text, box in sorted(body_lines, key=lambda item: (item[1][1], item[1][0])):
        normalized = re.sub(r"\s+", " ", text).strip().casefold()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append((text, box))
    if len(deduped) < 2:
        return None

    rows: list[list[str]] = []
    row_boxes: list[list[float]] = []
    cell_boxes: list[list[list[float]]] = []
    body_boxes: list[tuple[float, float, float, float]] = []
    has_explicit_pair = False
    for text, box in deduped:
        label, value = _split_field_value(text)
        if not value:
            continue
        has_explicit_pair = has_explicit_pair or bool(label)
        rows.append([label, value])
        serialized_box = [round(float(part), 2) for part in box]
        row_boxes.append(serialized_box)
        # The source line is the evidence for both label and value. More precise
        # token-level boxes are retained by the OCR evidence pipeline separately.
        cell_boxes.append([serialized_box, serialized_box])
        body_boxes.append(box)
    if len(rows) < 2:
        return None

    # Require either explicit label/value evidence or several distinct body
    # lines. This keeps a lone title followed by decorative text from becoming a
    # structured group.
    if not has_explicit_pair and len(rows) < 3:
        return None

    all_boxes = [title_bbox, *body_boxes]
    source_bbox = [
        round(min(box[0] for box in all_boxes), 2),
        round(min(box[1] for box in all_boxes), 2),
        round(max(box[2] for box in all_boxes), 2),
        round(max(box[3] for box in all_boxes), 2),
    ]
    title_box_list = [round(float(part), 2) for part in title_bbox]
    return {
        "table_index": 0,
        "table_role": "key_value_group",
        "layout_type": "key_value_group",
        "group_title": _heading_text(title),
        "source_page": int(page_number),
        "is_source_table": False,
        "headers": ["Field", "Value"],
        "header_rows": [["Field", "Value"]],
        "header_cells": [
            {"row": 0, "column": 0, "text": "Field", "rowspan": 1, "colspan": 1, "source_bbox": None},
            {"row": 0, "column": 1, "text": "Value", "rowspan": 1, "colspan": 1, "source_bbox": None},
        ],
        "header_detected": True,
        "header_source": "normalized_key_value_schema",
        "column_count": 2,
        "row_count": len(rows),
        "rows": rows,
        "source_bbox": source_bbox,
        "header_source_bbox": title_box_list,
        "row_source_bboxes": row_boxes,
        "cell_source_bboxes": cell_boxes,
        "context_rows": [],
        "detection_strategy": extraction_method,
        "extraction_method": extraction_method,
        "source_title_bbox": title_box_list,
        "detection_confidence": round(float(confidence), 2),
        "review_required": False,
        "review_issues": [],
    }


def _extract_from_vector_panels(
    page: Any,
    visual_lines: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    try:
        drawings = page.get_drawings()
    except Exception:
        return []
    page_width = float(page.rect.width)
    page_height = float(page.rect.height)
    rectangles: list[tuple[float, float, float, float]] = []
    for drawing in drawings or []:
        if not isinstance(drawing, dict):
            continue
        box = _valid_bbox(drawing.get("rect"))
        if box is None:
            continue
        width, height = box[2] - box[0], box[3] - box[1]
        if width < page_width * 0.16 or height < 36.0:
            continue
        if width > page_width * 0.98 or height > page_height * 0.68:
            continue
        if width * height > page_width * page_height * 0.40:
            continue
        rectangles.append(box)

    rectangles = _collapse_nested_rectangles(rectangles)
    spans = _span_records(page)
    groups: list[dict[str, Any]] = []
    used_titles: set[str] = set()
    for rect in sorted(rectangles, key=lambda box: ((box[2] - box[0]) * (box[3] - box[1]))):
        # A ruled grid can contain many vector rectangles. Never reinterpret a
        # rectangle that substantially overlaps a grid already reconstructed
        # by the primary table pipeline as a separate key/value panel.
        if _is_inside_existing_table_panel(rect, existing_tables):
            continue
        candidates: list[tuple[float, str, tuple[float, float, float, float]]] = []
        top_limit = rect[1] + min(48.0, (rect[3] - rect[1]) * 0.34)
        for line in visual_lines:
            text, box = _line_payload(line, x_range=(rect[0], rect[2]))
            if not text or box is None or not _is_panel_heading(
                page, text, box, rect, spans=spans
            ):
                continue
            center_y = (box[1] + box[3]) / 2.0
            if not (rect[1] - 2.0 <= center_y <= top_limit):
                continue
            if box[0] < rect[0] - 2.0 or box[2] > rect[2] + 2.0:
                continue
            candidates.append((center_y, text, box))
        if not candidates:
            continue
        _center, title, title_box = min(candidates, key=lambda item: item[0])
        title_key = _heading_text(title).casefold()
        if title_key in used_titles:
            continue

        default_bottom = min(rect[3], title_box[3] + max(72.0, page_height * 0.16))
        end_y = min(
            rect[3],
            _nearest_following_table_top(title_box, rect[0], rect[2], existing_tables, default_bottom),
        )
        body: list[tuple[str, tuple[float, float, float, float]]] = []
        for line in visual_lines:
            text, box = _line_payload(line, x_range=(rect[0] + 1.5, rect[2] - 1.5))
            if not text or box is None:
                continue
            if box[1] <= title_box[3] + 2.0 or (box[1] + box[3]) / 2.0 >= end_y - 0.5:
                continue
            if any(
                (table_box := _table_box(table)) is not None
                and table_box[1] <= (box[1] + box[3]) / 2.0 <= table_box[3]
                and _overlaps_x(table_box, rect[0], rect[2])
                for table in existing_tables
            ):
                continue
            body.append((text, box))

        group = _build_group(
            title=title,
            title_bbox=title_box,
            body_lines=body,
            page_number=int(getattr(page, "number", 0)) + 1,
            extraction_method="vector_panel_geometry",
            confidence=0.86,
        )
        if group is not None:
            # Preserve the full detected panel extent, not just the visible
            # text extent, so the UI can navigate back to the correct region.
            group["source_bbox"] = [round(float(part), 2) for part in rect]
            group["panel_bbox"] = list(group["source_bbox"])
            groups.append(group)
            used_titles.add(title_key)
    return _deduplicate_groups(groups)


def _extract_from_paired_headings(
    page: Any,
    visual_lines: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fallback for positioned text panels without reliable vector borders.

    Runs are assigned as whole units to the closest heading anchor. This avoids
    splitting long address/value strings at an arbitrary midpoint between two
    panel headings.
    """
    page_width = float(page.rect.width)
    page_height = float(page.rect.height)
    groups: list[dict[str, Any]] = []
    spans = _span_records(page)

    for line in visual_lines:
        headings: list[tuple[str, tuple[float, float, float, float]]] = []
        for run in line.get("runs", []) if isinstance(line.get("runs"), list) else []:
            text = _heading_text(run.get("text", "")) if isinstance(run, dict) else ""
            if not text:
                continue
            box = _valid_bbox([run.get("x0"), run.get("y0"), run.get("x1"), run.get("y1")])
            if box is None or not _is_panel_heading(page, text, box, spans=spans):
                continue
            if any(
                (table_box := _table_box(table)) is not None
                and table_box[1] - 3.0 <= (box[1] + box[3]) / 2.0 <= table_box[3] + 3.0
                and _overlaps_x(table_box, box[0], box[2])
                for table in existing_tables
            ):
                continue
            headings.append((text, box))
        headings.sort(key=lambda item: item[1][0])
        if len(headings) < 2:
            continue

        heading_centers = [((box[0] + box[2]) / 2.0) for _title, box in headings]
        if any(
            right - left < page_width * 0.18
            for left, right in zip(heading_centers, heading_centers[1:])
        ):
            continue

        # A candidate line/run belongs to the closest heading anchor. Unlike a
        # midpoint lane split, this preserves whole strings such as long address
        # lines that naturally extend beyond the center of their panel.
        body_by_heading: list[list[tuple[str, tuple[float, float, float, float]]]] = [
            [] for _ in headings
        ]
        known_heading_texts = {
            re.sub(r"\s+", " ", title).strip().casefold()
            for title, _box in headings
        }
        for content_line in visual_lines:
            raw_runs = content_line.get("runs") if isinstance(content_line.get("runs"), list) else []
            candidates: list[tuple[str, tuple[float, float, float, float]]] = []
            if raw_runs:
                for run in raw_runs:
                    if not isinstance(run, dict):
                        continue
                    text = re.sub(r"\s+", " ", str(run.get("text", ""))).strip()
                    box = _valid_bbox([run.get("x0"), run.get("y0"), run.get("x1"), run.get("y1")])
                    if text and box is not None:
                        candidates.append((text, box))
            else:
                text, box = _line_payload(content_line)
                if text and box is not None:
                    candidates.append((text, box))

            for text, box in candidates:
                center_y = (box[1] + box[3]) / 2.0
                if re.sub(r"\s+", " ", text).strip().casefold() in known_heading_texts:
                    continue
                if any(
                    (table_box := _table_box(table)) is not None
                    and table_box[1] <= center_y <= table_box[3]
                    and _overlaps_x(table_box, box[0], box[2])
                    for table in existing_tables
                ):
                    continue
                center_x = (box[0] + box[2]) / 2.0
                nearest_index = min(
                    range(len(heading_centers)),
                    key=lambda index: abs(center_x - heading_centers[index]),
                )
                nearest_distance = abs(center_x - heading_centers[nearest_index])
                # Reject page-wide lines that are not plausibly part of either
                # panel, while allowing long address/value text to extend wide.
                anchor_limit = max(page_width * 0.28, (box[2] - box[0]) * 0.72)
                if nearest_distance > anchor_limit:
                    continue
                title_box = headings[nearest_index][1]
                if center_y <= title_box[3] + 2.0:
                    continue
                body_by_heading[nearest_index].append((text, box))

        for index, (title, title_box) in enumerate(headings):
            candidates = sorted(
                body_by_heading[index], key=lambda item: ((item[1][1] + item[1][3]) / 2.0, item[1][0])
            )
            if not candidates:
                continue

            # Determine a conservative bottom bound from the next source table
            # in this horizontal neighbourhood and end at the first large gap.
            lane_left = page.rect.x0 if index == 0 else (heading_centers[index - 1] + heading_centers[index]) / 2.0
            lane_right = page.rect.x1 if index == len(headings) - 1 else (heading_centers[index] + heading_centers[index + 1]) / 2.0
            default_bottom = min(page_height * 0.78, title_box[3] + max(110.0, page_height * 0.24))
            end_y = _nearest_following_table_top(title_box, lane_left, lane_right, existing_tables, default_bottom)
            selected: list[tuple[str, tuple[float, float, float, float]]] = []
            previous_y: float | None = None
            observed_gaps: list[float] = []
            for text, box in candidates:
                center_y = (box[1] + box[3]) / 2.0
                if center_y >= end_y - 1.0:
                    continue
                if previous_y is not None:
                    gap = center_y - previous_y
                    typical_gap = median(observed_gaps) if observed_gaps else 18.0
                    if gap > max(42.0, typical_gap * 3.0):
                        break
                    observed_gaps.append(gap)
                selected.append((text, box))
                previous_y = center_y

            is_ocr = bool(getattr(page, "ocr_word_count", 0))
            group = _build_group(
                title=title,
                title_bbox=title_box,
                body_lines=selected,
                page_number=int(getattr(page, "number", 0)) + 1,
                extraction_method=(
                    "paired_heading_ocr_geometry" if is_ocr else "paired_heading_text_geometry"
                ),
                confidence=0.72 if is_ocr else 0.78,
            )
            if group is not None:
                groups.append(group)

    return _deduplicate_groups(groups)


def _deduplicate_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove repeated or nested detections of the same physical panel."""
    ordered = sorted(groups, key=lambda item: (
        -(
            max(0.0, (_valid_bbox(item.get("source_bbox")) or (0, 0, 0, 0))[2] - (_valid_bbox(item.get("source_bbox")) or (0, 0, 0, 0))[0])
            * max(0.0, (_valid_bbox(item.get("source_bbox")) or (0, 0, 0, 0))[3] - (_valid_bbox(item.get("source_bbox")) or (0, 0, 0, 0))[1])
        ),
        float((item.get("source_bbox") or [0.0, 0.0])[1]),
        float((item.get("source_bbox") or [0.0, 0.0])[0]),
    ))
    retained: list[dict[str, Any]] = []
    for group in ordered:
        title = str(group.get("group_title", "")).casefold()
        box = _valid_bbox(group.get("source_bbox"))
        duplicate = False
        for previous in retained:
            previous_title = str(previous.get("group_title", "")).casefold()
            previous_box = _valid_bbox(previous.get("source_bbox"))
            if not box or not previous_box:
                continue
            smaller_share = max(
                _overlap_share_of_first(box, previous_box),
                _overlap_share_of_first(previous_box, box),
            )
            smaller_width = min(box[2] - box[0], previous_box[2] - previous_box[0])
            x_overlap = max(0.0, min(box[2], previous_box[2]) - max(box[0], previous_box[0]))
            same_lane = smaller_width > 0 and x_overlap / smaller_width >= 0.85
            if title == previous_title and smaller_share >= 0.55:
                duplicate = True
                break
            # Different headings inside one enclosing rectangle are usually
            # field labels, not independent section groups. Suppress only when
            # one candidate is almost wholly contained in the other and both
            # occupy the same horizontal lane.
            if same_lane and smaller_share >= 0.90:
                duplicate = True
                break
        if not duplicate:
            retained.append(group)
    return sorted(retained, key=lambda item: (
        float((item.get("source_bbox") or [0.0, 0.0])[1]),
        float((item.get("source_bbox") or [0.0, 0.0])[0]),
    ))


def key_value_group_to_metadata(group: dict[str, Any]) -> dict[str, Any]:
    """Convert an internal positioned panel candidate into non-table metadata.

    The original text and per-line source geometry are retained. No synthetic
    ``Field | Value`` header or table rows are exposed through the public table
    contract.
    """
    rows = group.get("rows") if isinstance(group.get("rows"), list) else []
    row_boxes = group.get("row_source_bboxes") if isinstance(group.get("row_source_bboxes"), list) else []
    items: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)):
            continue
        label = str(row[0] if len(row) > 0 else "").strip()
        value = str(row[1] if len(row) > 1 else "").strip()
        if not label and not value:
            continue
        source_bbox = row_boxes[index] if index < len(row_boxes) else None
        items.append({
            "label": label,
            "value": value,
            "text": f"{label}: {value}" if label and value else (value or label),
            "source_bbox": source_bbox,
        })
    return {
        "kind": "information_panel",
        "group_title": str(group.get("group_title") or "").strip(),
        "source_page": int(group.get("source_page") or 0),
        "source_bbox": group.get("source_bbox"),
        "title_bbox": group.get("source_title_bbox"),
        "items": items,
        "extraction_method": group.get("extraction_method") or group.get("detection_strategy"),
        "detection_confidence": group.get("detection_confidence"),
    }



def source_form_to_metadata_group(
    table: dict[str, Any],
    *,
    source_page: int,
    group_title: str = "Informasi dokumen",
) -> dict[str, Any] | None:
    """Convert a detected document form/source key-value grid into metadata.

    Physical borders alone do not make a region a data table. This converter
    preserves the original text and geometry for compact label/value forms while
    keeping them out of the public ``tables`` collection.
    """
    if not isinstance(table, dict):
        return None

    items: list[dict[str, Any]] = []
    form_rows = table.get("form_rows")
    if isinstance(form_rows, list) and form_rows:
        for row in form_rows:
            cells = [cell for cell in row if isinstance(cell, dict) and str(cell.get("text") or "").strip()]
            cells.sort(key=lambda cell: int(cell.get("column") or 0))
            if not cells:
                continue
            # Native form reconstruction preserves individual cell positions.
            # Pair neighbouring cells when a row contains an even number of
            # distinct cells; otherwise preserve the row as unlabelled text.
            if len(cells) >= 2 and len(cells) % 2 == 0:
                for index in range(0, len(cells), 2):
                    label_cell, value_cell = cells[index], cells[index + 1]
                    label = str(label_cell.get("text") or "").strip()
                    value = str(value_cell.get("text") or "").strip()
                    boxes = [
                        box for box in (label_cell.get("source_bbox"), value_cell.get("source_bbox"))
                        if _valid_bbox(box) is not None
                    ]
                    source_bbox = None
                    if boxes:
                        normalized = [_valid_bbox(box) for box in boxes]
                        source_bbox = [
                            round(min(box[0] for box in normalized if box), 2),
                            round(min(box[1] for box in normalized if box), 2),
                            round(max(box[2] for box in normalized if box), 2),
                            round(max(box[3] for box in normalized if box), 2),
                        ]
                    if label or value:
                        items.append({
                            "label": label,
                            "value": value,
                            "text": f"{label}: {value}" if label and value else (value or label),
                            "source_bbox": source_bbox,
                        })
            else:
                text = " ".join(str(cell.get("text") or "").strip() for cell in cells).strip()
                boxes = [_valid_bbox(cell.get("source_bbox")) for cell in cells]
                boxes = [box for box in boxes if box is not None]
                source_bbox = None
                if boxes:
                    source_bbox = [
                        round(min(box[0] for box in boxes), 2),
                        round(min(box[1] for box in boxes), 2),
                        round(max(box[2] for box in boxes), 2),
                        round(max(box[3] for box in boxes), 2),
                    ]
                if text:
                    items.append({"label": "", "value": text, "text": text, "source_bbox": source_bbox})
    else:
        rows = table.get("rows") if isinstance(table.get("rows"), list) else []
        cell_rows = table.get("cell_source_bboxes") if isinstance(table.get("cell_source_bboxes"), list) else []
        for row_index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                continue
            values = [str(value or "").strip() for value in row]
            values = [value for value in values if value]
            boxes = cell_rows[row_index] if row_index < len(cell_rows) and isinstance(cell_rows[row_index], list) else []
            if len(values) >= 2 and len(values) % 2 == 0:
                for index in range(0, len(values), 2):
                    label, value = values[index], values[index + 1]
                    source_bbox = None
                    if index + 1 < len(boxes):
                        pair_boxes = [_valid_bbox(boxes[index]), _valid_bbox(boxes[index + 1])]
                        pair_boxes = [box for box in pair_boxes if box is not None]
                        if pair_boxes:
                            source_bbox = [
                                round(min(box[0] for box in pair_boxes), 2),
                                round(min(box[1] for box in pair_boxes), 2),
                                round(max(box[2] for box in pair_boxes), 2),
                                round(max(box[3] for box in pair_boxes), 2),
                            ]
                    items.append({
                        "label": label, "value": value,
                        "text": f"{label}: {value}", "source_bbox": source_bbox,
                    })
            elif values:
                text = " ".join(values)
                items.append({"label": "", "value": text, "text": text, "source_bbox": None})

    if not items:
        return None

    return {
        "kind": "information_panel",
        "group_title": str(group_title or "Informasi dokumen"),
        "source_page": int(source_page),
        "source_bbox": table.get("source_bbox"),
        "title_bbox": table.get("header_source_bbox"),
        "items": items,
        "extraction_method": "native_document_form_geometry",
        "detection_confidence": table.get("detection_confidence"),
    }

def extract_key_value_groups(
    page: Any,
    visual_lines: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Extract visible content inside headed panels as separate metadata groups.

    The function is deliberately conservative. It needs a visible panel heading,
    source-positioned body text, and multiple content lines. It does not guess
    labels for unlabelled lines or synthesize values from context.
    """
    tables = [table for table in (existing_tables or []) if isinstance(table, dict)]
    vector_groups = _extract_from_vector_panels(page, visual_lines, tables)
    if vector_groups:
        return vector_groups
    # The positioned-heading fallback is also useful for digital PDFs whose
    # panels have no vector borders. It requires multiple horizontally
    # separated headings and contiguous source-positioned body lines.
    return _extract_from_paired_headings(page, visual_lines, tables)


def is_consumed_key_value_title_strip(
    table: dict[str, Any],
    key_value_groups: list[dict[str, Any]],
) -> bool:
    """Remove a one-row title strip only when its labels match detected groups."""
    if not isinstance(table, dict) or table.get("layout_type") == "key_value_group":
        return False
    row_count = int(table.get("row_count") or len(table.get("rows") or []))
    if row_count > 1:
        return False
    if table.get("header_detected"):
        values = table.get("headers") or []
    else:
        rows = table.get("rows") or []
        values = rows[0] if rows and isinstance(rows[0], (list, tuple)) else []
    labels = {
        re.sub(r"[^a-z0-9]+", "", _heading_text(value).casefold())
        for value in values if _heading_text(value)
    }
    group_titles = {
        re.sub(r"[^a-z0-9]+", "", _heading_text(group.get("group_title", "")).casefold())
        for group in key_value_groups
    }
    group_titles.discard("")
    return len(labels) >= 2 and labels.issubset(group_titles) and len(labels & group_titles) >= 2
