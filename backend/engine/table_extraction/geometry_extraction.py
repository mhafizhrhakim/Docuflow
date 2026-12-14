"""Geometry-anchored reconstruction of borderless and unruled tables.

This module owns the high-level geometry reconstruction path. Shared OCR lane,
header, and text helpers are injected by the legacy facade so existing runtime
patching and test seams remain compatible without introducing circular imports.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import math
import re
from statistics import median
from typing import Any, Callable, Mapping

# "Type: Freight", "Section: Engine room": a short label, a colon, a value.
_SECTION_LABEL_LINE = re.compile(r"^\s*([A-Za-zÀ-ž][A-Za-zÀ-ž .\-/]{0,30}?)\s*:\s*\S")


def _reconcile_observed_data_lanes_to_headers(
    observed_lanes: list[float],
    header_runs: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    *,
    header_y: float,
    first_anchor_tolerance: float = 10.0,
) -> list[float]:
    """Reconcile one extra repeated body lane with the visual header columns.

    Repeated numeric values (especially right-aligned prices) can begin at
    slightly different x-coordinates even when they belong to the same source
    column. When that creates exactly one more observed lane than header cells,
    map the non-leading lanes to the nearest header *span* and collapse only
    lanes that independently map to the same header. The identifier and
    following prose lanes are kept separate only when repeated source rows
    prove that two distinct starts exist immediately after the left edge.

    This deliberately refuses ambiguous or many-to-one mappings that do not
    cover every header column. In those cases the caller keeps the original
    header geometry and marks no inferred correction.
    """
    if len(header_runs) < 3 or len(observed_lanes) != len(header_runs) + 1:
        return observed_lanes

    lanes = [float(value) for value in observed_lanes]
    if any(right <= left for left, right in zip(lanes, lanes[1:])):
        return observed_lanes

    first_header = header_runs[0]
    second_header = header_runs[1]
    if abs(lanes[0] - float(first_header["x0"])) > first_anchor_tolerance:
        return observed_lanes

    # The split first identifier/description lanes are accepted only when
    # multiple item rows visibly contain a compact left token followed by a
    # substantial prose run at the same two x starts. This prevents ordinary
    # indentation or a one-off note from becoming a new table column.
    supporting_rows = 0
    for line in lines:
        y = float(line.get("y", 0.0))
        if y <= header_y + 8.0 or y > header_y + 280.0:
            continue
        runs = sorted(
            [run for run in line.get("runs", []) if isinstance(run, dict)],
            key=lambda run: float(run.get("x0", 0.0)),
        )
        if len(runs) < 2:
            continue
        first_text = str(runs[0].get("text", "")).strip()
        second_text = str(runs[1].get("text", "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_-]{0,11}[.)]?", first_text):
            continue
        if abs(float(runs[0]["x0"]) - lanes[0]) > first_anchor_tolerance:
            continue
        if abs(float(runs[1]["x0"]) - lanes[1]) > first_anchor_tolerance:
            continue
        if len(second_text.split()) < 2 or not re.search(r"[A-Za-zÀ-ž]", second_text):
            continue
        supporting_rows += 1
    if supporting_rows < 2:
        return observed_lanes

    # The first lane is the compact identifier; the second is the following
    # wide prose lane. Remaining lanes are reconciled against their actual
    # header spans. Right-aligned numeric cells may therefore contribute more
    # than one observed left edge to the same header column.
    grouped: dict[int, list[float]] = {0: [lanes[0]], 1: [lanes[1]]}
    previous_column = 1
    max_span_distance = max(16.0, max(
        float(run["x1"]) - float(run["x0"]) for run in header_runs
    ) * 0.65)
    for lane in lanes[2:]:
        distances = []
        for column, run in enumerate(header_runs[2:], start=2):
            left = float(run["x0"])
            right = float(run["x1"])
            distance = max(left - lane, 0.0, lane - right)
            distances.append((distance, column))
        if not distances:
            return observed_lanes
        distance, column = min(distances, key=lambda item: (item[0], item[1]))
        if distance > max_span_distance or column < previous_column:
            return observed_lanes
        grouped.setdefault(column, []).append(lane)
        previous_column = column

    if any(column not in grouped for column in range(len(header_runs))):
        return observed_lanes

    reconciled = [float(lanes[0]), float(lanes[1])]
    for column in range(2, len(header_runs)):
        values = grouped[column]
        reconciled.append(float(median(values)))
    if len(reconciled) != len(header_runs) or any(
        right <= left for left, right in zip(reconciled, reconciled[1:])
    ):
        return observed_lanes
    return reconciled


def _continuation_marker_present(runs: list[dict[str, Any]]) -> bool:
    """Identify a visibly indented continuation line without matching its text."""
    if not runs:
        return False
    first_text = str(runs[0].get("text", "")).lstrip()
    return bool(re.match(r"^[┗└├↳➤•▪‣·]", first_text))


_CONTEXT_FIELD_LABELS = (
    "SERIAL", "NUMBER", "NAME", "DATE", "TYPE", "MODEL", "CODE",
    "QTY", "UNIT", "REF", "ADDRESS", "VESSEL", "PORT", "CUSTOMER",
    "SUPPLIER", "ATTN", "FORWARDER",
)


def _split_fused_context_field_labels(text: str) -> str:
    """Separate a fused PDF text token when its suffix is a field label.

    Some digital PDFs encode adjacent label/value text as one word even though
    the visual layout has a normal word gap (for example ``STERILIZEDNAME:``).
    This conservative pass is restricted to section-context text and requires
    the fused suffix to be followed by a label delimiter or ``NUMBER``.
    """
    tokens = str(text or "").split()
    for index, token in enumerate(tokens):
        next_token = tokens[index + 1].strip() if index + 1 < len(tokens) else ""
        for label in _CONTEXT_FIELD_LABELS:
            match = re.fullmatch(
                rf"(?P<prefix>[A-Za-zÀ-ž][A-Za-zÀ-ž0-9&'./()_-]{{3,}}?)"
                rf"(?P<label>{label})(?P<suffix>[,;.]?)",
                token,
                flags=re.IGNORECASE,
            )
            if not match:
                continue
            next_upper = next_token.upper().strip(":=,;.")
            if next_token not in {":", "="} and not (
                label == "SERIAL" and next_upper == "NUMBER"
            ):
                continue
            tokens[index] = (
                f"{match.group('prefix')} {match.group('label')}"
                f"{match.group('suffix')}"
            )
            break
    return " ".join(tokens)


def _normalize_section_context_lines(lines: list[str]) -> list[str]:
    """Recover field/value line breaks from adjacent section-context baselines."""
    normalized = [
        _split_fused_context_field_labels(str(line)).strip()
        for line in lines if str(line).strip()
    ]
    output: list[str] = []
    index = 0
    field_pattern = (
        r"(?:SERIAL\s+NUMBER|NAME|DATE|TYPE|MODEL|CODE|QTY|UNIT|REF|"
        r"ADDRESS|VESSEL|PORT|CUSTOMER|SUPPLIER|ATTN|FORWARDER|NUMBER)"
        r"\s*[:=]"
    )
    while index < len(normalized):
        current = normalized[index]
        trailing_label = re.search(rf"\b{field_pattern}\s*$", current, re.IGNORECASE)
        if trailing_label and index + 1 < len(normalized):
            following = normalized[index + 1]
            next_label = re.search(rf"\b{field_pattern}", following, re.IGNORECASE)
            value_prefix = following[:next_label.start()].strip() if next_label else ""
            current_prefix = current[:trailing_label.start()].strip()
            if next_label and value_prefix and current_prefix:
                output.append(current_prefix)
                output.append(f"{current[trailing_label.start():].strip()} {value_prefix}".strip())
                output.append(following[next_label.start():].strip())
                index += 2
                continue
        output.append(current)
        index += 1
    return [line for line in output if line]


def _merge_adjacent_section_context_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge nearby section-context fragments from the same visual text lane."""
    merged: list[dict[str, Any]] = []
    for source in rows:
        current = dict(source)
        if merged and current.get("type") == "section_context":
            previous = merged[-1]
            previous_box = previous.get("source_bbox")
            current_box = current.get("source_bbox")
            same_column = current.get("column_index") == previous.get("column_index")
            if (
                previous.get("type") == "section_context"
                and same_column
                and isinstance(previous_box, (list, tuple)) and len(previous_box) >= 4
                and isinstance(current_box, (list, tuple)) and len(current_box) >= 4
            ):
                vertical_gap = float(current_box[1]) - float(previous_box[3])
                horizontal_distance = abs(float(current_box[0]) - float(previous_box[0]))
                if -3.0 <= vertical_gap <= 24.0 and horizontal_distance <= 18.0:
                    previous_lines = str(previous.get("text", "")).splitlines()
                    current_lines = str(current.get("text", "")).splitlines()
                    normalized_lines = _normalize_section_context_lines(
                        previous_lines + current_lines
                    )
                    text = "\n".join(normalized_lines)
                    previous["text"] = text
                    previous["cells"] = [text]
                    previous["source_bbox"] = [
                        round(min(float(previous_box[0]), float(current_box[0])), 2),
                        round(min(float(previous_box[1]), float(current_box[1])), 2),
                        round(max(float(previous_box[2]), float(current_box[2])), 2),
                        round(max(float(previous_box[3]), float(current_box[3])), 2),
                    ]
                    continue
        if current.get("type") == "section_context":
            lines = _normalize_section_context_lines(str(current.get("text", "")).splitlines())
            current["text"] = "\n".join(lines)
            current["cells"] = [current["text"]]
        merged.append(current)
    return merged


def _join_cell_fragments(
    fragments: list[str], line_break_positions: set[int] | None = None,
) -> str:
    """Join cell fragments while preserving explicitly marked continuation lines."""
    breaks = line_break_positions or set()
    output = ""
    for index, fragment in enumerate(fragments):
        value = str(fragment or "").strip()
        if not value:
            continue
        separator = "\n" if index in breaks else " "
        output = f"{output}{separator if output else ''}{value}"
    return re.sub(r"[ \t]{2,}", " ", output).strip()


def _is_number_glued_identifier(text: Any) -> bool:
    """A row number and a code read together as one OCR word."""
    try:
        match = re.fullmatch(r"\(?\d{1,4}[.)]?\s+(\S+)", str(text or "").strip())
        if not match:
            return False
        from .text_utils import _is_item_identifier as is_identifier

        return bool(is_identifier(match.group(1))) and any(
            character.isdigit() for character in match.group(1)
        )
    except Exception:
        return False


def _is_full_item_row(cells: list[str]) -> bool:
    """A complete item row: most columns filled, at least two digit values,
    and a digit-bearing last value (an amount). Wrapped description lines,
    section titles and total lines do not pass."""
    try:
        others = [str(cell or "").strip() for cell in cells[1:]]
        if sum(bool(value) for value in others) < max(3, math.ceil(len(others) * 0.6)):
            return False
        digit_values = [value for value in others if re.search(r"\d", value)]
        last = next((value for value in reversed(others) if value), "")
        return len(digit_values) >= 2 and bool(re.search(r"\d", last))
    except Exception:
        return False


def extract_geometry_table(
    page: Any,
    lines: list[dict[str, Any]],
    summary_candidates: list[dict[str, Any]] | None = None,
    *,
    header_hint: dict[str, Any] | None = None,
    stop_before_y: float | None = None,
    helpers: Mapping[str, Callable[..., Any]],
) -> tuple[dict[str, Any] | None, float | None]:
    """Reconstruct an unruled table using its observed header and x geometry.

    Unlike the prior fallback, a row no longer needs three numeric tokens.
    The header anchors the column layout; compact row identifiers or repeated
    aligned cell occupancy identify data rows. The search stops at a large gap
    after a discovered row sequence, reducing the chance of absorbing later
    notes or legal text.
    """
    _assign_continuation_column = helpers['_assign_continuation_column']
    _assign_run_to_geometry_column = helpers['_assign_run_to_geometry_column']
    _candidate_header_records = helpers['_candidate_header_records']
    _clean_cell = helpers['_clean_cell']
    _column_boundaries_from_header = helpers['_column_boundaries_from_header']
    _column_boundaries_from_observed_lanes = helpers['_column_boundaries_from_observed_lanes']
    _estimate_ocr_column_x_slope = helpers['_estimate_ocr_column_x_slope']
    _infer_ocr_continuation_column = helpers['_infer_ocr_continuation_column']
    _is_item_identifier = helpers['_is_item_identifier']
    _is_numeric_token = helpers['_is_numeric_token']
    _is_wide_observed_text_lane = helpers['_is_wide_observed_text_lane']
    _line_column_cells = helpers['_line_column_cells']
    _merge_stacked_header_labels = helpers['_merge_stacked_header_labels']
    _shift_line_x = helpers['_shift_line_x']
    _split_header_runs_by_observed_lanes = helpers['_split_header_runs_by_observed_lanes']
    _split_run_at_column_boundaries = helpers['_split_run_at_column_boundaries']
    _split_run_on_observed_lanes = helpers['_split_run_on_observed_lanes']
    page_width = float(page.rect.width)
    is_ocr_page = bool(getattr(page, "ocr_word_count", 0))

    def line_starts_left_of_table(line: dict[str, Any], table_left: float, tolerance: float) -> bool:
        """True when a run of ``line`` lies entirely left of the table edge.

        Only an alphabetic label counts, ending clearly (8 pt) before the first
        column begins; a slightly outdented number or code does not.
        """
        for run in line.get("runs", []):
            if not isinstance(run, dict):
                continue
            if float(run.get("x1", 0.0)) < table_left - 8.0 and re.search(
                r"[A-Za-zÀ-ž]{3,}", str(run.get("text", ""))
            ):
                return True
        return False

    def header_is_ruled_table_head(
        header: dict[str, Any], rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]] | None:
        """Rows of a borderless table whose header carries a printed mark, or None.

        Each label is a short caption (no colon, at most five words); the rows
        under it repeat at a steady pitch; and the header is marked by one
        printed rule under it across all its labels, or (v2.20) by a shaded
        band behind it. Rows after a clearly wider gap (a signature line under
        the table) are not part of it.
        """
        runs = [run for run in header.get("runs", []) if isinstance(run, dict)]
        if len(runs) < 2:
            return None
        for run in runs:
            text = re.sub(r"\s+", " ", str(run.get("text", ""))).strip()
            if not text or ":" in text or len(text.split(" ")) > 5:
                return None
        rows = _steady_pitch_rows(rows)
        if len(rows) < 2:
            return None
        row_ys = [float(row["y"]) for row in rows]
        gaps = [right - left for left, right in zip(row_ys, row_ys[1:])]
        if gaps and (min(gaps) <= 0 or max(gaps) > min(gaps) * 1.8):
            return None
        # Table rows are padded; a single-spaced block (an address under
        # "Bill To | Ship To") is one paragraph per lane, not rows.
        row_heights = [
            float(run.get("y1", 0.0)) - float(run.get("y0", 0.0))
            for row in rows for run in row["line"].get("runs", []) if isinstance(run, dict)
        ]
        row_heights = [height for height in row_heights if height > 0]
        # OCR boxes are taller than the glyphs (about 1.6-1.8x the font size,
        # digital text boxes about 1.2x), so the same row pitch measures
        # smaller against them. Single-spaced text stays below both limits.
        spacing_factor = 1.1 if is_ocr_page else 1.5
        if gaps and row_heights and median(gaps) < median(row_heights) * spacing_factor:
            return None
        header_bottom = max(float(run.get("y1", 0.0)) for run in runs)
        header_height = max(
            1.0, median(float(run.get("y1", 0.0)) - float(run.get("y0", 0.0)) for run in runs)
        )
        first_top = min(
            (float(run.get("y0", 0.0)) for run in rows[0]["line"].get("runs", []) if isinstance(run, dict)),
            default=float(rows[0]["y"]),
        )
        band_top = header_bottom - header_height * 0.25
        band_bottom = min(first_top, header_bottom + header_height * 2.5)
        if band_bottom - band_top < 1.0:
            return None
        x_left = float(runs[0].get("x0", 0.0))
        x_right = float(runs[-1].get("x1", 0.0))
        header_top = min(float(run.get("y0", 0.0)) for run in runs)
        first_bottom = max(
            (float(run.get("y1", 0.0)) for run in rows[0]["line"].get("runs", []) if isinstance(run, dict)),
            default=float(rows[0]["y"]),
        )
        # The header is marked either by a rule under it or (v2.20) by a shaded
        # band behind it, as in "Indikator | Hasil | Tindak Lanjut" on grey.
        if not (
            _rule_runs_under_header(
                page, x_left=x_left, x_right=x_right, y_top=band_top, y_bottom=band_bottom,
                is_ocr_page=is_ocr_page,
            )
            or _shaded_band_behind_header(
                page, x_left=x_left, x_right=x_right,
                header_top=header_top, header_bottom=header_bottom,
                row_top=first_top, row_bottom=first_bottom,
                is_ocr_page=is_ocr_page,
            )
        ):
            return None
        # Only the header is ruled. Rules between the data rows as well mean
        # a ruled grid or a row-ruled table (and the "header" here is just one
        # of its rows); those have their own detectors.
        # Searched from one row's middle to the next row's middle: OCR boxes
        # of a ruled grid often reach the rule, leaving no gap between them.
        for upper, lower in zip(rows, rows[1:3]):
            if _rule_runs_under_header(
                page, x_left=x_left, x_right=x_right,
                y_top=float(upper["y"]), y_bottom=float(lower["y"]),
                is_ocr_page=is_ocr_page,
            ):
                return None
        return rows

    header_candidates = (
        [header_hint]
        if header_hint is not None
        else _candidate_header_records(lines, page_width, ocr_page=is_ocr_page)
    )
    if not header_candidates:
        return None, None

    evaluated: list[tuple[
        float, dict[str, Any], list[dict[str, Any]], list[float], list[str],
        list[float], float, float,
    ]] = []
    # Visual baselines are y-sorted; use geometric bands to avoid rescanning
    # lines outside each header, context, or data-row region.
    line_y_positions = [float(line["y"]) for line in lines]
    ocr_x_slope = _estimate_ocr_column_x_slope(lines, page_width) if is_ocr_page else 0.0
    for original_header in header_candidates:
        header = _split_header_runs_by_observed_lanes(
            original_header, lines, ocr_page=is_ocr_page
        )
        header = _split_header_runs_over_sub_labels(header, lines)
        header = _split_header_runs_on_right_aligned_lanes(header, lines)
        headers, centers, column_starts = _merge_stacked_header_labels(
            header, lines, page_width=page_width, ocr_page=is_ocr_page
        )
        column_boundaries = _column_boundaries_from_header(header["runs"])
        if len(headers) < 2:
            continue
        header_y = float(header["y"])
        x_slope = ocr_x_slope
        first_col_left = float(header["runs"][0]["x0"])
        col0_right = (column_starts[0] + column_starts[1]) / 2 if len(column_starts) > 1 else float(header["runs"][0]["x1"]) + 30
        anchors: list[dict[str, Any]] = []
        header_heights = [
            max(1.0, float(run["y1"]) - float(run["y0"]))
            for run in header["runs"]
        ]
        anchor_clearance = (
            max(2.0, float(median(header_heights)) * 0.55)
            if is_ocr_page else 13.0
        )
        first_anchor_line = bisect_right(line_y_positions, header_y + anchor_clearance)
        body_stop_y: float | None = None
        unread_identifier_rows: list[dict[str, Any]] = []
        number_only_rows: list[dict[str, Any]] = []

        def is_row_without_read_identifier(cells: list[list[dict[str, Any]]]) -> bool:
            """A full item row whose small row number OCR did not read.

            It fills most columns (code, quantity, unit, amount) and ends in
            a digit-bearing value, unlike a wrapped description line (one
            lane) or a total line (two cells).
            """
            populated = [bool(cell) for cell in cells[1:]]
            if sum(populated) < max(3, math.ceil((len(cells) - 1) * 0.6)):
                return False
            digit_cells = [
                cell for cell in cells[1:]
                if cell and re.search(r"\d", " ".join(str(run.get("text", "")) for run in cell))
            ]
            last = next((cell for cell in reversed(cells) if cell), [])
            return len(digit_cells) >= 2 and bool(
                re.search(r"\d", " ".join(str(run.get("text", "")) for run in last))
            )
        # Generic fallback for tables whose rows are not led by an item number
        # or code (bank lists, charge breakdowns, payment terms, key/value
        # grids). Rows qualify by alignment to the header's own column lanes;
        # the run must be contiguous below the header. Used only when no
        # identifier-led row exists, so identifier tables are unaffected.
        lane_anchors: list[dict[str, Any]] = []
        lane_anchor_open = True
        min_lane_columns = max(2, int(math.ceil(len(headers) * 0.6)))
        header_pitch = max(header_heights) if header_heights else 8.0
        for line in lines[first_anchor_line:]:
            y = float(line["y"])
            if stop_before_y is not None and y >= float(stop_before_y):
                break
            # Later candidate anchors beyond this same gap are discarded below
            # when the table's contiguous row sequence is formed. Stop here so
            # unrelated footer/notes text is not scanned as table geometry.
            # v2.33: empty numbered rows count as rows for this gap too.
            last_row_y = None
            if anchors:
                last_row_y = float(anchors[-1]["y"])
                if number_only_rows:
                    last_row_y = max(last_row_y, float(number_only_rows[-1]["y"]))
            if last_row_y is not None and y - last_row_y > 112.0:
                break
            # Stay within the page; later non-table sections are cut off by a
            # large vertical gap between row starts.
            x_shift = x_slope * (y - header_y)
            aligned_line = _shift_line_x(line, x_shift)
            aligned_column_starts = [float(start) - x_shift for start in column_starts]
            cells = _line_column_cells(
                aligned_line, aligned_column_starts, len(headers), column_boundaries
            )
            first_column_gap = (
                max(0.0, aligned_column_starts[1] - aligned_column_starts[0])
                if len(aligned_column_starts) > 1 else 0.0
            )
            first_anchor_tolerance = max(18.0, min(48.0, first_column_gap * 0.55))
            anchor_column_left = aligned_column_starts[0] if aligned_column_starts else first_col_left
            first_candidates = [
                run for run in cells[0]
                if (
                    _is_item_identifier(run["text"])
                    # v2.31: OCR can read the row number and the code beside
                    # it as one word ("2 31000000027"); the row was then glued
                    # onto the item above and its numbers were lost.
                    or (is_ocr_page and _is_number_glued_identifier(run["text"]))
                )
                # A compact code embedded after a label (for example
                # "Hull No. H2535") is metadata, not an item row ID. Keep
                # anchors near the observed first-column start, with tolerance
                # scaled to that column's geometry.
                and float(run["x0"]) <= anchor_column_left + first_anchor_tolerance
                and float(run["x1"]) >= anchor_column_left - 8
            ]
            if lane_anchor_open:
                previous_y = (
                    float(lane_anchors[-1]["y"]) if lane_anchors else header_y
                )
                populated = sum(bool(cell) for cell in cells)
                lane_fit = (
                    bool(cells[0])
                    and populated >= min_lane_columns
                    and all(
                        float(run["x0"]) >= anchor_column_left - first_anchor_tolerance
                        for cell in cells for run in cell
                    )
                )
                if lane_fit and y - previous_y <= max(28.0, header_pitch * 3.0):
                    lane_anchors.append({"y": y, "line": line, "cells": cells})
                else:
                    lane_anchor_open = False
            if (
                anchors
                and line_starts_left_of_table(aligned_line, anchor_column_left, first_anchor_tolerance)
                and not any(
                    line_starts_left_of_table(
                        _shift_line_x(anchor["line"], x_slope * (float(anchor["y"]) - header_y)),
                        anchor_column_left,
                        first_anchor_tolerance,
                    )
                    for anchor in anchors
                )
            ):
                # The rows found so far keep their text inside the table. A
                # line carrying text left of the table edge ("Sell-to Customer
                # No. | 4738041200") starts the next block of the page; any
                # code-like value in it is not another item row.
                body_stop_y = y
                break
            if not first_candidates:
                if is_ocr_page and len(headers) >= 4 and not cells[0] and is_row_without_read_identifier(cells):
                    unread_identifier_rows.append({"y": y, "line": line, "cells": cells, "missing_identifier": True})
                continue
            populated_columns = sum(bool(cell) for cell in cells)
            # Avoid row-looking metadata that has an identifier but no spread
            # across the detected columns. At least one non-index cell is needed.
            other_text = [run for cell in cells[1:] for run in cell]
            if populated_columns < 2 or not other_text:
                # v2.33: an empty row that only carries its own number (a
                # weekend line on a timesheet, an unused numbered line) is
                # kept aside; it becomes a row below only when it continues
                # the numbering of the rows around it.
                if _row_number_value(cells[0]) is not None and not other_text:
                    number_only_rows.append({"y": y, "line": line, "cells": cells, "number_only": True})
                continue
            anchors.append({"y": y, "line": line, "cells": cells})
        anchors.sort(key=lambda item: item["y"])
        if len(anchors) >= 2 and number_only_rows:
            anchors = _with_number_only_rows(anchors, number_only_rows, lines, len(headers))
        if len(anchors) >= 2 and unread_identifier_rows:
            # Rows whose number OCR missed would otherwise be glued onto the
            # neighbouring item. Keep them as rows inside the numbered run,
            # flagged for review; they never start or extend a table alone.
            gaps = [right["y"] - left["y"] for left, right in zip(anchors, anchors[1:])]
            pitch = float(median(gaps))
            low = float(anchors[0]["y"]) - pitch * 1.5
            high = float(anchors[-1]["y"]) + pitch * 1.5
            for row in unread_identifier_rows:
                if not low <= float(row["y"]) <= high:
                    continue
                if any(abs(float(row["y"]) - float(anchor["y"])) < pitch * 0.6 for anchor in anchors):
                    continue
                anchors.append(row)
            anchors.sort(key=lambda item: item["y"])
        if not anchors and len(lane_anchors) >= 2 and len(headers) >= 3:
            # Address panels and label/value prose align to lanes too. A real
            # data table carries at least one column whose values are
            # consistently short and digit-bearing (amounts, dates, codes).
            def value_lane(column: int) -> bool:
                values = [
                    " ".join(str(run.get("text", "")) for run in anchor["cells"][column]).strip()
                    for anchor in lane_anchors if column < len(anchor["cells"])
                ]
                values = [value for value in values if value]
                return len(values) >= 2 and all(
                    len(value) <= 24 and sum(ch.isdigit() for ch in value) >= max(1, len(value) * 0.3)
                    for value in values
                )
            if any(value_lane(column) for column in range(1, len(headers))):
                anchors = lane_anchors
        if not anchors and len(lane_anchors) >= 2:
            # Rows led by plain text ("Total SKU dipantau | 6 SKU") under a
            # header that carries its own printed mark (a rule under it or a
            # shaded band behind it): a borderless table, any column count.
            marked_rows = header_is_ruled_table_head(header, lane_anchors)
            if marked_rows:
                # Text-led rows: the row's own line is the row, never a wrapped
                # continuation of the row above (v2.20).
                anchors = [dict(row, text_led=True) for row in marked_rows]
        if not anchors:
            continue

        # Drop improbable anchor jumps. A gap can be larger than a normal item
        # line because a description may wrap; allow a wide band, but do not
        # jump into a distant notes/remarks section lower on the page.
        grouped_anchors: list[dict[str, Any]] = []
        for anchor in anchors:
            if grouped_anchors:
                gap = anchor["y"] - grouped_anchors[-1]["y"]
                if gap > 112.0:
                    break
            grouped_anchors.append(anchor)
        if not grouped_anchors:
            continue

        # Rank header/data combinations: more independent item starts and a
        # wider, more distributed header are stronger evidence of a true table.
        mean_distance = median([item["y"] - header_y for item in grouped_anchors])
        # Prefer the closest preceding header band when multiple plausible bands
        # can anchor the same item rows. This helps prevent nearby document
        # metadata from winning over the actual table header on OCR pages.
        first_anchor_distance = max(0.0, float(grouped_anchors[0]["y"]) - header_y)
        header_text = " ".join(str(run.get("text", "")) for run in header["runs"])
        header_alphanumeric = re.sub(r"[^A-Za-z0-9]", "", header_text)
        header_digit_share = (
            sum(character.isdigit() for character in header_alphanumeric)
            / max(1, len(header_alphanumeric))
        )
        score = (
            len(grouped_anchors) * 20
            + len(headers) * 2
            + float(header["coverage"]) * 10
            - header_digit_share * 40
            - mean_distance / 25
            - first_anchor_distance * 0.4
        )
        if is_ocr_page:
            observed_lane_count = len(header.get("observed_data_lanes", []))
            # When repeated OCR rows expose more stable cell starts than a
            # candidate header has labels, that candidate is likely a nearby
            # metadata band (or a header that OCR merged). Prefer candidates
            # whose labels can be reconciled with those independently observed
            # lanes; a later true header is stronger evidence than a page title.
            if observed_lane_count >= 3 and len(grouped_anchors) >= 3:
                missing_header_lanes = max(0, observed_lane_count - len(headers))
                score -= min(60.0, missing_header_lanes * 12.0)
        if body_stop_y is not None:
            header = dict(header)
            header["body_stop_y"] = body_stop_y
        evaluated.append((
            score, header, grouped_anchors, column_starts, headers, centers,
            header_y, x_slope,
        ))

    if not evaluated:
        return None, None
    evaluated.sort(key=lambda item: item[0], reverse=True)
    score, header, anchors, column_starts, headers, centers, header_y, x_slope = evaluated[0]

    # Convert the raw header line into a true table bbox, preserving all content
    # from each item start through the next item start only when text remains
    # aligned with the observed column starts. This captures wrapped descriptions
    # without swallowing isolated subtotal amounts into the previous row.
    header_column_starts = [float(run["x0"]) for run in header["runs"]]
    observed_data_lanes = [float(value) for value in header.get("observed_data_lanes", [])]
    raw_observed_data_lanes = list(observed_data_lanes)
    observed_data_lanes = _reconcile_observed_data_lanes_to_headers(
        observed_data_lanes,
        header.get("runs", []),
        lines,
        header_y=header_y,
    )
    observed_lanes_reconciled = observed_data_lanes != raw_observed_data_lanes
    observed_lane_gaps = [
        right - left
        for left, right in zip(observed_data_lanes, observed_data_lanes[1:])
    ]
    # Header labels can be visually centered far from where body text begins.
    # When repeated identifier rows provide a one-to-one set of body lanes,
    # use those observed starts for assigning row text while retaining the
    # source header geometry for its boundaries and provenance. This prevents
    # a long description run from being assigned to the identifier column just
    # because it begins left of the midpoint between widely separated labels.
    # Observed lanes must also respect the header order: lane i has to start
    # after header i-1 begins and before header i+1 begins. A lane list with the
    # right count can still be wrong (a one-character column missed while a
    # right-aligned number column is counted twice); trusting it shifted whole
    # columns silently. Centered labels far from their body lane still pass.
    header_starts_for_order = [float(run["x0"]) for run in header["runs"]]
    observed_lanes_respect_header_order = (
        len(header_starts_for_order) == len(observed_data_lanes)
        and all(
            (index == 0 or lane > header_starts_for_order[index - 1])
            and (
                index + 1 >= len(header_starts_for_order)
                or lane < header_starts_for_order[index + 1]
            )
            for index, lane in enumerate(observed_data_lanes)
        )
    )
    has_aligned_observed_lanes = (
        len(observed_data_lanes) == len(headers)
        and observed_lane_gaps
        and min(observed_lane_gaps) >= 9.0
        and all(left < right for left, right in zip(observed_data_lanes, observed_data_lanes[1:]))
        and observed_lanes_respect_header_order
    )
    if has_aligned_observed_lanes:
        column_starts = observed_data_lanes
    else:
        column_starts = header_column_starts
    column_boundaries = _column_boundaries_from_header(header["runs"])
    if has_aligned_observed_lanes:
        # Repeated source rows provide the best evidence for both column starts
        # and separators, regardless of whether words came from native PDF text
        # or OCR. Centered header labels can sit far from their body lanes; using
        # their midpoints on native PDFs can pull the first words of a long
        # description into the identifier column. The same observed-lane rule is
        # safe for digital and scanned pages because it is activated only when
        # every header has a corresponding, ordered body lane.
        column_boundaries = _column_boundaries_from_observed_lanes(observed_data_lanes)
    body_lines_for_gutters = [
        line for line in lines
        if float(anchors[0]["y"]) - 2.5 <= float(line.get("y", 0.0)) <= float(anchors[-1]["y"]) + 2.5
    ]
    gutter_strips: dict[int, tuple[float, float]] = {}
    column_boundaries = _boundaries_in_body_gutters(
        column_boundaries,
        header["runs"],
        body_lines_for_gutters,
        lambda line_y: x_slope * (line_y - header_y),
        gutter_strips,
    )
    if gutter_strips and len(column_starts) == len(column_boundaries) + 1:
        # The column right of a moved separator starts where its body text
        # starts (the far side of the gutter), not under its centered label.
        column_starts = list(column_starts)
        for boundary_index, (_strip_left, strip_right) in sorted(gutter_strips.items()):
            column = boundary_index + 1
            if (
                strip_right < float(column_starts[column]) - 1.0
                and strip_right > float(column_starts[column - 1])
            ):
                column_starts[column] = strip_right
    row_records: list[tuple[list[str], list[float]]] = []
    geometry_row_review_reasons: list[list[str]] = []
    # ``row_continuations`` is a legacy/public field whose semantics are
    # intentionally preserved (notably explicit marked continuations). New
    # generic wrapped-fragment provenance is stored separately so additive
    # structural metadata cannot change existing consumers' row counts/kinds.
    row_continuations: list[list[dict[str, Any]]] = []
    row_continuation_evidence: list[list[dict[str, Any]]] = []
    context_rows: list[dict[str, Any]] = []
    first_data_y = float(anchors[0]["y"])
    # Header labels can be centered far from the actual body lanes. When the
    # row anchors establish one body start per dynamic column, use those starts
    # to distinguish identifier-lane section labels from description text.
    # Otherwise a wrapped description beginning at its observed lane can be
    # mistaken for a section heading and silently omitted from the item row.
    first_lane_boundary = (
        (float(column_starts[0]) + float(column_starts[1])) / 2.0
        if has_aligned_observed_lanes and len(column_starts) > 1
        else column_boundaries[0] if column_boundaries
        else float(header["runs"][0]["x1"])
    )
    # Preserve a numbered category line between the header and first item as
    # source context, while keeping it out of the header and item cells.
    context_start = bisect_right(line_y_positions, header_y + 2.5)
    context_end = bisect_left(line_y_positions, first_data_y - 2.5)
    pre_first_row_context_line_ids: set[int] = set()
    pre_first_row_context_indexes: list[int] = []
    pre_first_row_context_column: int | None = None

    if is_ocr_page and context_end > context_start and len(headers) >= 3:
        # Scanned documents can place a multi-line category/specification block
        # between the actual table header and the first numbered item. These
        # lines often occupy only the wide text lane and contain label/value
        # punctuation; treating them as the first item's description corrupts
        # the row. Infer the lane from the observed header/data geometry rather
        # than from a fixed column index or document-specific labels.
        lane_starts = (
            observed_data_lanes
            if len(observed_data_lanes) == len(headers)
            else column_starts
        )
        candidate_lines: list[dict[str, Any]] = []
        lane_tolerance = max(16.0, page_width * 0.035)
        for line_index in range(context_start, context_end):
            line = lines[line_index]
            runs = sorted(
                [run for run in line.get("runs", []) if isinstance(run, dict)],
                key=lambda run: float(run.get("x0", 0.0)),
            )
            if not runs:
                continue

            # A single visual line may be split into several OCR runs even
            # though all fragments belong to the same physical cell (for
            # example, a short section code followed by its description).
            # Recombine only fragments assigned to the same inferred wide
            # non-identifier lane; do not join neighbouring table columns.
            by_column: dict[int, list[dict[str, Any]]] = {}
            for run in runs:
                column = bisect_right(column_boundaries, float(run.get("x0", 0.0)))
                if 0 < column < len(headers):
                    by_column.setdefault(column, []).append(run)
            aligned_wide_columns = [
                column for column, column_runs in by_column.items()
                if (
                    column < len(lane_starts)
                    and abs(float(column_runs[0].get("x0", 0.0)) - float(lane_starts[column])) <= lane_tolerance
                    and _is_wide_observed_text_lane(column, lane_starts)
                )
            ]
            if len(aligned_wide_columns) != 1:
                continue

            column = aligned_wide_columns[0]
            # Once the first fragment anchors the correct cell, include all
            # subsequent OCR runs whose left edges remain inside that same
            # geometric column, even when their x positions naturally advance
            # across the description text.
            cell_runs = by_column[column]
            text = _clean_cell(" ".join(
                _clean_cell(run.get("text", "")).strip() for run in cell_runs
            )).strip()
            if not text or not re.search(r"[A-Za-zÀ-ž]", text):
                continue
            # A label/value marker is a useful structural cue only in a
            # non-identifier column. Plain multiline descriptions without this
            # cue remain attached to their first item as before.
            if not re.search(r"\b[^:]{1,64}\s*:\s*\S", text):
                continue
            candidate_lines.append({
                "index": line_index,
                "column": column,
                "x0": min(float(run.get("x0", 0.0)) for run in cell_runs),
                "y": float(line.get("y", 0.0)),
                "runs": cell_runs,
                "text": text,
            })

        # Group nearby label/value lines in the same wide source lane. Requiring
        # at least two aligned lines avoids detaching a legitimate single-line
        # description continuation from the first item.
        groups: list[list[dict[str, Any]]] = []
        for candidate in candidate_lines:
            if (
                not groups
                or candidate["column"] != groups[-1][-1]["column"]
                or abs(candidate["x0"] - groups[-1][-1]["x0"]) > lane_tolerance * 0.45
                or candidate["y"] - groups[-1][-1]["y"] > 24.0
            ):
                groups.append([candidate])
            else:
                groups[-1].append(candidate)
        credible_groups = [group for group in groups if len(group) >= 2]
        if credible_groups:
            selected_group = max(
                credible_groups,
                key=lambda group: (len(group), -group[0]["y"]),
            )
            pre_first_row_context_indexes = [item["index"] for item in selected_group]
            pre_first_row_context_line_ids = {id(lines[index]) for index in pre_first_row_context_indexes}
            pre_first_row_context_column = int(selected_group[0]["column"])
            selected_runs = [run for item in selected_group for run in item["runs"]]
            context_text = "\n".join(item["text"] for item in selected_group)
            context_rows.append({
                "type": "section_context",
                "cells": [context_text],
                "text": context_text,
                "column_index": pre_first_row_context_column,
                "source_bbox": [
                    round(min(float(run["x0"]) for run in selected_runs), 2),
                    round(min(float(run["y0"]) for run in selected_runs), 2),
                    round(max(float(run["x1"]) for run in selected_runs), 2),
                    round(max(float(run["y1"]) for run in selected_runs), 2),
                ],
            })

    if (
        is_ocr_page
        and not pre_first_row_context_line_ids
        and context_end > context_start
        and len(headers) >= 3
        and len(anchors) >= 3
    ):
        # A section heading printed between the header and the first item
        # ("SPARE PARTS F. INCINERATOR") has no item of its own above it. Decide
        # with the table's own row model: OCR rows run from their identifier
        # line downwards (the boundary between two anchors is biased towards
        # the lower anchor). When every wrapped line between two anchors in
        # this table belongs to the upper item and at least two items do wrap,
        # items here start at their identifier line, so text above the first
        # identifier is section context, not part of the first item. It must
        # sit only in one wide text lane and carry no amounts.
        lines_above_anchor = 0
        wrapping_gaps = 0
        for index in range(1, len(anchors)):
            upper_y = float(anchors[index - 1]["y"])
            lower_y = float(anchors[index]["y"])
            boundary = (upper_y + lower_y) / 2.0 + 5.0
            between = [
                float(line["y"])
                for line in lines[bisect_right(line_y_positions, upper_y + 2.5):bisect_left(line_y_positions, lower_y - 2.5)]
                if line.get("runs")
            ]
            if any(y >= boundary for y in between):
                lines_above_anchor += 1
            if any(y < boundary for y in between):
                wrapping_gaps += 1
        heading_lines: list[dict[str, Any]] = []
        heading_column: int | None = None
        heading_ok = lines_above_anchor == 0 and wrapping_gaps >= 2
        lane_starts = (
            observed_data_lanes
            if len(observed_data_lanes) == len(headers)
            else column_starts
        )
        money = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?\b|\b\d+[.,]\d{2}\b")
        for line_index in range(context_start, context_end) if heading_ok else ():
            line = lines[line_index]
            runs = [run for run in line.get("runs", []) if isinstance(run, dict)]
            if not runs:
                continue
            columns = {
                bisect_right(column_boundaries, float(run.get("x0", 0.0)))
                for run in runs
            }
            if len(columns) != 1:
                heading_ok = False
                break
            column = next(iter(columns))
            if (
                column <= 0
                or column >= len(headers)
                or column >= len(lane_starts)
                or not _is_wide_observed_text_lane(column, lane_starts)
                or (heading_column is not None and column != heading_column)
            ):
                heading_ok = False
                break
            text = _clean_cell(" ".join(
                _clean_cell(run.get("text", "")).strip() for run in runs
            )).strip()
            if not re.search(r"[A-Za-zÀ-ž]{3,}", text) or money.search(text):
                heading_ok = False
                break
            heading_column = column
            heading_lines.append({"index": line_index, "runs": runs, "text": text})
        if heading_ok and heading_lines and heading_column is not None and len(heading_lines) <= 3:
            pre_first_row_context_indexes = [item["index"] for item in heading_lines]
            pre_first_row_context_line_ids = {id(lines[index]) for index in pre_first_row_context_indexes}
            pre_first_row_context_column = heading_column
            selected_runs = [run for item in heading_lines for run in item["runs"]]
            context_text = "\n".join(item["text"] for item in heading_lines)
            context_rows.append({
                "type": "section_context",
                "cells": [context_text],
                "text": context_text,
                "column_index": heading_column,
                "section_heading_before_first_item": True,
                "source_bbox": [
                    round(min(float(run["x0"]) for run in selected_runs), 2),
                    round(min(float(run["y0"]) for run in selected_runs), 2),
                    round(max(float(run["x1"]) for run in selected_runs), 2),
                    round(max(float(run["y1"]) for run in selected_runs), 2),
                ],
            })

    for line in lines[context_start:context_end]:
        y = float(line["y"])
        if not (header_y + 2.5 < y < first_data_y - 2.5) or len(line.get("runs", [])) != 1:
            continue
        if id(line) in pre_first_row_context_line_ids:
            continue
        run = line["runs"][0]
        text = _clean_cell(run.get("text", "")).strip()
        if (
            not is_ocr_page
            and float(run["x0"]) < first_lane_boundary
            and re.match(r"^\d+(?:[.)])?\s+[A-Za-zÀ-ž]", text)
        ):
            context_rows.append({
                "type": "possible_section_heading",
                "cells": [text],
                "text": text,
                "source_bbox": [round(float(run[key]), 2) for key in ("x0", "y0", "x1", "y1")],
            })
    item_bottom = float(anchors[-1]["line"]["y"])
    gaps = [anchors[index + 1]["y"] - anchors[index]["y"] for index in range(len(anchors) - 1)]
    typical_gap = float(median(gaps)) if gaps else 26.0
    last_row_end = anchors[-1]["y"] + min(48.0, max(4.0, typical_gap * 1.15))
    if anchors[-1].get("number_only"):
        # An empty numbered last row owns only its own line; a footer such as
        # "Jumlah Lembur :" below it is not its content (v2.33).
        last_row_end = anchors[-1]["y"] + max(4.0, typical_gap * 0.5)
    for line in lines:
        # A field label waiting for its value ("Jumlah Lembur :", "Total :")
        # a row pitch below the last row starts the table's footer; it is not
        # a wrapped line of the last row (v2.33).
        line_y = float(line.get("y", 0.0))
        if not anchors[-1]["y"] + typical_gap * 0.8 <= line_y < last_row_end:
            continue
        text = " ".join(str(run.get("text", "")) for run in line.get("runs", [])).strip()
        if re.search(r"[A-Za-zÀ-ž]{3,}.*:\s*$", text):
            last_row_end = line_y - 1.0
            break
    if header.get("body_stop_y") is not None:
        # The next page block begins here (see line_starts_left_of_table).
        last_row_end = min(last_row_end, float(header["body_stop_y"]) - 2.5)

    stacked_header_boxes = [
        [float(value) for value in box]
        for box in header.get("stacked_header_bboxes", [])
        if isinstance(box, (list, tuple)) and len(box) == 4
    ]

    def is_stacked_header_line(line: dict[str, Any]) -> bool:
        """True when every run of a line below the header was merged into it."""
        if not stacked_header_boxes or float(line.get("y", 0.0)) <= header_y:
            return False
        runs = [run for run in line.get("runs", []) if isinstance(run, dict)]
        if not runs:
            return False
        for run in runs:
            x0, y0, x1, y1 = (float(run.get(key, 0.0)) for key in ("x0", "y0", "x1", "y1"))
            covered = sum(
                max(0.0, min(x1, box[2]) - max(x0, box[0]))
                for box in stacked_header_boxes
                if min(y1, box[3]) - max(y0, box[1]) > 0.0
            )
            if covered < 0.6 * max(1.0, x1 - x0) and not label_already_in_header(run):
                return False
        return True

    def label_already_in_header(run: dict[str, Any]) -> bool:
        # The stacked-label merge skips a sub-label whose text the column
        # label already contains ("kg." under "... total kg."); it is still
        # header text, not row data.
        text = re.sub(r"\s+", " ", _clean_cell(run.get("text", ""))).strip(" ():").casefold()
        return bool(text) and re.search(r"[a-zà-ž]", text) is not None and any(
            text in str(label).casefold() for label in headers
        )

    def single_text_column_line(line: dict[str, Any]) -> tuple[int, str, list[dict[str, Any]]] | None:
        """(column, text, runs) when all of a line sits in one text column."""
        runs = [run for run in line.get("runs", []) if isinstance(run, dict)]
        if not runs or not column_boundaries:
            return None
        aligned = _shift_line_x(line, x_slope * (float(line.get("y", 0.0)) - header_y))
        aligned_runs = [run for run in aligned.get("runs", []) if isinstance(run, dict)]
        columns = {
            bisect_right(column_boundaries, float(run.get("x0", 0.0)))
            for run in aligned_runs
        }
        if len(columns) != 1:
            return None
        column = next(iter(columns))
        if not 0 < column < len(headers):
            return None
        text = _clean_cell(" ".join(
            _clean_cell(run.get("text", "")).strip() for run in runs
        )).strip()
        if not text:
            return None
        return column, text, runs

    def section_label_key(text: str) -> str | None:
        match = _SECTION_LABEL_LINE.match(text)
        return match.group(1).strip().casefold() if match else None

    # v2.24: a "Label: value" line printed between the header and the first
    # item ("Type: Hydraulic Pump ...") heads a section of the table.
    # When the same label returns on its own line between two items
    # ("Type: Freight"), it opens the next section; it is not the end of the
    # item description above it. The table's own first section line is the
    # evidence, so plain wrapped descriptions are never cut.
    pre_first_section_lines: list[tuple[int, str, list[dict[str, Any]]]] = []
    pre_first_section_line_ids: set[int] = set()
    for line in lines[context_start:context_end]:
        y = float(line.get("y", 0.0))
        if not header_y + 2.5 < y < first_data_y - 2.5 or is_stacked_header_line(line):
            continue
        section = single_text_column_line(line)
        if section is not None and section_label_key(section[1]):
            pre_first_section_lines.append(section)
            pre_first_section_line_ids.add(id(line))
    section_label_keys = {
        key for _column, text, _runs in pre_first_section_lines
        if (key := section_label_key(text))
    }
    mid_table_sections: list[dict[str, Any]] = []

    def mid_table_section_row(line: dict[str, Any]) -> dict[str, Any] | None:
        if not section_label_keys:
            return None
        section = single_text_column_line(line)
        if section is None:
            return None
        column, text, runs = section
        if section_label_key(text) not in section_label_keys:
            return None
        return {
            "type": "section_context",
            "cells": [text],
            "text": text,
            "column_index": column,
            "section_between_items": True,
            "source_bbox": [
                round(min(float(run["x0"]) for run in runs), 2),
                round(min(float(run["y0"]) for run in runs), 2),
                round(max(float(run["x1"]) for run in runs), 2),
                round(max(float(run["y1"]) for run in runs), 2),
            ],
        }

    # Only when the label returns between items is the first line a section
    # heading for certain. OCR rows begin right under the header, so that
    # first line sits inside the first item's range there and is held back.
    first_section_is_heading = bool(section_label_keys) and any(
        mid_table_section_row(line) is not None
        for line in lines[bisect_right(line_y_positions, first_data_y + 2.5):]
        if float(line.get("y", 0.0)) < last_row_end
    )

    # v2.26: where one scanned item ends and the next begins. Between two item
    # numbers the widest blank gap between text lines separates the items:
    # "Remarks:" printed under an item's description is nearer to the next
    # item number than the midpoint rule allows, yet still part of its own
    # item. The midpoint (with its small tolerance) stays when no gap stands
    # out, e.g. rows evenly one line apart.
    ocr_row_splits: dict[int, float] = {}
    ocr_items_start_at_number = False
    digital_items_centered_on_number = False
    digital_first_row_start: float | None = None
    if len(anchors) >= 2:
        splits_at_next_number = 0
        clear_splits = 0
        for pair_index in range(len(anchors) - 1):
            upper_y = float(anchors[pair_index]["y"])
            lower_y = float(anchors[pair_index + 1]["y"])
            between = sorted(
                float(line.get("y", 0.0)) for line in lines
                if upper_y + 2.5 < float(line.get("y", 0.0)) < lower_y - 2.5
            )
            if not between:
                continue
            ladder = [upper_y] + between + [lower_y]
            gaps = sorted(
                ((ladder[step + 1] - ladder[step], step) for step in range(len(ladder) - 1)),
                reverse=True,
            )
            widest, step = gaps[0]
            runner_up = gaps[1][0]
            if widest >= 1.25 * runner_up and widest - runner_up >= 2.5:
                ocr_row_splits[pair_index] = (ladder[step] + ladder[step + 1]) / 2.0
                clear_splits += 1
                if step == len(ladder) - 2:
                    splits_at_next_number += 1
        # Every item's text starts on its number's own line: lines above the
        # first number then belong to the table's context, not to item one.
        ocr_items_start_at_number = clear_splits >= 2 and splits_at_next_number >= 0.75 * clear_splits
        if is_ocr_page and not ocr_items_start_at_number and splits_at_next_number == clear_splits:
            # No gap stands out (e.g. "Remarks:" printed midway between an
            # item's last line and the next number). The page still shows
            # where items begin: nothing between the header and the first
            # number, while the last number has lines under it. Items then run
            # from their number down to the next one.
            first_y = float(anchors[0]["y"])
            last_y = float(anchors[-1]["y"])
            lines_above_first = [
                line for line in lines
                if header_y + 2.5 < float(line.get("y", 0.0)) < first_y - 2.5
                and id(line) not in pre_first_row_context_line_ids
                and id(line) not in pre_first_section_line_ids
                and not is_stacked_header_line(line)
            ]
            lines_below_last = [
                line for line in lines
                if last_y + 2.5 < float(line.get("y", 0.0)) < last_row_end
            ]
            ocr_items_start_at_number = not lines_above_first and bool(lines_below_last)
        if ocr_items_start_at_number:
            for pair_index in range(len(anchors) - 1):
                if pair_index not in ocr_row_splits:
                    ocr_row_splits[pair_index] = float(anchors[pair_index + 1]["y"]) - 4.0
        # Digital rows are taken to start on their number's line. When instead
        # the numbers sit in the middle of each item's lines (wide blank gaps
        # fall between items, not right above the numbers), follow the gaps.
        digital_items_centered_on_number = (
            not is_ocr_page
            and clear_splits >= 2
            and clear_splits - splits_at_next_number >= 0.75 * clear_splits
        )
        if digital_items_centered_on_number:
            upper_extents = [
                float(anchors[pair_index + 1]["y"]) - split_y
                for pair_index, split_y in ocr_row_splits.items()
            ]
            digital_first_row_start = float(anchors[0]["y"]) - float(median(upper_extents))
        elif not is_ocr_page:
            ocr_row_splits = {}

    for index, anchor in enumerate(anchors):
        continuation_annotations: list[dict[str, Any]] = []
        structural_continuation_annotations: list[dict[str, Any]] = []
        continuation_break_positions: dict[int, set[int]] = {}
        if is_ocr_page:
            # OCR can place a wrapped description line just above its item
            # number baseline. Divide the gap at its midpoint. Add a small
            # geometry tolerance and assign the boundary to the preceding row;
            # OCR baselines can straddle the exact midpoint by a few points
            # even when the continuation clearly belongs to that row.
            # v2.24: on a dense table (rows about one line apart) the
            # tolerance never reaches the next item's own line; otherwise
            # that item loses its number and is glued to this one.
            def boundary_tolerance(upper_y: float, lower_y: float) -> float:
                return min(5.0, max(0.0, (lower_y - upper_y) / 2.0 - 3.0))

            row_start = (
                ocr_row_splits.get(
                    index - 1,
                    float((anchors[index - 1]["y"] + anchor["y"]) / 2.0)
                    + boundary_tolerance(float(anchors[index - 1]["y"]), float(anchor["y"])),
                )
                if index > 0
                else float(anchor["y"]) - 4.0 if ocr_items_start_at_number
                else float(header_y + 2.5)
            )
            row_end = (
                ocr_row_splits.get(
                    index,
                    float((anchor["y"] + anchors[index + 1]["y"]) / 2.0)
                    + boundary_tolerance(float(anchor["y"]), float(anchors[index + 1]["y"])),
                )
                if index + 1 < len(anchors) else last_row_end
            )
        elif digital_items_centered_on_number:
            row_start = (
                ocr_row_splits.get(index - 1, float((anchors[index - 1]["y"] + anchor["y"]) / 2.0))
                if index > 0
                else max(float(header_y + 2.5), float(digital_first_row_start or anchor["y"]) - 2.0)
            )
            row_end = (
                ocr_row_splits.get(index, float((anchor["y"] + anchors[index + 1]["y"]) / 2.0))
                if index + 1 < len(anchors) else last_row_end
            )
        else:
            row_start = float(anchor["y"] - 2.5)
            row_end = float(anchors[index + 1]["y"] - 2.0) if index + 1 < len(anchors) else last_row_end
        cells: list[list[str]] = [[] for _ in headers]
        row_spans: list[dict[str, Any]] = []
        alignment_uncertain = False
        row_line_start = bisect_left(line_y_positions, row_start)
        row_line_end = bisect_left(line_y_positions, row_end)
        for line in lines[row_line_start:row_line_end]:
            y = float(line["y"])
            if y < row_start or y >= row_end:
                continue
            if index == 0 and id(line) in pre_first_row_context_line_ids:
                continue
            if index == 0 and y < anchor["y"] - 2.5 and is_stacked_header_line(line):
                # A second header line (units, "No.") already merged into the
                # column labels is not data of the first row.
                continue
            if first_section_is_heading and index == 0 and id(line) in pre_first_section_line_ids:
                continue
            if (
                section_label_keys
                and abs(y - float(anchor["y"])) > 2.5
                and not (index == 0 and y < float(anchor["y"]))
            ):
                section_row = mid_table_section_row(line)
                if section_row is not None:
                    mid_table_sections.append(section_row)
                    context_rows.append(section_row)
                    continue
            if (
                is_ocr_page
                and y > anchor["y"] + 2.5
                and len(line.get("runs", [])) == 1
            ):
                margin_run = line["runs"][0]
                margin_text = _clean_cell(margin_run.get("text", "")).strip()
                if (
                    float(margin_run["x0"]) < first_lane_boundary
                    and re.search(r"[A-Za-zÀ-ž]", margin_text)
                    and not _is_item_identifier(margin_text)
                ):
                    # Preserve scan notes/footer text in the identifier gutter
                    # as context instead of appending it to the item number.
                    context_rows.append({
                        "type": "unclassified_context",
                        "cells": [margin_text],
                        "text": margin_text,
                        "source_bbox": [
                            round(float(margin_run[key]), 2)
                            for key in ("x0", "y0", "x1", "y1")
                        ],
                    })
                    continue
            preassigned_continuation_run_indices: set[int] = set()
            if is_ocr_page:
                # Align this visual line to the header's horizontal frame before
                # deciding which source column owns a wrapped continuation.
                # The anchor-discovery loop also computes x_shift, but its final
                # value belongs to a different line and must never be reused here.
                line_x_shift = x_slope * (y - header_y)
                continuation_line = _shift_line_x(line, line_x_shift)
                continuation_line_runs = continuation_line.get("runs", [])
                continuation_column_starts = [
                    float(start) - line_x_shift for start in column_starts
                ]
                continuation_column_boundaries = [
                    float(boundary) - line_x_shift for boundary in column_boundaries
                ]
                aligned_first_lane_boundary = first_lane_boundary - line_x_shift
                line_has_identifier = any(
                    float(run["x0"]) < aligned_first_lane_boundary
                    and _is_item_identifier(str(run.get("text", "")))
                    for run in continuation_line_runs
                )
                text_continuations = [
                    run for run in continuation_line_runs
                    if float(run["x0"]) >= aligned_first_lane_boundary
                    and len(_clean_cell(run.get("text", "")).strip()) >= 12
                    and re.search(r"[A-Za-zÀ-ž]", str(run.get("text", "")))
                ]
                continuation_column, continuation_column_ambiguous = (
                    _infer_ocr_continuation_column(
                        continuation_line_runs,
                        continuation_column_starts,
                        continuation_column_boundaries,
                        aligned_first_lane_boundary,
                    )
                )
                body_lanes = (
                    observed_data_lanes
                    if len(observed_data_lanes) == len(headers)
                    else column_starts
                )
                body_value_lanes = [
                    (lane_index, float(lane) - line_x_shift)
                    for lane_index, lane in enumerate(body_lanes)
                    if lane_index not in {0, continuation_column}
                ]
                compact_value_evidence = sum(
                    1 for run in continuation_line_runs
                    if len(_clean_cell(run.get("text", "")).strip()) <= 12
                    and any(
                        abs(float(run["x0"]) - lane) <= 20.0
                        for _lane_index, lane in body_value_lanes
                    )
                )
                if (
                    not line_has_identifier
                    and not (anchor.get("text_led") and y <= float(anchor["y"]) + 2.5)
                    and text_continuations
                    and continuation_column is not None
                    and compact_value_evidence < 2
                    and len(headers) > 1
                ):
                    # Wrapped OCR text can extend visually across empty cells.
                    # Keep it in the column where the continuation actually
                    # begins, derived from the observed header boundaries, not
                    # from a fixed description-column index.
                    continuation_left = continuation_column_starts[continuation_column]
                    if (continuation_column - 1) in gutter_strips:
                        # The column's left edge is a body gutter (v2.26): any
                        # text right of it starts in this column, whatever the
                        # small drift of a tilted scan.
                        continuation_left = min(
                            continuation_left,
                            continuation_column_boundaries[continuation_column - 1] + 2.0,
                        )
                    continuation_runs = []
                    for run_index, run in enumerate(continuation_line_runs):
                        if (
                            float(run["x0"]) >= continuation_left - 2.0
                            and _clean_cell(run.get("text", "")).strip()
                            and re.search(r"[A-Za-zÀ-ž]", str(run.get("text", "")))
                        ):
                            continuation_runs.append(run)
                            preassigned_continuation_run_indices.add(run_index)
                    continuation_text = " ".join(
                        _clean_cell(run.get("text", "")).strip()
                        for run in continuation_runs
                        if _clean_cell(run.get("text", "")).strip()
                    ).strip()
                    cells[continuation_column].extend(
                        _clean_cell(run.get("text", "")) for run in continuation_runs
                    )
                    if continuation_text and continuation_runs:
                        structural_continuation_annotations.append({
                            "column_index": continuation_column,
                            "text": continuation_text,
                            "kind": "wrapped_continuation",
                            "source_bbox": [
                                round(min(float(run[key]) for run in continuation_runs), 2)
                                for key in ("x0", "y0")
                            ] + [
                                round(max(float(run[key]) for run in continuation_runs), 2)
                                for key in ("x1", "y1")
                            ],
                        })
                    if continuation_column_ambiguous:
                        alignment_uncertain = True
                    row_spans.extend(continuation_runs)
                    # Preserve compact numeric values that share the wrapped
                    # text baseline but clearly align to another body column.
                    # Isolated numeric-only baselines are still handled by the
                    # normal continuation/footer rules below.
                    for run_index, run in enumerate(continuation_line_runs):
                        if run_index in preassigned_continuation_run_indices:
                            continue
                        value_text = _clean_cell(run.get("text", "")).strip()
                        if not value_text or len(value_text) > 12 or not _is_numeric_token(value_text):
                            continue
                        if not body_value_lanes:
                            continue
                        value_column, value_lane = min(
                            body_value_lanes,
                            key=lambda candidate: abs(float(run["x0"]) - candidate[1]),
                        )
                        if abs(float(run["x0"]) - value_lane) <= 20.0:
                            cells[value_column].append(value_text)
                            row_spans.append(run)
                            preassigned_continuation_run_indices.add(run_index)
                    # Other text boxes on this line remain available to normal
                    # geometry assignment; only preassigned fragments are
                    # skipped below.
            if index == len(anchors) - 1 and y > anchor["y"] + 2.5 and summary_candidates:
                is_positioned_summary = any(
                    abs(float(summary.get("_y", -10000.0)) - y) <= 3.0
                    and summary.get("source_bbox")
                    for summary in summary_candidates
                )
                if is_positioned_summary:
                    # Keep the total as a separate summary value instead of
                    # merging its label into the preceding invoice/item row.
                    continue
            # Section labels commonly begin in the margin/identifier lane and
            # span only that lane plus whitespace. Description continuations
            # start at the description lane and remain part of the item row.
            if y > anchor["y"] + 2.5 and len(line.get("runs", [])) == 1:
                context_run = line["runs"][0]
                context_text = _clean_cell(context_run.get("text", "")).strip()
                if (
                    not is_ocr_page
                    and float(context_run["x0"]) < first_lane_boundary
                    and re.search(r"[A-Za-zÀ-ž]", context_text)
                    and not _is_item_identifier(context_text)
                ):
                    context_rows.append({
                        "type": "possible_section_heading",
                        "cells": [context_text],
                        "text": context_text,
                        "source_bbox": [round(float(context_run[key]), 2) for key in ("x0", "y0", "x1", "y1")],
                    })
                    continue
            previous_continuation_column: int | None = None
            previous_continuation_run: dict[str, Any] | None = None
            # Explicit source continuation glyphs indicate that the visual line
            # belongs to the item's wide prose cell even when the line extends
            # horizontally across otherwise-empty quantity/price columns.
            # Keep every fragment in that cell instead of splitting a long
            # technical description by x midpoint alone.
            if y > anchor["y"] + 2.5 and _continuation_marker_present(line.get("runs", [])):
                candidate_text_columns = [
                    column for column in range(1, len(column_starts) - 1)
                    if _is_wide_observed_text_lane(column, column_starts)
                ]
                if candidate_text_columns:
                    description_column = max(
                        candidate_text_columns,
                        key=lambda column: float(column_starts[column + 1]) - float(column_starts[column]),
                    )
                    continuation_text = " ".join(
                        _clean_cell(run.get("text", "")).strip()
                        for run in line.get("runs", [])
                        if _clean_cell(run.get("text", "")).strip()
                    ).strip()
                    if continuation_text:
                        continuation_break_positions.setdefault(description_column, set()).add(
                            len(cells[description_column])
                        )
                        cells[description_column].append(continuation_text)
                        continuation_runs = [
                            run for run in line.get("runs", [])
                            if _clean_cell(run.get("text", "")).strip()
                        ]
                        continuation_annotations.append({
                            "column_index": description_column,
                            "text": continuation_text,
                            "kind": "marked_continuation",
                            "marker": str(continuation_runs[0].get("text", "")).lstrip()[:1] if continuation_runs else "",
                            "source_bbox": [
                                round(min(float(run[key]) for run in continuation_runs), 2)
                                for key in ("x0", "y0")
                            ] + [
                                round(max(float(run[key]) for run in continuation_runs), 2)
                                for key in ("x1", "y1")
                            ] if continuation_runs else None,
                        })
                        row_spans.extend(continuation_runs)
                        continue
            x_shift = x_slope * (y - header_y)
            aligned_line = _shift_line_x(line, x_shift)
            aligned_column_starts = [float(start) - x_shift for start in column_starts]
            aligned_observed_lanes = [
                float(lane) - x_shift
                for lane in header.get("observed_data_lanes", [])
            ]
            for run_index, (original_run, aligned_run) in enumerate(
                zip(line["runs"], aligned_line["runs"])
            ):
                if run_index in preassigned_continuation_run_indices:
                    continue
                if y <= anchor["y"] + 2.5:
                    boundary_pieces = _split_run_at_column_boundaries(
                        aligned_run,
                        column_boundaries,
                        collapse_overlapping_duplicates=is_ocr_page,
                        split_crossing_boxes=is_ocr_page,
                        split_crossing_runs_by_word_start=not is_ocr_page,
                        column_starts=aligned_column_starts,
                    )
                    for piece, column in boundary_pieces:
                        if (
                            piece.get("overlapping_duplicate_words_removed")
                            or piece.get("crossing_column_boundary")
                        ):
                            alignment_uncertain = True
                        if column is None:
                            lane_pieces = _split_run_on_observed_lanes(
                                piece, aligned_observed_lanes
                            )
                            for lane_piece in lane_pieces:
                                lane_column = _assign_run_to_geometry_column(
                                    lane_piece, aligned_column_starts, column_boundaries
                                )
                                if (
                                    is_ocr_page
                                    and len(aligned_observed_lanes) == len(headers)
                                    and 0 < lane_column < len(headers)
                                    and float(lane_piece["x0"]) < aligned_observed_lanes[lane_column] - 22.0
                                ):
                                    alignment_uncertain = True
                                if lane_column < len(headers):
                                    cells[lane_column].append(_clean_cell(lane_piece["text"]))
                            continue
                        if column >= len(headers):
                            continue
                        if (
                            is_ocr_page
                            and len(aligned_observed_lanes) == len(headers)
                            and 0 < column < len(headers)
                            and float(piece["x0"]) < aligned_observed_lanes[column] - 22.0
                        ):
                            alignment_uncertain = True
                        cells[column].append(_clean_cell(piece["text"]))
                    row_spans.append(original_run)
                    continue

                text = _clean_cell(aligned_run["text"])
                has_alpha = bool(re.search(r"[A-Za-zÀ-ž]", text))
                column = _assign_continuation_column(
                    aligned_run, header["runs"], aligned_column_starts,
                    previous_continuation_column, previous_continuation_run,
                )
                if column is None and len(column_boundaries) == len(headers) - 1:
                    # A continuation can be indented well inside a wide prose
                    # cell (rather than starting exactly at its observed lane).
                    # Use the containing geometric lane only when that lane is
                    # independently proven to be the unusually wide text cell.
                    candidate_column = bisect_right(column_boundaries, float(aligned_run["x0"]))
                    if (
                        0 < candidate_column < len(headers) - 1
                        and _is_wide_observed_text_lane(candidate_column, column_starts)
                        and float(aligned_run["x0"]) >= aligned_column_starts[candidate_column] - 8.0
                    ):
                        column = candidate_column
                if not has_alpha:
                    # Numeric-only continuations can be legitimate description
                    # content (catalog/part codes). Retain them only when they
                    # start at a demonstrably wide text lane. Repeated body lanes
                    # are preferred; native PDFs without enough repeated-lane
                    # evidence fall back to the aligned header starts. Numeric
                    # values in compact Qty/Price columns therefore remain out.
                    continuation_lanes = (
                        aligned_observed_lanes
                        if len(aligned_observed_lanes) == len(headers)
                        else aligned_column_starts
                    )
                    # v2.26: the last line of a wrapped description can be the
                    # number alone ("990127" under "...IMPA no:"). It stays
                    # when it lies wholly inside that column and the cell above
                    # it already holds words; numbers in compact value columns
                    # still stay out (their cells hold no words).
                    inside_text_cell = (
                        column is not None
                        and 0 < column < len(headers)
                        and any(re.search(r"[A-Za-zÀ-ž]{2,}", str(part)) for part in cells[column])
                        and bisect_right(column_boundaries, float(aligned_run["x0"])) == column
                        and bisect_right(column_boundaries, float(aligned_run["x1"])) == column
                    )
                    # v2.30: a second code under a code ("0520700" over
                    # "000105" in an ISSA/IMPA cell) is part of that cell, not
                    # a value. Both must be long digit codes with no decimal
                    # mark, so quantities and amounts still stay out.
                    code_shape = re.compile(r"\d{5,}(?:[-/]\d+)*")
                    inside_code_cell = (
                        column is not None
                        and 0 < column < len(headers)
                        and bool(cells[column])
                        and all(code_shape.fullmatch(str(part).strip()) for part in cells[column])
                        and bool(code_shape.fullmatch(text.strip()))
                        and bisect_right(column_boundaries, float(aligned_run["x0"])) == column
                        and bisect_right(column_boundaries, float(aligned_run["x1"])) == column
                    )
                    inside_text_cell = inside_text_cell or inside_code_cell
                    if not inside_text_cell and (
                        column is None
                        or not _is_wide_observed_text_lane(column, continuation_lanes)
                        or abs(float(aligned_run["x0"]) - aligned_column_starts[column]) > 22.0
                    ):
                        previous_continuation_column = None
                        previous_continuation_run = None
                        continue
                if column is None or column >= len(headers):
                    previous_continuation_column = None
                    previous_continuation_run = None
                    continue
                if (
                    is_ocr_page
                    and len(aligned_observed_lanes) == len(headers)
                    and 0 < column < len(headers)
                    and float(aligned_run["x0"]) < aligned_observed_lanes[column] - 22.0
                ):
                    alignment_uncertain = True
                cells[column].append(text)
                row_spans.append(original_run)
                structural_continuation_annotations.append({
                    "column_index": column,
                    "text": text,
                    "kind": "wrapped_continuation",
                    "source_bbox": [
                        round(float(original_run[key]), 2)
                        for key in ("x0", "y0", "x1", "y1")
                    ],
                })
                previous_continuation_column = column
                previous_continuation_run = original_run

        clean_cells = [
            _join_cell_fragments(cell, continuation_break_positions.get(column))
            for column, cell in enumerate(cells)
        ]
        if (
            is_ocr_page
            and not clean_cells[0]
            and not anchor.get("missing_identifier")
            and len(clean_cells) >= 5
            and _is_full_item_row(clean_cells)
        ):
            # v2.31: the row was anchored by its code, but OCR did not read the
            # small row number. Dropping it lost the whole item (and a later
            # recovery glued part of it onto the row above). Keep it as its own
            # row, flagged, like the other unread-number rows.
            anchor = dict(anchor, missing_identifier=True)
        # A candidate row must have content in the identifier cell and at least
        # one other column. Empty columns remain present to preserve structure.
        if (
            (not clean_cells[0] and not anchor.get("missing_identifier"))
            or (sum(bool(value) for value in clean_cells[1:]) < 1 and not anchor.get("number_only"))
        ):
            continue
        bbox = [
            round(min(float(run["x0"]) for run in row_spans), 2),
            round(min(float(run["y0"]) for run in row_spans), 2),
            round(max(float(run["x1"]) for run in row_spans), 2),
            round(max(float(run["y1"]) for run in row_spans), 2),
        ] if row_spans else [round(float(header["x0"]), 2), round(row_start, 2), round(float(header["x1"]), 2), round(row_end, 2)]
        row_records.append((clean_cells, bbox))
        row_continuations.append(continuation_annotations)
        row_continuation_evidence.append(structural_continuation_annotations)
        geometry_row_review_reasons.append(
            (["row_alignment_uncertain"] if alignment_uncertain else [])
            + (["identifier_not_read"] if anchor.get("missing_identifier") else [])
        )
        item_bottom = max(item_bottom, bbox[3])

    if not row_records:
        return None, None

    if mid_table_sections:
        # The table now carries its own section rows, so the later pass that
        # keeps text between the header and the first item as context does
        # not run; keep that first section heading here.
        existing_text = "\n".join(str(row.get("text", "")) for row in context_rows)
        leading_sections = []
        for column, text, runs in pre_first_section_lines:
            if text in existing_text:
                continue
            leading_sections.append({
                "type": "section_context",
                "cells": [text],
                "text": text,
                "column_index": column,
                "source_bbox": [
                    round(min(float(run["x0"]) for run in runs), 2),
                    round(min(float(run["y0"]) for run in runs), 2),
                    round(max(float(run["x1"]) for run in runs), 2),
                    round(max(float(run["y1"]) for run in runs), 2),
                ],
            })
        context_rows = leading_sections + context_rows
    context_rows = _merge_adjacent_section_context_rows(context_rows)
    table_bbox = [
        round(float(header["x0"]), 2),
        round(min(float(run["y0"]) for run in header["runs"]), 2),
        round(float(header["x1"]), 2),
        round(max(record[1][3] for record in row_records), 2),
    ]
    # Preserve physical column spans explicitly. Header cells can be missing
    # OCR boxes even when the header run boundaries and repeated body lanes
    # provide enough geometry to reconstruct stable column proportions.
    column_edges = [float(header["x0"])]
    column_edges.extend(sorted(
        float(value) for value in column_boundaries
        if float(header["x0"]) < float(value) < float(header["x1"])
    ))
    column_edges.append(float(header["x1"]))
    column_source_bounds = []
    if len(column_edges) == len(headers) + 1 and all(
        left < right for left, right in zip(column_edges, column_edges[1:])
    ):
        column_source_bounds = [
            [round(left, 2), round(right, 2)]
            for left, right in zip(column_edges, column_edges[1:])
        ]
    payload = {
        "table_index": 1,
        "table_role": "line_items",
        "layout_type": "item_table",
        "is_source_table": True,
        "headers": headers,
        "header_rows": [headers],
        "header_cells": [
            {"row": 0, "column": index, "text": str(label), "rowspan": 1, "colspan": 1, "source_bbox": None}
            for index, label in enumerate(headers)
        ],
        "header_detected": True,
        "header_source": "detected_from_page_geometry",
        "column_count": len(headers),
        "column_source_bounds": column_source_bounds,
        "row_count": len(row_records),
        "rows": [record[0] for record in row_records],
        "row_continuations": row_continuations,
        "row_continuation_evidence": row_continuation_evidence,
        "rows_need_review": [bool(reasons) for reasons in geometry_row_review_reasons],
        "row_review_reasons": geometry_row_review_reasons,
        "context_rows": (
            [{
                "type": "section_context",
                "text": _clean_cell(header["caption_run"].get("text", "")).strip(),
                "cells": [_clean_cell(header["caption_run"].get("text", "")).strip()],
                "table_caption": True,
                "source_bbox": [
                    round(float(header["caption_run"][key]), 2) for key in ("x0", "y0", "x1", "y1")
                ],
            }]
            if isinstance(header.get("caption_run"), dict) else []
        ) + context_rows,
        "source_bbox": table_bbox,
        "header_source_bbox": [round(float(header["x0"]), 2), round(min(float(run["y0"]) for run in header["runs"]), 2), round(float(header["x1"]), 2), round(max(float(run["y1"]) for run in header["runs"]), 2)],
        "header_source_bboxes": [
            [round(float(header["x0"]), 2), round(min(float(run["y0"]) for run in header["runs"]), 2), round(float(header["x1"]), 2), round(max(float(run["y1"]) for run in header["runs"]), 2)],
            *header.get("stacked_header_bboxes", []),
        ],
        "row_source_bboxes": [record[1] for record in row_records],
        "detection_strategy": "geometry_header_anchored",
        "observed_data_lanes": [round(value, 2) for value in observed_data_lanes],
        "observed_lanes_reconciled": observed_lanes_reconciled,
        "summary_items": [],
        "metadata_items": [],
        "detection_confidence": round(min(0.97, 0.62 + len(row_records) * 0.04 + float(header["coverage"]) * 0.12), 2),
    }
    return payload, float(table_bbox[3])

def is_page_identity_band(header: dict[str, Any], *, helpers: Mapping[str, Callable[..., Any]]) -> bool:
    """Recognize a running page-identity baseline, not a table header.

    This uses generic pagination syntax (for example ``Page: 3/9``) and is
    only used to suppress the band when a stronger, nearby column header is
    independently detected below it.
    """
    _clean_cell = helpers['_clean_cell']
    for run in header.get("runs", []):
        text = _clean_cell(run.get("text", ""))
        if re.search(r"\b(?:page|pg\.?)\s*[:#]?\s*\d+\s*(?:[/|–—-]\s*\d+)?\b", text, re.IGNORECASE):
            return True
    return False

def suppress_page_identity_header_bands(
    headers: list[dict[str, Any]], page_width: float,
    *, helpers: Mapping[str, Callable[..., Any]],
) -> list[dict[str, Any]]:
    """Drop page mastheads only when a stronger table header follows nearby."""
    _is_page_identity_band = helpers['_is_page_identity_band']
    _ocr_header_label_quality = helpers['_ocr_header_label_quality']
    retained: list[dict[str, Any]] = []
    ordered = sorted(headers, key=lambda item: float(item.get("y", 0.0)))
    for candidate in ordered:
        if not _is_page_identity_band(candidate):
            retained.append(candidate)
            continue
        candidate_quality = _ocr_header_label_quality(candidate)
        candidate_x0 = float(candidate.get("x0", 0.0))
        candidate_x1 = float(candidate.get("x1", 0.0))
        stronger_following = False
        for later in ordered:
            delta = float(later.get("y", 0.0)) - float(candidate.get("y", 0.0))
            if delta <= 0 or delta > max(24.0, page_width * 0.055):
                continue
            lx0, lx1 = float(later.get("x0", 0.0)), float(later.get("x1", 0.0))
            overlap = max(0.0, min(candidate_x1, lx1) - max(candidate_x0, lx0))
            denominator = max(1.0, min(candidate_x1 - candidate_x0, lx1 - lx0))
            horizontal_alignment = overlap / denominator
            later_quality = _ocr_header_label_quality(later)
            if (
                horizontal_alignment >= 0.70
                and len(later.get("runs", [])) >= len(candidate.get("runs", []))
                and later_quality >= max(0.80, candidate_quality + 0.10)
            ):
                stronger_following = True
                break
        if not stronger_following:
            retained.append(candidate)
    return retained

def _split_header_runs_over_sub_labels(
    header: dict[str, Any], lines: list[dict[str, Any]],
) -> dict[str, Any]:
    """Split one header run that OCR grouped over two printed column labels.

    "Gross Weight Net Weight total" above "total kg." | "kg." is two labels:
    the line below shows two separate sub-labels inside the run's span, and
    the run's words have one clearly wider gap (at least twice the run's
    usual word spacing and 4 pt) between those sub-labels. A real group label
    ("ORDER QUANTITY" over "Requested | Approved") keeps normal word spacing,
    so it is never split here.
    """
    runs = [run for run in header.get("runs", []) if isinstance(run, dict)]
    header_y = float(header.get("y", 0.0))
    below = [
        run
        for line in lines
        if 2.5 < float(line.get("y", 0.0)) - header_y <= 15.0
        for run in line.get("runs", [])
        if isinstance(run, dict) and re.search(r"[A-Za-zÀ-ž]", str(run.get("text", "")))
        and len(str(run.get("text", "")).strip()) <= 24
    ]
    if not below:
        return header
    output: list[dict[str, Any]] = []
    changed = False
    for run in runs:
        words = sorted(
            (
                word for word in run.get("words", [])
                if isinstance(word, dict) and str(word.get("text", "")).strip()
                and word.get("x0") is not None and word.get("x1") is not None
            ),
            key=lambda word: float(word["x0"]),
        )
        x0, x1 = float(run.get("x0", 0.0)), float(run.get("x1", 0.0))
        subs = sorted(
            (
                sub for sub in below
                if float(sub.get("x0", 0.0)) >= x0 - 6.0 and float(sub.get("x1", 0.0)) <= x1 + 6.0
            ),
            key=lambda sub: float(sub.get("x0", 0.0)),
        )
        if len(words) < 3 or len(subs) < 2:
            output.append(run)
            continue
        gaps = [
            (float(right["x0"]) - float(left["x1"]), index)
            for index, (left, right) in enumerate(zip(words, words[1:]))
        ]
        usual = float(median([gap for gap, _index in gaps]))
        cuts: list[int] = []
        for left_sub, right_sub in zip(subs, subs[1:]):
            low = float(left_sub.get("x1", 0.0)) - 3.0
            high = float(right_sub.get("x0", 0.0))
            if high - low < 8.0:
                continue
            inside = [
                (gap, index) for gap, index in gaps
                if low <= (float(words[index]["x1"]) + float(words[index + 1]["x0"])) / 2.0 <= high
            ]
            if not inside:
                continue
            gap, index = max(inside)
            if gap >= 4.0 and gap >= 2.0 * max(0.5, usual):
                cuts.append(index)
        if not cuts:
            output.append(run)
            continue
        start = 0
        for cut in sorted(set(cuts)) + [len(words) - 1]:
            group = words[start:cut + 1]
            start = cut + 1
            if not group:
                continue
            output.append({
                **{key: value for key, value in run.items() if key not in {"text", "x0", "x1", "y0", "y1", "words"}},
                "text": " ".join(str(word.get("text", "")).strip() for word in group),
                "x0": min(float(word["x0"]) for word in group),
                "y0": min(float(word.get("y0", run.get("y0", 0.0))) for word in group),
                "x1": max(float(word["x1"]) for word in group),
                "y1": max(float(word.get("y1", run.get("y1", 0.0))) for word in group),
                "words": group,
            })
        changed = True
    if not changed:
        return header
    split = dict(header)
    split["runs"] = output
    return split


def _boundaries_in_body_gutters(
    boundaries: list[float],
    header_runs: list[dict[str, Any]],
    body_lines: list[dict[str, Any]],
    shift_for_y: Callable[[float], float],
    moved_strips: dict[int, tuple[float, float]] | None = None,
) -> list[float]:
    """Move column separators that cut through body text into its gutters (v2.26).

    A separator placed halfway between two header labels is wrong when a
    label is centered over a wide column whose text starts far to its left
    ("Description" over left-aligned descriptions) or when centered text lines
    run wider than the label: the left part of every line then lands in the
    previous column ("990401 COUPLER" | "QUICK-JOINT ..."). The body itself
    shows where columns part: a vertical strip, between the two label
    centers, that (almost) no text line crosses. When the halfway separator
    is crossed by several lines and such a strip exists, the separator moves
    to the middle of the strip nearest to it. Separators already in a gutter
    stay where they are.
    """
    if len(boundaries) != len(header_runs) - 1 or len(body_lines) < 3:
        return boundaries

    def profile(word_level: bool) -> tuple[list[float], list[int], int]:
        """Piecewise-constant count of body lines covering each x."""
        events: list[tuple[float, int]] = []
        line_count = 0
        for line in body_lines:
            shift = shift_for_y(float(line.get("y", 0.0)))
            boxes: list[tuple[float, float]] = []
            for run in line.get("runs", []):
                if not isinstance(run, dict) or not str(run.get("text", "")).strip():
                    continue
                words = [
                    word for word in (run.get("words") or [])
                    if isinstance(word, dict) and str(word.get("text", "")).strip()
                    and word.get("x0") is not None and word.get("x1") is not None
                ] if word_level else []
                for item in words or [run]:
                    x0, x1 = float(item["x0"]) - shift, float(item["x1"]) - shift
                    if x1 > x0:
                        boxes.append((x0, x1))
            if not boxes:
                continue
            line_count += 1
            merged: list[list[float]] = []
            for x0, x1 in sorted(boxes):
                if merged and x0 <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], x1)
                else:
                    merged.append([x0, x1])
            for x0, x1 in merged:
                events.append((x0, 1))
                events.append((x1, -1))
        events.sort()
        starts: list[float] = []
        counts: list[int] = []
        level = 0
        for x, delta in events:
            level += delta
            if starts and abs(starts[-1] - x) < 1e-6:
                counts[-1] = level
            else:
                starts.append(x)
                counts.append(level)
        return starts, counts, line_count

    run_starts, run_counts, line_count = profile(word_level=False)
    if line_count < 3 or not run_starts:
        return boundaries
    word_starts, word_counts, _ = profile(word_level=True)

    def coverage_at(starts: list[float], counts: list[int], x: float) -> int:
        index = bisect_right(starts, x) - 1
        return counts[index] if index >= 0 else 0

    def coverage(x: float) -> int:
        return coverage_at(run_starts, run_counts, x)

    def strips(low: float, high: float, starts: list[float] | None = None,
               counts: list[int] | None = None) -> list[tuple[float, float, int]]:
        starts = run_starts if starts is None else starts
        counts = run_counts if counts is None else counts
        points = [low] + [x for x in starts if low < x < high] + [high]
        return [
            (left, right, coverage_at(starts, counts, (left + right) / 2.0))
            for left, right in zip(points, points[1:])
            if right - left > 1e-6
        ]

    result = list(boundaries)
    for index, boundary in enumerate(boundaries):
        left_run, right_run = header_runs[index], header_runs[index + 1]
        left_center = (float(left_run["x0"]) + float(left_run["x1"])) / 2.0
        right_center = (float(right_run["x0"]) + float(right_run["x1"])) / 2.0
        if right_center - left_center < 6.0:
            continue
        # Words actually cut by the separator (by more than a point on each
        # side); a separator in the space between two words of a grouped run
        # ("1 PIECE") is in place.
        crossing = min(
            coverage_at(word_starts, word_counts, boundary - 1.0),
            coverage_at(word_starts, word_counts, boundary),
            coverage_at(word_starts, word_counts, boundary + 1.0),
        )
        if crossing < 2:
            continue
        pieces = strips(left_center, right_center)
        if not pieces:
            continue
        lowest = min(count for _left, _right, count in pieces)
        if lowest > max(1, crossing // 3):
            continue
        # Merge neighbouring pieces at the lowest coverage into strips.
        candidates: list[list[float]] = []
        for left, right, count in pieces:
            if count != lowest:
                continue
            if candidates and abs(candidates[-1][1] - left) < 1e-6:
                candidates[-1][1] = right
            else:
                candidates.append([left, right])
        # A gutter lies between the two columns' text, never at the edge of
        # the search span (that only means text was glued across it in every
        # row, and the true gutter cannot be seen at this level).
        candidates = [
            strip for strip in candidates
            if strip[1] - strip[0] >= 1.0
            and strip[0] > left_center + 0.5
            and strip[1] < right_center - 0.5
        ]
        if not candidates:
            continue
        chosen = min(
            candidates,
            key=lambda strip: 0.0 if strip[0] <= boundary <= strip[1]
            else min(abs(boundary - strip[0]), abs(boundary - strip[1])),
        )
        moved = (chosen[0] + chosen[1]) / 2.0
        # A line glued across the gutter (a code and the first word of a
        # centered description one space apart) still leaves a word gap:
        # settle on the emptiest word-level spot inside the chosen strip.
        word_pieces = strips(chosen[0], chosen[1], word_starts, word_counts)
        if word_pieces:
            fewest = min(count for _left, _right, count in word_pieces)
            if fewest < lowest:
                spots = [
                    (left, right) for left, right, count in word_pieces
                    if count == fewest and right - left >= 0.5
                ]
                if spots:
                    left, right = max(spots, key=lambda spot: spot[1] - spot[0])
                    moved = (left + right) / 2.0
        lower = result[index - 1] if index > 0 else float("-inf")
        upper = boundaries[index + 1] if index + 1 < len(boundaries) else float("inf")
        if lower < moved < upper:
            result[index] = moved
            if moved_strips is not None:
                moved_strips[index] = (float(chosen[0]), float(chosen[1]))
    return result


_NUMERIC_VALUE = re.compile(r"[-+(]?\d[\d.,\s]*%?\)?")


def _split_header_runs_on_right_aligned_lanes(
    header: dict[str, Any], lines: list[dict[str, Any]],
) -> dict[str, Any]:
    """Split a header run that covers two right-aligned number columns (v2.24).

    "Quantity Unit Price" grouped into one run (OCR boxes are tall, so the
    gap between two labels can look like word spacing) sits over two columns
    of numbers. Numbers in such columns end at the same x; when one word of
    the run ends on one such edge and a later word ends on another, the run
    holds two labels and is cut after the first. Words that do not end on a
    column edge ("Unit Price" over one column) are never cut.
    """
    runs = [run for run in header.get("runs", []) if isinstance(run, dict)]
    if not runs:
        return header
    header_y = float(header.get("y", 0.0))
    header_right = max(float(run.get("x1", 0.0)) for run in runs)
    edges: list[float] = []
    data_rows = 0
    for line in lines:
        y = float(line.get("y", 0.0))
        if y <= header_y + 8.0 or y > header_y + 300.0:
            continue
        values = [
            run for run in line.get("runs", [])
            if isinstance(run, dict)
            and _NUMERIC_VALUE.fullmatch(str(run.get("text", "")).strip())
            and float(run.get("x1", 0.0)) <= header_right + 12.0
        ]
        if len(values) < 3:
            continue
        data_rows += 1
        edges.extend(float(run["x1"]) for run in values)
    if data_rows < 3:
        return header
    edges.sort()
    clusters: list[list[float]] = []
    for edge in edges:
        if clusters and edge - clusters[-1][-1] <= 2.5:
            clusters[-1].append(edge)
        else:
            clusters.append([edge])
    lanes = [
        float(median(cluster)) for cluster in clusters
        if len(cluster) >= max(3, int(data_rows * 0.5))
    ]
    if len(lanes) < 2:
        return header

    def lane_of(x: float) -> int | None:
        best = min(range(len(lanes)), key=lambda index: abs(lanes[index] - x))
        return best if abs(lanes[best] - x) <= 4.0 else None

    output: list[dict[str, Any]] = []
    changed = False
    for run in runs:
        words = sorted(
            (
                word for word in run.get("words", [])
                if isinstance(word, dict) and str(word.get("text", "")).strip()
                and word.get("x0") is not None and word.get("x1") is not None
            ),
            key=lambda word: float(word["x0"]),
        )
        cuts: list[int] = []
        for index in range(len(words) - 1):
            lane = lane_of(float(words[index]["x1"]))
            if lane is None:
                continue
            later = {lane_of(float(word["x1"])) for word in words[index + 1:]}
            later.discard(None)
            if later and min(later) > lane:
                cuts.append(index)
        if not cuts:
            output.append(run)
            continue
        start = 0
        for cut in cuts + [len(words) - 1]:
            group = words[start:cut + 1]
            start = cut + 1
            if not group:
                continue
            output.append({
                **{key: value for key, value in run.items() if key not in {"text", "x0", "x1", "y0", "y1", "words"}},
                "text": " ".join(str(word.get("text", "")).strip() for word in group),
                "x0": min(float(word["x0"]) for word in group),
                "y0": min(float(word.get("y0", run.get("y0", 0.0))) for word in group),
                "x1": max(float(word["x1"]) for word in group),
                "y1": max(float(word.get("y1", run.get("y1", 0.0))) for word in group),
                "words": group,
            })
        changed = True
    if not changed:
        return header
    split = dict(header)
    split["runs"] = output
    return split


def _is_label_value_line(header: dict[str, Any], lines: list[dict[str, Any]]) -> bool:
    """True for "Packing: 1 Colli ... 0,8 Kg. Gross": a label and its values.

    A column header names columns; it does not start with a colon-terminated
    label directly followed by a number. Such a line is page metadata.
    """
    header_y = float(header.get("y", 0.0))
    line = next(
        (item for item in lines if abs(float(item.get("y", 0.0)) - header_y) < 0.01),
        None,
    )
    if line is None:
        return False
    runs = sorted(
        (run for run in line.get("runs", []) if isinstance(run, dict)),
        key=lambda run: float(run.get("x0", 0.0)),
    )
    if len(runs) < 2:
        return False
    first = str(runs[0].get("text", "")).strip()
    following = str(runs[1].get("text", "")).strip()
    return first.endswith(":") and bool(re.match(r"[\d.,]*\d", following))


_DOCUMENT_VALUE_PATTERNS = (
    re.compile(r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b"),            # 2026-07-25
    re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"),          # 25/07/2026
    re.compile(
        r"\b\d{1,2}\.?\s*(?:jan|feb|mar|apr|may|mei|jun|jul|aug|agu|sep|oct|okt|nov|dec|des)[a-z]*\.?\s+\d{4}\b",
        re.IGNORECASE,
    ),                                                                   # 16. July 2026
    re.compile(r"\d{5,}"),                                             # 100200300, ASOR130906
    re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b"),              # CH-0000-26-01
    re.compile(r"\S+@\S+\.\w+"),                                     # e-mail
)


def _is_document_value(text: str) -> bool:
    text = str(text or "").strip()
    if not re.search(r"\d", text) and "@" not in text:
        return False
    return any(pattern.search(text) for pattern in _DOCUMENT_VALUE_PATTERNS)


def _rule_runs_under_header(
    page: Any,
    *,
    x_left: float,
    x_right: float,
    y_top: float,
    y_bottom: float,
    is_ocr_page: bool,
) -> bool:
    """True when one printed horizontal rule spans ``x_left..x_right`` in the band.

    A borderless table is often printed with a single rule under its header
    and nothing else. That rule is what tells a two-column table ("Indikator |
    Hasil") apart from label/value text that merely aligns. Read from the
    vector drawing of a digital page and from the raster of a scanned page, so
    both sources decide the same way.
    """
    if x_right - x_left < 12.0 or y_bottom <= y_top:
        return False
    if not is_ocr_page:
        try:
            drawings = page.get_drawings()
        except Exception:
            return False
        segments: list[tuple[float, float, float]] = []
        for path in drawings:
            for item in path.get("items", []):
                kind = item[0]
                if kind == "l":
                    p0, p1 = item[1], item[2]
                    if abs(float(p0.y) - float(p1.y)) > 1.5:
                        continue
                    y = (float(p0.y) + float(p1.y)) / 2.0
                    x0, x1 = sorted((float(p0.x), float(p1.x)))
                    segments.append((y, x0, x1))
                elif kind == "re":
                    rect = item[1]
                    if float(rect.height) <= 3.0:
                        segments.append(((float(rect.y0) + float(rect.y1)) / 2.0, float(rect.x0), float(rect.x1)))
                    elif path.get("fill") is None:
                        segments.append((float(rect.y0), float(rect.x0), float(rect.x1)))
                        segments.append((float(rect.y1), float(rect.x0), float(rect.x1)))
        band = sorted((y, x0, x1) for y, x0, x1 in segments if y_top <= y <= y_bottom)
        # Collinear pieces (a rule drawn per cell) count as one rule.
        index = 0
        while index < len(band):
            y = band[index][0]
            pieces = []
            while index < len(band) and band[index][0] - y <= 1.2:
                pieces.append((band[index][1], band[index][2]))
                index += 1
            covered, reach = 0.0, x_left
            for x0, x1 in sorted(pieces):
                if x1 <= reach:
                    continue
                if x0 > reach + 3.0:
                    reach = max(reach, min(x0, x_right))
                start = max(reach, x0, x_left)
                end = min(x1, x_right)
                if end > start:
                    covered += end - start
                    reach = end
            if covered >= (x_right - x_left) * 0.9:
                return True
        return False
    try:
        from .ocr_raster_detector import _horizontal_rule_mask, _scan_source_raster

        cached = getattr(page, "_docuflow_rule_mask", None)
        if cached is None:
            rendered = _scan_source_raster(page)
            if rendered is None:
                return False
            cached = (_horizontal_rule_mask(rendered[0]), rendered[1], rendered[2])
            try:
                setattr(page, "_docuflow_rule_mask", cached)
            except Exception:
                pass
        mask, sx, sy = cached
        height, width = mask.shape[:2]
        px0 = max(0, int(round(x_left * sx)))
        px1 = min(width, int(round(x_right * sx)))
        py0 = max(0, int(round(y_top * sy)))
        py1 = min(height, int(round(y_bottom * sy)))
        if px1 - px0 < 8 or py1 - py0 < 1:
            return False
        window = mask[py0:py1, px0:px1] > 0
        # Column-wise: a slightly tilted scan spreads one rule over a few
        # pixel rows; the rule still covers (almost) every column.
        return bool(window.any(axis=0).mean() >= 0.9)
    except Exception:
        return False


def _steady_pitch_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Leading rows that keep the table's row pitch (v2.20).

    Stops before the first gap clearly wider (>1.4x) than the gaps so far: a
    signature or note line printed a little further below a text table aligns
    to its lanes but is not one of its rows.
    """
    kept = list(rows[:2])
    for row in rows[2:]:
        gaps = [float(b["y"]) - float(a["y"]) for a, b in zip(kept, kept[1:])]
        gap = float(row["y"]) - float(kept[-1]["y"])
        if gaps and gap > max(gaps) * 1.4:
            break
        kept.append(row)
    return kept


def _header_printed_mark(
    page: Any, header: dict[str, Any], lines: list[dict[str, Any]], *, is_ocr_page: bool,
) -> bool:
    """Whether a header line carries a rule under it or a shaded band behind it."""
    runs = sorted(
        (run for run in header.get("runs", []) if isinstance(run, dict)),
        key=lambda run: float(run.get("x0", 0.0)),
    )
    if len(runs) < 2:
        return False
    header_top = min(float(run.get("y0", 0.0)) for run in runs)
    header_bottom = max(float(run.get("y1", 0.0)) for run in runs)
    header_height = max(1.0, header_bottom - header_top)
    below = [
        line for line in lines
        if float(line.get("y", 0.0)) > float(header.get("y", 0.0)) + header_height * 0.6
        and any(isinstance(run, dict) for run in line.get("runs", []))
    ]
    if not below:
        return False
    next_line = min(below, key=lambda line: float(line.get("y", 0.0)))
    next_runs = [run for run in next_line.get("runs", []) if isinstance(run, dict)]
    row_top = min(float(run.get("y0", 0.0)) for run in next_runs)
    row_bottom = max(float(run.get("y1", 0.0)) for run in next_runs)
    x_left = float(runs[0].get("x0", 0.0))
    x_right = float(runs[-1].get("x1", 0.0))
    band_top = header_bottom - header_height * 0.25
    band_bottom = min(row_top, header_bottom + header_height * 2.5)
    if band_bottom - band_top >= 1.0 and _rule_runs_under_header(
        page, x_left=x_left, x_right=x_right, y_top=band_top, y_bottom=band_bottom,
        is_ocr_page=is_ocr_page,
    ):
        return True
    return _shaded_band_behind_header(
        page, x_left=x_left, x_right=x_right, header_top=header_top, header_bottom=header_bottom,
        row_top=row_top, row_bottom=row_bottom, is_ocr_page=is_ocr_page,
    )


def _runs_on_header_lanes(header: dict[str, Any], line: dict[str, Any]) -> bool:
    """``line`` reads as a row of ``header``'s columns.

    Its first run starts at the first column, and every run falls in its own
    header column (a run may start a little right of the label: a value OCR
    read without its first character, or a right-aligned number).
    """
    starts = sorted(float(run.get("x0", 0.0)) for run in header.get("runs", []) if isinstance(run, dict))
    runs = sorted(
        (run for run in line.get("runs", []) if isinstance(run, dict)),
        key=lambda run: float(run.get("x0", 0.0)),
    )
    if len(starts) < 2 or len(runs) < 2:
        return False
    heights = [float(run.get("y1", 0.0)) - float(run.get("y0", 0.0)) for run in runs]
    tolerance = max(3.0, (median(heights) if heights else 8.0) * 0.6)
    if abs(float(runs[0].get("x0", 0.0)) - starts[0]) > tolerance:
        return False
    columns = []
    for run in runs:
        x0 = float(run.get("x0", 0.0))
        column = max((index for index, start in enumerate(starts) if x0 >= start - tolerance), default=None)
        if column is None:
            return False
        columns.append(column)
    return len(set(columns)) == len(columns)


def _shaded_band_behind_header(
    page: Any,
    *,
    x_left: float,
    x_right: float,
    header_top: float,
    header_bottom: float,
    row_top: float,
    row_bottom: float,
    is_ocr_page: bool,
) -> bool:
    """True when the header labels sit on one shaded band and the first row does not (v2.20).

    A shaded header band marks a table head the same way a rule under it
    does. It must span all labels, stay a band (not a box behind the rows
    too), and be clearly darker than the background of the first data row.
    Read from filled vector shapes on a digital page and from the raster of a
    scanned page or image, so both sources decide the same way.
    """
    width = x_right - x_left
    header_height = header_bottom - header_top
    if width < 12.0 or header_height <= 0 or row_bottom <= row_top or row_top < header_bottom - 1.0:
        return False
    header_middle = (header_top + header_bottom) / 2.0
    row_middle = (row_top + row_bottom) / 2.0
    if not is_ocr_page:
        try:
            drawings = page.get_drawings()
        except Exception:
            return False
        for path in drawings:
            fill = path.get("fill")
            if fill is None or len(fill) < 3:
                continue
            if min(float(value) for value in fill[:3]) >= 0.97:
                continue  # white or near-white: the page itself
            rect = path.get("rect")
            if rect is None:
                continue
            x0, y0, x1, y1 = (float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1))
            covers = max(0.0, min(x1, x_right) - max(x0, x_left)) >= width * 0.9
            if covers and y0 <= header_middle <= y1 and y1 < row_middle and (y1 - y0) <= header_height * 4.0:
                return True
        return False
    try:
        import numpy as np

        from .ocr_raster_detector import _scan_source_raster

        cached = getattr(page, "_docuflow_gray_raster", None)
        if cached is None:
            rendered = _scan_source_raster(page)
            if rendered is None:
                return False
            samples = rendered[0]
            gray = samples if samples.ndim == 2 else samples[:, :, :3].mean(axis=2)
            cached = (gray.astype(np.float32), rendered[1], rendered[2])
            try:
                setattr(page, "_docuflow_gray_raster", cached)
            except Exception:
                pass
        gray, sx, sy = cached
        height, raster_width = gray.shape[:2]
        px0 = max(0, int(round(x_left * sx)))
        px1 = min(raster_width, int(round(x_right * sx)))

        def background(y_from: float, y_to: float):
            py0 = max(0, int(round(y_from * sy)))
            py1 = min(height, int(round(y_to * sy)))
            if px1 - px0 < 8 or py1 - py0 < 2:
                return None
            # The bright end of each pixel column is the paper or the band,
            # not the text printed on it.
            return np.percentile(gray[py0:py1, px0:px1], 85, axis=0)

        header_background = background(header_top, header_bottom)
        row_background = background(row_top, row_bottom)
        if header_background is None or row_background is None:
            return False
        darker = (row_background - header_background) >= 10.0
        return bool(darker.mean() >= 0.9)
    except Exception:
        return False


def _header_carries_document_values(header: dict[str, Any]) -> bool:
    """True when a "header" band holds document values (an info block).

    Column labels name columns. A band that contains a document number, a
    date, a long reference number or an e-mail ("Invoice No CH-0000-26-01")
    is a label/value block above the table, not the table's header.
    """
    return any(
        _is_document_value(str(run.get("text", "")))
        for run in header.get("runs", []) if isinstance(run, dict)
    )


def _without_leading_caption_label(header: dict[str, Any], page_width: float) -> dict[str, Any]:
    """Drop a colon-terminated caption printed at the left of a header band.

    "Packing details: | Package | Description | Gross Weight | ..." names the
    table; it is not a column. Column labels do not end with a colon, so the
    leftmost label is treated as a caption only when it is the single
    colon-terminated label and at least three column labels follow it. The
    caption text stays on the page as context; it never becomes a column.
    """
    runs = [run for run in header.get("runs", []) if isinstance(run, dict)]
    runs.sort(key=lambda run: float(run.get("x0", 0.0)))
    if len(runs) < 4:
        return header
    texts = [str(run.get("text", "")).strip() for run in runs]
    if not texts[0].endswith(":") or any(text.endswith(":") for text in texts[1:]):
        return header
    if not re.search(r"[A-Za-zÀ-ž]{3,}", texts[0]):
        return header
    stripped = dict(header)
    stripped["runs"] = runs[1:]
    stripped["x0"] = float(runs[1].get("x0", 0.0))
    stripped["x1"] = max(float(run.get("x1", 0.0)) for run in runs[1:])
    stripped["coverage"] = (stripped["x1"] - stripped["x0"]) / max(1.0, page_width)
    stripped["caption_label"] = texts[0]
    stripped["caption_run"] = runs[0]
    return stripped


def extract_geometry_tables(
    page: Any,
    lines: list[dict[str, Any]],
    summary_candidates: list[dict[str, Any]] | None = None,
    *, helpers: Mapping[str, Callable[..., Any]],
) -> tuple[list[dict[str, Any]], float | None]:
    """Reconstruct all independently anchored borderless tables on a page.

    The legacy single-table routine selected only the highest-scoring header on
    the whole page. This wrapper evaluates each candidate header independently,
    limits its search at the next header occupying the same horizontal lane, and
    de-duplicates overlapping reconstructions. It does not use document labels
    or a predefined number of tables/columns.
    """
    _bbox_overlap_ratio = helpers['_bbox_overlap_ratio']
    _candidate_header_records = helpers['_candidate_header_records']
    _extract_geometry_table = helpers['_extract_geometry_table']
    _is_repeated_identifier_data_line = helpers['_is_repeated_identifier_data_line']
    _is_item_identifier = helpers['_is_item_identifier']
    _ocr_header_label_quality = helpers['_ocr_header_label_quality']
    _suppress_page_identity_header_bands = helpers['_suppress_page_identity_header_bands']
    page_width = float(page.rect.width)
    is_ocr_page = bool(getattr(page, "ocr_word_count", 0))
    headers = _candidate_header_records(lines, page_width, ocr_page=is_ocr_page)
    if is_ocr_page:
        # Repeated item baselines can look like compact headers when OCR splits
        # the identifier, measure, description, and numeric cells into several
        # runs. They must remain data rows and must never terminate the table
        # region above them.
        headers = [
            header for header in headers
            if not _is_repeated_identifier_data_line(header, lines, page_width)
            and _ocr_header_label_quality(header) >= 0.60
        ]
        headers = _suppress_page_identity_header_bands(headers, page_width)
    headers = [
        _without_leading_caption_label(header, page_width)
        for header in headers
        if not _is_label_value_line(header, lines)
        and not _header_carries_document_values(header)
    ]
    if not headers:
        return [], None

    # Keep each header baseline intact. A large horizontal gap alone is not
    # enough evidence to split a borderless table: it may be a wide description
    # column between identifier and amount lanes. Separate tables are segmented
    # by independent vertical header bands and spatial row evidence below.
    ordered = sorted(headers, key=lambda item: (float(item["y"]), float(item["x0"])))
    recovered: list[dict[str, Any]] = []
    recovered_bottom: float | None = None

    def horizontal_overlap(left: dict[str, Any], right: dict[str, Any]) -> float:
        lx0, lx1 = float(left["x0"]), float(left["x1"])
        rx0, rx1 = float(right["x0"]), float(right["x1"])
        overlap = max(0.0, min(lx1, rx1) - max(lx0, rx0))
        denominator = max(1.0, min(lx1 - lx0, rx1 - rx0))
        return overlap / denominator

    def is_independent_region_identifier(
        first_cell: dict[str, Any],
        row_runs: list[dict[str, Any]],
    ) -> bool:
        """Recognize a compact row ID without mistaking a person's initial for one.

        PDF text extraction often separates names such as ``R. Mahendra`` into
        two adjacent runs. The generic item-identifier recognizer accepts the
        isolated ``R.`` token, but that is not sufficient evidence for splitting
        a table horizontally. A punctuated one-letter token followed closely by
        alphabetic text is therefore treated as an initial, not a row ID.
        """
        text = str(first_cell.get("text", "")).strip()
        if re.fullmatch(r"[A-Za-z][.)]", text):
            first_right = float(first_cell.get("x1", first_cell.get("x0", 0.0)))
            first_height = max(
                1.0,
                float(first_cell.get("y1", 0.0)) - float(first_cell.get("y0", 0.0)),
            )
            following = [
                run for run in row_runs
                if float(run.get("x0", 0.0)) >= first_right
                and re.search(r"[A-Za-zÀ-ž]", str(run.get("text", "")))
            ]
            if following:
                nearest = min(following, key=lambda run: float(run.get("x0", 0.0)))
                horizontal_gap = float(nearest.get("x0", 0.0)) - first_right
                if horizontal_gap <= max(8.0, first_height * 0.9):
                    return False
        return _is_item_identifier(text)

    def has_independent_row_support(
        header_runs: list[dict[str, Any]],
        *,
        header_y: float,
    ) -> bool:
        """Require repeated identifier + text evidence within one x-region.

        A large gap between header labels is not sufficient to split a table:
        it may be a wide description column. Each proposed horizontal region
        must independently show repeated row starts and at least one separate
        alphabetic data lane. This intentionally leaves numeric-only/ambiguous
        layouts unsplit rather than inventing a region boundary.
        """
        if len(header_runs) < 2:
            return False

        lane_starts = [float(run["x0"]) for run in header_runs]
        if any(right <= left for left, right in zip(lane_starts, lane_starts[1:])):
            return False

        lane_tolerances: list[float] = []
        for index, start in enumerate(lane_starts):
            neighbour_gap = (
                lane_starts[index + 1] - start
                if index + 1 < len(lane_starts)
                else start - lane_starts[index - 1]
            )
            lane_tolerances.append(max(14.0, min(42.0, neighbour_gap * 0.45)))

        supported_baselines: list[float] = []
        row_keys: list[str] = []
        last_region_line_y: float | None = None
        header_height = max(
            (float(run.get("y1", 0.0)) - float(run.get("y0", 0.0)) for run in header_runs),
            default=8.0,
        )
        for line in lines:
            y = float(line.get("y", 0.0))
            if y <= header_y + max(8.0, header_height * 0.65) or y > header_y + 280.0:
                continue

            runs = [run for run in line.get("runs", []) if isinstance(run, dict)]
            region_runs = [
                run for run in runs
                if lane_starts[0] - lane_tolerances[0] <= (
                    float(run.get("x0", 0.0)) + float(run.get("x1", 0.0))
                ) / 2.0 <= lane_starts[-1] + lane_tolerances[-1] + 36.0
            ]
            if not region_runs:
                continue
            # Do not borrow row evidence from a later, vertically separated
            # table that happens to reuse the same x positions. If the current
            # horizontal region has a large gap after its preceding content,
            # its own row sequence has ended.
            if (
                last_region_line_y is not None
                and y - last_region_line_y > max(32.0, header_height * 3.2)
            ):
                break
            last_region_line_y = y
            assigned: dict[int, dict[str, Any]] = {}
            used_runs: set[int] = set()
            for lane_index, lane_start in enumerate(lane_starts):
                choices = [
                    (abs(float(run.get("x0", 0.0)) - lane_start), run_index, run)
                    for run_index, run in enumerate(runs)
                    if run_index not in used_runs
                    and abs(float(run.get("x0", 0.0)) - lane_start) <= lane_tolerances[lane_index]
                ]
                if not choices:
                    continue
                _distance, run_index, run = min(choices, key=lambda item: (item[0], item[1]))
                assigned[lane_index] = run
                used_runs.add(run_index)

            first_cell = assigned.get(0)
            if first_cell is None or not is_independent_region_identifier(first_cell, runs):
                continue

            # Repeated IDs plus any alphabetic token are not enough to prove an
            # independent table. Compact unit/status fragments (for example
            # ``1 PCS`` or ``SET``) commonly occupy quantity/measure columns in
            # the same wide table as the identifier and description. Require
            # phrase-like or meaningfully textual evidence in a separate lane;
            # numeric/code + compact unit lanes must not be split away from the
            # description region merely because they contain letters.
            def has_descriptive_text(run: dict[str, Any]) -> bool:
                text = re.sub(r"\s+", " ", str(run.get("text", ""))).strip()
                alpha_tokens = re.findall(r"[A-Za-zÀ-ž]+", text)
                if not alpha_tokens:
                    return False
                long_tokens = [token for token in alpha_tokens if len(token) >= 4]
                return bool(long_tokens) or (
                    len(alpha_tokens) >= 2
                    and sum(len(token) for token in alpha_tokens) >= 6
                )

            has_text_lane = any(
                lane_index > 0 and has_descriptive_text(run)
                for lane_index, run in assigned.items()
            )
            if has_text_lane and len(assigned) >= 2:
                supported_baselines.append(y)
                row_keys.append(str(first_cell.get("text", "")).strip())

        unique_baselines = sorted(set(round(value, 2) for value in supported_baselines))
        if len(unique_baselines) < 2:
            return False
        # Row keys of an independent table that are plain numbers count up
        # (1, 2, 3 or 21, 22, 23). Plain numbers that do not ("10, 2, 12, 5")
        # are a quantity column of the same table, not a second table's keys.
        numbers = [
            float(key.replace(",", "."))
            for key in row_keys
            if re.fullmatch(r"\d+(?:[.,]\d+)?", key)
        ]
        if len(numbers) == len(row_keys) and len(numbers) >= 2 and any(
            right <= left for left, right in zip(numbers, numbers[1:])
        ):
            return False
        return True

    def body_span(header: dict[str, Any]) -> tuple[float, float]:
        """Top of the header band and bottom of the contiguous body below it."""
        header_y = float(header.get("y", 0.0))
        header_runs = [run for run in header.get("runs", []) if isinstance(run, dict)]
        header_height = max(
            (float(run.get("y1", 0.0)) - float(run.get("y0", 0.0)) for run in header_runs),
            default=8.0,
        )
        top = min((float(run.get("y0", header_y)) for run in header_runs), default=header_y)
        bottom = header_y + header_height
        previous_y: float | None = None
        for line in sorted(lines, key=lambda item: float(item.get("y", 0.0))):
            y = float(line.get("y", 0.0))
            if y <= header_y + max(8.0, header_height * 0.65) or y > header_y + 280.0:
                continue
            if previous_y is not None and y - previous_y > max(32.0, header_height * 3.2):
                break
            previous_y = y
            bottom = max(
                bottom,
                max((float(run.get("y1", y)) for run in line.get("runs", []) if isinstance(run, dict)), default=y),
            )
        return top, bottom

    ruling_cache: dict[str, Any] = {}

    def gutter_is_crossed_by_ruling(header: dict[str, Any], cut: float) -> bool:
        """True when a printed horizontal rule runs through the proposed gutter.

        Two tables printed side by side end their rules at their own borders;
        a single ruled or banded table carries its header rule and row rules
        straight across every column gap. Checked on the vector drawing of a
        digital page and on the rendered raster of a scanned page.
        """
        top, bottom = body_span(header)
        # The free gap is between the last text left of the cut and the
        # first text right of it, on the header and body lines. A rule joins
        # the two sides only when it covers that whole gap.
        left_edge, right_edge = float("-inf"), float("inf")
        for line in lines:
            y = float(line.get("y", 0.0))
            if not top - 1.0 <= y <= bottom + 1.0:
                continue
            for run in line.get("runs", []):
                if not isinstance(run, dict):
                    continue
                x0, x1 = float(run.get("x0", 0.0)), float(run.get("x1", 0.0))
                if (x0 + x1) / 2.0 < cut:
                    left_edge = max(left_edge, x1)
                else:
                    right_edge = min(right_edge, x0)
        if left_edge == float("-inf") or right_edge == float("inf") or right_edge - left_edge < 6.0:
            gap_left, gap_right = cut - 3.0, cut + 3.0
        else:
            gap_left, gap_right = left_edge + 2.0, right_edge - 2.0
        top -= 6.0
        bottom += 6.0
        if not is_ocr_page:
            try:
                drawings = page.get_drawings()
            except Exception:
                return False
            for path in drawings:
                for item in path.get("items", []):
                    kind = item[0]
                    if kind == "l":
                        p0, p1 = item[1], item[2]
                        if abs(float(p0.y) - float(p1.y)) > 1.5:
                            continue
                        y = (float(p0.y) + float(p1.y)) / 2.0
                        x0, x1 = sorted((float(p0.x), float(p1.x)))
                    elif kind == "re":
                        rect = item[1]
                        if float(rect.height) > 3.0 and path.get("fill") is None:
                            # A stroked rectangle contributes its top/bottom edges.
                            for y in (float(rect.y0), float(rect.y1)):
                                if top <= y <= bottom and float(rect.x0) <= gap_left and float(rect.x1) >= gap_right:
                                    return True
                            continue
                        y = (float(rect.y0) + float(rect.y1)) / 2.0
                        x0, x1 = float(rect.x0), float(rect.x1)
                    else:
                        continue
                    if top <= y <= bottom and x0 <= gap_left and x1 >= gap_right:
                        return True
            return False
        try:
            if "mask" not in ruling_cache:
                from .ocr_raster_detector import _horizontal_rule_mask, _scan_source_raster

                rendered = _scan_source_raster(page)
                ruling_cache["mask"] = (
                    None if rendered is None
                    else (_horizontal_rule_mask(rendered[0]), rendered[1], rendered[2])
                )
            cached = ruling_cache["mask"]
            if cached is None:
                return False
            mask, sx, sy = cached
            height, width = mask.shape[:2]
            px0 = max(0, int(round(gap_left * sx)))
            px1 = min(width, int(round(gap_right * sx)))
            py0 = max(0, int(round(top * sy)))
            py1 = min(height, int(round(bottom * sy)))
            if px1 - px0 < 4 or py1 - py0 < 2:
                return False
            window = mask[py0:py1, px0:px1] > 0
            # A rule row fills (almost) the whole window width; text never does.
            filled = window.mean(axis=1)
            return bool((filled >= 0.85).any())
        except Exception:
            return False

    def gutter_is_crossed_by_body_text(header: dict[str, Any], cut: float) -> bool:
        """True when the body below ``header`` runs text through ``cut``.

        The body is the contiguous sequence of lines below the header (it ends
        at the first large vertical gap). A line crosses the cut when one of
        its runs starts clearly left of it and ends clearly right of it. One
        crossing line can be a full-width note; two or more crossing lines that
        make up at least a fifth of the body mean the gap belongs to one table.
        """
        header_y = float(header.get("y", 0.0))
        header_height = max(
            (
                float(run.get("y1", 0.0)) - float(run.get("y0", 0.0))
                for run in header.get("runs", []) if isinstance(run, dict)
            ),
            default=8.0,
        )
        margin = 2.0
        body_lines = 0
        crossing_lines = 0
        previous_y: float | None = None
        for line in sorted(lines, key=lambda item: float(item.get("y", 0.0))):
            y = float(line.get("y", 0.0))
            if y <= header_y + max(8.0, header_height * 0.65) or y > header_y + 280.0:
                continue
            if previous_y is not None and y - previous_y > max(32.0, header_height * 3.2):
                break
            previous_y = y
            body_lines += 1
            if any(
                float(run.get("x0", 0.0)) < cut - margin
                and float(run.get("x1", 0.0)) > cut + margin
                for run in line.get("runs", []) if isinstance(run, dict)
            ):
                crossing_lines += 1
        return crossing_lines >= 2 and crossing_lines >= 0.2 * max(1, body_lines)

    def scope_lines_to_horizontal_region(
        source_lines: list[dict[str, Any]],
        left: float,
        right: float,
    ) -> list[dict[str, Any]]:
        """Copy visual lines while excluding runs assigned to neighbouring tables."""
        scoped: list[dict[str, Any]] = []
        for source_line in source_lines:
            selected_runs = [
                run for run in source_line.get("runs", [])
                if left <= (float(run.get("x0", 0.0)) + float(run.get("x1", 0.0))) / 2.0 <= right
            ]
            if not selected_runs:
                continue
            line = dict(source_line)
            line["runs"] = selected_runs
            line["x0"] = min(float(run.get("x0", 0.0)) for run in selected_runs)
            line["x1"] = max(float(run.get("x1", 0.0)) for run in selected_runs)
            if isinstance(source_line.get("words"), list):
                line["words"] = [
                    word for word in source_line["words"]
                    if left <= (float(word.get("x0", 0.0)) + float(word.get("x1", 0.0))) / 2.0 <= right
                ]
            scoped.append(line)
        return scoped

    def horizontal_header_regions(
        header: dict[str, Any],
    ) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """Split independently supported side-by-side borderless table headers.

        This is deliberately conservative. Candidate cuts must be unusually
        wide relative to the other header gaps, and every resulting region must
        prove its own repeated row sequence. If either condition is absent the
        original full-width interpretation is retained for normal evaluation.
        """
        header_runs = sorted(
            [run for run in header.get("runs", []) if isinstance(run, dict)],
            key=lambda run: float(run.get("x0", 0.0)),
        )
        if len(header_runs) < 4:
            return [(header, lines)]

        gaps = [
            float(right.get("x0", 0.0)) - float(left.get("x1", 0.0))
            for left, right in zip(header_runs, header_runs[1:])
        ]
        positive_gaps = [gap for gap in gaps if gap > 0.0]
        if len(positive_gaps) < 3:
            return [(header, lines)]
        typical_gap = float(median(positive_gaps))
        split_threshold = max(36.0, page_width * 0.08, typical_gap * 2.0)
        split_indexes = [index for index, gap in enumerate(gaps) if gap >= split_threshold]
        if not split_indexes:
            return [(header, lines)]

        groups: list[list[dict[str, Any]]] = []
        group_start = 0
        for split_index in split_indexes:
            groups.append(header_runs[group_start:split_index + 1])
            group_start = split_index + 1
        groups.append(header_runs[group_start:])
        if len(groups) < 2 or any(len(group) < 2 for group in groups):
            return [(header, lines)]

        header_y = float(header.get("y", 0.0))
        if not all(has_independent_row_support(group, header_y=header_y) for group in groups):
            return [(header, lines)]

        page_left = float(page.rect.x0)
        page_right = float(page.rect.x1)
        cut_positions = [
            (
                float(header_runs[index].get("x1", 0.0))
                + float(header_runs[index + 1].get("x0", 0.0))
            ) / 2.0
            for index in split_indexes
        ]
        # The gutter between two independent side-by-side tables is never
        # crossed by body text. A wide description column, however, has a wide
        # gap between its header label and the next label while its own
        # wrapped text runs straight through that gap. Reject the split when
        # the body lines below the header repeatedly cross a proposed cut.
        if any(
            gutter_is_crossed_by_body_text(header, cut)
            or gutter_is_crossed_by_ruling(header, cut)
            for cut in cut_positions
        ):
            return [(header, lines)]
        regions: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        for group_index, group in enumerate(groups):
            region_left = page_left if group_index == 0 else cut_positions[group_index - 1]
            region_right = page_right if group_index == len(groups) - 1 else cut_positions[group_index]
            region_header = dict(header)
            region_header["runs"] = group
            region_header["x0"] = float(group[0]["x0"])
            region_header["x1"] = float(group[-1]["x1"])
            region_header["coverage"] = (
                region_header["x1"] - region_header["x0"]
            ) / max(1.0, page_width)
            region_header["horizontal_region_split"] = True
            region_header["horizontal_region_bounds"] = [region_left, region_right]
            region_lines = scope_lines_to_horizontal_region(lines, region_left, region_right)
            regions.append((region_header, region_lines))
        return regions

    for header_index, header in enumerate(ordered):
        for regional_header, regional_lines in horizontal_header_regions(header):
            next_header_y: float | None = None
            header_height = max(
                (float(run["y1"]) - float(run["y0"]) for run in regional_header.get("runs", [])),
                default=8.0,
            )
            minimum_separation = max(18.0, header_height * 2.2)
            header_marked: bool | None = None
            for later in ordered[header_index + 1:]:
                vertical_distance = float(later["y"]) - float(regional_header["y"])
                if vertical_distance < minimum_separation:
                    continue
                # v2.20: under a header marked by a rule or a shaded band, a
                # text row on exactly the same lanes without a mark of its own
                # is a data row of this table, not the header of a new one.
                if _runs_on_header_lanes(regional_header, later):
                    if header_marked is None:
                        header_marked = _header_printed_mark(
                            page, regional_header, regional_lines, is_ocr_page=is_ocr_page,
                        )
                    if header_marked and not _header_printed_mark(
                        page, later, regional_lines, is_ocr_page=is_ocr_page,
                    ):
                        continue
                # A two-run row can look header-like after OCR groups a long
                # description and a neighbouring value. Require a distributed
                # three-run band before it can terminate the current table region.
                if _starts_with_row_number_in_first_lane(regional_header, later, regional_lines):
                    # v2.33: "3 | x | x | Izin Sakit" is a numbered data row
                    # with words in it, not the header of a new table; it
                    # used to cut the table and start a second one at row 3.
                    continue
                if (
                    len(later.get("runs", [])) >= 3
                    and horizontal_overlap(regional_header, later) >= 0.35
                    and not (
                        is_ocr_page
                        and _is_repeated_identifier_data_line(later, lines, page_width)
                    )
                ):
                    next_header_y = float(later["y"])
                    break

            table, bottom = _extract_geometry_table(
                page,
                regional_lines,
                summary_candidates,
                header_hint=regional_header,
                stop_before_y=next_header_y,
            )
            if not table:
                continue
            column_total = int(table.get("column_count") or len(table.get("headers") or []))
            table_rows = table.get("rows") or []
            if column_total <= 2 and len(table_rows) <= 1:
                # Two text lanes with a single line under them is a label/value
                # pair or a letterhead ("PT ... | LETTER" over the address),
                # not a table. Wider one-row tables (a packing summary) stay.
                continue
            if len(table_rows) == 1 and column_total >= 3:
                filled = sum(1 for cell in table_rows[0] if str(cell or "").strip())
                if filled <= 2 and filled < column_total:
                    # A single line that fills at most two of three or more
                    # lanes is a letterhead or signature block whose title
                    # OCR split into words ("PACKING" | "LIST"), not a record.
                    # A real one-row table (a packing summary) fills its lanes.
                    continue
            bbox = table.get("source_bbox")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue

            duplicate_index: int | None = None
            duplicate_overlap = 0.0
            table_box = tuple(float(value) for value in bbox)
            for index, previous in enumerate(recovered):
                previous_bbox = previous.get("source_bbox")
                if not isinstance(previous_bbox, (list, tuple)) or len(previous_bbox) != 4:
                    continue
                overlap = _bbox_overlap_ratio(
                    table_box, tuple(float(value) for value in previous_bbox)
                )
                if overlap >= 0.72 and overlap > duplicate_overlap:
                    duplicate_index = index
                    duplicate_overlap = overlap

            if duplicate_index is None:
                recovered.append(table)
            else:
                previous = recovered[duplicate_index]
                previous_quality = (
                    bool(previous.get("header_detected")),
                    int(previous.get("row_count") or 0),
                    int(previous.get("column_count") or 0),
                    float(previous.get("detection_confidence") or 0.0),
                )
                current_quality = (
                    bool(table.get("header_detected")),
                    int(table.get("row_count") or 0),
                    int(table.get("column_count") or 0),
                    float(table.get("detection_confidence") or 0.0),
                )
                if current_quality > previous_quality:
                    recovered[duplicate_index] = table
            if bottom is not None:
                recovered_bottom = max(recovered_bottom or float(bottom), float(bottom))

    recovered.sort(
        key=lambda table: (
            float((table.get("source_bbox") or [0.0, 0.0])[1]),
            float((table.get("source_bbox") or [0.0, 0.0])[0]),
        )
    )
    return recovered, recovered_bottom


_ROW_NUMBER = re.compile(r"\(?(\d{1,4})[.)]?")


def _row_number_value(cell: list[dict[str, Any]]) -> int | None:
    """The plain row number in a first-column cell ("21", "21.", "(21)"), else None."""
    if len(cell) != 1:
        return None
    match = _ROW_NUMBER.fullmatch(" ".join(str(cell[0].get("text", "")).split()))
    return int(match.group(1)) if match else None


def _next_in_sequence(previous: int, value: int) -> bool:
    """value follows previous in a numbered run; day numbers wrap after 28-31."""
    return value == previous + 1 or (value == 1 and 28 <= previous <= 31)


def _with_number_only_rows(
    anchors: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    column_count: int,
) -> list[dict[str, Any]]:
    """Add empty numbered rows that continue the numbering of the table.

    A line holding only a row number used to be glued onto the row above as a
    wrapped continuation ("20 / 21 / 22" in one cell, v2.33). It is its own
    row when (1) its number is the next one after the row above (20 -> 21,
    or a day number wrapping 31 -> 1), (2) it sits at least half a row pitch
    below that row and no more than about two pitches, and (3) no other text
    of the table lies beside it. The last rule keeps a row number that is
    vertically centred between two description lines inside its tall row:
    that number has text right above and below it. (4) It sits a whole row
    pitch (0.75-1.35) below the row above and at least 0.75 pitch above the
    next row: an offset-printed item number half a row from its own item
    text is not an empty row.
    """
    gaps = [float(b["y"]) - float(a["y"]) for a, b in zip(anchors, anchors[1:]) if float(b["y"]) > float(a["y"])]
    if not gaps:
        return anchors
    # Gaps that skip empty rows are multiples of the pitch: use the lower
    # half of the gaps, which are the plain row-to-row steps.
    ordered_gaps = sorted(gaps)
    pitch = float(median(ordered_gaps[: max(1, (len(ordered_gaps) + 1) // 2)]))
    if pitch <= 0:
        return anchors
    numbered = sorted(
        [dict(item, _value=_row_number_value(item["cells"][0]) if item.get("cells") else None, _candidate=False) for item in anchors]
        + [dict(item, _value=_row_number_value(item["cells"][0]), _candidate=True) for item in candidates],
        key=lambda item: float(item["y"]),
    )
    candidate_lines = {id(item["line"]) for item in candidates}

    def beside_is_clear(y: float) -> bool:
        for other in lines:
            if id(other) in candidate_lines:
                continue
            if abs(float(other.get("y", 0.0)) - y) < pitch * 0.45:
                return False
        return True

    accepted: list[dict[str, Any]] = []
    last_value: int | None = None
    last_y: float | None = None
    for item in numbered:
        value = item["_value"]
        y = float(item["y"])
        if not item["_candidate"]:
            accepted.append(item)
            if value is not None:
                last_value, last_y = value, y
            elif last_y is not None:
                last_y = y
            continue
        next_y = next((float(other["y"]) for other in numbered if float(other["y"]) > y + 0.5), None)
        if (
            last_value is None or last_y is None or value is None
            or not _next_in_sequence(last_value, value)
            # An empty printed row sits a whole row pitch from its neighbours.
            # A number half a row away from item text is that item's own
            # number printed off its line (offset print), not an empty row.
            or not pitch * 0.75 <= y - last_y <= pitch * 1.35
            or (next_y is not None and next_y - y < pitch * 0.75)
            or not beside_is_clear(y)
        ):
            continue
        # The next numbered row must not contradict it (20, 21, 23 is fine;
        # 20, 21, 21 or 20, 21, 5 means "21" was not a row number).
        following = next(
            (other["_value"] for other in numbered if float(other["y"]) > y and not other["_candidate"] and other["_value"] is not None),
            None,
        )
        if following is not None and not (following > value or _next_in_sequence(value, following) or value >= 28 and following <= 4):
            continue
        accepted.append(item)
        last_value, last_y = value, y
    result = []
    for item in accepted:
        clean = {key: val for key, val in item.items() if key not in ("_value", "_candidate")}
        result.append(clean)
    return result


def _starts_with_row_number_in_first_lane(
    header: dict[str, Any], line: dict[str, Any], lines: list[dict[str, Any]] | None = None,
) -> bool:
    """The line is the next numbered data row of the table under ``header``.

    It begins with a plain row number under the header's first column, and
    that number follows a row number already printed between the header and
    this line (2 above 3; 31 above 1). The number can sit on its own text
    line a point or two higher or lower than the rest of the row ("3" beside
    "x  x  Izin Sakit"); a number line at the same height counts too.
    """
    header_runs = sorted(header.get("runs") or [], key=lambda run: float(run["x0"]))
    if len(header_runs) < 2:
        return False
    first_lane_right = float(header_runs[1]["x0"])
    header_y = float(header.get("y", 0.0))
    y = float(line.get("y", 0.0))

    def leading_number(candidate: dict[str, Any]) -> int | None:
        runs = sorted(candidate.get("runs") or [], key=lambda run: float(run.get("x0", 0.0)))
        if not runs or float(runs[0].get("x1", 0.0)) > first_lane_right:
            return None
        return _row_number_value(runs[:1])

    runs = line.get("runs") or []
    height = max((float(run["y1"]) - float(run["y0"]) for run in runs), default=8.0)
    value = leading_number(line)
    if value is None:
        for other in lines or []:
            if other is not line and abs(float(other.get("y", 0.0)) - y) <= height * 0.6:
                value = leading_number(other)
                if value is not None:
                    break
    if value is None:
        return False
    earlier = {
        number for other in lines or []
        if header_y < float(other.get("y", 0.0)) < y - height * 0.6
        for number in [leading_number(other)] if number is not None
    }
    return any(_next_in_sequence(previous, value) for previous in earlier)
