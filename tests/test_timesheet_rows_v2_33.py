"""v2.33: numbered rows are never glued together or dropped.

A timesheet (formulir lembur) has one printed row per day. Days off are
shaded and empty except for their number, some rows hold only "x" marks, and
a "Jumlah Lembur :" footer closes the grid. Before v2.33 the empty rows were
dropped or their numbers were glued onto the row above ("20 / 21 / 22"), and
rows with few filled cells vanished. All documents here are fictional.
"""
from __future__ import annotations

import io

import pymupdf
import pytest

from backend.engine.table_extraction.geometry_extraction import _with_number_only_rows
from backend.engine.table_extraction.native_detector import _numbered_rows_in_sequence
from backend.engine.table_extraction.ocr_raster_detector import _partition_merges_numbered_rows
from backend.engine.table_extraction.text_utils import next_in_sequence, row_number_value

COLUMNS = ["Tgl", "Masuk", "Pulang", "Keterangan", "Paraf", "Diketahui", "Disetujui"]


def _timesheet_pdf(gray: float = 0.75) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    x0, y0, row_height = 50.0, 120.0, 26.0
    widths = [38, 70, 70, 120, 64, 70, 70]
    xs = [x0]
    for width in widths:
        xs.append(xs[-1] + width)
    page.insert_text((x0, 80), "FORMULIR LEMBUR KARYAWAN", fontsize=13)
    for index, name in enumerate(COLUMNS):
        page.insert_text((xs[index] + 4, y0 + 18), name, fontsize=9)
    y = y0 + 30
    ys = [y0, y]
    for day in range(1, 16):
        if day in (6, 7):
            page.draw_rect(pymupdf.Rect(xs[0], y, xs[-1], y + row_height), color=None, fill=(gray, gray, gray))
        page.insert_text((xs[0] + 6, y + 17), str(day), fontsize=10)
        if day == 3:
            page.insert_text((xs[1] + 8, y + 17), "x", fontsize=10)
            page.insert_text((xs[2] + 8, y + 17), "x", fontsize=10)
            page.insert_text((xs[3] + 6, y + 17), "Izin Sakit", fontsize=10)
        elif day not in (6, 7, 14, 15):
            page.insert_text((xs[1] + 8, y + 17), f"08.{10 + day:02d}", fontsize=10)
            page.insert_text((xs[2] + 8, y + 17), f"19.{20 + day:02d}", fontsize=10)
        y += row_height
        ys.append(y)
    page.insert_text((xs[3] + 4, y + 16), "Jumlah Lembur :", fontsize=9)
    ys.append(y + 2 * row_height)
    for line_y in ys:
        page.draw_line((xs[0], line_y), (xs[-1], line_y), width=1.0)
    for line_x in xs:
        page.draw_line((line_x, y0), (line_x, ys[-1]), width=1.0)
    return doc.tobytes()


def _main_table(result: dict) -> dict:
    tables = result["pages"][0]["tables"]
    return max(tables, key=lambda table: len(table.get("rows") or []))


def test_row_number_helpers() -> None:
    assert row_number_value("21") == 21
    assert row_number_value("21.") == 21
    assert row_number_value("(7)") == 7
    assert row_number_value("21 22") is None
    assert row_number_value("A-01") is None
    assert next_in_sequence(20, 21)
    assert next_in_sequence(31, 1) and next_in_sequence(28, 1)
    assert not next_in_sequence(20, 22)


def test_sparse_and_empty_rows_follow_the_numbering() -> None:
    kept = [["16", "08.1", "19.2"], ["17", "08.1", "19.2"], ["20", "08.1", "19.2"], ["23", "08.1", "19.2"]]
    kept_index = [1, 2, 5, 8]
    sparse = [
        (3, ["18", "", ""], None, ["18", "", ""]),
        (4, ["19", "", ""], None, ["19", "", ""]),
        (6, ["21", "", ""], None, ["21", "", ""]),
        (("empty_band", 0), ["", "", ""], None, ["", "", ""]),  # 22, number unread
    ]
    order = {("empty_band", 0): 6.5}
    assert _numbered_rows_in_sequence(kept, kept_index, sparse, order) == {3, 4, 6, ("empty_band", 0)}


def test_misread_number_still_fills_its_place() -> None:
    kept = [["20", "a", "b"], ["23", "a", "b"], ["24", "a", "b"]]
    sparse = [(2, ["2", "", ""], None, ["2", "", ""]), (3, ["22", "", ""], None, ["22", "", ""])]
    # "2" (misread 21) and 22 sit exactly in the gap between 20 and 23.
    assert _numbered_rows_in_sequence(kept, [1, 4, 5], sparse) == {2, 3}


def test_numbers_that_do_not_fit_are_not_rows() -> None:
    kept = [["20", "a", "b"], ["21", "a", "b"], ["22", "a", "b"]]
    # "21" again below 21: not the next number, and nothing leaves room for it.
    assert _numbered_rows_in_sequence(kept, [1, 2, 4], [(3, ["21", "", ""], None, ["21", "", ""])]) == set()
    # A table whose item rows carry no numbers (the grid is offset from the
    # print) must not gain one row per stray number.
    unnumbered = [["", "GUAVA", "400"], ["", "FISH", "1"], ["", "RICE", "5"]]
    sparse = [(2, ["1", "", ""], None, ["1", "", ""]), (4, ["2", "", ""], None, ["2", "", ""])]
    assert _numbered_rows_in_sequence(unnumbered, [1, 3, 5], sparse) == set()


def test_text_baseline_rows_may_not_join_numbered_printed_rows() -> None:
    page_rect = pymupdf.Rect(0, 0, 100, 100)
    words = [(2, 10, 6, 14, "18"), (2, 20, 6, 24, "19"), (2, 30, 6, 34, "20")]
    raster = [0.0, 17.0, 27.0, 40.0]  # one printed row per number
    inferred = [0.0, 40.0]            # one text row for all three
    assert _partition_merges_numbered_rows(words, page_rect, (0, 0, 100, 100), [0.0, 10.0, 100.0], raster, inferred, 1.0, 1.0)
    assert not _partition_merges_numbered_rows(words, page_rect, (0, 0, 100, 100), [0.0, 10.0, 100.0], raster, raster, 1.0, 1.0)


def _line(y: float, *texts: tuple[float, str]) -> dict:
    return {"y": y, "runs": [{"x0": x, "x1": x + 10, "y0": y - 4, "y1": y + 4, "text": text} for x, text in texts]}


def _anchor(y: float, number: str) -> dict:
    line = _line(y, (10, number), (60, "08.10"))
    return {"y": y, "line": line, "cells": [[line["runs"][0]], [line["runs"][1]]]}


def _number_only(y: float, number: str) -> dict:
    line = _line(y, (10, number))
    return {"y": y, "line": line, "cells": [[line["runs"][0]], []], "number_only": True}


def test_empty_numbered_row_becomes_its_own_row() -> None:
    anchors = [_anchor(100, "1"), _anchor(126, "2"), _anchor(204, "5")]
    candidates = [_number_only(152, "3"), _number_only(178, "4")]
    lines = [item["line"] for item in anchors + candidates]
    result = _with_number_only_rows(anchors, candidates, lines, 2)
    assert [item["cells"][0][0]["text"] for item in result] == ["1", "2", "3", "4", "5"]


def test_number_with_text_beside_or_half_a_row_away_stays_glued() -> None:
    anchors = [_anchor(100, "1"), _anchor(126, "2"), _anchor(178, "4")]
    # "3" centred between two description lines of its own tall row.
    centred = _number_only(152, "3")
    lines = [item["line"] for item in anchors] + [centred["line"], _line(146, (60, "long text")), _line(158, (60, "wraps"))]
    assert len(_with_number_only_rows(anchors, [centred], lines, 2)) == 3
    # "3" printed half a row below item 2 (offset print).
    offset = _number_only(139, "3")
    lines = [item["line"] for item in anchors] + [offset["line"]]
    assert len(_with_number_only_rows(anchors, [offset], lines, 2)) == 3


def test_digital_timesheet_keeps_every_day_row(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import inspect_pdf

    table = _main_table(inspect_pdf(_timesheet_pdf(), run_ocr=False))
    rows = table["rows"]
    assert [row[0] for row in rows] == [str(day) for day in range(1, 16)]
    assert rows[2][:4] == ["3", "x", "x", "Izin Sakit"]
    assert all("Jumlah" not in " ".join(row) for row in rows)


@pytest.mark.skipif(
    not __import__("backend.engine.ocr_adapter", fromlist=["ocr_dependencies_available"]).ocr_dependencies_available(),
    reason="RapidOCR + ONNX Runtime are not installed",
)
def test_scanned_timesheet_keeps_every_day_row_unmerged(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import inspect_pdf

    source = pymupdf.open(stream=_timesheet_pdf(gray=0.7), filetype="pdf")
    pixmap = source[0].get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    scan = pymupdf.open()
    page = scan.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=io.BytesIO(pixmap.tobytes("png")).getvalue())
    table = _main_table(inspect_pdf(scan.tobytes(), run_ocr=True))
    first = [str(row[0]).strip() for row in table["rows"]]
    assert len(first) == 15
    # Never two numbers in one cell; a shaded number OCR cannot read stays
    # an empty cell in its own row.
    assert all(len(value.split()) <= 1 for value in first)
    assert [value for value in first if value] == [str(day) for day in range(1, 16) if str(day) in first]
