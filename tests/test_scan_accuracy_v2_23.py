"""v2.23: struck-through rows, stamp text in line numbers, duplicated context,
digital pages published before OCR, and the OCR model switch. Invented data."""
from __future__ import annotations

import copy

import pytest

from backend.engine import document_parser as dp
from backend.engine.table_extraction.row_repair import (
    drop_context_inside_other_tables,
    merge_split_row_fragments,
    repair_numbered_cells,
)


def _numbered_table(rows, row_boxes, cell_boxes=None, context_rows=None):
    return {
        "table_role": "line_items", "column_count": len(rows[0]), "rows": rows,
        "row_source_bboxes": row_boxes,
        "cell_source_bboxes": cell_boxes or [[box, box, box] for box in row_boxes],
        "context_rows": context_rows or [], "source_bbox": [100, 300, 400, 500],
    }


def _two_line_rows():
    rows, boxes, cells = [], [], []
    top = 300.0
    for number in range(5, 11):
        height = 20.0 if number != 8 else 10.0  # row 8 lost its first line
        if number == 8:
            top += 5.0  # the split-off first line sits here
        rows.append([str(number), f"ITEM {number}, Ordered from catalog", "2"])
        boxes.append([100.0, top, 400.0, top + height])
        centre = top + height / 2
        cells.append([[100.0, centre - 4, 140.0, centre + 4], [140.0, top, 360.0, top + height], [360.0, top, 400.0, top + height]])
        top += height
    return rows, boxes, cells


def test_a_struck_first_line_goes_back_into_its_row():
    rows, boxes, cells = _two_line_rows()
    row8 = boxes[3]
    fragment = {"type": "possible_section_heading", "cells": ["", "NIPPLE LONG STEEL GALV", ""],
                "text": "NIPPLE LONG STEEL GALV", "source_bbox": [140.0, row8[1] - 6.0, 360.0, row8[1] - 1.0]}
    note = {"type": "possible_section_heading", "cells": ["", "NOT RECEIVED", ""],
            "text": "NOT RECEIVED", "source_bbox": [140.0, row8[3] + 0.5, 360.0, row8[3] + 4.5]}
    table = _numbered_table(rows, boxes, cells, [fragment, note])
    assert merge_split_row_fragments(table) == 2
    assert table["rows"][3][1] == "NIPPLE LONG STEEL GALV ITEM 8, Ordered from catalog NOT RECEIVED"
    assert table["context_rows"] == []
    assert table["rows_need_review"][3] is True
    assert sum(issue["code"] == "row_fragment_merged" for issue in table["review_issues"]) == 2


def test_a_real_heading_next_to_normal_rows_stays_a_heading():
    rows, boxes, cells = _two_line_rows()
    boxes[3] = [100.0, boxes[3][1] - 10.0, 400.0, boxes[3][3]]  # row 8 has its normal height
    heading = {"type": "possible_section_heading", "cells": ["", "FROZEN ITEMS", ""],
               "text": "FROZEN ITEMS", "source_bbox": [140.0, boxes[3][1] - 6.0, 360.0, boxes[3][1] - 1.0]}
    table = _numbered_table(rows, boxes, cells, [heading])
    assert merge_split_row_fragments(table) == 0
    assert table["context_rows"] == [heading]


def test_stamp_text_in_a_line_number_cell_is_set_aside():
    rows = [[str(number), f"ITEM {number}", "1"] for number in range(165, 172)]
    rows[5][0] = "170\n20"
    boxes = [[100.0, 300.0 + 10 * index, 400.0, 309.0 + 10 * index] for index in range(len(rows))]
    table = _numbered_table(rows, boxes)
    assert repair_numbered_cells(table) == 1
    assert table["rows"][5][0] == "170"
    assert table["review_issues"][0]["raw_text"] == "170\n20"


def test_a_number_that_does_not_fit_the_sequence_is_left_alone():
    rows = [[str(number), f"ITEM {number}", "1"] for number in range(165, 172)]
    rows[5][0] = "20\n7"
    table = _numbered_table(rows, [[100.0, 300.0 + 10 * i, 400.0, 309.0 + 10 * i] for i in range(7)])
    assert repair_numbered_cells(table) == 0
    assert table["rows"][5][0] == "20\n7"


def test_context_read_inside_another_table_is_dropped():
    info = {"table_role": "line_items", "source_bbox": [100, 100, 500, 200], "context_rows": [
        {"type": "post_table_context", "text": "Line No. Item Quantity", "source_bbox": [110, 230, 480, 240]},
        {"type": "post_table_context", "text": "Note under the box", "source_bbox": [110, 205, 480, 215]},
    ]}
    items = {"table_role": "line_items", "source_bbox": [100, 225, 500, 700], "context_rows": []}
    assert drop_context_inside_other_tables([info, items]) == 1
    assert [row["text"] for row in info["context_rows"]] == ["Note under the box"]


def _page(number, *, scan=False, tables=None):
    return {"page_number": number, "_page_height": 842.0, "ocr_applied": scan, "tables": tables or []}


def test_partial_result_has_digital_pages_and_scan_placeholders():
    digital = _page(1, tables=[{"table_role": "line_items", "is_data_table": True, "headers": ["No", "Item"],
                                "column_count": 2, "rows": [["1", "Rice"]], "source_bbox": [0, 0, 1, 1]}])
    contexts = [
        {"source_candidate": "native_text", "image_count": 0, "native_text": "No Item"},
        {"source_candidate": "scan_candidate", "image_count": 1, "native_text": ""},
    ]
    pages = [digital]
    partial = dp._partial_result(pages, contexts, 2)
    assert partial["partial"] is True and partial["pending_scan_pages"] == [2]
    assert [page["page_number"] for page in partial["pages"]] == [1, 2]
    assert partial["pages"][1]["table_extraction_status"] == "ocr_processing"
    assert partial["pages"][1]["source_candidate"] == "scan_candidate"
    assert "_page_height" not in partial["pages"][0]
    assert pages[0]["_page_height"] == 842.0  # the running extraction keeps its own copy


def test_model_switch_and_fallback(monkeypatch, tmp_path):
    from backend.config import config as config_module

    monkeypatch.setenv("OCR_MODEL", "ppocrv5")
    assert config_module._resolve_ocr_model() == "ppocrv5"
    monkeypatch.setenv("OCR_MODEL", "something-else")
    with pytest.raises(RuntimeError):
        config_module._resolve_ocr_model()
    settings = config_module.Settings(ocr_model="ppocrv6-small", ocr_ppocrv6_dir=tmp_path)
    assert settings.ocr_uses_ppocrv6 is False
    assert settings.ocr_model_identity.startswith("ppocrv5-")
    (tmp_path / "rec.onnx").write_bytes(b"x")
    (tmp_path / "dict.txt").write_text("a\n")
    assert settings.ocr_uses_ppocrv6 is True
    assert settings.ocr_model_identity.startswith("ppocrv6-small-rec")
