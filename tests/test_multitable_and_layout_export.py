"""Non-identifier borderless tables and the layout-preserving Excel export."""
from __future__ import annotations

import io

import pymupdf
from openpyxl import load_workbook

from backend.engine.layout_xlsx import _column_convention, build_layout_workbook
from backend.engine.table_extractor import extract_tables_from_page


def _borderless(page, x0, y0, widths, header, rows, *, right_from=None):
    xs = [x0]
    for width in widths:
        xs.append(xs[-1] + width)
    right_from = len(header) if right_from is None else right_from

    def put(column, y, text, font):
        if column >= right_from:
            width = pymupdf.get_text_length(text, fontname=font, fontsize=8)
            page.insert_text((xs[column + 1] - width - 3, y), text, fontsize=8, fontname=font)
        else:
            page.insert_text((xs[column] + 3, y), text, fontsize=8, fontname=font)

    for column, label in enumerate(header):
        put(column, y0, label, "hebo")
    for index, row in enumerate(rows):
        for column, value in enumerate(row):
            put(column, y0 + 16 * (index + 1), value, "helv")


def test_tables_whose_rows_do_not_start_with_an_item_number_are_detected():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _borderless(page, 40, 80, [40, 200, 80, 90], ["No", "Contents", "Pieces", "Gross kg"],
                [[str(i + 1), f"Crate {i + 1} spare parts", str(i + 1), f"{12.5 * (i + 1):.1f}"] for i in range(4)])
    _borderless(page, 40, 220, [200, 120, 130], ["Charge", "Basis", "Amount"],
                [["Freight", "per kg", "1.250.000"], ["Handling", "flat", "350.000"], ["Insurance", "0.2%", "95.000"]],
                right_from=2)
    _borderless(page, 40, 330, [130, 130, 255], ["Bank", "Account", "Beneficiary"],
                [["BCA", "123-456-7890", "PT Gamma Konsultan"], ["Mandiri", "987-000-1122", "PT Gamma Konsultan"]])
    try:
        result = extract_tables_from_page(page)
        headers = [table["headers"] for table in result["tables"]]
        assert ["Charge", "Basis", "Amount"] in headers
        assert ["Bank", "Account", "Beneficiary"] in headers
        charges = next(t for t in result["tables"] if t["headers"][0] == "Charge")
        assert charges["rows"] == [["Freight", "per kg", "1.250.000"], ["Handling", "flat", "350.000"],
                                   ["Insurance", "0.2%", "95.000"]]
    finally:
        document.close()


def test_two_text_columns_without_value_lane_stay_out_of_tables():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _borderless(page, 40, 80, [250, 250, 10], ["SHIPPER", "CONSIGNEE", ""],
                [["PT Alpha Logistik", "PT Beta Marine"], ["Jalan Industri Raya", "Harbour Road Street"],
                 ["Jakarta Utara", "Batam Center"]])
    try:
        result = extract_tables_from_page(page)
        assert not any(t["headers"][:2] == ["SHIPPER", "CONSIGNEE"] for t in result["tables"])
    finally:
        document.close()


def test_number_typing_is_column_level_and_never_guesses():
    assert _column_convention(["1.250.000", "350.000", "95.000"]) == "id"
    assert _column_convention(["1,250.00", "350.50"]) == "en"
    assert _column_convention(["1.250", "2.500"]) is None          # ID thousands or EN decimals: stay text
    assert _column_convention(["0014", "0015"]) is None            # leading zeros are identifiers
    assert _column_convention(["1.250.000", "n/a"]) is None        # any text keeps the column as text
    assert _column_convention(["Rp 73.000.000", "Rp 52.450.000"]) == "id"


def test_layout_workbook_keeps_geometry_spans_and_real_numbers():
    table = {
        "headers": ["No", "Description", "Amount"],
        "header_rows": [["No", "Description", "Amount"]],
        "header_cells": [
            {"row": 0, "column": 0, "text": "No", "colspan": 1, "source_bbox": [40, 100, 70, 116]},
            {"row": 0, "column": 1, "text": "Description", "colspan": 1, "source_bbox": [70, 100, 270, 116]},
            {"row": 0, "column": 2, "text": "Amount", "colspan": 1, "source_bbox": [270, 100, 370, 116]},
        ],
        "rows": [["1", "Seal kit", "1.375.000"], ["2", "Bearing", "150.000"]],
        "cell_source_bboxes": [
            [[40, 116, 70, 132], [70, 116, 270, 132], [270, 116, 370, 132]],
            [[40, 132, 70, 148], [70, 132, 270, 148], [270, 132, 370, 148]],
        ],
        "source_bbox": [40, 100, 370, 148],
    }
    summary = {
        "headers": ["Summary", "Value"],
        "header_cells": [
            {"row": 0, "column": 0, "text": "Summary", "colspan": 1, "source_bbox": [200, 160, 270, 176]},
            {"row": 0, "column": 1, "text": "Value", "colspan": 1, "source_bbox": [270, 160, 370, 176]},
        ],
        "rows": [["Total", "1.525.000"]],
        "cell_source_bboxes": [[[200, 176, 270, 192], [270, 176, 370, 192]]],
        "source_bbox": [200, 160, 370, 192],
    }
    payload = build_layout_workbook({"pages": [{"page_number": 1, "tables": [table, summary]}]})
    workbook = load_workbook(io.BytesIO(payload))
    assert workbook.sheetnames[0] == "Daftar Isi"
    replica = workbook["Tampilan Hal 1"]
    # Description (70-270) spans the grid line at x=200 introduced by the summary table.
    assert any(str(rng).startswith("C") for rng in replica.merged_cells.ranges)
    values = [cell.value for row in replica.iter_rows() for cell in row if cell.value is not None]
    assert 1375000 in values and 1525000 in values
    data = workbook[[name for name in workbook.sheetnames if name.startswith("Data H1-T1")][0]]
    assert [c.value for c in data[1]] == ["No", "Description", "Amount"]
    assert data["C2"].value == 1375000 and data["C2"].number_format == "#,##0"
    assert data.auto_filter.ref and data.freeze_panes == "A2"
    assert not data.merged_cells.ranges


def test_single_digit_column_next_to_right_aligned_numbers_does_not_shift():
    """Observed lanes that contradict header order must not override header columns."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _borderless(page, 40, 80, [30, 200, 60, 100, 115], ["No", "Description", "Qty", "Unit Price", "Amount"],
                [[str(i + 1), f"Material line {i + 1}", str(i + 3), f"{10 * (i + 1)}.000",
                  f"{10 * (i + 1) * (i + 3)}.000"] for i in range(4)],
                right_from=3)
    # A second table below whose right-aligned single-digit column sits near
    # the first table's Unit Price lane; its rows used to leak into the first
    # table's observed lanes. Booktabs-style rules, no vertical lines.
    _borderless(page, 40, 200, [30, 260, 100, 115], ["No", "Service", "Hours", "Amount"],
                [[str(i + 1), f"Service task {i + 1}", str(4 + i), f"{250 * (i + 1)}.000"] for i in range(3)],
                right_from=2)
    for y in (68, 84, 150, 188, 204, 254):
        page.draw_line((40, y), (545, y), width=0.6)
    try:
        result = extract_tables_from_page(page)
        table = next(t for t in result["tables"] if t["headers"][:2] == ["No", "Description"])
        assert table["rows"][0] == ["1", "Material line 1", "3", "10.000", "30.000"]
        assert table["rows"][3] == ["4", "Material line 4", "6", "40.000", "240.000"]
    finally:
        document.close()


def test_page_vote_resolves_single_group_numbers_only_when_unanimous():
    from backend.engine.layout_xlsx import page_number_convention

    id_page = [{"rows": [["Total", "15.000.000"]]}, {"rows": [["1", "10.000"]]}]
    mixed_page = [{"rows": [["A", "1.250.000"]]}, {"rows": [["B", "12.50"]]}]
    assert page_number_convention(id_page) == "id"
    assert _column_convention(["10.000", "20.000"], "id") == "id"
    assert page_number_convention(mixed_page) is None
    assert _column_convention(["10.000", "20.000"], None) is None


def test_ocr_tables_without_cell_boxes_still_get_a_layout_sheet():
    table = {
        "headers": ["No", "Description", "Amount"],
        "header_cells": [{"row": 0, "column": c, "text": t, "colspan": 1, "source_bbox": None}
                         for c, t in enumerate(["No", "Description", "Amount"])],
        "rows": [["1", "Seal kit", "1.375.000"], ["2", "Bearing", "150.000"]],
        "column_source_bounds": [[40, 70], [70, 270], [270, 370]],
        "header_source_bboxes": [[40, 100, 370, 116]],
        "row_source_bboxes": [[40, 116, 370, 132], [40, 132, 370, 148]],
        "cell_word_evidence": [[{"words": []}] * 3] * 2,
        "source_bbox": [40, 100, 370, 148],
    }
    workbook = load_workbook(io.BytesIO(build_layout_workbook({"pages": [{"page_number": 2, "tables": [table]}]})))
    assert "Tampilan Hal 2" in workbook.sheetnames
    values = [c.value for row in workbook["Tampilan Hal 2"].iter_rows() for c in row if c.value is not None]
    assert "Description" in values and 1375000 in values
