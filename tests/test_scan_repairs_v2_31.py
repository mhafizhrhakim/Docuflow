"""v2.31: scan repairs found with the OCR stress matrix (fictional data only)."""
from __future__ import annotations

import copy

import numpy as np
import cv2
from types import SimpleNamespace

from backend.engine.table_extraction.geometry_extraction import (
    _is_full_item_row,
    _is_number_glued_identifier,
)
from backend.engine.table_extraction.pipeline import _has_glyph_ink, _is_row_number_sequence
from backend.engine.table_extraction.scan_cell_repairs import (
    normalize_dimension_marks,
    normalize_inch_marks,
    normalize_number_separators,
    split_glued_row_numbers,
)
from backend.engine.table_extractor import (
    _merge_stacked_header_labels,
    _split_header_runs_by_observed_lanes,
)

HEADERS = ["No", "Code", "Description", "Qty", "Unit", "Amount"]
ROWS = [
    ["1", "99000000012", "PAIL GALVANISED 12LTR", "8", "PC", "19.20"],
    ["2 99000000027", "", "HULL SURVEY KIT", "5", "PC", "4.50"],
    ["3", "99000000044", "SCRAPER FLAT 8MM", "12", "PC", "3.36"],
    ["4", "", "MOORING LINE HOLDER", "4", "PC", "50.00"],
]


def _table(rows):
    return {
        "headers": list(HEADERS),
        "rows": copy.deepcopy(rows),
        "cell_review_flags": [[False] * len(HEADERS) for _ in rows],
        "rows_need_review": [False] * len(rows),
        "row_review_reasons": [[] for _ in rows],
    }


def test_row_number_read_together_with_its_code_is_put_back_in_two_columns():
    table = _table(ROWS)
    assert split_glued_row_numbers(table) == 1
    assert table["rows"][1][:2] == ["2", "99000000027"]
    assert table["rows_need_review"][1] is True
    assert "row_number_split_from_code" in table["row_review_reasons"][1]
    # An empty code cell with nothing to move stays empty.
    assert table["rows"][3][:2] == ["4", ""]


def test_glued_value_that_breaks_the_sequence_or_the_code_shape_is_not_moved():
    rows = copy.deepcopy(ROWS)
    rows[1][0] = "7 99000000027"  # 7 does not fit between 1 and 3
    assert split_glued_row_numbers(_table(rows)) == 0
    rows[1][0] = "2 SEE NOTE"  # not a code like the others
    assert split_glued_row_numbers(_table(rows)) == 0


def test_glued_number_and_code_is_recognised_as_a_row_start():
    assert _is_number_glued_identifier("2 99000000027")
    assert _is_number_glued_identifier("12 BRG-00158")
    assert not _is_number_glued_identifier("2 PC")
    assert not _is_number_glued_identifier("Ordered from catalog")


def test_complete_item_line_without_its_number_is_a_row():
    assert _is_full_item_row(["", "99000000318", "MOORING LINE HOLDER", "4", "PC", "12.50", "0", "50.00"])
    # A wrapped description line or a total line is not.
    assert not _is_full_item_row(["", "", "Ordered from catalog", "", "", "", "", ""])
    assert not _is_full_item_row(["", "", "", "", "", "Total", "", "250.00"])


def test_ocr_multiplication_sign_in_dimensions_is_written_as_x():
    table = {"rows": [["40× 30× 25", "35×25×5", "Cable 4x16 mm", "2 x4", "Box 3 x 4", "30x20 x 15"]]}
    normalize_dimension_marks(table)
    assert table["rows"][0] == [
        "40 x 30 x 25", "35 x 25 x 5", "Cable 4x16 mm", "2 x 4", "Box 3 x 4", "30 x 20 x 15",
    ]


def test_row_number_sequence_detection():
    assert _is_row_number_sequence(["1", "2", "4", "5"])
    assert not _is_row_number_sequence(["1", "3", "2"])
    assert not _is_row_number_sequence(["0.90", "1.20"])


def _page_with(image):
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return SimpleNamespace(
        rect=SimpleNamespace(width=200.0, height=100.0),
        get_table_image_bytes=lambda: encoded.tobytes(),
    )


def test_glyph_ink_sees_a_small_zero_but_not_specks_or_a_rule():
    # 2 px per point.
    image = np.full((200, 400), 235, np.uint8)
    cv2.putText(image, "0", (60, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 20, 2)
    page = _page_with(image)
    assert _has_glyph_ink(page, [25.0, 15.0, 45.0, 35.0])
    specks = np.full((200, 400), 235, np.uint8)
    for x, y in [(110, 40), (130, 52), (150, 47)]:
        specks[y, x] = 30
    assert not _has_glyph_ink(_page_with(specks), [50.0, 15.0, 80.0, 35.0])
    rule = np.full((200, 400), 235, np.uint8)
    rule[:, 300:302] = 20
    assert not _has_glyph_ink(_page_with(rule), [140.0, 20.0, 160.0, 30.0])


def _word(text, x, y, width=None):
    return {"text": text, "x0": x, "x1": x + (width or len(text) * 4.0), "y0": y, "y1": y + 9.0}


def _run(words):
    return {
        "text": " ".join(w["text"] for w in words),
        "x0": words[0]["x0"], "x1": words[-1]["x1"], "y0": words[0]["y0"], "y1": words[0]["y1"],
        "words": words,
    }


def test_two_word_label_is_not_split_by_loosely_aligned_second_words():
    """Blurred scan: "Nama Barang" over descriptions whose second words start
    near "Barang" while other rows run text through that position."""
    header_y = 100.0
    header = {"y": header_y, "x0": 37.0, "x1": 554.0, "runs": [
        _run([_word("No", 37, header_y)]),
        _run([_word("Kode", 68, header_y), _word("Barang", 92, header_y)]),
        _run([_word("Nama", 138, header_y, 22), _word("Barang", 164, header_y, 29)]),
        _run([_word("Qty", 344, header_y)]),
        _run([_word("Jumlah", 524, header_y)]),
    ]}
    names = [("Kabel", 23, "NYY 4x16 mm"), ("Elbow", 21, "galvanis 2 inch"), ("Kuas", 18, "cat 3 inch"),
             ("Thinner", 33, "A 1 liter"), ("Majun", 23, "putih"), ("Lampu", 23, "LED 18 watt"),
             ("Sarung", 26, "tangan katun"), ("Stop", 16, "kontak tanam")]
    lines = []
    for index, (first, width, rest) in enumerate(names):
        y = 120.0 + index * 17.0
        second_x = 139.0 + width + 3.5 + (2.0 if index % 2 else 0.0)
        words = [_word(first, 139.0, y, width)] + [
            _word(part, second_x + 22.0 * k, y, 18.0) for k, part in enumerate(rest.split())
        ]
        lines.append({"y": y, "x0": 38.0, "x1": 554.0, "runs": [
            _run([_word(str(index + 1), 38.0, y, 6.0)]),
            _run([_word(f"BRG-{index:05d}", 68.0, y, 44.0)]),
            _run(words),
            _run([_word(str(10 + index), 349.0, y, 9.0)]),
            _run([_word("640.000", 520.0, y, 30.0)]),
        ]})
    rebuilt = _split_header_runs_by_observed_lanes(header, lines, ocr_page=True)
    labels = [run["text"] for run in rebuilt["runs"]]
    assert "Nama Barang" in labels


def test_first_item_row_close_under_the_header_is_not_a_stacked_label():
    header_y = 100.0
    header = {"y": header_y, "x0": 47.0, "x1": 336.0, "runs": [
        _run([_word("Line", 49, header_y)]), _run([_word("Ordered", 213, header_y)]),
        _run([_word("Delivered", 247, header_y)]), _run([_word("Unit", 281, header_y)]),
    ]}
    data_line = {"y": header_y + 13.0, "x0": 47.0, "x1": 336.0, "runs": [
        _run([_word("70.00", 47, header_y + 13.0)]),
        _run([_word("12.00", 222, header_y + 13.0)]),
        _run([_word("12.00", 255, header_y + 13.0), _word("CAN", 282, header_y + 13.0)]),
    ]}
    headers, _centers, _starts = _merge_stacked_header_labels(
        header, [header, data_line], page_width=595.0, ocr_page=True,
    )
    assert headers == ["Line", "Ordered", "Delivered", "Unit"]


def test_slightly_rotated_header_run_splits_at_the_wide_gap_between_labels():
    header_y = 100.0
    header = {"y": header_y, "x0": 42.0, "x1": 300.0, "runs": [
        # "No" sits a little nearer the Description lane after deskewing.
        _run([_word("Pkg", 42, header_y, 18), _word("No", 62, header_y, 11), _word("Description", 93, header_y, 47)]),
        _run([_word("Qty", 254, header_y, 14)]),
    ]}
    lines = []
    for index in range(6):
        y = 120.0 + 18.0 * index
        lines.append({"y": y, "x0": 48.0, "x1": 270.0, "runs": [
            _run([_word(str(index + 1), 48.0, y, 5.0)]),
            _run([_word("Bearing", 75.0, y, 29.0), _word(f"63{index}9", 107.0, y, 18.0)]),
            _run([_word(str(index + 2), 263.0, y, 5.0)]),
        ]})
    rebuilt = _split_header_runs_by_observed_lanes(header, lines, ocr_page=True)
    assert [run["text"] for run in rebuilt["runs"]] == ["Pkg No", "Description", "Qty"]


def test_degree_sign_after_a_fraction_is_the_inch_mark():
    table = {"rows": [['GREY/BLUE 2- 1/2°CIRX150MTR', 'connection 1/2° NPT', "angle 45°", "temp 0-120 °C", "3/4\" valve"]]}
    normalize_inch_marks(table)
    assert table["rows"][0] == ['GREY/BLUE 2- 1/2"CIRX150MTR', 'connection 1/2" NPT', "angle 45°", "temp 0-120 °C", '3/4" valve']


def test_repeated_code_that_lost_one_digit_is_marked():
    from backend.engine.table_extraction.consistency_checks import check_repeated_codes

    table = {"rows": [
        ["1", "BULB LED E27 15W, Ordered from catalog IMPA: 999001, IMPA no: 99001"],
        ["2", "HAMMER CHIPPING, Ordered from catalog IMPA: 991081, IMPA no: 991081"],
        ["3", "Pipe 10200 and 1020 mm"],
    ]}
    assert check_repeated_codes(table) == 1
    assert table["rows_need_review"][0] is True
    assert not table["rows_need_review"][1]


def test_misread_separator_in_an_amount_follows_the_column_format():
    table = {"rows": [["1", "1,250.00"], ["2", "3.290.40"], ["3", "84.50"], ["4", "12,000.00"]]}
    assert normalize_number_separators(table) == 1
    assert table["rows"][1][1] == "3,290.40"
    assert table["rows_need_review"][1] is True
    indonesian = {"rows": [["1", "1.250.000,00"], ["2", "3,290,40"], ["3", "84,50"], ["4", "7.500,00"]]}
    assert normalize_number_separators(indonesian) == 1
    assert indonesian["rows"][1][1] == "3.290,40"
    # Mixed or unclear columns are left alone.
    mixed = {"rows": [["1", "1,250.00"], ["2", "3.290.40"], ["3", "84,50"], ["4", "7.500,00"]]}
    assert normalize_number_separators(mixed) == 0


def test_a_faulty_refinement_step_is_skipped_not_fatal(caplog):
    from backend.engine.table_extraction.pipeline import _refine

    table = {"rows": [["1", "A"]]}

    def broken(_table):
        raise IndexError("list index out of range")

    assert _refine(table, "broken_step", broken, table) is None
    assert table["rows"] == [["1", "A"]]
    assert table["skipped_refinements"] == ["broken_step"]
    assert "broken_step" in caplog.text


def test_item_row_whose_code_cell_was_empty_is_not_a_parent_heading():
    """v2.31.2: dark copy, item 1's number and code were read as one word, so
    its code cell was empty when parent headings were searched. The item line
    (with its own qty, price and amount) was shown again as a heading row."""
    from backend.engine.table_extractor import _attach_parent_item_context

    table = {
        "column_count": 6,
        "headers": ["No", "Code", "Description", "Qty", "Unit Price", "Amount"],
        "rows": [
            ["1 99000000012", "", "PAIL GALVANISED 12LTR", "8", "2.40", "19.20"],
            ["2", "99000000027", "HULL SURVEY KIT", "5", "0.90", "4.50"],
            ["3", "99000000044", "SCRAPER FLAT 8MM", "12", "0.28", "3.36"],
        ],
        "source_bbox": [40, 140, 520, 300],
        "row_source_bboxes": [[40, 200, 520, 220], [40, 240, 520, 260], [40, 280, 520, 300]],
        "cell_source_bboxes": [
            [[40, y, 55, y + 12], [62, y, 110, y + 12], [150, y, 300, y + 12],
             [330, y, 340, y + 12], [400, y, 420, y + 12], [480, y, 505, y + 12]]
            for y in (204, 244, 284)
        ],
    }

    class FakePage:
        rect = SimpleNamespace(width=560, height=800)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            return [
                (62, 244, 110, 256, "99000000027", 0, 0, 0),
                (62, 284, 110, 296, "99000000044", 0, 0, 1),
            ]

    item_line = {"y": 210, "runs": [
        {"text": "99000000012", "x0": 62, "x1": 110, "y0": 204, "y1": 216},
        {"text": "PAIL GALVANISED 12LTR", "x0": 150, "x1": 260, "y0": 204, "y1": 216},
        {"text": "8", "x0": 330, "x1": 336, "y0": 204, "y1": 216},
        {"text": "2.40", "x0": 400, "x1": 420, "y0": 204, "y1": 216},
        {"text": "19.20", "x0": 480, "x1": 505, "y0": 204, "y1": 216},
    ]}
    _attach_parent_item_context(FakePage(), table, [item_line])
    assert not table.get("parent_item_context")

    # A real heading above the items (no numbers of its own) is still found.
    table["rows"] = [
        ["4.1", "99000000012", "PAIL GALVANISED 12LTR", "8", "2.40", "19.20"],
        ["4.2", "99000000027", "HULL SURVEY KIT", "5", "0.90", "4.50"],
        ["4.3", "99000000044", "SCRAPER FLAT 8MM", "12", "0.28", "3.36"],
    ]
    table.pop("parent_item_context", None)
    FakePage.get_text = staticmethod(lambda _kind, sort=True: [
        (40, 204, 54, 216, "4.1", 0, 0, 0),
        (40, 244, 54, 256, "4.2", 0, 0, 1),
        (40, 284, 54, 296, "4.3", 0, 0, 2),
    ])
    heading = {"y": 180, "runs": [
        {"text": "4", "x0": 40, "x1": 46, "y0": 174, "y1": 186},
        {"text": "DECK STORES GROUP", "x0": 150, "x1": 250, "y0": 174, "y1": 186},
    ]}
    _attach_parent_item_context(FakePage(), table, [heading, item_line])
    assert table["parent_item_context"]["identifier"] == "4"


def test_parent_heading_repeating_an_item_is_dropped_at_the_end():
    from backend.engine.table_extraction.parent_child import drop_parent_context_duplicating_a_row

    table = {
        "rows": [["1", "99000000012", "PAIL GALVANISED 12LTR, Ordered from catalog", "19.20"],
                 ["2", "99000000027", "HULL SURVEY KIT", "4.50"]],
        "parent_item_context": {"identifier": "99000000012", "identifier_column_index": 1,
                                "description": "PAIL GALVANISED 12LTR,", "detail_lines": []},
        "row_parent_links": [{"row_index": 1}],
    }
    assert drop_parent_context_duplicating_a_row(table) is True
    assert table["parent_item_context"] is None and "row_parent_links" not in table
    real = {"rows": table["rows"], "parent_item_context": {"identifier": "4", "identifier_column_index": 0,
                                                           "description": "DECK STORES GROUP"}}
    assert drop_parent_context_duplicating_a_row(real) is False

    heading_only = {"rows": table["rows"], "context_rows": [
        {"type": "parent_item_heading", "text": "1) PAIL GALVANISED 12LTR,\nOrdered from catalog"},
        {"type": "section_context", "text": "SO.NO.SXO-00012345"},
    ]}
    assert drop_parent_context_duplicating_a_row(heading_only) is True
    assert [item["type"] for item in heading_only["context_rows"]] == ["section_context"]
