"""Internal amount cues for OCR row cleanup and duplicate-header suppression.

Positioned amount cues are used only to keep out-of-table totals from being
absorbed into OCR item rows. They are not emitted as metadata or tables.
"""
from __future__ import annotations

import re
from statistics import median
from typing import Any, Callable, Mapping

def build_summary_extraction(helpers: Mapping[str, Any]) -> dict[str, Callable[..., Any]]:
    """Bind active facade helpers to the summary extraction functions."""
    _clean_cell = helpers["_clean_cell"]
    _MONEY_TOKEN_RE = helpers["_MONEY_TOKEN_RE"]
    _word_runs_on_visual_baselines = helpers["_word_runs_on_visual_baselines"]
    _bbox_intersects = helpers["_bbox_intersects"]
    _bbox_overlap_ratio = helpers["_bbox_overlap_ratio"]
    _is_item_identifier = helpers["_is_item_identifier"]

    def _is_currency_marker(value: str) -> bool:
        """Recognize standalone currency markers without listing invoice labels."""
        cleaned = _clean_cell(value).strip(" _-:")
        return bool(
            re.fullmatch(r"\(?[A-Z]{3}\)?", cleaned)
            or re.fullmatch(r"[$€£¥₹]", cleaned)
        )

    def _find_summary_candidates(
        page: Any,
        visual_lines: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Find positioned label/value pairs using numeric formatting and geometry.

        No summary labels are whitelisted. Formatted amounts are paired with the
        closest text run on their left. A standalone currency marker between the
        label and amount is folded back into the label rather than mistaken for it.
        """
        lines = visual_lines if visual_lines is not None else _word_runs_on_visual_baselines(page)
        summaries: list[dict[str, Any]] = []
        for line in lines:
            runs = line["runs"]
            for index, run in enumerate(runs):
                matches = list(_MONEY_TOKEN_RE.finditer(run["text"]))
                if not matches or index == 0:
                    continue
                value_match = matches[-1]
                # Keep the complete source run. The token regex intentionally finds
                # a numeric anchor, but locale formats such as 43.050.000 may be
                # tokenized as a partial match; truncating to group(0) corrupts
                # thousands-separated amounts and drops currency/parentheses.
                value = _clean_cell(run["text"]).strip()
                label_run = runs[index - 1]
                label = _clean_cell(label_run["text"]).strip(" _-:")
                label_start_x = float(label_run["x0"])
                label_first_index = index - 1
                # Some layouts put a currency code/symbol in its own visual cell:
                # e.g. TOTAL AMOUNT | (YEN) | 2,040,000. Preserve the label text.
                if _is_currency_marker(label) and index >= 2:
                    previous = _clean_cell(runs[index - 2]["text"]).strip(" _-:")
                    if re.search(r"[A-Za-zÀ-ž]", previous):
                        label = f"{previous} ({label.strip('()')})".strip()
                        label_start_x = float(runs[index - 2]["x0"])
                        label_first_index = index - 2
                if not label or not re.search(r"[A-Za-zÀ-ž]", label):
                    continue

                # Avoid treating multiple amounts on one baseline as one summary:
                # only pair a label with a value when no later formatted amount is
                # present. This is useful for totals aligned at the far right.
                trailing = runs[index + 1:]
                if any(_MONEY_TOKEN_RE.search(item["text"]) for item in trailing):
                    continue
                gap = float(run["x0"]) - float(label_run["x1"])
                median_height = median([max(1.0, w["y1"] - w["y0"]) for w in line["words"]])
                # A generous geometric limit supports distant right-aligned totals,
                # while still requiring a plausible label/value relationship.
                page_width = float(page.rect.width)
                # Label/value summaries commonly span most of the printable page
                # width. Bound the gap to the page geometry, not a fixed point
                # threshold that rejects right-aligned totals on wide layouts.
                if gap < -2 or gap > max(page_width * 0.82, median_height * 18.0):
                    continue
                bbox = [
                    round(min(label_start_x, float(run["x0"])), 2),
                    round(min(float(label_run["y0"]), float(run["y0"])), 2),
                    round(max(float(label_run["x1"]), float(run["x1"])), 2),
                    round(max(float(label_run["y1"]), float(run["y1"])), 2),
                ]
                summaries.append({
                    "label": label.rstrip(" :\t–—-"),
                    # Label exactly as printed (e.g. "Total Discount : DKK").
                    "source_label": " ".join(
                        _clean_cell(item["text"]).strip() for item in runs[label_first_index:index]
                    ).strip(),
                    "value": value,
                    "source_page": int(getattr(page, "number", 0)) + 1,
                    "source_bbox": bbox,
                    "_y": float(line["y"]),
                })
        deduped: list[dict[str, Any]] = []
        seen: set[tuple[str, str, int]] = set()
        for item in sorted(summaries, key=lambda current: (current["_y"], current["source_bbox"][0])):
            key = (item["label"].casefold(), item["value"], round(item["_y"]))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

    def _detach_ocr_summary_candidates_from_item_rows(
        page: Any,
        tables: list[dict[str, Any]],
        candidates: list[dict[str, Any]],
        data_bottom: float | None,
    ) -> float | None:
        """Separate a positioned summary accidentally absorbed into the last OCR row.

        OCR line grouping can extend the last item's description box into a separate
        label/amount line below the item sequence. Detach only when the summary is
        geometrically inside that row, below its independently recognized item
        identifier, and its exact label/value text is present in a cell. No summary
        text or amount is inferred or rewritten.
        """
        if not getattr(page, "ocr_word_count", 0):
            return data_bottom
        page_items = [item for item in getattr(page, "items", []) if isinstance(item, dict)]

        def normalized_identifier(value: Any) -> str:
            return _clean_cell(value).strip().rstrip(".)").casefold()

        def remove_summary_phrase(text: str, label: str, value: str) -> str | None:
            label_words = r"\s+".join(re.escape(part) for part in label.split())
            value_pattern = re.escape(value.strip())
            pattern = re.compile(
                rf"(?<![\w]){label_words}\s*[:：]?\s*{value_pattern}(?![\w])",
                re.IGNORECASE,
            )
            cleaned, replacements = pattern.subn(" ", text, count=1)
            if not replacements:
                return None
            return _clean_cell(cleaned).strip(" :：")

        for candidate in candidates:
            summary_bbox = candidate.get("source_bbox")
            if not isinstance(summary_bbox, (list, tuple)) or len(summary_bbox) != 4:
                continue
            try:
                summary_box = [float(value) for value in summary_bbox]
                summary_y = float(candidate["_y"])
            except (KeyError, TypeError, ValueError):
                continue
            if summary_box[2] <= summary_box[0] or summary_box[3] <= summary_box[1]:
                continue

            for table in tables:
                if table.get("table_role", "line_items") == "document_header":
                    continue
                rows = table.get("rows")
                row_boxes = table.get("row_source_bboxes") or []
                if not isinstance(rows, list) or not rows:
                    continue
                overlapping_rows = [
                    row_index for row_index, row_box in enumerate(row_boxes[:len(rows)])
                    if isinstance(row_box, (list, tuple)) and len(row_box) == 4
                    and _bbox_intersects(summary_box, [float(value) for value in row_box])
                ]
                if not overlapping_rows:
                    continue

                # Summary text is only detached from the final source row, and only
                # when the OCR identifier on that row proves the summary is on a
                # later baseline. This leaves same-line item descriptions intact.
                row_index = max(overlapping_rows)
                row = rows[row_index]
                if not isinstance(row, (list, tuple)) or not row or not _is_item_identifier(_clean_cell(row[0])):
                    continue
                row_box = row_boxes[row_index]
                identifier = normalized_identifier(row[0])
                identifier_cell_boxes = table.get("cell_source_bboxes") or []
                identifier_box = (
                    identifier_cell_boxes[row_index][0]
                    if row_index < len(identifier_cell_boxes)
                    and identifier_cell_boxes[row_index]
                    else None
                )
                id_matches: list[dict[str, Any]] = []
                for item in page_items:
                    if normalized_identifier(item.get("text", "")) != identifier:
                        continue
                    try:
                        item_box = [float(item[key]) for key in ("x0", "y0", "x1", "y1")]
                    except (KeyError, TypeError, ValueError):
                        continue
                    if not _bbox_intersects(item_box, [float(value) for value in row_box]):
                        continue
                    if (
                        isinstance(identifier_box, (list, tuple))
                        and len(identifier_box) == 4
                        and not _bbox_intersects(item_box, [float(value) for value in identifier_box])
                    ):
                        continue
                    id_matches.append({"bbox": item_box, "text": item.get("text", "")})
                if not id_matches:
                    continue
                id_word = min(id_matches, key=lambda item: float(item["bbox"][0]))
                id_bbox = id_word["bbox"]
                id_height = max(1.0, id_bbox[3] - id_bbox[1])
                if summary_y <= id_bbox[3] + max(3.0, id_height * 0.55):
                    continue

                label, value = str(candidate.get("label", "")).strip(), str(candidate.get("value", "")).strip()
                if not label or not value:
                    continue
                values = list(row)
                cell_boxes = table.get("cell_source_bboxes") or []
                changed_columns: list[int] = []
                for column_index, cell in enumerate(values):
                    cell_box = (
                        cell_boxes[row_index][column_index]
                        if row_index < len(cell_boxes) and column_index < len(cell_boxes[row_index])
                        else row_box
                    )
                    if not isinstance(cell_box, (list, tuple)) or len(cell_box) != 4:
                        continue
                    if not _bbox_intersects(summary_box, [float(value) for value in cell_box]):
                        continue
                    cleaned = remove_summary_phrase(_clean_cell(cell), label, value)
                    if cleaned is None:
                        continue
                    values[column_index] = cleaned
                    changed_columns.append(column_index)
                if not changed_columns:
                    continue

                if isinstance(row, tuple):
                    rows[row_index] = tuple(values)
                else:
                    rows[row_index] = values
                new_bottom = max(float(row_box[1]), summary_box[1] - 1.0)
                row_boxes[row_index] = [*map(float, row_box[:3]), new_bottom]
                table["row_source_bboxes"] = row_boxes
                for box_collection_name in ("cell_source_bboxes", "row_band_bboxes"):
                    box_collection = table.get(box_collection_name) or []
                    if row_index >= len(box_collection):
                        continue
                    row_cells = box_collection[row_index]
                    if not isinstance(row_cells, list):
                        continue
                    for column_index in changed_columns:
                        if column_index >= len(row_cells):
                            continue
                        cell_box = row_cells[column_index]
                        if isinstance(cell_box, (list, tuple)) and len(cell_box) == 4:
                            row_cells[column_index] = [
                                float(cell_box[0]), float(cell_box[1]), float(cell_box[2]),
                                min(float(cell_box[3]), new_bottom),
                            ]
                    box_collection[row_index] = row_cells
                    table[box_collection_name] = box_collection
                source_box = table.get("source_bbox")
                if isinstance(source_box, (list, tuple)) and len(source_box) == 4:
                    table["source_bbox"] = [
                        float(source_box[0]), float(source_box[1]), float(source_box[2]),
                        min(float(source_box[3]), new_bottom),
                    ]
                data_bottom = new_bottom if data_bottom is None else min(data_bottom, new_bottom)
                break
        return data_bottom

    def _suppress_duplicate_ocr_header_rows(table: dict[str, Any]) -> None:
        """Remove leading OCR rows that repeat a whole or partial header.

        OCR may merge adjacent header cells into one string (for example,
        ``"NO.) DESCRIPTION"``) instead of reproducing the header as separate
        columns. Treat a short, ordered sequence of header tokens as a header
        fragment only in the first few rows and only when no numeric/item key
        is present, so legitimate descriptions later in the table are retained.
        """
        rows = table.get("rows")
        if not isinstance(rows, list) or not rows:
            return
        header_rows = table.get("header_rows")
        headers = table.get("headers")
        candidates = header_rows if isinstance(header_rows, list) and header_rows else (
            [headers] if isinstance(headers, list) and headers else []
        )
        if not candidates:
            return

        def norm(values: Any) -> list[str]:
            if not isinstance(values, (list, tuple)):
                return []
            return [re.sub(r"[\W_]+", "", _clean_cell(value).casefold()) for value in values]

        def tokens(values: Any) -> list[str]:
            if not isinstance(values, (list, tuple)):
                values = [values]
            text = " ".join(_clean_cell(value).casefold() for value in values if _clean_cell(value))
            return re.findall(r"[a-z0-9]+", text)

        normalized_headers = [norm(row) for row in candidates]
        header_token_rows = [tokens(row) for row in candidates]
        kept = []
        kept_indexes: list[int] = []
        boxes = table.get("row_source_bboxes") or []
        for index, row in enumerate(rows):
            current = norm(row)
            # A genuine data row can repeat a heading phrase later in the table.
            # Header echoes belong to the header band, so limit suppression to
            # the first three rows of the extracted table.
            if index > 2:
                kept.append(row)
                kept_indexes.append(index)
                continue
            duplicate = False
            for header in normalized_headers:
                if not current or len(current) != len(header):
                    continue
                nonempty = [(a, b) for a, b in zip(current, header) if a or b]
                if not nonempty:
                    continue
                exact = sum(a == b for a, b in nonempty) / len(nonempty)
                if exact >= 0.90:
                    duplicate = True
                    break
            if not duplicate:
                row_tokens = tokens(row)
                # Detect a header fragment that OCR collapsed into one cell.
                # Require an ordered contiguous token sequence, at least two
                # header terms, and no numeric/identifier evidence.
                if 2 <= len(row_tokens) <= 6 and not any(
                    re.search(r"\d", _clean_cell(value)) or _is_item_identifier(_clean_cell(value))
                    for value in (row if isinstance(row, (list, tuple)) else [row])
                    if _clean_cell(value)
                ):
                    for header_tokens in header_token_rows:
                        if len(row_tokens) > len(header_tokens):
                            continue
                        if any(
                            header_tokens[offset:offset + len(row_tokens)] == row_tokens
                            for offset in range(len(header_tokens) - len(row_tokens) + 1)
                        ):
                            duplicate = True
                            break
            if not duplicate:
                kept.append(row)
                kept_indexes.append(index)

        if len(kept) != len(rows):
            table["rows"] = kept
            table["row_count"] = len(kept)
            table["duplicate_header_rows_removed"] = len(rows) - len(kept)
            if isinstance(boxes, list) and len(boxes) == len(rows):
                table["row_source_bboxes"] = [boxes[index] for index in kept_indexes]
            for key in ("row_band_bboxes", "cell_source_bboxes", "cell_bboxes"):
                collection = table.get(key)
                if isinstance(collection, list) and len(collection) == len(rows):
                    table[key] = [collection[index] for index in kept_indexes]

    return {
        "_is_currency_marker": _is_currency_marker,
        "_find_summary_candidates": _find_summary_candidates,
        "_detach_ocr_summary_candidates_from_item_rows": _detach_ocr_summary_candidates_from_item_rows,
        "_suppress_duplicate_ocr_header_rows": _suppress_duplicate_ocr_header_rows,
    }
