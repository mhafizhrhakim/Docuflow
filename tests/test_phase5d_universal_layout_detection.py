"""Acceptance regressions for horizontally independent table regions.

These fixtures ensure that same-baseline tables are segmented by their own
repeated row evidence instead of being combined into one wide geometry table.
"""
from __future__ import annotations

from types import SimpleNamespace

import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


def _insert_borderless_table(page, x_positions, headers, rows, header_y):
    for x, value in zip(x_positions, headers):
        page.insert_text((x, header_y), value, fontsize=9)
    for row_index, row in enumerate(rows, start=1):
        y = header_y + 22 + (row_index - 1) * 20
        for x, value in zip(x_positions, row):
            page.insert_text((x, y), value, fontsize=9)


def _insert_ruled_table(page, x0, y0, widths, headers, rows, *, row_height=24):
    x_edges = [float(x0)]
    for width in widths:
        x_edges.append(x_edges[-1] + float(width))
    y_edges = [float(y0) + index * row_height for index in range(len(rows) + 2)]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for column, value in enumerate(headers):
        page.insert_text((x_edges[column] + 3, y0 + 16), value, fontsize=8)
    for row_index, row in enumerate(rows, start=1):
        for column, value in enumerate(row):
            page.insert_text(
                (x_edges[column] + 3, y0 + row_index * row_height + 16),
                value,
                fontsize=8,
            )


def test_two_borderless_tables_on_same_baseline_are_returned_independently():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    left_rows = [["A1", "First device", "2"], ["A2", "Second device", "3"]]
    right_rows = [["S1", "Install work", "100"], ["S2", "Repair work", "200"]]
    _insert_borderless_table(
        page, [40, 120, 240], ["Ref", "Description", "Qty"], left_rows, 110,
    )
    _insert_borderless_table(
        page, [560, 660, 820], ["Code", "Service description", "Amount"], right_rows, 110,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["headers"] for table in result["tables"]] == [
        ["Ref", "Description", "Qty"],
        ["Code", "Service description", "Amount"],
    ]
    assert [table["rows"] for table in result["tables"]] == [left_rows, right_rows]
    assert [table["table_index"] for table in result["tables"]] == [1, 2]


def test_ruled_and_borderless_tables_on_same_baseline_are_not_cross_assigned():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    ruled_rows = [["R1", "Router alpha", "2"], ["R2", "Router beta", "3"]]
    borderless_rows = [["S1", "Install work", "100"], ["S2", "Repair work", "200"]]
    _insert_ruled_table(
        page, 40, 100, [80, 170, 70], ["ID", "Description", "Qty"], ruled_rows,
    )
    _insert_borderless_table(
        page, [560, 660, 820], ["Code", "Service description", "Amount"],
        borderless_rows, 116,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["headers"] for table in result["tables"]] == [
        ["ID", "Description", "Qty"],
        ["Code", "Service description", "Amount"],
    ]
    assert [table["rows"] for table in result["tables"]] == [ruled_rows, borderless_rows]


def test_single_borderless_table_with_wide_description_column_stays_intact():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    headers = ["No", "Description", "Unit Price", "Amount"]
    rows = [
        ["1", "Marine pump assembly with stainless steel housing", "125.00", "250.00"],
        ["2", "Pressure gauge 0-10 bar, stainless steel", "55.00", "110.00"],
    ]
    _insert_borderless_table(page, [40, 120, 640, 820], headers, rows, 110)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 1
    assert result["tables"][0]["headers"] == headers
    assert result["tables"][0]["rows"] == rows


def test_three_borderless_tables_on_same_baseline_are_returned_in_source_order():
    document = pymupdf.open()
    page = document.new_page(width=1200, height=792)
    rows_by_table = [
        [["A1", "First component", "2"], ["A2", "Second component", "3"]],
        [["B1", "Inspection work", "4"], ["B2", "Testing work", "5"]],
        [["C1", "Cable assembly", "6"], ["C2", "Adapter assembly", "7"]],
    ]
    definitions = [
        ([30, 100, 220], ["Ref", "Description", "Qty"]),
        ([440, 520, 650], ["Code", "Service", "Hours"]),
        ([850, 930, 1080], ["Item", "Component", "Count"]),
    ]
    for (x_positions, headers), rows in zip(definitions, rows_by_table):
        _insert_borderless_table(page, x_positions, headers, rows, 110)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 3
    assert [table["rows"] for table in result["tables"]] == rows_by_table
    assert [table["table_index"] for table in result["tables"]] == [1, 2, 3]


def test_two_ruled_tables_on_same_baseline_do_not_gain_a_geometry_duplicate():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    left_rows = [["R1", "Router alpha", "2"], ["R2", "Router beta", "3"]]
    right_rows = [["S1", "Install work", "100"], ["S2", "Repair work", "200"]]
    _insert_ruled_table(
        page, 40, 100, [80, 170, 70], ["ID", "Description", "Qty"], left_rows,
    )
    _insert_ruled_table(
        page, 560, 100, [90, 180, 90],
        ["Code", "Service description", "Amount"], right_rows,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["rows"] for table in result["tables"]] == [left_rows, right_rows]


class _OCRWordProxy:
    """Expose positioned native words through the OCR-page interface."""

    def __init__(self, page: pymupdf.Page) -> None:
        self._page = page
        self.rect = page.rect
        self.number = page.number
        self.ocr_word_count = len(page.get_text("words", sort=True))
        self.words = page.get_text("words", sort=True)
        self.items = [
            {
                "text": str(word[4]),
                "x0": float(word[0]), "y0": float(word[1]),
                "x1": float(word[2]), "y1": float(word[3]),
                "confidence": 0.99,
            }
            for word in self.words if len(word) >= 5 and str(word[4]).strip()
        ]

    def get_text(self, option: str = "text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "text":
            return "\n".join(str(word[4]) for word in self.words)
        return self._page.get_text(option, *args, **kwargs)

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])

    def get_stamp_regions(self):
        return []

    def __getattr__(self, name: str):
        return getattr(self._page, name)


def test_ocr_geometry_splits_two_borderless_tables_on_the_same_baseline():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    left_rows = [["A1", "First device", "2"], ["A2", "Second device", "3"]]
    right_rows = [["S1", "Install work", "100"], ["S2", "Repair work", "200"]]
    _insert_borderless_table(
        page, [40, 120, 240], ["Ref", "Description", "Qty"], left_rows, 110,
    )
    _insert_borderless_table(
        page, [560, 660, 820], ["Code", "Service description", "Amount"], right_rows, 110,
    )

    try:
        result = extract_tables_from_page(_OCRWordProxy(page))
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["rows"] for table in result["tables"]] == [left_rows, right_rows]


def test_single_wide_table_with_compact_code_quantity_unit_lanes_is_not_split():
    document = pymupdf.open()
    page = document.new_page(width=1000, height=792)
    headers = ["NO.", "DESCRIPTION", "CODE", "Q'TY UNIT"]
    rows = [
        ["1", "Valve assembly with mounting kit", "612431", "1 PCS"],
        ["2", "Replacement filter cartridge", "632204", "2 PCS"],
        ["3", "Stainless steel pressure gauge", "632487", "1 SET"],
        ["4", "Heavy duty cable connector", "653278", "4 PCS"],
        ["5", "Thermal insulation gasket", "651022", "3 PCS"],
    ]
    # The wide DESCRIPTION column creates a large visual gap before CODE.
    # Quantity and unit occupy compact adjacent lanes under a merged header.
    x_positions = [40, 120, 560, 760]
    for x, value in zip(x_positions, headers):
        page.insert_text((x, 110), value, fontsize=9)
    for row_index, row in enumerate(rows, start=1):
        y = 110 + row_index * 24
        values = row[:3] + [row[3]]
        for x, value in zip(x_positions, values):
            page.insert_text((x, y), value, fontsize=9)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 1
    table = result["tables"][0]
    # This digital fixture does not provide OCR sub-word boxes for the merged
    # final header. It must still remain one physical table; OCR-specific lane
    # splitting is covered separately with positioned word evidence.
    # v2.30: the merged "Q'TY UNIT" header over "1 PCS" cells is two packed
    # columns (quantity, unit code); they are split, still one table.
    assert table["headers"] == ["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"]
    assert table["row_count"] == 5
    assert table["rows"][0] == ["1", "Valve assembly with mounting kit", "612431", "1", "PCS"]
