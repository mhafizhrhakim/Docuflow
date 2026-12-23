"""v2.38 "Pilih area tabel": a table from the words inside a box.

All names and numbers are invented.
"""
from __future__ import annotations

from types import SimpleNamespace

import fitz

from backend.engine.area_table import build_area_table
from backend.engine.document_parser import _area_selection_words, inspect_pdf


def _line(y, cells, height=10.0):
    """Words of one printed line; cells are (x, text) with one word per token."""
    words = []
    for x, text in cells:
        cursor = x
        for token in text.split():
            width = len(token) * 5.0
            words.append([token, cursor, y, cursor + width, y + height])
            cursor += width + 3.0
    return words


ITEMS = [
    *_line(100, [(60, "No"), (90, "Description"), (260, "Qty"), (300, "Amount")]),
    *_line(116, [(60, "1"), (90, "Sample gasket set"), (260, "2"), (300, "120,000")]),
    *_line(132, [(60, "2"), (90, "Example seal kit"), (260, "4"), (300, "88,500")]),
    *_line(148, [(60, "3"), (90, "Test valve spring"), (260, "1"), (300, "9,900")]),
]
BOX = [50, 95, 360, 160]


def test_columns_drawn_by_the_user_split_the_rows():
    table = build_area_table(ITEMS, BOX, [80, 250, 290], first_row_header=True)

    assert table["headers"] == ["No", "Description", "Qty", "Amount"]
    assert table["rows"] == [
        ["1", "Sample gasket set", "2", "120,000"],
        ["2", "Example seal kit", "4", "88,500"],
        ["3", "Test valve spring", "1", "9,900"],
    ]
    assert table["columns_source"] == "user"
    assert table["detection_strategy"] == "manual_area"
    assert table["is_source_table"] is True
    assert len(table["cell_source_bboxes"]) == 3
    assert all(len(row) == 4 for row in table["cell_source_bboxes"])


def test_columns_are_suggested_from_the_gaps_when_none_are_given():
    table = build_area_table(ITEMS, BOX, None)

    assert table["columns_source"] == "suggested"
    assert table["column_count"] == 4
    assert table["rows"][1] == ["1", "Sample gasket set", "2", "120,000"]
    # Without "first row is header" the header row stays empty.
    assert table["headers"] == ["", "", "", ""]
    assert table["rows"][0] == ["No", "Description", "Qty", "Amount"]


def test_words_outside_the_box_are_ignored():
    outside = [["Total", 60, 200, 85, 210], ["999,999", 300, 200, 335, 210]]
    table = build_area_table(ITEMS + outside, BOX, [80, 250, 290])

    assert all("Total" not in row for row in table["rows"])
    assert table["row_count"] == 4


def test_a_wrapped_description_joins_the_row_above():
    words = [
        *_line(116, [(60, "1"), (90, "Sample gasket set"), (260, "2"), (300, "120,000")]),
        *_line(128, [(90, "for test pump")]),
        *_line(144, [(60, "2"), (90, "Example seal kit"), (260, "4"), (300, "88,500")]),
    ]
    table = build_area_table(words, [50, 110, 360, 160], [80, 250, 290])

    assert table["rows"] == [
        ["1", "Sample gasket set\nfor test pump", "2", "120,000"],
        ["2", "Example seal kit", "4", "88,500"],
    ]


def test_an_empty_box_gives_an_empty_table():
    table = build_area_table(ITEMS, [400, 400, 500, 500], None)

    assert table["rows"] == []
    assert table["row_count"] == 0


def test_ocr_words_follow_the_preview_not_the_levelled_frame():
    # A segment "2 sets" is split into two words, and the shear that levelled
    # the text for extraction is undone (y moves back by k * x).
    page = SimpleNamespace(
        _shear_k=0.01,
        items=[{"text": "2 sets", "x0": 100.0, "y0": 50.0, "x1": 130.0, "y1": 60.0, "confidence": 0.613}, {"text": " ", "x0": 0, "y0": 0, "x1": 1, "y1": 1}],
        perspective_matrix=None,
    )

    words = _area_selection_words(page)

    assert [word[0] for word in words] == ["2", "sets"]
    assert words[0][1] == 100.0 and words[1][3] == 130.0
    assert words[0][2] == round(50.0 + 0.01 * (100.0 + 105.0) / 2, 1)
    # v2.39: the OCR confidence of the segment travels with each word.
    assert words[0][5] == words[1][5] == 0.613


def test_cells_read_with_low_ocr_confidence_are_marked_yellow():
    words = [word + [0.98] for word in ITEMS]
    for word in words:
        if word[0] == "88,500":
            word[5] = 0.52
    table = build_area_table(words, BOX, [80, 250, 290], first_row_header=True)

    assert table["cell_review_flags"][1] == [False, False, False, True]
    assert table["rows_need_review"] == [False, True, False]
    assert table["row_review_reasons"][1] == ["low_ocr_confidence"]
    issue = table["review_issues"][0]
    assert (issue["code"], issue["row_index"], issue["column_index"]) == ("low_ocr_confidence", 1, 3)
    assert issue["source_bbox"] is not None

    # Text from the PDF itself carries no confidence and is never marked.
    plain = build_area_table(ITEMS, BOX, [80, 250, 290], first_row_header=True)
    assert plain["review_issues"] == []
    assert not any(any(row) for row in plain["cell_review_flags"])


def test_every_page_result_carries_ocr_words():
    document = fitz.open()
    page = document.new_page(width=400, height=300)
    page.insert_text((40, 60), "Sample text only", fontsize=11)
    pdf = document.tobytes()
    document.close()

    result = inspect_pdf(pdf, run_ocr=False)

    assert result["pages"][0]["ocr_words"] == []


def test_area_table_route_needs_a_session_and_builds_the_table(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    payload = {"words": ITEMS, "bbox": BOX, "columns": [80, 250, 290], "first_row_header": True}

    assert client.post("/api/documents/area-table", json=payload).status_code in {401, 403}

    response = client.post("/api/documents/area-table", json=payload, headers=csrf)
    assert response.status_code == 200, response.text
    assert response.json()["rows"][0] == ["1", "Sample gasket set", "2", "120,000"]

    tiny = client.post("/api/documents/area-table", json={**payload, "bbox": [10, 10, 11, 11]}, headers=csrf)
    assert tiny.status_code == 400
    broken = client.post("/api/documents/area-table", json={**payload, "words": "nope"}, headers=csrf)
    assert broken.status_code == 400
