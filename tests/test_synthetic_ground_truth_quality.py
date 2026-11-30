"""Ground-truth regression tests using synthetic PDFs generated from scratch.

These tests intentionally avoid customer/official PDFs and assert extracted cell
content, not merely table/row counts. The raster-only case validates routing with
OCR disabled; OCR transcription accuracy requires a separately pinned model run.
"""
from __future__ import annotations

import pymupdf

from backend.engine.document_parser import inspect_pdf


def _draw_table(page, x, y, widths, rows, *, row_height=25, ruled=True):
    x_positions = [x]
    for width in widths:
        x_positions.append(x_positions[-1] + width)
    y_positions = [y + index * row_height for index in range(len(rows) + 1)]

    if ruled:
        shape = page.new_shape()
        for x_pos in x_positions:
            shape.draw_line((x_pos, y_positions[0]), (x_pos, y_positions[-1]))
        for y_pos in y_positions:
            shape.draw_line((x_positions[0], y_pos), (x_positions[-1], y_pos))
        shape.finish(color=(0, 0, 0), width=0.6)
        shape.commit()

    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            page.insert_text(
                (x_positions[column_index] + 4, y_positions[row_index] + 16),
                str(value), fontsize=8, fontname="helv",
            )


def _new_page(document, title):
    page = document.new_page(width=595, height=842)
    page.insert_text((42, 38), title, fontsize=13, fontname="helv")
    return page


def _extract(pdf_bytes: bytes):
    result = inspect_pdf(pdf_bytes, run_ocr=False)
    assert result.get("table_extraction_status") == "completed"
    return result


def test_synthetic_ruled_table_matches_every_ground_truth_cell():
    expected_headers = ["No", "Description", "Qty", "Unit", "Amount"]
    expected_rows = [
        ["1", "Valve assembly", "2", "PCS", "125.00"],
        ["2", "Pressure gauge", "4", "PCS", "80.50"],
        ["3", "Filter element", "1", "SET", "42.75"],
    ]
    document = pymupdf.open()
    page = _new_page(document, "Synthetic ruled invoice")
    _draw_table(page, 42, 90, [40, 210, 65, 75, 90], [expected_headers, *expected_rows])
    payload = document.tobytes()
    document.close()

    result = _extract(payload)
    tables = result["pages"][0]["tables"]
    assert len(tables) == 1
    assert tables[0]["headers"] == expected_headers
    assert tables[0]["rows"] == expected_rows


def test_synthetic_borderless_table_matches_every_ground_truth_cell():
    expected_headers = ["Item", "Description", "Qty", "Amount"]
    expected_rows = [
        ["A-01", "Hydraulic pump", "2", "1,250.00"],
        ["A-02", "Seal kit", "5", "75.25"],
        ["A-03", "Bearing set", "3", "90.00"],
    ]
    document = pymupdf.open()
    page = _new_page(document, "Synthetic borderless invoice")
    _draw_table(page, 42, 90, [45, 210, 70, 85], [expected_headers, *expected_rows], ruled=False)
    payload = document.tobytes()
    document.close()

    result = _extract(payload)
    tables = result["pages"][0]["tables"]
    assert len(tables) == 1
    assert tables[0]["headers"] == expected_headers
    assert tables[0]["rows"] == expected_rows


def test_synthetic_multiple_tables_on_one_page_remain_separate():
    first = (["No", "Part", "Qty", "Price"], [
        ["1", "Bolt M8", "100", "0.15"],
        ["2", "Nut M8", "100", "0.10"],
    ])
    second = (["No", "Service", "Hours", "Rate"], [
        ["1", "Inspection", "2", "45.00"],
        ["2", "Testing", "3", "60.00"],
    ])
    document = pymupdf.open()
    page = _new_page(document, "Synthetic multi-table page")
    _draw_table(page, 42, 90, [45, 210, 70, 85], [first[0], *first[1]])
    _draw_table(page, 42, 260, [45, 210, 70, 85], [second[0], *second[1]])
    payload = document.tobytes()
    document.close()

    result = _extract(payload)
    tables = result["pages"][0]["tables"]
    assert len(tables) == 2
    assert [(table["headers"], table["rows"]) for table in tables] == [first, second]


def test_synthetic_continuation_pages_preserve_each_pages_exact_rows():
    expected = [
        (["No", "Description", "Qty", "Unit", "Amount"], [
            ["1", "Cable assembly", "4", "PCS", "20.00"],
            ["2", "Junction box", "2", "PCS", "32.00"],
        ]),
        (["No", "Description", "Qty", "Unit", "Amount"], [
            ["3", "Terminal block", "8", "PCS", "12.00"],
            ["4", "Cable gland", "6", "PCS", "8.50"],
        ]),
    ]
    document = pymupdf.open()
    for index, (headers, rows) in enumerate(expected, start=1):
        page = _new_page(document, f"Synthetic continuation page {index}")
        _draw_table(page, 42, 90, [40, 210, 65, 75, 90], [headers, *rows])
    payload = document.tobytes()
    document.close()

    result = _extract(payload)
    assert len(result["pages"]) == 2
    for page, (headers, rows) in zip(result["pages"], expected, strict=True):
        assert len(page["tables"]) == 1
        assert page["tables"][0]["headers"] == headers
        assert page["tables"][0]["rows"] == rows


def test_synthetic_page_without_a_table_is_not_fabricated_as_a_table():
    document = pymupdf.open()
    page = _new_page(document, "Synthetic no-table page")
    page.insert_text((42, 100), "This page intentionally contains no table.", fontsize=11)
    payload = document.tobytes()
    document.close()

    result = _extract(payload)
    assert result["pages"][0]["tables"] == []
    assert result["pages"][0]["table_extraction_status"] == "no_table_detected"


def test_synthetic_raster_only_page_is_left_pending_when_ocr_is_disabled():
    source = pymupdf.open()
    source_page = _new_page(source, "Synthetic raster-only page")
    _draw_table(source_page, 42, 90, [40, 210, 65, 75, 90], [
        ["No", "Description", "Qty", "Unit", "Amount"],
        ["1", "Scanned item", "3", "PCS", "15.00"],
    ])
    pixmap = source_page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)

    target = pymupdf.open()
    target_page = target.new_page(width=595, height=842)
    target_page.insert_image(target_page.rect, stream=pixmap.tobytes("png"))
    payload = target.tobytes()
    source.close()
    target.close()

    result = inspect_pdf(payload, run_ocr=False)
    page = result["pages"][0]
    assert page["source_candidate"] in {"scan_candidate", "scan_with_text_layer"}
    assert page["ocr_applied"] is False
    assert page["table_extraction_status"] in {"ocr_pending", "no_table_detected"}
