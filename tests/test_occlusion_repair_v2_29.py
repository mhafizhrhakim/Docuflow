"""v2.29: stamps and strike-through lines over ruled scan tables (fictional data)."""
import copy

import numpy as np

from backend.engine.ocr_adapter import _remove_colored_stamp_ink
from backend.engine.table_extraction.occlusion_repair import (
    merge_complementary_fragments,
    remove_words_crossing_rules,
    space_after_label_colons,
    split_rows_with_two_item_numbers,
)

COLUMNS = [(44.0, 99.0), (99.0, 424.0), (424.0, 494.0)]


def _ruled_table(rows, tops, height=24.0):
    boxes = [[[x0, top, x1, top + height] for x0, x1 in COLUMNS] for top in tops]
    return {
        "headers": ["Line No.", "Item", "Quantity"],
        "detection_strategy": "ocr_raster_grid",
        "table_role": "line_items",
        "rows": copy.deepcopy(rows),
        "row_source_bboxes": [[44.0, top, 494.0, top + height] for top in tops],
        "cell_source_bboxes": boxes,
        "rows_need_review": [False] * len(rows),
        "row_review_reasons": [[] for _ in rows],
        "cell_review_flags": [[False] * 3 for _ in rows],
        "cell_ocr_data": [[{"words": []} for _ in range(3)] for _ in rows],
        "row_classifications": [{"type": "data_row", "row_index": i, "row_number": i + 1} for i in range(len(rows))],
        "review_issues": [{"code": "x", "row_index": 3, "cells": [[3, 1]]}],
    }


def test_an_item_merged_into_the_row_above_gets_its_own_row_back():
    rows = [
        ["111", "FUNNEL PLASTIC 160MM", "200"],
        ["112", "BUCKET GALVANISED 12LTR", "12"],
        ["113\n114", "SCRAPER TRIANGULAR 50MM", "15"],
        ["116", "SANDPAPER SHEET GRIT 120", "15"],
        ["117", "PAINT THINNER 5LTR", "50"],
    ]
    table = _ruled_table(rows, [525.0, 549.0, 573.0, 621.0, 645.0])
    reads = {1: "WIRE BRUSH HAND 4 ROWS", 2: "20"}
    count = split_rows_with_two_item_numbers(None, table, lambda page, box, column: reads[column])
    assert count == 1
    assert [row[0] for row in table["rows"]] == ["111", "112", "113", "114", "116", "117"]
    assert table["rows"][3] == ["114", "WIRE BRUSH HAND 4 ROWS", "20"]
    assert table["row_source_bboxes"][3] == [44.0, 597.0, 494.0, 621.0]
    for key in ("row_source_bboxes", "cell_source_bboxes", "rows_need_review", "row_review_reasons",
                "cell_review_flags", "cell_ocr_data", "row_classifications"):
        assert len(table[key]) == len(table["rows"]), key
    assert table["rows_need_review"][3] is True
    assert [item["row_index"] for item in table["row_classifications"]] == list(range(6))
    # The issue that pointed at row 3 (116) now points at row 4.
    assert table["review_issues"][0]["row_index"] == 4 and table["review_issues"][0]["cells"] == [[4, 1]]
    assert table["review_issues"][-1]["code"] == "row_recovered_from_merged_number"


def test_two_numbers_that_do_not_fit_the_sequence_are_left_alone():
    rows = [["1", "A", "1"], ["2", "B", "1"], ["3 170", "C", "1"], ["4", "D", "1"], ["5", "E", "1"]]
    table = _ruled_table(rows, [100.0, 124.0, 148.0, 196.0, 220.0])
    assert split_rows_with_two_item_numbers(None, table, lambda *args: "x") == 0
    assert len(table["rows"]) == 5


def test_stamp_text_over_a_column_rule_is_taken_out_of_the_cell():
    rows = [["116", "SANDPAPER SHEET GRIT 120, IMPA no: 02/12/2026", "15"], ["117", "PAINT THINNER 5LTR", "50"]]
    table = _ruled_table(rows, [621.0, 645.0])
    table["cell_ocr_data"][0][1]["words"] = [
        {"text": "SANDPAPER", "source_bbox": [104, 625, 150, 638]},
        {"text": "02/12/2026", "source_bbox": [382, 633, 461, 653]},
    ]
    assert remove_words_crossing_rules(table) == 1
    assert table["rows"][0][1] == "SANDPAPER SHEET GRIT 120, IMPA no:"
    issue = table["review_issues"][-1]
    assert issue["code"] == "text_crosses_column_rule" and "'02/12/2026'" in issue["message"]
    assert issue["cells"] == [[0, 1], [0, 2]]


def test_a_row_split_by_a_strike_through_line_is_joined_again():
    rows = [
        ["7", "WIRE CUP BRUSH KNOT TYPE", "200"],
        ["8", "SELF-LOCKING LIFELINE 20MTR", "12"],
        ["", "NIPPLE LONG CARBON STEEL GALV, IMPA: 992680,", "0"],
        ["10", "IMPA no: 992680 NOT RECEIVED", ""],
        ["12", "RAG COTTON OVER 60% STERILIZED", "1"],
        ["13", "SIGNAL HALYARD (FLAG LINE)", "200"],
    ]
    table = _ruled_table(rows, [100.0, 124.0, 148.0, 160.0, 172.0, 196.0])
    for index, height in ((2, 12.0), (3, 12.0)):
        top = table["row_source_bboxes"][index][1]
        table["row_source_bboxes"][index][3] = top + height
        for box in table["cell_source_bboxes"][index]:
            box[3] = top + height
    assert merge_complementary_fragments(table) == 1
    assert table["rows"][2] == ["10", "NIPPLE LONG CARBON STEEL GALV, IMPA: 992680, IMPA no: 992680 NOT RECEIVED", "0"]
    assert [row[0] for row in table["rows"]] == ["7", "8", "10", "12", "13"]
    assert len(table["cell_source_bboxes"]) == 5 and table["rows_need_review"][2] is True


def test_glued_label_colons_get_their_space_back():
    table = {"rows": [["1", "IMPA no:998701", "10:30"], ["2", "http://x.example", "Ref:A1"]]}
    assert space_after_label_colons(table) == 1
    assert table["rows"][0] == ["1", "IMPA no: 998701", "10:30"]
    assert table["rows"][1] == ["2", "http://x.example", "Ref:A1"]


def test_colored_stamp_ink_is_removed_but_black_text_stays():
    import cv2

    image = np.full((1754, 1240, 3), 255, np.uint8)  # an A4 page at 150 dpi
    cv2.putText(image, "WIRE BRUSH HAND 4 ROWS 996273", (100, 900), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    cv2.ellipse(image, (560, 900), (150, 80), 0, 0, 360, (190, 80, 60), 5)  # blue ring (BGR)
    cv2.putText(image, "RECEIVED", (480, 915), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (190, 80, 60), 2)
    cleaned = _remove_colored_stamp_ink(image)
    assert cleaned is not None
    hsv = cv2.cvtColor(cleaned, cv2.COLOR_BGR2HSV)
    assert int(((hsv[..., 1] >= 30) & (hsv[..., 2] >= 95)).sum()) < 50
    black_before = int((cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) < 60).sum())
    black_after = int((cv2.cvtColor(cleaned, cv2.COLOR_BGR2GRAY) < 60).sum())
    assert black_after >= 0.9 * black_before


def test_a_filled_colored_band_is_never_erased():
    import cv2

    image = np.full((1754, 1240, 3), 255, np.uint8)
    cv2.rectangle(image, (500, 800), (700, 980), (160, 60, 20), -1)  # filled blue block
    cv2.putText(image, "TOTAL", (540, 900), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    assert _remove_colored_stamp_ink(image) is None


def test_colored_printed_text_without_a_stamp_border_is_kept():
    import cv2

    image = np.full((1754, 1240, 3), 255, np.uint8)
    for line in range(6):  # a block of blue printed form text, no border
        cv2.putText(image, "KODE BARANG  NAMA BARANG", (420, 820 + 36 * line), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (170, 60, 20), 2)
    assert _remove_colored_stamp_ink(image) is None
