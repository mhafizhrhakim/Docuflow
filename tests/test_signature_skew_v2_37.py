"""v2.37: the Paraf column on a tilted scan.

OCR's cell boxes are level, but the printed rules of a tilted scan are not:
at the right edge of a wide timesheet the box can sit most of a row away from
the cell it names. A row rule then runs through the box's middle band and
looked like a signature, and a signature could be credited to the row next to
it. The measured band now follows the rules themselves, anchored on the row's
first cell. All documents here are fictional and drawn by the test.
"""
from __future__ import annotations

import math
import random

import pymupdf
import pytest

from backend.engine.table_extraction.signature_cells import SIGNATURE_MARK, mark_signature_cells

X = [50.0, 90.0, 250.0, 420.0, 540.0]  # Tgl | Masuk | Keterangan | Paraf
ROW_TOP, ROW_HEIGHT, ROWS = 150.0, 24.0, 12


def _tilted_page(angle_degrees: float, signed_rows: set[int]):
    """Rules and signatures tilted about the table's left edge; boxes stay level."""
    slope = math.tan(math.radians(angle_degrees))
    lift = lambda x: (x - X[0]) * slope  # noqa: E731
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rnd = random.Random(11)
    boxes = []
    for row in range(ROWS):
        y0 = ROW_TOP + row * ROW_HEIGHT
        page.insert_text((X[0] + 4, y0 + 16), str(row + 1), fontsize=10)
        if row in signed_rows:
            shape = page.new_shape()
            points = []
            for k in range(9):
                x = X[3] + 10 + (X[4] - X[3] - 20) * k / 8
                points.append(pymupdf.Point(x, y0 + lift(x) + ROW_HEIGHT * (0.2 + 0.6 * rnd.random())))
            for a, b in zip(points, points[1:]):
                shape.draw_line(a, b)
            shape.finish(color=(0.05, 0.05, 0.1), width=1.3)
            shape.commit()
        boxes.append([[X[c], y0, X[c + 1], y0 + ROW_HEIGHT] for c in range(4)])
    for r in range(ROWS + 1):
        y = ROW_TOP + r * ROW_HEIGHT
        page.draw_line((X[0], y), (X[-1], y + lift(X[-1])), width=0.8)
    for x in X:
        page.draw_line((x, ROW_TOP + lift(x)), (x, ROW_TOP + ROWS * ROW_HEIGHT + lift(x)), width=0.8)
    return doc, page, boxes


class _OcrPage:
    def __init__(self, page):
        self._page = page
        self.rect = page.rect
        self.ocr_word_count = 10


def _table(boxes):
    rows = [[str(index + 1), "08.10", "", "mw"] for index in range(len(boxes))]
    return {
        "headers": ["Tgl", "Masuk", "Keterangan", "Paraf"],
        "rows": rows,
        "cell_source_bboxes": boxes,
        "rows_need_review": [False] * len(rows),
        "row_review_reasons": [[] for _ in rows],
        "cell_review_flags": [[False] * 4 for _ in rows],
        "review_issues": [],
    }


@pytest.mark.parametrize("angle", [-3.0, -1.5, 1.0, 2.5])
def test_tilted_rules_are_not_signatures_and_signatures_stay_in_their_row(angle):
    signed = {1, 2, 5, 8, 9}
    doc, page, boxes = _tilted_page(angle, signed)
    table = _table(boxes)
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    marks = {index for index, row in enumerate(table["rows"]) if row[3] == SIGNATURE_MARK}
    assert marks == signed
    doc.close()


def test_level_page_is_measured_as_before():
    doc, page, boxes = _tilted_page(0.0, {0, 3, 4})
    table = _table(boxes)
    mark_signature_cells(_OcrPage(page), table, ocr_page=True)
    assert [row[3] for row in table["rows"]][:6] == [SIGNATURE_MARK, "", "", SIGNATURE_MARK, SIGNATURE_MARK, ""]
    doc.close()
