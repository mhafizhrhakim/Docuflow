"""v2.42: what the user joined, added or typed, in the Excel files. Invented data.

The document-look sheet places cells by their box in the source. A row, column
or text that has no box of its own must not disappear from it.
"""
from __future__ import annotations

import io

from openpyxl import load_workbook

from backend.engine.layout_xlsx import build_layout_workbook

XS = [40.0, 70.0, 270.0, 370.0]
YS = [100.0, 116.0, 132.0, 148.0, 164.0]
ROWS = [["1", "Pump", "10.00"], ["2", "Valve", "20.00"], ["3", "Pipe", "30.00"]]


def _table(**extra):
    return {
        "headers": ["No", "Item", "Amount"],
        "header_cells": [
            {"row": 0, "column": index, "text": text, "colspan": 1, "source_bbox": [XS[index], YS[0], XS[index + 1], YS[1]]}
            for index, text in enumerate(["No", "Item", "Amount"])
        ],
        "rows": [list(row) for row in ROWS],
        "cell_source_bboxes": [[[XS[c], YS[r + 1], XS[c + 1], YS[r + 2]] for c in range(3)] for r in range(3)],
        "row_source_bboxes": [[XS[0], YS[r + 1], XS[3], YS[r + 2]] for r in range(3)],
        "source_bbox": [40.0, 100.0, 370.0, 164.0],
        **extra,
    }


def _look(*tables):
    book = load_workbook(io.BytesIO(build_layout_workbook({"pages": [{"page_number": 1, "tables": list(tables)}]})))
    sheet = book["Tampilan Hal 1"]
    texts = [[cell.value for cell in row] for row in sheet.iter_rows(min_row=2, min_col=2)]
    return texts, sorted(str(item) for item in sheet.merged_cells.ranges), book


def _insert_row(table, at, values):
    table["rows"].insert(at, values)
    if table.get("cell_source_bboxes"):
        table["cell_source_bboxes"].insert(at, [None] * len(values))
    table["row_source_bboxes"].insert(at, None)
    if table.get("cell_word_evidence"):
        table["cell_word_evidence"].insert(at, [None] * len(values))


def test_a_row_added_by_hand_is_in_the_document_look():
    for at, expected in ((0, ["2a", "1", "2", "3"]), (1, ["1", "2a", "2", "3"]), (3, ["1", "2", "3", "2a"])):
        table = _table()
        _insert_row(table, at, ["2a", "Typed", "15.00"])
        texts, merges, book = _look(table)
        assert [row[0] for row in texts] == ["No", *expected]
        assert texts[at + 1] == ["2a", "Typed", 15]
        assert merges == []
        assert [row[2].value for row in book["Data H1-T1"].iter_rows(min_row=2)] == [
            {"1": 10, "2": 20, "3": 30, "2a": 15}[key] for key in expected]


def test_several_rows_added_below_each_other_keep_their_order():
    table = _table()
    for number in range(3):
        _insert_row(table, 1 + number, [f"n{number}", "", ""])
    texts, _merges, _book = _look(table)
    assert [row[0] for row in texts] == ["No", "1", "n0", "n1", "n2", "2", "3"]


def test_an_empty_row_added_by_hand_changes_nothing():
    table = _table()
    _insert_row(table, 1, ["", "", ""])
    assert _look(table)[0] == _look(_table())[0]


def test_a_column_added_by_hand_is_in_the_document_look_with_its_name():
    table = _table()
    table["headers"].insert(2, "Unit")
    table["header_cells"][2]["column"] = 3
    for index, row in enumerate(table["rows"]):
        row.insert(2, ["PCS", "", "SET"][index])
        table["cell_source_bboxes"][index].insert(2, None)
    texts, _merges, _book = _look(table)
    assert texts[0] == ["No", "Item", "Unit", "Amount"]
    assert [row[2] for row in texts[1:]] == ["PCS", None, "SET"]
    assert [row[3] for row in texts[1:]] == [10, 20, 30]


def test_what_stands_below_and_beside_moves_on():
    first, second = _table(), _table()

    def lower(box):
        return [box[0], box[1] + 100.0, box[2], box[3] + 100.0]

    second["cell_source_bboxes"] = [[lower(box) for box in row] for row in second["cell_source_bboxes"]]
    second["row_source_bboxes"] = [lower(box) for box in second["row_source_bboxes"]]
    for cell in second["header_cells"]:
        cell["source_bbox"] = lower(cell["source_bbox"])
    second["source_bbox"] = lower(second["source_bbox"])
    _insert_row(first, 3, ["4", "Typed", "40.00"])
    texts, _merges, _book = _look(first, second)
    assert [str(row[0]) for row in texts if row[0]] == ["No", "1", "2", "3", "4", "No", "1", "2", "3"]


def test_a_text_typed_under_a_joined_cell_is_not_hidden():
    table = _table()
    # Joined over two rows; the second row stayed because of its amount, and
    # something was typed into the emptied cell later.
    table["cell_source_bboxes"][0][1] = [XS[1], YS[1], XS[2], YS[3]]
    table["rows"][0][1] = "Pump\nhead"
    table["rows"][1][1] = ""
    texts, merges, _book = _look(table)
    assert texts[1][1] == "Pump head" and merges == ["C3:C4"]
    table["rows"][1][1] = "Typed later"
    texts, merges, _book = _look(table)
    assert [row[1] for row in texts[1:]] == ["Pump head", "Typed later", "Pipe"]
    assert merges == []


def test_a_scan_without_cell_boxes_keeps_its_sheet_after_adding_a_row_and_a_column():
    def scan():
        table = _table()
        del table["cell_source_bboxes"], table["header_cells"]
        table["header_source_bboxes"] = [[40.0, 100.0, 370.0, 116.0]]
        table["cell_word_evidence"] = [
            [{"words": [{"source_bbox": [XS[c] + 2, YS[r + 1] + 2, XS[c + 1] - 2, YS[r + 2] - 2]}]} for c in range(3)]
            for r in range(3)
        ]
        return table

    table = scan()
    assert [row[0] for row in _look(table)[0]] == ["No", 1, 2, 3]
    _insert_row(table, 2, ["2a", "Typed", "25.00"])
    table["headers"].append("Note")
    for index, row in enumerate(table["rows"]):
        row.append("ok" if index == 2 else "")
    texts, _merges, _book = _look(table)
    assert texts[0] == ["No", "Item", "Amount", "Note"]
    assert [row[0] for row in texts[1:]] == ["1", "2", "2a", "3"]
    assert texts[3] == ["2a", "Typed", 25, "ok"]
