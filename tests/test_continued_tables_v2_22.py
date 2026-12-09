"""v2.22: long scanned lists that run over many pages.

Covers the four engine changes made for the delivery-note complaint:
two readings of one table where one silently lost rows, a data row read as a
continuation page's header, continued tables linked as one table, one-letter
OCR misreadings in short label columns, and spaces restored inside glued
OCR words. All data is invented.
"""
from __future__ import annotations

import cv2
import numpy as np

from backend.engine import document_parser as dp
from backend.engine import ocr_adapter as oa
from backend.engine.table_extraction.column_vocabulary import correct_ocr_column_vocabulary
from backend.engine.table_extraction.ocr_raster_detector import (
    _merge_ocr_raster_grid_tables,
    _row_superset_winner,
)

HEADERS = ["Line No.", "Item", "Weight", "Unit", "Packaging", "Quantity"]


def _rows(first, count):
    units = [("1", "KG", "PACK"), ("500", "GM", "PIECE"), ("1", "LTR", "PIECE")]
    rows = []
    for offset in range(count):
        weight, unit, pack = units[offset % 3]
        rows.append([str(first + offset), f"ITEM {first + offset}", weight, unit, pack, str(5 + offset)])
    return rows


def _table(rows, *, headers=None, bbox=(80, 90, 560, 760), strategy="ocr_raster_grid", **extra):
    headers = headers if headers is not None else [""] * 6
    return {
        "table_index": 1, "table_role": "line_items", "is_data_table": True,
        "detection_strategy": strategy, "headers": list(headers), "column_count": 6,
        "rows": [list(row) for row in rows], "row_count": len(rows),
        "source_bbox": list(bbox), **extra,
    }


# -- two readings of one region ------------------------------------------------

def test_the_reading_that_keeps_every_row_wins():
    full = _table(_rows(86, 46), bbox=(80, 96, 560, 752))
    partial = _table(_rows(106, 26), bbox=(80, 380, 560, 752), strategy="ocr_repeated_row_geometry")
    assert _row_superset_winner(partial, full) == "right"
    merged = _merge_ocr_raster_grid_tables([partial], [full])
    assert [len(table["rows"]) for table in merged] == [46]


def test_rows_lost_by_the_grid_keep_the_fuller_text_reading():
    grid = _table(_rows(85, 44), bbox=(80, 113, 560, 737))
    text_reading = _table(_rows(83, 46), bbox=(80, 83, 560, 739), strategy="ocr_repeated_row_geometry")
    merged = _merge_ocr_raster_grid_tables([text_reading], [grid])
    assert [table["rows"][0][0] for table in merged] == ["83"]


def test_different_rows_are_not_a_superset():
    left = _table(_rows(1, 20))
    right = _table(_rows(300, 30))
    assert _row_superset_winner(left, right) is None


# -- a data row read as the header of a continuation page ----------------------

def _pages(second_headers, second_rows, *, second_top=90.0):
    first = _table(_rows(1, 40), headers=HEADERS)
    second = _table(second_rows, headers=second_headers, bbox=(80, second_top, 560, 760),
                    header_source_bbox=[80, second_top, 560, second_top + 7])
    return [
        {"page_number": 1, "_page_height": 842.0, "tables": [first]},
        {"page_number": 2, "_page_height": 842.0, "tables": [second]},
    ]


def test_a_data_row_taken_as_header_gets_the_previous_header_back():
    pages = _pages(["", "BROWNSUGAR", "", "NO", "PACK", "25"], _rows(41, 40))
    dp._inherit_continuation_table_headers(pages)
    table = pages[1]["tables"][0]
    assert table["headers"] == HEADERS
    assert table["header_inherited"] is True
    context = table["context_rows"][0]
    assert context["text"] == "BROWNSUGAR | NO | PACK | 25" and context["review_required"] is True
    assert any(issue["code"] == "header_read_from_data_row" for issue in table["review_issues"])


def test_a_real_header_on_the_continuation_page_is_kept():
    own = ["No.", "Description", "Wt", "UOM", "Pack", "Qty"]
    pages = _pages(own, _rows(41, 40))
    dp._inherit_continuation_table_headers(pages)
    assert pages[1]["tables"][0]["headers"] == own


def test_a_table_lower_on_the_page_is_not_a_continuation():
    pages = _pages(["", "BROWNSUGAR", "", "NO", "PACK", "25"], _rows(41, 20), second_top=500.0)
    dp._inherit_continuation_table_headers(pages)
    assert pages[1]["tables"][0]["headers"][1] == "BROWNSUGAR"


# -- continued tables linked as one table ---------------------------------------

def test_tables_continuing_over_pages_form_one_group():
    pages = [{"page_number": 1, "_page_height": 842.0, "tables": [_table(_rows(1, 30), headers=HEADERS)]}]
    for number, first in ((2, 31), (3, 77)):
        pages.append({"page_number": number, "_page_height": 842.0, "tables": [_table(_rows(first, 46))]})
    dp._inherit_continuation_table_headers(pages)
    dp._link_continued_tables(pages)
    groups = [page["tables"][0]["continuation_group"] for page in pages]
    assert {group["id"] for group in groups} == {"lanjutan-1-1"}
    assert [group["position"] for group in groups] == [0, 1, 2]
    assert groups[0]["pages"] == [1, 2, 3] and groups[0]["total_rows"] == 122


def test_a_different_table_breaks_the_chain():
    other = ["Code", "Name", "Price"]
    pages = [
        {"page_number": 1, "_page_height": 842.0, "tables": [_table(_rows(1, 30), headers=HEADERS)]},
        {"page_number": 2, "_page_height": 842.0, "tables": [{**_table([["A", "B", "1"]] * 5, headers=other), "column_count": 3}]},
    ]
    dp._inherit_continuation_table_headers(pages)
    dp._link_continued_tables(pages)
    assert all("continuation_group" not in page["tables"][0] for page in pages)


def test_a_summary_table_after_the_list_ends_the_chain_on_that_page():
    pages = [
        {"page_number": 1, "_page_height": 842.0, "tables": [_table(_rows(1, 30), headers=HEADERS)]},
        {"page_number": 2, "_page_height": 842.0, "tables": [
            _table(_rows(31, 10)),
            {**_table([["Total", "", "", "", "", "99"]], headers=["", "", "", "", "", ""]), "table_index": 2,
             "source_bbox": [80, 600, 560, 640]},
        ]},
    ]
    dp._inherit_continuation_table_headers(pages)
    dp._link_continued_tables(pages)
    assert pages[1]["tables"][0]["continuation_group"]["position"] == 1
    assert "continuation_group" not in pages[1]["tables"][1]


# -- short label columns ----------------------------------------------------------

def test_one_letter_misreadings_follow_the_column_vocabulary():
    rows = _rows(1, 30)
    rows[3][4], rows[7][3], rows[9][4] = "PAOK", "Ke", "PIECE."
    table = _table(rows)
    assert correct_ocr_column_vocabulary(table) == 3
    assert (table["rows"][3][4], table["rows"][7][3], table["rows"][9][4]) == ("PACK", "KG", "PIECE")
    codes = [issue["code"] for issue in table["review_issues"]]
    assert codes.count("ocr_column_vocabulary_normalized") == 3
    assert table["cell_review_flags"][3][4] is True


def test_real_variants_and_numbers_are_left_alone():
    rows = _rows(1, 30)
    rows[2][3] = "GMS"   # one added letter: a different, real unit
    rows[4][2] = "400"   # numbers differ legitimately
    table = _table(rows)
    assert correct_ocr_column_vocabulary(table) == 0
    assert table["rows"][2][3] == "GMS" and table["rows"][4][2] == "400"


def test_a_real_unit_code_one_letter_away_is_kept_as_read():
    # v2.26: "PR" (pair) among many "PC" is a different unit, not a misreading.
    rows = [[str(n), f"ITEM {n}", "PC", "1"] for n in range(1, 11)]
    rows[7][2] = "PR"
    rows[4][2] = "PG"   # not a unit code: still an OCR misreading of "PC"
    table = _table(rows)
    table["column_count"] = 4
    assert correct_ocr_column_vocabulary(table) == 1
    assert table["rows"][7][2] == "PR"
    assert table["rows"][4][2] == "PC"
    assert [issue["raw_text"] for issue in table["review_issues"]] == ["PG"]


# -- spaces restored inside glued OCR words ---------------------------------------

def _word_image(tmp_path, parts, gap):
    canvas = np.full((60, 600), 255, np.uint8)
    x = 10
    boxes = []
    for part in parts:
        cv2.putText(canvas, part, (x, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
        width = cv2.getTextSize(part, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0][0]
        boxes.append((x, x + width))
        x += width + gap
    path = tmp_path / "words.png"
    cv2.imwrite(str(path), canvas)
    return path, (10, 14, x - gap, 48)


def _entry(text, box):
    x0, y0, x1, y1 = box
    return {"text": text, "raw_text": text, "confidence": 0.9, "points": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}


def test_a_visible_space_between_dictionary_words_is_restored(tmp_path):
    path, box = _word_image(tmp_path, ["HAMBURGER", "BUN"], gap=14)
    entries = oa._split_glued_words([_entry("HAMBURGERBUN", box)], path)
    assert [entry["text"] for entry in entries] == ["HAMBURGER", "BUN"]
    assert entries[0]["split_from"] == "HAMBURGERBUN"
    assert entries[0]["points"][1][0] <= entries[1]["points"][0][0] + 1


def test_without_a_visible_gap_the_word_is_left_alone(tmp_path):
    path, box = _word_image(tmp_path, ["HAMBURGERBUN"], gap=0)
    entries = oa._split_glued_words([_entry("HAMBURGERBUN", box)], path)
    assert [entry["text"] for entry in entries] == ["HAMBURGERBUN"]


def test_unknown_words_are_never_split(tmp_path):
    path, box = _word_image(tmp_path, ["SKYFL", "AKESZ"], gap=14)
    entries = oa._split_glued_words([_entry("SKYFLAKESZ", box)], path)
    assert [entry["text"] for entry in entries] == ["SKYFLAKESZ"]


def test_a_dictionary_word_is_never_cut(tmp_path):
    path, box = _word_image(tmp_path, ["COCK", "TAIL"], gap=14)
    entries = oa._split_glued_words([_entry("COCKTAIL", box)], path)
    assert [entry["text"] for entry in entries] == ["COCKTAIL"]
