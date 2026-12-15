"""v2.34: a signature column shows ✓ when signed, empty when not.

OCR reads a handwritten paraf as letters ("WM", "mw"). In a column titled
Paraf / TTD / Tanda tangan / Signature the cell shows ``✓`` when there is ink
in it and stays empty otherwise; what OCR read is kept for the tooltip.
Shaded rows and a signature spilling over from the next row do not count as
a signature. All documents here are fictional and drawn by the test.
"""
from __future__ import annotations

import random

import pymupdf

from backend.engine.table_extraction.signature_cells import (
    SIGNATURE_MARK,
    mark_signature_cells,
    signature_columns,
)

X = [50.0, 90.0, 160.0, 240.0, 310.0]  # Tgl | Masuk | Keterangan | Paraf
ROW_TOP, ROW_HEIGHT = 150.0, 26.0


def _scribble(page, x, y, width, height, rnd):
    shape = page.new_shape()
    points = [pymupdf.Point(x + width * k / 8, y + height * (0.15 + 0.7 * rnd.random())) for k in range(9)]
    for a, b in zip(points, points[1:]):
        shape.draw_line(a, b)
    shape.finish(color=(0.05, 0.05, 0.1), width=1.3)
    shape.commit()


def _page(signed_rows, shaded_rows=(), spill_rows=()):
    """A ruled 4-column page; returns the page and per-cell boxes."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rnd = random.Random(7)
    boxes = []
    for row in range(8):
        y0 = ROW_TOP + row * ROW_HEIGHT
        y1 = y0 + ROW_HEIGHT
        if row in shaded_rows:
            page.draw_rect(pymupdf.Rect(X[0], y0, X[-1], y1), color=None, fill=(0.55, 0.55, 0.55))
        page.insert_text((X[0] + 4, y0 + 17), str(row + 1), fontsize=10)
        if row in signed_rows:
            _scribble(page, X[3] + 4, y0 + 2, X[4] - X[3] - 8, ROW_HEIGHT - 4, rnd)
        if row in spill_rows:
            # A tall signature from this row reaching 8 pt into the next row.
            _scribble(page, X[3] + 4, y0 + 2, X[4] - X[3] - 8, ROW_HEIGHT + 8, rnd)
        boxes.append([[X[c], y0, X[c + 1], y1] for c in range(4)])
    for c in range(5):
        page.draw_line((X[c], ROW_TOP), (X[c], ROW_TOP + 8 * ROW_HEIGHT), width=1.1)
    for r in range(9):
        page.draw_line((X[0], ROW_TOP + r * ROW_HEIGHT), (X[-1], ROW_TOP + r * ROW_HEIGHT), width=1.1)
    return doc, page, boxes


def _table(boxes, paraf_text=None):
    rows = [[str(index + 1), "08.10", "", (paraf_text or {}).get(index, "")] for index in range(len(boxes))]
    return {
        "headers": ["Tgl", "Masuk", "Keterangan", "Paraf"],
        "rows": rows,
        "cell_source_bboxes": boxes,
        "rows_need_review": [False] * len(rows),
        "row_review_reasons": [[] for _ in rows],
        "cell_review_flags": [[False] * 4 for _ in rows],
        "review_issues": [],
    }


class _OcrPage:
    """The OCR page proxy keeps the PyMuPDF page as ``_page``."""

    def __init__(self, page):
        self._page = page
        self.rect = page.rect
        self.ocr_word_count = 10


def test_signature_headers_are_recognised_and_names_columns_are_not():
    table = {"headers": ["Tgl", "Paraf", "TTD", "Tanda Tangan", "Signature", "Paraf Atasan", "Diketahui oleh", "Disetujui oleh", "Nama", "Signed by", "T.T.D."]}
    assert signature_columns(table) == [1, 2, 3, 4, 5, 10]


def test_ocr_letters_become_a_tick_and_empty_cells_stay_empty():
    _doc, page, boxes = _page(signed_rows={0, 1, 3, 6})
    table = _table(boxes, paraf_text={0: "WM", 1: "mw", 6: "Ww"})
    table["cell_review_flags"][0][3] = True
    table["rows_need_review"][0] = True
    table["row_review_reasons"][0] = ["low_ocr_confidence"]
    table["review_issues"] = [
        {"code": "low_ocr_confidence", "row_index": 0, "column_index": 3, "message": "Confidence OCR sel ini 54%"},
        {"code": "possible_missing_numeric_cell", "row_index": 2, "column_index": 1, "message": "kosong"},
    ]
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    paraf = [row[3] for row in table["rows"]]
    assert paraf == [SIGNATURE_MARK, SIGNATURE_MARK, "", SIGNATURE_MARK, "", "", SIGNATURE_MARK, ""]
    assert table["signature_columns"] == [3]
    assert table["signature_cell_text"] == {"0:3": "WM", "1:3": "mw", "6:3": "Ww"}
    # The OCR confidence warning described the scribble: it is gone, the
    # unrelated warning on another row stays.
    assert [issue["code"] for issue in table["review_issues"]] == ["possible_missing_numeric_cell"]
    assert table["cell_review_flags"][0][3] is False
    assert table["rows_need_review"][0] is False
    # Other columns are untouched.
    assert [row[1] for row in table["rows"]] == ["08.10"] * 8


def test_shaded_rows_and_spill_from_the_row_above_are_not_signatures():
    _doc, page, boxes = _page(signed_rows={0}, shaded_rows={4, 5}, spill_rows={2})
    table = _table(boxes, paraf_text={4: "M"})  # OCR noise read in a shaded row
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    paraf = [row[3] for row in table["rows"]]
    assert paraf[0] == SIGNATURE_MARK
    assert paraf[2] == SIGNATURE_MARK
    assert paraf[3] == "", "8 pt of the row-2 signature reaching into row 3 is not a signature"
    assert paraf[4] == "" and paraf[5] == "", "grey shading is not ink"
    assert table["signature_cell_text"] == {"4:3": "M"}


def test_digital_typed_values_are_kept_and_drawn_signatures_get_a_tick():
    _doc, page, boxes = _page(signed_rows={1})
    table = _table(boxes, paraf_text={0: "Budi"})
    mark_signature_cells(page, table, ocr_page=False)
    paraf = [row[3] for row in table["rows"]]
    assert paraf[0] == "Budi"
    assert paraf[1] == SIGNATURE_MARK
    assert paraf[2] == ""
    assert "signature_cell_text" not in table


def test_no_signature_column_changes_nothing():
    _doc, page, boxes = _page(signed_rows={0})
    table = _table(boxes, paraf_text={0: "WM"})
    table["headers"] = ["Tgl", "Masuk", "Keterangan", "Diketahui oleh"]
    before = [list(row) for row in table["rows"]]
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    assert table["rows"] == before
    assert "signature_columns" not in table


def test_without_cell_geometry_ocr_text_is_the_only_evidence():
    table = _table([[None] * 4 for _ in range(3)], paraf_text={0: "WM"})
    table["cell_source_bboxes"] = []
    mark_signature_cells(object(), table, ocr_page=True)
    assert [row[3] for row in table["rows"]] == [SIGNATURE_MARK, "", ""]


def test_scribble_word_evidence_is_emptied_but_stays_a_mapping():
    """The correction-suggestion API takes one mapping per cell (v2.34)."""
    _doc, page, boxes = _page(signed_rows={0})
    table = _table(boxes, paraf_text={0: "WM"})
    table["cell_word_evidence"] = [[{"raw_text": "x", "words": [{"text": "x"}]} for _ in range(4)] for _ in range(8)]
    table["cell_word_evidence"][0][3] = {"raw_text": "WM", "words": [{"text": "WM", "confidence": 0.5}], "source_bbox": boxes[0][3]}
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    evidence = table["cell_word_evidence"]
    assert all(isinstance(cell, dict) for row in evidence for cell in row)
    assert evidence[0][3]["raw_text"] == "" and evidence[0][3]["words"] == []
    assert evidence[0][3]["source_bbox"] == boxes[0][3]
    assert evidence[0][0]["raw_text"] == "x"
