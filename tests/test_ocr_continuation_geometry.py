"""Regression tests for geometry-driven OCR continuation cell placement."""
from types import SimpleNamespace

import backend.engine.table_extractor as table_extractor
from backend.engine.table_extractor import (
    _candidate_header_records,
    _extract_geometry_table,
    _infer_ocr_continuation_column,
    _word_runs_on_visual_baselines,
)
from backend.engine.table_extraction.geometry_extraction import (
    _normalize_section_context_lines,
    _reconcile_observed_data_lanes_to_headers,
)




def test_reconcile_one_extra_observed_lane_only_with_repeated_identifier_description_evidence():
    header_runs = [
        {"text": "NO.", "x0": 42.29, "x1": 56.92},
        {"text": "DESCRIPTION", "x0": 173.0, "x1": 226.63},
        {"text": "Q'TY", "x0": 363.0, "x1": 382.53},
        {"text": "UNIT", "x0": 391.76, "x1": 411.255},
        {"text": "U/PRICE", "x0": 455.475, "x1": 489.6},
        {"text": "AMOUNT", "x0": 532.35, "x1": 561.6},
    ]
    observed = [42.29, 68.25, 377.65, 394.19, 460.35, 470.1, 537.22]
    lines = [
        {"y": 270.0, "runs": [
            {"text": "191", "x0": 42.29, "x1": 56.0},
            {"text": "STEEL FLAT HOT-ROLLED", "x0": 68.25, "x1": 220.0},
        ]},
        {"y": 294.0, "runs": [
            {"text": "192", "x0": 42.29, "x1": 56.0},
            {"text": "STEEL FLAT HOT-ROLLED", "x0": 68.25, "x1": 220.0},
        ]},
    ]

    reconciled = _reconcile_observed_data_lanes_to_headers(
        observed, header_runs, lines, header_y=250.0,
    )
    assert reconciled == [42.29, 68.25, 377.65, 394.19, 465.225, 537.22]

    # A single supporting row is not enough to infer a new identifier lane.
    assert _reconcile_observed_data_lanes_to_headers(
        observed, header_runs, lines[:1], header_y=250.0,
    ) == observed


def test_section_context_recovers_fused_field_labels_and_value_lines():
    assert _normalize_section_context_lines([
        "P.04 - TYPE : WHITE 100% COTTON, STERILIZEDNAME :",
        "PART INFORMATIONSERIAL NUMBER : 900907",
    ]) == [
        "P.04 - TYPE : WHITE 100% COTTON, STERILIZED",
        "NAME : PART INFORMATION",
        "SERIAL NUMBER : 900907",
    ]

class _OCRContinuationInNonSecondColumnPage:
    """OCR word boxes where the wide text lane is the third logical column."""

    rect = SimpleNamespace(width=750.0, height=500.0, x0=0.0, y0=0.0, x1=750.0, y1=500.0)
    number = 0
    ocr_word_count = 60
    ocr_elapsed_seconds = 0.01

    def __init__(self, x_slope: float = 0.0) -> None:
        self.words = []
        for text, x0, x1 in [
            ("Item", 50, 82),
            ("Code", 120, 152),
            ("Description", 350, 410),
            ("Qty", 490, 510),
            ("Unit", 550, 578),
            ("Amount", 630, 670),
        ]:
            self._add(text, x0, 100, x1, 112)

        source_rows = [
            ("1", "A-100", "Safety valve assembly", "2", "SET", ""),
            ("2", "B-200", "Replacement control unit", "1", "PCS", "250.00"),
            ("3", "C-300", "Pressure gauge", "4", "PCS", "100.00"),
            ("4", "D-400", "Valve service kit", "1", "KIT", "75.00"),
        ]
        positions = [
            (50, 58), (120, 155), (350, 450),
            (490, 502), (550, 575), (630, 670),
        ]
        for row_index, values in enumerate(source_rows):
            y0 = 140 + row_index * 40
            for text, (x0, x1) in zip(values, positions):
                if text:
                    self._add(text, x0, y0, x1, y0 + 12)
            if row_index == 0:
                # Wrapped description belongs to row 1, not the Code column.
                self._add("including", 350, y0 + 16, 395, y0 + 28)
                self._add("replacement", 400, y0 + 16, 463, y0 + 28)
                self._add("gasket", 468, y0 + 16, 495, y0 + 28)
                # A value in another column on the same baseline must survive.
                self._add("150.00", 630, y0 + 16, 670, y0 + 28)
                # This run sits close to a column boundary, to exercise deskew.
                self._add("Additional quantity detail", 527, y0 + 24, 645, y0 + 36)

        if x_slope:
            self.words = [
                (
                    x0 + x_slope * (y0 - 100.0), y0,
                    x1 + x_slope * (y0 - 100.0), y1,
                    text, block, line, word,
                )
                for x0, y0, x1, y1, text, block, line, word in self.words
            ]

    def _add(self, text, x0, y0, x1, y1) -> None:
        index = len(self.words)
        self.words.append((x0, y0, x1, y1, text, 0, index, index))

    def get_text(self, option="text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "dict":
            return {
                "width": self.rect.width,
                "height": self.rect.height,
                "blocks": [{
                    "type": 0,
                    "bbox": list(word[:4]),
                    "lines": [{"spans": [{"text": word[4], "bbox": list(word[:4])}]}],
                } for word in self.words],
            }
        if option == "text":
            return "\n".join(word[4] for word in self.words)
        return ""

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])


def _extract_from_page(page):
    visual_lines = _word_runs_on_visual_baselines(page)
    header_candidates = _candidate_header_records(
        visual_lines, float(page.rect.width), ocr_page=True,
    )
    assert header_candidates
    table, _bottom = _extract_geometry_table(
        page, visual_lines, header_hint=header_candidates[0],
    )
    return table, visual_lines


def test_ocr_multiline_continuation_uses_source_column_not_fixed_second_column() -> None:
    table, _lines = _extract_from_page(_OCRContinuationInNonSecondColumnPage())

    assert table is not None
    assert table["headers"] == ["Item", "Code", "Description", "Qty", "Unit", "Amount"]
    assert table["rows"][0][1] == "A-100"
    assert table["rows"][0][2] == (
        "Safety valve assembly including replacement gasket"
    )
    assert table["rows"][0][3] == "2 Additional quantity detail"
    assert table["rows"][0][5] == "150.00"
    # Generic wrapped fragments are additive evidence; the legacy field keeps
    # its source-marked-only semantics for compatibility with existing callers.
    assert table["row_continuations"][0] == []
    continuation_segments = table["row_continuation_evidence"][0]
    assert any(
        item["column_index"] == 2
        and item["text"] == "including replacement gasket"
        and item["kind"] == "wrapped_continuation"
        for item in continuation_segments
    )
    assert any(
        item["column_index"] == 3
        and item["text"] == "Additional quantity detail"
        for item in continuation_segments
    )
    assert table["rows"][1][1] == "B-200"
    assert table["rows"][1][2] == "Replacement control unit"


def test_ocr_continuation_column_is_inferred_for_the_second_column_too() -> None:
    runs = [{"text": "continued technical description", "x0": 125.0, "x1": 275.0}]
    column_starts = [50.0, 120.0, 490.0, 550.0, 630.0]
    boundaries = [85.0, 305.0, 520.0, 590.0]

    column, ambiguous = _infer_ocr_continuation_column(
        runs, column_starts, boundaries, first_lane_boundary=85.0,
    )

    assert column == 1
    assert ambiguous is False


def test_ocr_continuation_uses_current_line_skew_not_previous_anchor_shift(monkeypatch) -> None:
    page = _OCRContinuationInNonSecondColumnPage(x_slope=0.03)
    observed_shifts = []
    original_shift = table_extractor._shift_line_x

    def record_shift(line, shift):
        if abs(float(line.get("y", -1000.0)) - 162.0) <= 2.0:
            observed_shifts.append(float(shift))
        return original_shift(line, shift)

    monkeypatch.setattr(table_extractor, "_estimate_ocr_column_x_slope", lambda *_args: 0.03)
    monkeypatch.setattr(table_extractor, "_shift_line_x", record_shift)
    table, _lines = _extract_from_page(page)

    assert table is not None
    assert table["rows"][0][2] == (
        "Safety valve assembly including replacement gasket"
    )
    assert table["rows"][0][3] == "2 Additional quantity detail"
    assert table["rows"][0][5] == "150.00"
    # The same continuation baseline is shifted once for its special mapping
    # and once for regular geometry handling, both using its own y-coordinate.
    assert len(observed_shifts) >= 2
    assert all(abs(shift - 0.03 * (162.0 - 106.0)) < 1e-6 for shift in observed_shifts)


class _NativeWideDescriptionContinuationPage(_OCRContinuationInNonSecondColumnPage):
    """Native PDF word geometry with numeric catalog-code continuations."""

    ocr_word_count = 0

    def __init__(self) -> None:
        self.words = []
        for text, x0, x1 in [
            ("L.no", 50, 80), ("Qty", 120, 150), ("Unit", 180, 210),
            ("Description", 350, 420), ("Unit price", 680, 735),
            ("Total price", 760, 815),
        ]:
            self._add(text, x0, 100, x1, 112)

        positions = [(50, 58), (120, 150), (180, 210), (350, 500), (680, 735), (760, 815)]
        source_rows = [
            ("1", "300", "KGM", "Wiping Rags", "0.00", "0.00"),
            ("2", "2", "SET", "HOIST CHAIN SPUR-GEAR 1/2TON", "0.00", "0.00"),
            ("3", "20", "MTR", "AIR FILTER 15X1600MM", "0.00", "0.00"),
        ]
        for row_index, values in enumerate(source_rows):
            y0 = 150 + row_index * 100
            for text, (x0, x1) in zip(values, positions):
                self._add(text, x0, y0, x1, y0 + 12)
            if row_index == 0:
                self._add("White 100% cotton, sterilized", 350, y0 + 16, 535, y0 + 28)
                self._add("900907", 350, y0 + 32, 390, y0 + 44)
                self._add("IMPA", 350, y0 + 48, 385, y0 + 60)
                self._add("900907", 350, y0 + 64, 390, y0 + 76)


def test_native_pdf_retains_numeric_codes_in_a_wide_description_continuation():
    page = _NativeWideDescriptionContinuationPage()
    visual_lines = _word_runs_on_visual_baselines(page)
    headers = _candidate_header_records(visual_lines, float(page.rect.width), ocr_page=False)
    assert headers
    table, _bottom = _extract_geometry_table(page, visual_lines, header_hint=headers[0])

    assert table is not None
    assert table["headers"] == ["L.no", "Qty", "Unit", "Description", "Unit price", "Total price"]
    assert table["rows"][0][:3] == ["1", "300", "KGM"]
    assert table["rows"][0][3] == "Wiping Rags White 100% cotton, sterilized 900907 IMPA 900907"
    assert table["rows"][0][4:] == ["0.00", "0.00"]
    assert table["rows"][1][3] == "HOIST CHAIN SPUR-GEAR 1/2TON"


class _OCRSectionContextBeforeFirstItemPage:
    """A scanned table with a multi-line section block in its description lane."""

    rect = SimpleNamespace(width=750.0, height=500.0, x0=0.0, y0=0.0, x1=750.0, y1=500.0)
    number = 0
    ocr_word_count = 80
    ocr_elapsed_seconds = 0.01

    def __init__(self) -> None:
        self.words = []
        for text, x0, x1 in [
            ("NO.", 30, 55), ("DESCRIPTION", 100, 195),
            ("CODE", 500, 550), ("Q'TY", 620, 655), ("UNIT", 700, 735),
        ]:
            self._add(text, x0, 100, x1, 112)

        # The first section line is split into multiple OCR runs in the same
        # wide description cell, as happens with a short code preceding text.
        self._add("P.04", 100, 140, 130, 152)
        self._add("- TYPE : WHITE 100% COTTON, STERILIZED", 136, 140, 350, 152)
        self._add("NAME : PART INFORMATION", 100, 154, 245, 166)
        self._add("SERIAL NUMBER : 900907", 100, 168, 230, 180)

        rows = [
            ("1.", "WIPING RAGS, ORDERED FROM CATALOG", "232905", "250", "KGS"),
            ("2.", "HOIST CHAIN SPUR-GEAR 1/2TON", "615006", "2", "SET"),
            ("3.", "AIR FILTER 15X1600MM", "813102", "20", "MTR"),
            ("4.", "HOIST CHAIN SPUR-GEAR 1TON", "615007", "1", "SET"),
        ]
        positions = [(30, 42), (100, 420), (500, 550), (620, 650), (700, 730)]
        for row_index, row in enumerate(rows):
            y = 200 + row_index * 40
            for text, (x0, x1) in zip(row, positions):
                self._add(text, x0, y, x1, y + 12)
            if row_index == 0:
                self._add("OFFER = A GRADE, PRICE PER KGS", 100, y + 16, 280, y + 28)

    def _add(self, text, x0, y0, x1, y1) -> None:
        index = len(self.words)
        self.words.append((x0, y0, x1, y1, text, 0, index, index))

    def get_text(self, option="text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "dict":
            return {
                "width": self.rect.width,
                "height": self.rect.height,
                "blocks": [{
                    "type": 0,
                    "bbox": list(word[:4]),
                    "lines": [{"spans": [{"text": word[4], "bbox": list(word[:4])}]}],
                } for word in self.words],
            }
        if option == "text":
            return "\n".join(word[4] for word in self.words)
        return ""

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])


def test_ocr_section_context_recombines_same_cell_runs_without_polluting_first_item() -> None:
    page = _OCRSectionContextBeforeFirstItemPage()
    visual_lines = _word_runs_on_visual_baselines(page)
    headers = _candidate_header_records(visual_lines, float(page.rect.width), ocr_page=True)
    assert headers

    table, _bottom = _extract_geometry_table(page, visual_lines, header_hint=headers[0])

    assert table is not None
    assert table["headers"] == ["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"]
    assert table["rows"][0][0] == "1."
    assert table["rows"][0][1].startswith("WIPING RAGS, ORDERED FROM CATALOG")
    assert "P.04" not in table["rows"][0][1]
    assert "NAME : PART INFORMATION" not in table["rows"][0][1]
    assert "SERIAL NUMBER : 900907" not in table["rows"][0][1]

    section_rows = [row for row in table.get("context_rows", []) if row.get("type") == "section_context"]
    assert len(section_rows) == 1
    assert section_rows[0]["column_index"] == 1
    assert section_rows[0]["text"].splitlines() == [
        "P.04 - TYPE : WHITE 100% COTTON, STERILIZED",
        "NAME : PART INFORMATION",
        "SERIAL NUMBER : 900907",
    ]
    assert "OFFER = A GRADE, PRICE PER KGS" in table["rows"][0][1]
