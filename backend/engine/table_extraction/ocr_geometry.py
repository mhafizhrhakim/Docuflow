"""OCR-aware geometric helpers for reconstructing table rows and headers.

This module owns the lower-level line, lane, and header geometry algorithms
used by the higher-level geometry extractor. ``build_ocr_geometry`` receives
text classifiers from the legacy facade so runtime monkeypatch seams and
existing test contracts remain compatible.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from statistics import median
from typing import Any, Callable, Mapping


def build_ocr_geometry(helpers: Mapping[str, Callable[..., Any]]) -> dict[str, Callable[..., Any]]:
    """Build geometry helpers using the active facade-level text classifiers."""
    _MONEY_TOKEN_RE = helpers['_MONEY_TOKEN_RE']
    _clean_cell = helpers['_clean_cell']
    _is_header_like_run = helpers['_is_header_like_run']
    _is_item_identifier = helpers['_is_item_identifier']
    _is_numeric_token = helpers['_is_numeric_token']

    def _assign_run_to_column(run: dict[str, Any], column_starts: list[float]) -> int:
        """Assign a text run to the nearest observed header start coordinate."""
        x = float(run["x0"])
        if not column_starts:
            return 0
        return min(range(len(column_starts)), key=lambda index: abs(x - column_starts[index]))

    def _is_repeated_identifier_data_line(
        line: dict[str, Any],
        lines: list[dict[str, Any]],
        page_width: float,
    ) -> bool:
        """Recognize a data baseline from repeated aligned identifiers and values."""
        runs = sorted(line.get("runs", []), key=lambda run: float(run.get("x0", 0)))
        if len(runs) < 3:
            return False
        first = runs[0]
        first_x = float(first["x0"])
        if first_x > page_width * 0.42 or not _is_item_identifier(str(first.get("text", ""))):
            return False

        def has_right_value(candidate_runs: list[dict[str, Any]]) -> bool:
            return any(
                _is_numeric_token(_clean_cell(run.get("text", "")))
                and float(run["x0"]) >= max(page_width * 0.54, first_x + page_width * 0.32)
                for run in candidate_runs[2:]
            )

        if not has_right_value(runs):
            return False

        identifier = str(first.get("text", "")).casefold()
        # Visual baselines are emitted in ascending y order by
        # word_runs_on_visual_baselines. Restrict peer checks to the local
        # vertical window with binary search instead of scanning every line
        # for every potential identifier row. The accepted geometry and
        # bidirectional peer semantics remain unchanged.
        line_y = float(line.get("y", 0))
        max_vertical_distance = max(48.0, page_width * 0.10)
        peer_start = bisect_left(
            lines,
            line_y - max_vertical_distance,
            key=lambda item: float(item.get("y", 0)),
        )
        peer_end = bisect_right(
            lines,
            line_y + max_vertical_distance,
            key=lambda item: float(item.get("y", 0)),
        )
        for other in lines[peer_start:peer_end]:
            delta = abs(float(other.get("y", 0)) - line_y)
            if delta <= 2.5:
                continue
            other_runs = sorted(other.get("runs", []), key=lambda run: float(run.get("x0", 0)))
            if len(other_runs) < 3:
                continue
            other_first = other_runs[0]
            other_identifier = str(other_first.get("text", "")).casefold()
            if (
                other_identifier != identifier
                and abs(float(other_first["x0"]) - first_x) <= max(8.0, page_width * 0.015)
                and _is_item_identifier(str(other_first.get("text", "")))
                and has_right_value(other_runs)
            ):
                return True
        return False

    def _compact_identifier_lane_profile(table: dict[str, Any]) -> tuple[float, int]:
        """Score repeated compact identifiers in the first source data column.

        The score is based on the extracted row shape, not on a document-specific
        identifier vocabulary. It helps distinguish genuine repeated item rows from
        geometry candidates that merge parent context and several child IDs.
        """
        rows = [row for row in (table.get("rows") or []) if isinstance(row, (list, tuple)) and row]
        identifiers = [
            _clean_cell(row[0]).strip()
            for row in rows
            if _clean_cell(row[0]).strip()
        ]
        if not identifiers:
            return 0.0, 0
        compact = [value for value in identifiers if _is_item_identifier(value)]
        unique = {value.casefold() for value in compact}
        return len(compact) / len(identifiers), len(unique)

    def _table_row_median_height(table: dict[str, Any]) -> float | None:
        """Return median physical row height when source row boxes are available."""
        heights: list[float] = []
        for bbox in table.get("row_source_bboxes") or []:
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            try:
                height = float(bbox[3]) - float(bbox[1])
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(height) and height > 0:
                heights.append(height)
        return float(median(heights)) if heights else None

    def _repeated_identifier_table_is_structurally_better(
        existing: dict[str, Any],
        recovered: dict[str, Any],
    ) -> bool:
        """Prefer repeated-row recovery when it restores clean, source-aligned IDs.

        A geometry table can have the same row/column counts while combining a tall
        parent-description block with multiple child rows. Compact unique IDs and
        physical row heights provide independent evidence that the repeated-row
        reconstruction is the more faithful representation.
        """
        existing_rows = int(existing.get("row_count") or len(existing.get("rows") or []))
        recovered_rows = int(recovered.get("row_count") or len(recovered.get("rows") or []))
        # A geometry candidate may count a tall parent-description block as one
        # extra data row. In that case the repeated-ID reconstruction can contain
        # one fewer row while still being structurally more faithful: the parent
        # block is attached separately by _attach_parent_item_context().
        minimum_recovered_rows = max(2, existing_rows - 1)
        if recovered_rows < minimum_recovered_rows:
            return False

        existing_ratio, existing_unique = _compact_identifier_lane_profile(existing)
        recovered_ratio, recovered_unique = _compact_identifier_lane_profile(recovered)
        identifiers_are_stronger = (
            recovered_ratio >= 0.80
            and recovered_unique >= 2
            and recovered_ratio >= existing_ratio + 0.25
        )
        if identifiers_are_stronger and recovered_rows >= existing_rows:
            return True

        existing_height = _table_row_median_height(existing)
        recovered_height = _table_row_median_height(recovered)
        if (
            identifiers_are_stronger
            and existing_height is not None
            and recovered_height is not None
            and existing_height >= recovered_height * 1.7
        ):
            return True
        return False

    def _estimate_ocr_column_x_slope(
        lines: list[dict[str, Any]],
        page_width: float,
    ) -> float:
        """Estimate horizontal drift of a scanned table from repeated row IDs."""
        anchors = []
        for line in lines:
            if _is_repeated_identifier_data_line(line, lines, page_width):
                runs = sorted(line.get("runs", []), key=lambda run: float(run.get("x0", 0)))
                anchors.append((float(line["y"]), float(runs[0]["x0"])))
        if len(anchors) < 4:
            return 0.0

        slopes = []
        for index, (y0, x0) in enumerate(anchors):
            for y1, x1 in anchors[index + 1:]:
                dy = y1 - y0
                if dy < 30.0:
                    continue
                slope = (x1 - x0) / dy
                if abs(slope) <= 0.20:
                    slopes.append(slope)
        if not slopes:
            return 0.0
        slope = float(median(slopes))
        return slope if abs(slope) >= 0.008 else 0.0

    def _shift_line_x(line: dict[str, Any], shift: float) -> dict[str, Any]:
        """Return a shallow line copy shifted into the header's horizontal frame."""
        if abs(shift) < 0.01:
            return line
        shifted = dict(line)
        shifted_runs = []
        for run in line.get("runs", []):
            shifted_run = dict(run)
            shifted_run["x0"] = float(run["x0"]) - shift
            shifted_run["x1"] = float(run["x1"]) - shift
            shifted_run["words"] = []
            for word in run.get("words", []):
                shifted_word = dict(word)
                shifted_word["x0"] = float(word["x0"]) - shift
                shifted_word["x1"] = float(word["x1"]) - shift
                shifted_run["words"].append(shifted_word)
            shifted_runs.append(shifted_run)
        shifted["runs"] = shifted_runs
        shifted["words"] = [
            {**word, "x0": float(word["x0"]) - shift, "x1": float(word["x1"]) - shift}
            for word in line.get("words", [])
        ]
        shifted["x0"] = float(line["x0"]) - shift
        shifted["x1"] = float(line["x1"]) - shift
        return shifted

    def _is_identifier_led_data_line(line: dict[str, Any]) -> bool:
        """Reject compact-ID-led baselines that contain data values, not labels.

        A row such as ``57K4022 | SOCKET ... | 2 PC`` can satisfy a naive
        header-label heuristic because both the code and description contain
        letters. A true header normally starts with a field label (e.g. Item No.,
        NO., L.no) rather than a populated compact identifier.
        """
        runs = sorted(line.get("runs", []), key=lambda run: float(run.get("x0", 0.0)))
        if len(runs) < 2:
            return False
        first = _clean_cell(runs[0].get("text", "")).strip()
        if not _is_item_identifier(first) or not any(character.isdigit() for character in first):
            return False
        remainder = " ".join(_clean_cell(run.get("text", "")) for run in runs[1:])
        has_value_evidence = bool(
            re.search(r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?![A-Za-z])", remainder)
            or _MONEY_TOKEN_RE.search(remainder)
        )
        has_description = any(
            len(_clean_cell(run.get("text", "")).split()) >= 2
            and re.search(r"[A-Za-zÀ-ž]", _clean_cell(run.get("text", "")))
            for run in runs[1:]
        )
        return has_value_evidence and has_description

    def _candidate_header_records(
        lines: list[dict[str, Any]],
        page_width: float,
        *,
        ocr_page: bool = False,
    ) -> list[dict[str, Any]]:
        """Find plausible, distributed header lines from positioned text runs."""
        candidates: list[dict[str, Any]] = []
        for line in lines:
            # A repeated compact identifier followed by aligned values is a data
            # row even when the source is a digital PDF. Treating it as a header
            # creates a second geometry table and can truncate the real item table.
            if (
                _is_repeated_identifier_data_line(line, lines, page_width)
                or _is_identifier_led_data_line(line)
            ):
                continue
            runs = [
                run for run in line["runs"]
                if _is_header_like_run(run, ocr_page=ocr_page)
            ]
            if not 2 <= len(runs) <= 12:
                continue
            # v2.24: a column whose label is only a unit symbol ("%" under a
            # stacked "Discount") is still a column. Keep such a run when it
            # stands apart from the labels beside it and a caption is stacked
            # right on top of (or under) it; otherwise its values would be
            # merged into the neighbouring column ("10 1080,00").
            symbol_runs = [
                run for run in line["runs"]
                if run not in runs and _is_stacked_unit_column_label(run, line, lines)
            ]
            if symbol_runs:
                runs = sorted(runs + symbol_runs, key=lambda run: float(run["x0"]))
                if len(runs) > 12:
                    continue
            # v2.37: a grouped header ("Quantity" spanning "Order | Deliv.")
            # puts the sub-labels on the line under the other labels, where
            # no column label sits above them. Those sub-labels are columns
            # of their own; a group label right above names them both.
            sub_runs = _grouped_sub_label_runs(line, runs, lines, ocr_page=ocr_page)
            if sub_runs:
                runs = sorted(runs + sub_runs, key=lambda run: float(run["x0"]))
                if len(runs) > 12:
                    continue
            x0 = min(float(run["x0"]) for run in runs)
            x1 = max(float(run["x1"]) for run in runs)
            coverage = (x1 - x0) / max(1.0, page_width)
            # Do not require the visible header text to fill a large share of the
            # page width. Compact tables often have a wide empty final cell, so
            # their labels may occupy only a narrow band. Actual row-anchor evidence
            # below is responsible for distinguishing these from ordinary metadata.
            if coverage < 0.18:
                continue
            # A header is a distributed band of labels, not a sentence fragmented
            # into many parts. Several independent short runs plus broad coverage
            # give useful evidence without depending on particular header words.
            chars = sum(len(_clean_cell(run["text"])) for run in runs)
            if chars > 150:
                continue
            centers = [(float(run["x0"]) + float(run["x1"])) / 2 for run in runs]
            if any(centers[index + 1] - centers[index] < 8 for index in range(len(centers) - 1)):
                continue
            # v2.24: column labels do not carry phone, account or registration
            # numbers. A band like "Company AS | Tel. +00 55 01 23 45 | Bank
            # ASA" (a letterhead footer) is page furniture, not a table header.
            digit_counts = [
                sum(character.isdigit() for character in str(run.get("text", "")))
                for run in runs
            ]
            if (
                any(count >= 6 for count in digit_counts)
                and sum(count == 0 for count in digit_counts) < 3
            ):
                continue
            candidates.append({
                "y": float(line["y"]),
                "runs": sorted(runs, key=lambda run: float(run["x0"])),
                "x0": x0,
                "x1": x1,
                "coverage": coverage,
            })
        return candidates

    def _grouped_sub_label_runs(
        line: dict[str, Any], runs: list[dict[str, Any]], lines: list[dict[str, Any]],
        *, ocr_page: bool = False,
    ) -> list[dict[str, Any]]:
        """Sub-labels printed one line under a header, in a gap between its labels.

        Returns header runs for them, prefixed with a group label printed one
        line above when that label spans two or more of them ("Quantity
        Order", "Quantity Deliv."). Each sub-label must stand clear of every
        label on the header line, the sub-label line must hold only labels,
        and nothing is returned for a single loose word.
        """
        line_y = float(line.get("y", 0.0))
        def clear_of_labels(run: dict[str, Any]) -> bool:
            r0, r1 = float(run.get("x0", 0.0)), float(run.get("x1", 0.0))
            return all(r1 + 4.0 <= float(o["x0"]) or float(o["x1"]) + 4.0 <= r0 for o in runs)
        def label_text(run: dict[str, Any]) -> str:
            return _clean_cell(run.get("text", "")).strip()
        below = [other for other in lines if 3.0 <= float(other.get("y", 0.0)) - line_y <= 15.0]
        above = [other for other in lines if 3.0 <= line_y - float(other.get("y", 0.0)) <= 15.0]
        for sub_line in below:
            sub_runs = [run for run in sub_line.get("runs", []) if isinstance(run, dict)]
            if not 2 <= len(sub_runs) <= 6:
                continue
            if not all(
                _is_header_like_run(run, ocr_page=ocr_page)
                and len(label_text(run)) <= 24
                and not _is_numeric_token(label_text(run))
                and clear_of_labels(run)
                for run in sub_runs
            ):
                continue
            # The sub-labels sit in one block between two header labels.
            left = min(float(run["x0"]) for run in sub_runs)
            right = max(float(run["x1"]) for run in sub_runs)
            if any(float(o["x0"]) < right and float(o["x1"]) > left for o in runs):
                continue
            group = ""
            for group_line in above:
                spanning = [
                    run for run in group_line.get("runs", [])
                    if isinstance(run, dict) and _is_header_like_run(run, ocr_page=ocr_page)
                    and float(run["x0"]) >= left - 30.0 and float(run["x1"]) <= right + 30.0
                    and sum(
                        float(run["x0"]) < float(sub["x1"]) + 12.0 and float(run["x1"]) > float(sub["x0"]) - 12.0
                        for sub in sub_runs
                    ) >= 2
                ]
                if len(spanning) == 1:
                    group = label_text(spanning[0])
                    break
            output = []
            for run in sub_runs:
                text = f"{group} {label_text(run)}".strip()
                output.append({
                    **run,
                    "text": text,
                    "words": [{"text": text, "x0": run["x0"], "x1": run["x1"],
                               "y0": run.get("y0"), "y1": run.get("y1")}],
                    "grouped_sub_label": True,
                })
            return output
        return []

    _UNIT_SYMBOL_LABEL = re.compile(r"\(?\s*[%‰°#№]\s*\)?")

    def _is_stacked_unit_column_label(
        run: dict[str, Any], line: dict[str, Any], lines: list[dict[str, Any]],
    ) -> bool:
        """True for a unit-symbol label ("%", "(%)") that heads its own column.

        It must stand clearly apart from the labels beside it on the header
        line (more than a word gap) and carry a short alphabetic caption
        stacked directly above or below it ("Discount" over "%"). A symbol
        glued to its label ("VAT %") is one run and never reaches here.
        """
        text = _clean_cell(run.get("text", "")).strip()
        if not _UNIT_SYMBOL_LABEL.fullmatch(text):
            return False
        x0, y0, x1, y1 = (float(run.get(key, 0.0)) for key in ("x0", "y0", "x1", "y1"))
        height = max(1.0, y1 - y0)
        others = sorted(
            (other for other in line.get("runs", []) if other is not run),
            key=lambda other: float(other.get("x0", 0.0)),
        )
        left = [other for other in others if float(other.get("x1", 0.0)) <= x0]
        right = [other for other in others if float(other.get("x0", 0.0)) >= x1]
        if not left and not right:
            return False
        # More than a word space on both sides. v2.37: 0.6 of the box height
        # (it was a full height, which rejected "#" 11.6 pt from "Item" under
        # an 11.7 pt box). A word space is about a quarter of the height, and
        # the evidence below (a caption, or numbers under the symbol) is still
        # required.
        if left and x0 - float(left[-1].get("x1", 0.0)) < 0.6 * height:
            return False
        if right and float(right[0].get("x0", 0.0)) - x1 < 0.6 * height:
            return False
        line_y = float(line.get("y", 0.0))
        for other_line in lines:
            delta = float(other_line.get("y", 0.0)) - line_y
            if other_line is line or abs(delta) < 2.5 or not -14.0 <= delta <= 15.0:
                continue
            for caption in other_line.get("runs", []):
                caption_text = _clean_cell(caption.get("text", "")).strip(" _-:")
                if (
                    not caption_text
                    or len(caption_text) > 24
                    or len(caption_text.split()) > 3
                    or not re.search(r"[A-Za-zÀ-ž]{3,}", caption_text)
                    or _is_numeric_token(caption_text)
                ):
                    continue
                c0, c1 = float(caption.get("x0", 0.0)), float(caption.get("x1", 0.0))
                overlap = min(x1, c1) - max(x0, c0)
                if overlap >= 0.6 * max(1.0, x1 - x0) and c1 - c0 <= 12.0 * height:
                    return True
        # v2.25: without a caption, the column's own numbers decide. Rows of
        # figures must keep a separate short number right under the symbol,
        # apart from the numbers under the labels beside it.
        left_edge = float(left[-1].get("x1", 0.0)) if left else x0 - 40.0
        right_edge = float(right[0].get("x0", 0.0)) if right else x1 + 40.0
        data_lines = under_symbol = 0
        for other_line in lines:
            delta = float(other_line.get("y", 0.0)) - line_y
            if not 4.0 < delta <= 350.0:
                continue
            numbers = [
                run for run in other_line.get("runs", [])
                if _is_numeric_token(_clean_cell(run.get("text", "")).strip())
            ]
            # v2.37: a row number can be grouped with the text beside it
            # ("1 Shackle ..."); its own word box still sits under the symbol.
            leading_numbers = [
                word for run in other_line.get("runs", [])
                for word in (run.get("words") or [])[:1]
                if isinstance(word, dict) and word.get("x0") is not None and word.get("x1") is not None
                and re.fullmatch(r"\d{1,4}[.)]?", _clean_cell(word.get("text", "")).strip())
                and not _is_numeric_token(_clean_cell(run.get("text", "")).strip())
            ]
            if len(numbers) < 3:
                continue
            data_lines += 1
            for run in numbers + leading_numbers:
                r0, r1 = float(run.get("x0", 0.0)), float(run.get("x1", 0.0))
                inside_gap = r0 > left_edge and r1 < right_edge
                overlap = min(x1, r1) - max(x0, r0)
                if inside_gap and overlap >= 0.5 * min(x1 - x0, r1 - r0) and r1 - r0 <= 8.0 * height:
                    under_symbol += 1
                    break
        return under_symbol >= 3 and under_symbol >= 0.4 * data_lines

    def _split_stacked_header_run_by_columns(
        run: dict[str, Any], column_starts: list[float],
    ) -> list[dict[str, Any]]:
        """Split an OCR stacked-header run when its words align to adjacent columns."""
        words = sorted(
            (word for word in run.get("words", []) if str(word.get("text", "")).strip()),
            key=lambda word: float(word.get("x0", 0.0)),
        )
        if len(words) < 2 or len(column_starts) < 2:
            return [run]
        if any(len(str(word.get("text", ""))) > 24 for word in words):
            return [run]

        assignments = [_assign_run_to_column(word, column_starts) for word in words]
        mapped = sorted(set(assignments))
        if len(mapped) < 2 or any(right - left > 1 for left, right in zip(mapped, mapped[1:])):
            return [run]

        groups: list[list[dict[str, Any]]] = []
        group_columns: list[int] = []
        for word, column in zip(words, assignments):
            if not groups or column != group_columns[-1]:
                groups.append([])
                group_columns.append(column)
            groups[-1].append(word)
        # Words at normal word spacing belong to one printed label even when
        # the label is right-aligned near the next column's start ("total kg."
        # under "Gross Weight"). Only a gap wider than word spacing separates
        # labels of two columns.
        merged_groups: list[list[dict[str, Any]]] = []
        for group in groups:
            if merged_groups:
                previous_word = merged_groups[-1][-1]
                gap = float(group[0].get("x0", 0.0)) - float(previous_word.get("x1", 0.0))
                height = max(
                    1.0,
                    float(previous_word.get("y1", 0.0)) - float(previous_word.get("y0", 0.0)),
                )
                if gap < max(4.0, height * 0.35):
                    merged_groups[-1].extend(group)
                    continue
            merged_groups.append(list(group))
        groups = merged_groups
        if len(groups) < 2:
            return [run]
        return [_positioned_word_group(group) for group in groups]

    _ROW_NUMBER_TEXT = re.compile(r"\(?(\d{1,4})[.)]?")

    def _reads_as_data_row(line: dict[str, Any], lines: list[dict[str, Any]] | None = None) -> bool:
        """A line with two or more number values (or a decimal amount) is a row.

        v2.37: so is a line that starts with a row number when the next line
        below starts with the next number at the same place ("1. Tali
        tambang | 10 Rol" then "2. Kawat las"). A second header line never
        counts on like that.
        """
        try:
            texts = [_clean_cell(run.get("text", "")).strip() for run in line.get("runs", [])]
            numbers = sum(1 for text in texts if text and _is_numeric_token(text))
            decimals = sum(1 for text in texts if re.search(r"\d[.,]\d", text))
            if numbers >= 2 or decimals >= 1:
                return True
            runs = sorted(line.get("runs", []), key=lambda run: float(run.get("x0", 0.0)))
            if not lines or len(runs) < 2:
                return False
            first = _ROW_NUMBER_TEXT.fullmatch(_clean_cell(runs[0].get("text", "")).strip())
            if not first:
                return False
            x0 = float(runs[0].get("x0", 0.0)); y = float(line.get("y", 0.0))
            for other in lines:
                delta = float(other.get("y", 0.0)) - y
                if not 4.0 < delta <= 60.0:
                    continue
                other_runs = sorted(other.get("runs", []), key=lambda run: float(run.get("x0", 0.0)))
                if not other_runs or abs(float(other_runs[0].get("x0", 0.0)) - x0) > 6.0:
                    continue
                following = _ROW_NUMBER_TEXT.fullmatch(_clean_cell(other_runs[0].get("text", "")).strip())
                if following:
                    return int(following.group(1)) == int(first.group(1)) + 1
            return False
        except Exception:
            return False

    def _is_text_under_label(line: dict[str, Any], labels: list[dict[str, Any]]) -> bool:
        """A single phrase below the labels that is table text, not a sub-label.

        v2.42: a table without rules can open with the rest of a description
        from the previous page. "(USD)" or "Price" stands centred under its
        label or shares one of its edges; a text line starts where the text of
        its column starts, or runs well past the label.
        """
        own = [run for run in line.get("runs") or [] if str(run.get("text", "")).strip()]
        if len(own) != 1:
            return False
        x0, x1 = float(own[0]["x0"]), float(own[0]["x1"])

        def offset(label: dict[str, Any]) -> float:
            left, right = float(label["x0"]), float(label["x1"])
            return min(abs(x0 - left), abs(x1 - right), abs((x0 + x1) - (left + right)) / 2.0)

        label = min(labels, key=offset)
        width = max(1.0, float(label["x1"]) - float(label["x0"]))
        text = str(own[0]["text"]).strip()
        long_text = len(text.split()) >= 3 and x1 - x0 > 1.4 * width and not text.startswith("(")
        return offset(label) > 8.0 or long_text

    def _merge_stacked_header_labels(
        header: dict[str, Any],
        lines: list[dict[str, Any]],
        *,
        page_width: float,
        ocr_page: bool = False,
        ruled_off: Callable[[dict[str, Any]], bool] | None = None,
    ) -> tuple[list[str], list[float], list[float]]:
        """Attach nearby second-line header fragments using observed x positions.

        ``ruled_off`` tells whether a printed rule separates a line from the
        header above it.
        """
        runs = header["runs"]
        centers = [(float(run["x0"]) + float(run["x1"])) / 2 for run in runs]
        starts = [float(run["x0"]) for run in runs]
        headers = [_clean_cell(run["text"]).strip(" _-:") for run in runs]
        stacked_header_bboxes: list[list[float]] = []
        # Both top-stacked labels (e.g. Order / quantity) and bottom-stacked units
        # (e.g. Unit Price / (YEN)) are supported. Nearby prose is excluded by the
        # narrow vertical band and short-fragment checks. Baselines are y-sorted,
        # so inspect only the 29-point band around this header instead of the whole
        # page for every candidate header.
        header_y = float(header["y"])
        nearby_start = bisect_left(
            lines, header_y - 14.0, key=lambda item: float(item.get("y", 0))
        )
        nearby_end = bisect_right(
            lines, header_y + 15.0, key=lambda item: float(item.get("y", 0))
        )
        for line in lines[nearby_start:nearby_end]:
            if _is_repeated_identifier_data_line(line, lines, page_width):
                continue
            delta = float(line["y"]) - header_y
            if delta == 0 or delta < -14.0 or delta > 15.0 or abs(delta) < 2.5:
                continue
            if delta > 0 and _reads_as_data_row(line, lines):
                # v2.31: the first item row printed close under the labels
                # ("70.00 1441745 ... 12.00 CAN TUNA") is data, not a second
                # header line; "Delivered (12.00 CAN)" was the result.
                continue
            if (
                delta > 0 and ruled_off is not None and len(runs) >= 3
                and len(line.get("runs") or []) == 1 and ruled_off(line)
            ):
                # v2.42: one short text below the rule that closes the header
                # is the table's first line: the rest of a description from
                # the previous page or a section heading.
                continue
            if delta > 0 and len(runs) >= 3 and _is_text_under_label(line, runs):
                continue
            if delta < 0 and any(":" in str(run.get("text", "")) for run in line.get("runs") or []):
                # v2.42: "DEPARTMENT :  (24) DECK STORES" right above the
                # table is a label with its value; no part of it names a column.
                continue
            for source_run in line["runs"]:
                stacked_runs = (
                    _split_stacked_header_run_by_columns(source_run, starts)
                    if ocr_page else [source_run]
                )
                for run in stacked_runs:
                    raw_text = _clean_cell(run["text"])
                    # Key/value metadata such as "Dock:" or "ETA:" above a quotation
                    # table is not a stacked column header.
                    if delta < 0 and raw_text.rstrip().endswith(":"):
                        continue
                    text = raw_text.strip(" _-:")
                    if not text or len(text) > 24 or not (
                        re.search(r"[A-Za-zÀ-ž]", text)
                        # A unit/currency sub-label such as "(%)" or "°C" names
                        # the column's unit even without letters.
                        or re.fullmatch(r"\(?\s*[%‰°$€£¥#№]+\s*\)?", text)
                    ):
                        continue
                    if _is_numeric_token(text):
                        continue
                    # Decorative rules/underscores have no alphabetic content after
                    # normalization and were filtered above.
                    column = _assign_run_to_column(run, starts)
                    # A short, numbered label immediately below a first-column header
                    # is often a section/category label rather than a second header
                    # row. Its position and token shape distinguish it without a
                    # document-specific vocabulary.
                    if (
                        not ocr_page
                        and delta > 0
                        and column == 0
                        and len(line.get("runs", [])) == 1
                        and re.match(r"^\d+(?:[.)])?\s+[A-Za-zÀ-ž]", text)
                        and float(run["x0"]) <= starts[0] + 8.0
                    ):
                        continue
                    # v2.24: a table caption printed on its own line just
                    # above the first label ("VAT Amount Specification" over
                    # "VAT Identifier") is the table's title, not the top half
                    # of that label. A stacked label is a word or two; a
                    # caption is a longer phrase that runs well past the label.
                    if (
                        delta < 0
                        and column == 0
                        and len(runs) >= 3
                        and len(line.get("runs", [])) == 1
                        and len(text.split()) >= 3
                        and float(run["x1"]) - float(run["x0"])
                        > 1.4 * max(1.0, float(runs[0]["x1"]) - float(runs[0]["x0"]))
                        and float(run["x1"]) > float(runs[0]["x1"]) + 8.0
                    ):
                        continue
                    center = (float(run["x0"]) + float(run["x1"])) / 2
                    # Require spatial alignment with the actual header start/center.
                    if abs(float(run["x0"]) - starts[column]) > 28.0 and abs(center - centers[column]) > 32.0:
                        continue
                    normalized = text.strip("() ")
                    if not normalized or normalized.casefold() in headers[column].casefold():
                        continue
                    if delta < 0:
                        headers[column] = f"{normalized} {headers[column]}".strip()
                    else:
                        headers[column] = f"{headers[column]} ({normalized})".strip()
                    # Save the exact position of each attached sub-header. Metadata
                    # exclusion uses these component boxes instead of expanding one big
                    # header rectangle into nearby but unrelated fields.
                    stacked_header_bboxes.append([
                        round(float(run["x0"]), 2),
                        round(float(run["y0"]), 2),
                        round(float(run["x1"]), 2),
                        round(float(run["y1"]), 2),
                    ])
        header["stacked_header_bboxes"] = stacked_header_bboxes
        return headers, centers, starts

    def _line_column_cells(
        line: dict[str, Any], column_starts: list[float], column_count: int,
        column_boundaries: list[float] | None = None,
    ) -> list[list[dict[str, Any]]]:
        cells: list[list[dict[str, Any]]] = [[] for _ in range(column_count)]
        for run in line["runs"]:
            pieces = _split_run_at_column_boundaries(run, column_boundaries or [])
            for piece, column in pieces:
                if column is None:
                    column = _assign_run_to_geometry_column(
                        piece, column_starts, column_boundaries or []
                    )
                if column < column_count:
                    cells[column].append(piece)
        return cells

    def _split_run_at_column_boundaries(
        run: dict[str, Any], boundaries: list[float],
        *, collapse_overlapping_duplicates: bool = False,
        split_crossing_boxes: bool = False,
        split_crossing_runs_by_word_start: bool = False,
        column_starts: list[float] | None = None,
    ) -> list[tuple[dict[str, Any], int | None]]:
        """Split a grouped run only where complete word boxes occupy distinct lanes."""
        words = sorted(
            (word for word in run.get("words", []) if str(word.get("text", "")).strip()),
            key=lambda word: float(word.get("x0", 0.0)),
        )
        duplicate_removed = False
        if collapse_overlapping_duplicates and len(words) > 1:
            remove_indices: set[int] = set()
            for small_index, small in enumerate(words):
                small_text = re.sub(r"[^a-z0-9]", "", _clean_cell(small.get("text", "")).casefold())
                if not small_text:
                    continue
                small_box = tuple(float(small[key]) for key in ("x0", "y0", "x1", "y1"))
                small_area = max(0.0, small_box[2] - small_box[0]) * max(0.0, small_box[3] - small_box[1])
                if small_area <= 0:
                    continue
                for large_index, large in enumerate(words):
                    if small_index == large_index or large_index in remove_indices:
                        continue
                    large_text = re.sub(r"[^a-z0-9]", "", _clean_cell(large.get("text", "")).casefold())
                    if not large_text or small_text == large_text:
                        if small_index >= large_index:
                            continue
                    elif len(small_text) > max(1, len(large_text) // 2) or small_text not in large_text:
                        continue
                    large_box = tuple(float(large[key]) for key in ("x0", "y0", "x1", "y1"))
                    intersection = (
                        max(0.0, min(small_box[2], large_box[2]) - max(small_box[0], large_box[0]))
                        * max(0.0, min(small_box[3], large_box[3]) - max(small_box[1], large_box[1]))
                    )
                    if intersection / small_area >= 0.70:
                        remove_indices.add(small_index)
                        duplicate_removed = True
                        break
            if remove_indices:
                words = [word for index, word in enumerate(words) if index not in remove_indices]

        def unchanged_run() -> dict[str, Any]:
            if not duplicate_removed:
                return run
            cleaned = _positioned_word_group(words)
            cleaned["overlapping_duplicate_words_removed"] = True
            return cleaned

        if len(words) < 2 or not boundaries:
            return [(unchanged_run(), None)]

        assignments: list[int] = []
        crossing_word_ids: set[int] = set()
        supported_boundary_indexes: set[int] = set()
        if split_crossing_runs_by_word_start and column_starts:
            for index, boundary in enumerate(boundaries):
                has_crossing_word = any(
                    float(word["x0"]) < boundary < float(word["x1"])
                    for word in words
                )
                has_word_at_next_lane = (
                    index + 1 < len(column_starts)
                    and any(
                    float(candidate["x0"]) >= boundary
                    and abs(float(candidate["x0"]) - float(column_starts[index + 1])) <= 22.0
                    for candidate in words
                )
                )
                if has_crossing_word and has_word_at_next_lane:
                    supported_boundary_indexes.add(index)
        if supported_boundary_indexes and not split_crossing_boxes:
            # Honor only separators for which the run contains a word starting at
            # the next header lane. Long descriptions can cross geometric midpoints
            # without entering the adjacent value column; those unsupported
            # midpoints must not split the description.
            current_column = bisect_right(boundaries, float(words[0]["x0"]))
            for word in words:
                x0 = float(word["x0"])
                for index in sorted(supported_boundary_indexes):
                    if x0 >= boundaries[index]:
                        current_column = max(current_column, index + 1)
                assignments.append(current_column)
        else:
            for word in words:
                x0, x1 = float(word["x0"]), float(word["x1"])
                if any(x0 < boundary < x1 for boundary in boundaries):
                    if not split_crossing_boxes:
                        return [(unchanged_run(), None)]
                    # OCR can return one oversized box crossing several lanes while
                    # other words on that baseline have clear positions. Keep the wide
                    # token in the lane where its text starts and flag that cell; do not
                    # let it collapse the separable neighboring words into one column.
                    assignments.append(bisect_right(boundaries, x0))
                    crossing_word_ids.add(id(word))
                else:
                    assignments.append(bisect_right(boundaries, (x0 + x1) / 2.0))
        if len(set(assignments)) < 2:
            unchanged = dict(unchanged_run())
            if crossing_word_ids:
                unchanged["crossing_column_boundary"] = True
            return [(unchanged, None)]

        pieces: list[tuple[dict[str, Any], int | None]] = []
        group: list[dict[str, Any]] = []
        group_column = assignments[0]

        def append_group(group_words: list[dict[str, Any]], column_index: int) -> None:
            piece = _positioned_word_group(group_words)
            if any(id(word) in crossing_word_ids for word in group_words):
                piece["crossing_column_boundary"] = True
            pieces.append((piece, column_index))

        for word, column in zip(words, assignments):
            if group and column != group_column:
                append_group(group, group_column)
                group = []
            if not group:
                group_column = column
            group.append(word)
        if group:
            append_group(group, group_column)
        if duplicate_removed and pieces:
            pieces[0][0]["overlapping_duplicate_words_removed"] = True
        return pieces

    def _column_boundaries_from_observed_lanes(lanes: list[float]) -> list[float]:
        """Use observed starts to keep long text inside unusually wide columns.

        For a gap that is much wider than the other lane gaps, the right lane start
        is a better separator than the midpoint: wrapped text in the wide cell can
        extend almost to that start. The small inset leaves room for OCR box jitter.
        """
        gaps = [right - left for left, right in zip(lanes, lanes[1:])]
        positive_gaps = [gap for gap in gaps if gap > 0]
        if not positive_gaps:
            return []
        typical_gap = float(median(positive_gaps))
        boundaries: list[float] = []
        for left, right in zip(lanes, lanes[1:]):
            gap = right - left
            if gap > typical_gap * 2.5:
                inset = max(2.0, min(6.0, typical_gap * 0.1))
                boundaries.append(right - inset)
            else:
                boundaries.append((left + right) / 2.0)
        return boundaries

    def _is_wide_observed_text_lane(column: int, lanes: list[float]) -> bool:
        """Whether a non-identifier lane has unusually wide source geometry."""
        gaps = [right - left for left, right in zip(lanes, lanes[1:])]
        positive_gaps = [gap for gap in gaps if gap > 0]
        if column <= 0 or column >= len(lanes) - 1 or not positive_gaps:
            return False
        return gaps[column] > float(median(positive_gaps)) * 2.5

    def _infer_ocr_continuation_column(
        runs: list[dict[str, Any]],
        column_starts: list[float],
        column_boundaries: list[float],
        first_lane_boundary: float,
    ) -> tuple[int | None, bool]:
        """Infer a wrapped OCR text line's destination from its source x-position.

        The first substantial alphabetic fragment marks the beginning of the
        continuation cell. Its x-coordinate is mapped through the table's observed
        column boundaries. This avoids assuming that the description is always
        column 1 (or that any particular header name is present).

        The boolean reports whether substantial fragments on the same visual line
        begin in different columns; callers can preserve the text while flagging
        that ambiguous geometry for review.
        """
        column_count = len(column_starts)
        if column_count < 2 or len(column_boundaries) != column_count - 1:
            return None, False

        candidates: list[tuple[float, int]] = []
        for run in runs:
            text = _clean_cell(run.get("text", "")).strip()
            if (
                not text
                or len(text) < 12
                or not re.search(r"[A-Za-zÀ-ž]", text)
            ):
                continue
            try:
                x0 = float(run["x0"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(x0) or x0 < first_lane_boundary:
                continue
            column = bisect_right(column_boundaries, x0)
            if 0 < column < column_count:
                candidates.append((x0, column))

        if not candidates:
            return None, False
        candidates.sort()
        selected_column = candidates[0][1]
        distinct_columns = {column for _x0, column in candidates}
        return selected_column, len(distinct_columns) > 1

    def _positioned_word_group(words: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "text": " ".join(str(word["text"]).strip() for word in words),
            "x0": min(float(word["x0"]) for word in words),
            "y0": min(float(word["y0"]) for word in words),
            "x1": max(float(word["x1"]) for word in words),
            "y1": max(float(word["y1"]) for word in words),
            "words": words,
        }

    def _column_boundaries_from_header(header_runs: list[dict[str, Any]]) -> list[float]:
        boundaries: list[float] = []
        for left, right in zip(header_runs, header_runs[1:]):
            left_edge = float(left["x1"])
            right_edge = float(right["x0"])
            if left_edge <= right_edge:
                boundaries.append((left_edge + right_edge) / 2.0)
            else:
                left_center = (float(left["x0"]) + left_edge) / 2.0
                right_center = (right_edge + float(right["x1"])) / 2.0
                boundaries.append((left_center + right_center) / 2.0)
        return boundaries

    def _assign_run_to_geometry_column(
        run: dict[str, Any], column_starts: list[float], boundaries: list[float],
    ) -> int:
        x0, x1 = float(run["x0"]), float(run["x1"])
        if boundaries and not any(x0 < boundary < x1 for boundary in boundaries):
            return bisect_right(boundaries, (x0 + x1) / 2.0)
        return _assign_run_to_column(run, column_starts)

    def _assign_continuation_column(
        run: dict[str, Any],
        header_runs: list[dict[str, Any]],
        column_starts: list[float],
        previous_column: int | None,
        previous_run: dict[str, Any] | None,
    ) -> int | None:
        """Map a wrapped text fragment to a table column without fixed schemas.

        Continuation fragments may begin slightly left of a wide column's header or
        continue to the right on the same visual line. Use horizontal overlap with
        observed header-label spans first, then close same-line continuation, and
        only then the stricter nearest-start alignment.
        """
        x0, x1 = float(run["x0"]), float(run["x1"])
        overlaps: list[tuple[float, int]] = []
        for index, header_run in enumerate(header_runs[:len(column_starts)]):
            overlap = max(0.0, min(x1, float(header_run["x1"])) - max(x0, float(header_run["x0"])))
            if overlap > 0:
                overlaps.append((overlap, index))
        if overlaps:
            return max(overlaps, key=lambda item: item[0])[1]

        if previous_column is not None and previous_run is not None:
            gap = x0 - float(previous_run["x1"])
            heights = [max(1.0, float(word.get("y1", 0)) - float(word.get("y0", 0)))
                       for word in run.get("words", [])]
            typical_height = float(median(heights)) if heights else 10.0
            if -2.0 <= gap <= max(30.0, typical_height * 3.8):
                return previous_column

        column = _assign_run_to_column(run, column_starts)
        start_distance = abs(x0 - float(column_starts[column]))
        if start_distance <= 12.0:
            return column
        return None

    def _lane_crossed_by_body_text(lane: float, rows: list[list[tuple[float, float]]]) -> bool:
        """True when words in several data rows run through ``lane``.

        A real column's left edge is a gutter: text of the column before it
        ends before it in every row. Two crossing rows (and at least a fifth
        of the rows) mean the position is inside a cell.
        """
        try:
            crossing = sum(
                1 for spans in rows
                if any(x0 < lane - 3.0 and x1 > lane + 3.0 for x0, x1 in spans)
            )
            return crossing >= 2 and crossing >= 0.2 * max(1, len(rows))
        except Exception:  # an unreadable box gives no evidence
            return False

    def _word_spans(line: dict[str, Any]) -> list[tuple[float, float]]:
        spans: list[tuple[float, float]] = []
        for run in line.get("runs", []):
            for word in (run.get("words") or [run]):
                try:
                    if str(word.get("text", "")).strip():
                        spans.append((float(word["x0"]), float(word["x1"])))
                except (KeyError, TypeError, ValueError):
                    continue
        return spans

    def _split_at_widest_gaps(words: list[dict[str, Any]], mapped: set[int], assignments: list[Any]) -> list[Any]:
        """Assign a header run's words to lanes by its clearly widest gaps."""
        try:
            gaps = [
                float(words[index]["x0"]) - float(words[index - 1]["x1"])
                for index in range(1, len(words))
            ]
            cut_count = len(mapped) - 1
            ranked = sorted(range(len(gaps)), key=lambda index: gaps[index], reverse=True)
            cuts = set(ranked[:cut_count])
            if len(cuts) != cut_count:
                return assignments
            next_gap = gaps[ranked[cut_count]] if len(ranked) > cut_count else 0.0
            if min(gaps[index] for index in cuts) < max(4.0, 2.0 * next_gap):
                return assignments
            ordered_lanes = sorted(mapped)
            group = 0
            result = [ordered_lanes[0]]
            for index in range(1, len(words)):
                if index - 1 in cuts:
                    group += 1
                result.append(ordered_lanes[group])
            return result
        except Exception:  # keep the nearest-lane assignment
            return assignments

    def _split_header_runs_by_observed_lanes(
        header: dict[str, Any], lines: list[dict[str, Any]], *, ocr_page: bool = False,
    ) -> dict[str, Any]:
        """Split accidentally merged header words when data proves two columns.

        PDF text extraction can join adjacent header cells when their visual gap is
        small. We split a header run only when its constituent word positions align
        with distinct, repeatedly observed data lanes below the header.
        """
        header_y = float(header["y"])
        header_runs = header["runs"]
        if len(header_runs) < 2:
            return header
        first_x = float(header_runs[0]["x0"])
        first_column_gap = (
            max(0.0, float(header_runs[1]["x0"]) - first_x)
            if len(header_runs) > 1 else 0.0
        )
        # First-column values are frequently indented within the header cell
        # (e.g. item number 1 under "Item No"). Scale the alignment tolerance to
        # the observed first-column width rather than demanding identical x starts.
        first_anchor_tolerance = max(18.0, min(48.0, first_column_gap * 0.55))
        likely_data_starts: list[tuple[float, int]] = []
        # v2.27: right edge of each numeric value recorded as a lane start.
        numeric_right_edges: dict[tuple[float, int], float] = {}
        # v2.37: right edge of every observed start, to know how far a lane's
        # values reach (a label centred over right-aligned numbers starts
        # well left of them).
        start_right_edges: dict[tuple[float, int], float] = {}
        likely_data_row_count = 0
        # v2.31: every word box of each data row, to see whether body text runs
        # through a lane (a description's second word is not a column start).
        data_row_word_spans: list[list[tuple[float, float]]] = []
        observed_page_width = max(
            (float(line.get("x1", 0.0)) for line in lines), default=600.0
        )
        for line in lines:
            y = float(line["y"])
            if y <= header_y + 13.0 or y > header_y + 280.0:
                continue
            if not line["runs"]:
                continue
            first = line["runs"][0]
            if abs(float(first["x0"]) - first_x) > first_anchor_tolerance or not _is_item_identifier(first["text"]):
                continue
            if sum(bool(run.get("text", "").strip()) for run in line["runs"]) < 2:
                continue
            likely_data_row_count += 1
            data_row_word_spans.append(_word_spans(line))
            # Keep the identifier lane as evidence too. When the first OCR header
            # run contains both an identifier label and the adjacent description
            # label, excluding this first data run leaves the identifier word with
            # no observed lane to align to, so the header cannot be split reliably.
            likely_data_starts.append((float(first["x0"]), likely_data_row_count - 1))
            description_start = None
            for run_index, run in enumerate(line["runs"][1:], start=1):
                words = list(run.get("words", []))
                run_x = float(run["x0"])
                if description_start is None:
                    # The first run after an item identifier anchors the prose
                    # lane. Later word runs inside that wide cell (catalog refs,
                    # wrapped phrases, etc.) are content, not extra columns.
                    description_start = run_x
                    likely_data_starts.append((run_x, likely_data_row_count - 1))
                    continue
                # Adjacent data columns can touch visually (e.g. quantity followed
                # by a unit token), and OCR can group code, quantity and unit words
                # into one run when their gaps are small. Recover compact word-level
                # starts from such runs, but only when the words sit underneath a
                # detected header span. This prevents numeric references embedded
                # in a wide description from becoming invented columns.
                compact_words = [
                    word for word in words
                    if str(word.get("text", "")).strip()
                    and len(str(word.get("text", "")).strip()) <= 12
                    and re.fullmatch(
                        r"[A-Za-z0-9./%+_-]+",
                        str(word.get("text", "")).strip(),
                    )
                    and word.get("x0") is not None
                ]
                header_lane_anchors = [
                    float(header_word["x0"])
                    for header_run in header_runs
                    for header_word in header_run.get("words", [])
                    if str(header_word.get("text", "")).strip()
                    and header_word.get("x0") is not None
                    and len(header_run.get("words", [])) >= 2
                ]
                header_lane_anchors.extend(
                    float(header_run.get("x0", 0.0))
                    for header_run in header_runs
                    if len(header_run.get("words", [])) < 2
                )
                # Only a word that starts after a gap wider than ordinary word
                # spacing can begin another column. Prose such as "Hex bolt
                # M12 x 50" keeps normal spacing and is one cell; OCR-grouped
                # cells ("200   PCS") are separated by a column gap.
                ordered_words = sorted(
                    (
                        word for word in words
                        if str(word.get("text", "")).strip()
                        and word.get("x0") is not None and word.get("x1") is not None
                    ),
                    key=lambda word: float(word["x0"]),
                )
                separated_ids: set[int] = set()
                for position, word in enumerate(ordered_words):
                    if position == 0:
                        separated_ids.add(id(word))
                        continue
                    previous_word = ordered_words[position - 1]
                    word_height = max(
                        1.0, float(word.get("y1", 0.0)) - float(word.get("y0", 0.0)),
                    )
                    gap = float(word["x0"]) - float(previous_word["x1"])
                    if gap >= max(3.5, word_height * 0.35):
                        separated_ids.add(id(word))
                word_lane_starts = [
                    float(word["x0"])
                    for word in compact_words
                    if id(word) in separated_ids
                    and any(
                        abs(float(word["x0"]) - header_start) <= 22.0
                        for header_start in header_lane_anchors
                    )
                ]
                if (
                    2 <= len(word_lane_starts) <= 8
                    and run_x - description_start >= observed_page_width * 0.10
                ):
                    likely_data_starts.extend(
                        (word_x, likely_data_row_count - 1)
                        for word_x in word_lane_starts
                    )
                    for word in compact_words:
                        if id(word) in separated_ids and word.get("x1") is not None:
                            start_right_edges[(float(word["x0"]), likely_data_row_count - 1)] = float(word["x1"])
                    continue
                run_text = _clean_cell(run.get("text", "")).strip()
                compact_cell = (
                    len(words) <= 2
                    and len(run_text) <= 10
                    and bool(re.fullmatch(r"[A-Za-z0-9./%+_-]+", run_text))
                )
                numeric_cell = _is_numeric_token(run_text)
                if (
                    (compact_cell or numeric_cell)
                    and run_x - description_start >= observed_page_width * 0.10
                ):
                    likely_data_starts.append((run_x, likely_data_row_count - 1))
                    if run.get("x1") is not None:
                        start_right_edges[(run_x, likely_data_row_count - 1)] = float(run["x1"])
                    if run.get("x1") is not None and (
                        numeric_cell or re.fullmatch(r"[(+-]?\d[\d.,]*\)?", run_text)
                    ):
                        numeric_right_edges[(run_x, likely_data_row_count - 1)] = float(run["x1"])
        # One isolated row can contain a currency marker and amount as separate
        # visual runs inside one wide source cell. It is not enough evidence to
        # infer columns from body positions alone. A merged Qty/Unit header is a
        # narrow exception: its two semantic labels plus the aligned source row
        # provide independent evidence for both observed lanes.
        normalized_header_text = " ".join(
            re.sub(
                r"[^a-z0-9]+", " ",
                re.sub(
                    r"(?<=[a-z])['’](?=[a-z])", "",
                    str(run.get("text", "")).casefold(),
                ),
            ).strip()
            for run in header_runs
        )
        header_tokens = set(normalized_header_text.split())
        has_quantity_unit_header = bool(
            header_tokens.intersection({"qty", "quantity"})
            and header_tokens.intersection({"unit", "uom"})
        )
        if (
            not likely_data_starts
            or likely_data_row_count < 1
            or (likely_data_row_count < 2 and not has_quantity_unit_header)
        ):
            return header

        # Collapse starts repeated across item rows into lanes. The tolerance is
        # geometric (PDF points), not tied to any header or vendor name.
        clusters: list[list[tuple[float, int]]] = []
        for x, row_index in sorted(likely_data_starts):
            if clusters and abs(x - median(item[0] for item in clusters[-1])) <= 8.0:
                clusters[-1].append((x, row_index))
            else:
                clusters.append([(x, row_index)])
        # v2.27: right-aligned numbers of different widths ("1.850.000" and
        # "210.000") start at different x but end together. Two start lanes
        # made only of numbers that end at the same x, never both in one row,
        # are one right-aligned column, not two. Splitting a header such as
        # "Unit Price" over them invented an empty column.
        merged_clusters: list[list[tuple[float, int]]] = []
        for cluster in clusters:
            if merged_clusters:
                previous = merged_clusters[-1]
                previous_edges = [numeric_right_edges.get(item) for item in previous]
                current_edges = [numeric_right_edges.get(item) for item in cluster]
                if (
                    None not in previous_edges and None not in current_edges
                    and abs(float(median(previous_edges)) - float(median(current_edges))) <= 3.0
                    and not ({row for _x, row in previous} & {row for _x, row in cluster})
                ):
                    previous.extend(cluster)
                    continue
            merged_clusters.append(list(cluster))
        clusters = merged_clusters
        minimum_lane_support = (
            1 if likely_data_row_count < 2 and has_quantity_unit_header
            else max(2, math.ceil(likely_data_row_count * 0.25))
        )
        supported_clusters = [
            cluster for cluster in clusters
            if len({row_index for _x, row_index in cluster}) >= minimum_lane_support
        ]
        lanes = [float(median(x for x, _row in cluster)) for cluster in supported_clusters]
        # v2.37: where each compact lane's values sit (start to end), for labels
        # centred over them. Wide prose lanes get no span.
        lane_spans: dict[float, tuple[float, float]] = {}
        for lane_x, cluster in zip(lanes, supported_clusters):
            ends = [start_right_edges[item] for item in cluster if item in start_right_edges]
            if len(ends) >= max(2, len(cluster) // 2):
                span = (min(x for x, _row in cluster), float(median(ends)))
                if span[1] - span[0] <= 60.0:
                    lane_spans[lane_x] = span
        # OCR can repeatedly start words from a long description at a similar x
        # (for example, a catalog reference embedded mid-sentence), making that
        # text position look like an extra column lane. A genuine lane in a compact
        # group of value columns is supported by much smaller neighboring gaps.
        # Remove only an interior lane bracketed by two unusually wide gaps; close
        # neighboring header labels remain available for the split logic below.
        header_words_span_lanes = False
        if lanes:
            for run in header_runs:
                if len(run.get("words", [])) < 2:
                    continue
                word_positions = [
                    float(word["x0"])
                    for word in run.get("words", [])
                    if str(word.get("text", "")).strip() and word.get("x0") is not None
                ]
                if not word_positions:
                    continue
                mapped_header_lanes = {
                    min(range(len(lanes)), key=lambda lane_index: abs(x - lanes[lane_index]))
                    for x in word_positions
                }
                if len(mapped_header_lanes) > 1:
                    header_words_span_lanes = True
                    break
        while (
            len(lanes) > len(header_runs)
            and len(lanes) >= 4
            and not header_words_span_lanes
        ):
            gaps = [right - left for left, right in zip(lanes, lanes[1:])]
            typical_gap = float(median(sorted(gaps)[:max(2, len(gaps) // 2)]))
            wide_gap_threshold = max(24.0, typical_gap * 2.5)
            redundant_indexes = [
                index for index in range(1, len(lanes) - 1)
                if min(gaps[index - 1], gaps[index]) >= wide_gap_threshold
            ]
            if not redundant_indexes:
                break
            drop_index = max(
                redundant_indexes,
                key=lambda index: min(gaps[index - 1], gaps[index]),
            )
            lanes.pop(drop_index)
        if len(lanes) < 2:
            return header
        header = dict(header)
        header["observed_data_lanes"] = lanes

        def lane_nearer_to_neighbour(group: dict[str, Any], neighbour: dict[str, Any]) -> bool:
            lane_x = lanes[group["lane"]]
            left, right = lane_spans.get(lane_x, (lane_x, lane_x))

            def distance(x0: float, x1: float) -> float:
                return max(0.0, left - x1, x0 - right)

            own = distance(float(group["words"][0]["x0"]), max(float(word.get("x1", word["x0"])) for word in group["words"]))
            return distance(float(neighbour.get("x0", 0.0)), float(neighbour.get("x1", 0.0))) < own - 2.0

        rebuilt: list[dict[str, Any]] = []
        changed = False
        for run in header_runs:
            words = list(run.get("words", []))
            if len(words) < 2:
                rebuilt.append(run)
                continue
            assignments: list[int | None] = []
            for word in words:
                x = float(word["x0"])
                lane_index = min(range(len(lanes)), key=lambda index: abs(x - lanes[index]))
                if abs(x - lanes[lane_index]) > 22.0:
                    # v2.37: a label centred over right-aligned numbers
                    # ("Banyaknya" over 10 / 25 / 5) starts far left of them
                    # but covers most of where they sit.
                    w0, w1 = x, float(word.get("x1", x))
                    covering = [
                        index for index, lane_x in enumerate(lanes)
                        if lane_x in lane_spans
                        and min(w1, lane_spans[lane_x][1]) - max(w0, lane_spans[lane_x][0])
                        >= 0.5 * (lane_spans[lane_x][1] - lane_spans[lane_x][0])
                    ]
                    lane_index = covering[0] if len(covering) == 1 else None
                assignments.append(lane_index)
            if ocr_page:
                # OCR sometimes places a second-line header fragment just inside
                # the next data lane. Reattach a compact neighboring token only
                # when its box is nearly touching the preceding word, it sits lower
                # on the page, and it would otherwise cross exactly one lane.
                for word_index in range(1, len(words)):
                    previous_text = re.sub(r"[^A-Za-z]", "", str(words[word_index - 1].get("text", "")))
                    current_raw = str(words[word_index].get("text", "")).strip()
                    current_text = re.sub(r"[^A-Za-z]", "", current_raw)
                    word_gap = float(words[word_index]["x0"]) - float(words[word_index - 1]["x1"])
                    previous_center_y = (
                        float(words[word_index - 1]["y0"]) + float(words[word_index - 1]["y1"])
                    ) / 2.0
                    current_center_y = (
                        float(words[word_index]["y0"]) + float(words[word_index]["y1"])
                    ) / 2.0
                    previous_height = max(
                        1.0, float(words[word_index - 1]["y1"]) - float(words[word_index - 1]["y0"])
                    )
                    current_height = max(
                        1.0, float(words[word_index]["y1"]) - float(words[word_index]["y0"])
                    )
                    lower_neighbor_is_wrapped = (
                        len(previous_text) <= 8
                        and 1 <= len(current_text) <= 8
                        and current_center_y - previous_center_y >= max(2.0, min(previous_height, current_height) * 0.30)
                    )
                    opening_mark_starts_wrapped_label = (
                        current_raw.startswith("(")
                        and current_center_y - previous_center_y >= max(2.0, min(previous_height, current_height) * 0.30)
                    )
                    compact_abbreviation_crosses_lane = (
                        len(previous_text) == 1
                        and len(current_text) == 1
                        and current_raw.endswith(".")
                        and abs(current_center_y - previous_center_y) <= max(previous_height, current_height)
                    )
                    if (
                        assignments[word_index] is not None
                        and assignments[word_index - 1] is not None
                        and abs(assignments[word_index] - assignments[word_index - 1]) == 1
                        and (
                            (-8.0 <= word_gap <= 10.0
                             and (lower_neighbor_is_wrapped or opening_mark_starts_wrapped_label))
                            or (-2.0 <= word_gap <= 9.0 and compact_abbreviation_crosses_lane)
                        )
                    ):
                        assignments[word_index] = assignments[word_index - 1]
                    elif (
                        str(words[word_index - 1].get("text", "")).strip().startswith("(")
                        and 1 <= len(current_text) <= 4
                        and assignments[word_index] is not None
                        and assignments[word_index - 1] is not None
                        and abs(assignments[word_index] - assignments[word_index - 1]) == 1
                        and -4.0 <= word_gap <= 10.0
                        and abs(current_center_y - previous_center_y) <= max(previous_height, current_height)
                    ):
                        assignments[word_index] = assignments[word_index - 1]
            mapped = {value for value in assignments if value is not None}
            if len(mapped) < 2:
                rebuilt.append(run)
                continue
            if ocr_page and len(words) > len(mapped):
                # v2.31: on a slightly rotated scan a short word next to the
                # boundary ("Pkg No | Description") can sit nearer the wrong
                # lane. Labels are separated by the widest gaps between their
                # words; when those gaps stand out clearly, they decide.
                assignments = _split_at_widest_gaps(words, mapped, assignments)
            # Require the split words to map to adjacent data lanes; this avoids
            # splitting normal multi-word labels where inner words merely start
            # farther to the right inside one wide cell.
            mapped_sorted = sorted(mapped)
            if any(b - a > 1 for a, b in zip(mapped_sorted, mapped_sorted[1:])):
                rebuilt.append(run)
                continue
            if ocr_page and any(
                _lane_crossed_by_body_text(lanes[lane_index], data_row_word_spans)
                for lane_index in mapped_sorted[1:]
            ):
                # v2.31: a column starts where no row's text runs across it. On
                # a blurred scan the second words of a description ("Nama
                # Barang" over "Kuas cat 3 inch", "Thinner A 1 liter") can line
                # up loosely; words that run through that position in other
                # rows show it is inside one cell, so the label stays whole.
                rebuilt.append(run)
                continue
            groups: list[dict[str, Any]] = []
            for word, lane_index in zip(words, assignments):
                if lane_index is None:
                    # Attach an ambiguous word to the nearest group by x position.
                    target_lane = min(mapped, key=lambda lane: abs(float(word["x0"]) - lanes[lane]))
                else:
                    target_lane = lane_index
                if not groups or groups[-1]["lane"] != target_lane:
                    groups.append({"lane": target_lane, "words": []})
                groups[-1]["words"].append(word)
            # v2.37: lanes come from where values start; over right-aligned
            # numbers a centred label ("Tax %" over 0 / 11) can straddle two of
            # them. A lone unit symbol a word space from its label stays with
            # it. (Labels may touch: "Invoice Qty" running into "Unit" is still
            # two columns, so word gaps alone decide nothing.)
            joined: list[dict[str, Any]] = []
            for entry in groups:
                if joined:
                    previous_word = joined[-1]["words"][-1]
                    first_word = entry["words"][0]
                    gap = float(first_word["x0"]) - float(previous_word["x1"])
                    word_height = max(1.0, float(first_word.get("y1", 0.0)) - float(first_word.get("y0", 0.0)))
                    symbol_only = all(
                        _UNIT_SYMBOL_LABEL.fullmatch(_clean_cell(word.get("text", "")).strip())
                        for word in entry["words"]
                    )
                    if symbol_only and gap < word_height * 0.6:
                        joined[-1]["words"].extend(entry["words"])
                        continue
                joined.append({"lane": entry["lane"], "words": list(entry["words"])})
            groups = joined
            # v2.42: "N.W. KG" beside "QTY". The quantities end closer to
            # "QTY" than to "N.W.", so their lane is not a second column under
            # this label. The outer words then stay with the rest of it.
            position = next(index for index, item in enumerate(header_runs) if item is run)
            if len(groups) >= 2 and position > 0 and lane_nearer_to_neighbour(groups[0], header_runs[position - 1]):
                groups[1]["words"] = groups[0]["words"] + groups[1]["words"]
                groups = groups[1:]
            if len(groups) >= 2 and position + 1 < len(header_runs) and lane_nearer_to_neighbour(groups[-1], header_runs[position + 1]):
                groups[-2]["words"] = groups[-2]["words"] + groups[-1]["words"]
                groups = groups[:-1]
            if len(groups) < 2:
                rebuilt.append(run)
                continue
            changed = True
            for entry in groups:
                group = entry["words"]
                rebuilt_run = _positioned_word_group(group)
                if ocr_page:
                    rebuilt_run["text"] = re.sub(
                        r"\b([A-Za-z])\s+([A-Za-z]\.)",
                        r"\1\2",
                        rebuilt_run["text"],
                    )
                rebuilt.append(rebuilt_run)
        if changed:
            rebuilt.sort(key=lambda run: float(run["x0"]))
            header = dict(header)
            header["runs"] = rebuilt
            header["x0"] = min(float(run["x0"]) for run in rebuilt)
            header["x1"] = max(float(run["x1"]) for run in rebuilt)
        return header

    def _split_run_on_observed_lanes(run: dict[str, Any], lanes: list[float]) -> list[dict[str, Any]]:
        """Split a short PDF run only when its words align with distinct data lanes."""
        words = list(run.get("words", []))
        if len(words) < 2 or not lanes:
            return [run]
        assignments: list[int | None] = []
        for word in words:
            x = float(word["x0"])
            lane_index = min(range(len(lanes)), key=lambda index: abs(x - lanes[index]))
            assignments.append(lane_index if abs(x - lanes[lane_index]) <= 22.0 else None)
        mapped = {value for value in assignments if value is not None}
        if len(mapped) < 2:
            return [run]
        # Do not split regular descriptions into words: only split when every
        # segment is a short token and at least one token is numeric.
        if len(words) > 3 or not any(_is_numeric_token(str(word.get("text", ""))) for word in words):
            return [run]
        groups: list[dict[str, Any]] = []
        for word, lane_index in zip(words, assignments):
            if lane_index is None:
                target_lane = min(mapped, key=lambda lane: abs(float(word["x0"]) - lanes[lane]))
            else:
                target_lane = lane_index
            if not groups or groups[-1]["lane"] != target_lane:
                groups.append({"lane": target_lane, "words": []})
            groups[-1]["words"].append(word)
        if len(groups) < 2:
            return [run]
        output: list[dict[str, Any]] = []
        for entry in groups:
            group = entry["words"]
            piece = {
                "text": " ".join(str(word["text"]) for word in group).strip(),
                "x0": min(float(word["x0"]) for word in group),
                "y0": min(float(word["y0"]) for word in group),
                "x1": max(float(word["x1"]) for word in group),
                "y1": max(float(word["y1"]) for word in group),
                "words": group,
            }
            output.append(piece)
        return output

    return {
        '_assign_run_to_column': _assign_run_to_column,
        '_is_repeated_identifier_data_line': _is_repeated_identifier_data_line,
        '_compact_identifier_lane_profile': _compact_identifier_lane_profile,
        '_table_row_median_height': _table_row_median_height,
        '_repeated_identifier_table_is_structurally_better': _repeated_identifier_table_is_structurally_better,
        '_estimate_ocr_column_x_slope': _estimate_ocr_column_x_slope,
        '_shift_line_x': _shift_line_x,
        '_is_identifier_led_data_line': _is_identifier_led_data_line,
        '_candidate_header_records': _candidate_header_records,
        '_split_stacked_header_run_by_columns': _split_stacked_header_run_by_columns,
        '_merge_stacked_header_labels': _merge_stacked_header_labels,
        '_line_column_cells': _line_column_cells,
        '_split_run_at_column_boundaries': _split_run_at_column_boundaries,
        '_column_boundaries_from_observed_lanes': _column_boundaries_from_observed_lanes,
        '_is_wide_observed_text_lane': _is_wide_observed_text_lane,
        '_infer_ocr_continuation_column': _infer_ocr_continuation_column,
        '_positioned_word_group': _positioned_word_group,
        '_column_boundaries_from_header': _column_boundaries_from_header,
        '_assign_run_to_geometry_column': _assign_run_to_geometry_column,
        '_assign_continuation_column': _assign_continuation_column,
        '_split_header_runs_by_observed_lanes': _split_header_runs_by_observed_lanes,
        '_split_run_on_observed_lanes': _split_run_on_observed_lanes,
    }
