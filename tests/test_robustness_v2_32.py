"""v2.32: hardening found by the handover audit (fictional data only)."""
from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pymupdf
import pytest
from openpyxl import load_workbook

from backend.engine.render_budget import MAX_RENDER_PIXELS, bounded_dpi, bounded_scale


def test_formula_looking_document_text_is_stored_as_text_in_excel():
    from backend.engine.layout_xlsx import build_layout_workbook

    table = {
        "headers": ["No", "Description", "Amount"],
        "header_cells": [
            {"row": 0, "column": c, "text": t, "colspan": 1, "source_bbox": [40 + 100 * c, 100, 140 + 100 * c, 116]}
            for c, t in enumerate(["No", "Description", "Amount"])
        ],
        "rows": [["1", '=HYPERLINK("http://example.invalid","klik")', "10.00"], ["2", "=1+1", "-5.00"]],
        "cell_source_bboxes": [
            [[40, 116, 140, 132], [140, 116, 240, 132], [240, 116, 340, 132]],
            [[40, 132, 140, 148], [140, 132, 240, 148], [240, 132, 340, 148]],
        ],
        "source_bbox": [40, 100, 340, 148],
    }
    workbook = load_workbook(io.BytesIO(build_layout_workbook({"pages": [{"page_number": 1, "tables": [table]}]})))
    texts = [
        cell for sheet in workbook.worksheets for row in sheet.iter_rows() for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    ]
    assert texts, "the values themselves are kept"
    assert all(cell.data_type == "s" for cell in texts), [(c.coordinate, c.data_type) for c in texts]


def test_render_budget_leaves_normal_pages_alone_and_bounds_huge_ones():
    a4 = pymupdf.Rect(0, 0, 595, 842)
    a0 = pymupdf.Rect(0, 0, 2384, 3370)
    huge = pymupdf.Rect(0, 0, 14400, 14400)
    assert bounded_dpi(a4, 210) == 210
    assert bounded_dpi(a4, 600) == 600
    assert bounded_dpi(a0, 150) == 150
    dpi = bounded_dpi(huge, 150)
    assert dpi < 150
    assert bounded_scale(a4, 600 / 72) == 600 / 72
    scale = bounded_scale(huge, 150 / 72)
    assert (14400 * scale) ** 2 <= MAX_RENDER_PIXELS * 1.5


def test_blank_and_inked_page_images_are_told_apart():
    import cv2
    from backend.engine.ocr_adapter import page_image_is_blank

    blank = np.full((1754, 1240), 236, np.uint8)
    blank[900, 600] = 40  # a speck
    ok, encoded = cv2.imencode(".png", blank)
    assert page_image_is_blank(encoded.tobytes())
    faint = blank.copy()
    for y in range(200, 1500, 40):
        cv2.putText(faint, "PAIL GALVANISED 12LTR  8  PC  2.40", (80, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, 175, 2)
    ok, encoded = cv2.imencode(".png", faint)
    assert not page_image_is_blank(encoded.tobytes()), "faint print is not a blank page"


def test_text_running_top_to_bottom_marks_a_turned_page():
    from backend.engine.ocr_adapter import page_text_is_turned

    def entry(text, w, h):
        return {"text": text, "points": [[0, 0], [w, 0], [w, h], [0, h]]}

    turned = [entry("991006", 12, 60) for _ in range(10)] + [entry("No", 10, 10)]
    upright = [entry("Description", 80, 12) for _ in range(10)] + [entry("991006", 12, 60)]
    assert page_text_is_turned(turned)
    assert not page_text_is_turned(upright)


def test_a_crashing_detection_strategy_does_not_fail_the_page(monkeypatch):
    import backend.engine.table_extractor as te

    doc = pymupdf.open()
    page = doc.new_page()
    for x, name in ((40, "No"), (80, "Description"), (300, "Qty"), (360, "Amount")):
        page.insert_text((x, 80), name, fontsize=9, fontname="hebo")
    for i in range(1, 5):
        for x, value in ((40, str(i)), (80, f"Item {i} fictional"), (300, str(i)), (360, f"{i * 2}.00")):
            page.insert_text((x, 80 + 16 * i), value, fontsize=9)

    calls = {"n": 0}

    def broken(*_args, **_kwargs):
        calls["n"] += 1
        raise IndexError("list index out of range")

    monkeypatch.setitem(te.__dict__, "_extract_geometry_tables", broken)
    result = te.extract_tables_from_page(page)
    assert calls["n"] == 1
    assert result["skipped_strategies"] == ["_extract_geometry_tables"]
    assert result["status"] in {"table_found", "no_table_detected"}


def test_a_crash_outside_the_strategies_still_raises(monkeypatch):
    import backend.engine.table_extractor as te

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setitem(te.__dict__, "_native_table_candidates", broken)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 80), "No Description Amount", fontsize=9)
    with pytest.raises(RuntimeError):
        te.extract_tables_from_page(page)


def _scan_like_pdf(gray_value: int = 255, ink: bool = False) -> bytes:
    import cv2
    from PIL import Image

    image = np.full((1100, 850), gray_value, np.uint8)
    if ink:
        for y in range(120, 900, 36):
            cv2.putText(image, "NO  CODE  DESCRIPTION  QTY  AMOUNT", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 170, 2)
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, "PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=buffer.getvalue())
    return doc.tobytes()


def _fake_ocr(monkeypatch, image_bytes_holder):
    import backend.engine.document_parser as dp
    from backend.engine.ocr_adapter import OCRNoTextError

    def fake_prepare(page, dpi=150, cache_key=None, page_number=1):
        pix = page.get_pixmap(dpi=72)
        image_bytes_holder["png"] = pix.tobytes("png")
        return {"dpi": 72, "image_width": pix.width, "image_height": pix.height,
                "table_image_bytes": image_bytes_holder["png"], "temp_path": None}

    def fake_infer(prepared):
        raise OCRNoTextError("Tidak ada teks yang terbaca di halaman ini.")

    monkeypatch.setattr(dp, "prepare_ocr_page", fake_prepare)
    monkeypatch.setattr(dp, "infer_prepared_ocr", fake_infer)
    monkeypatch.setattr(dp, "discard_prepared_ocr", lambda prepared: None)
    monkeypatch.setattr(dp, "ocr_dependencies_available", lambda: True)


def test_blank_scanned_page_is_reported_as_blank_not_failed(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import inspect_pdf

    _fake_ocr(monkeypatch, {})
    result = inspect_pdf(_scan_like_pdf(), run_ocr=True)
    page = result["pages"][0]
    assert page["table_extraction_status"] == "blank_page"
    assert not page.get("ocr_error")
    assert result["scanned_pages_ocr_failed"] == 0


def test_unreadable_page_with_print_is_a_clear_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import OCR_NO_TEXT_MESSAGE, inspect_pdf

    _fake_ocr(monkeypatch, {})
    result = inspect_pdf(_scan_like_pdf(ink=True), run_ocr=True)
    page = result["pages"][0]
    assert page["table_extraction_status"] == "ocr_failed"
    assert page["ocr_error"] == OCR_NO_TEXT_MESSAGE


def test_damaged_pdf_is_flagged(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import inspect_pdf

    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(30):
        page.insert_text((40, 60 + 20 * i), f"{i + 1}  ITEM FICTIONAL {i}  {i * 2}.00", fontsize=9)
    raw = doc.tobytes()
    result = inspect_pdf(raw[: int(len(raw) * 0.6)], run_ocr=False)
    assert result["document_repaired"] is True
    assert result["document_warnings"]
    intact = inspect_pdf(raw, run_ocr=False)
    assert intact["document_repaired"] is False and "document_warnings" not in intact


def test_one_broken_digital_page_does_not_fail_the_document(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    import backend.engine.document_parser as dp

    original = dp.extract_tables_from_page

    def flaky(page, **kwargs):
        if getattr(page, "number", 0) == 1:
            raise KeyError("x0")
        return original(page, **kwargs)

    monkeypatch.setattr(dp, "extract_tables_from_page", flaky)
    doc = pymupdf.open()
    for _ in range(3):
        page = doc.new_page()
        page.insert_text((40, 80), "No  Description  Amount", fontsize=9)
        page.insert_text((40, 96), "1  Item fictional  10.00", fontsize=9)
    result = dp.inspect_pdf(doc.tobytes(), run_ocr=False)
    statuses = [p["table_extraction_status"] for p in result["pages"]]
    assert statuses[1] == "detection_error"
    assert len(statuses) == 3 and statuses[0] != "detection_error" and statuses[2] != "detection_error"


def test_numbers_longer_than_excel_precision_stay_text():
    from backend.engine.layout_xlsx import _to_number

    assert _to_number("12345678" * 2, "plain") is None        # 16 digits, like a NIK/NPWP
    assert _to_number("123456789012345678", "plain") is None
    assert _to_number("12345" * 3, "plain") == (int("12345" * 3), "0")  # 15 digits stay a number
    assert _to_number("1.250.000,50", "id") == (1250000.5, "#,##0.00")


def test_oversized_image_gets_a_plain_message():
    """A >179 MP image (e.g. a 200 MP phone photo) is refused with a clear reason."""
    import struct
    import zlib

    from backend.engine.document_conversion import ConversionError, image_to_pdf

    width, height = 14000, 13000  # 182 MP, grayscale
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = zlib.compress(b"\x00" * (width + 1) * 64, 9)  # header check fires before decoding
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)) \
        + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    with pytest.raises(ConversionError, match="terlalu besar"):
        image_to_pdf(png, "png")


def test_blank_render_of_a_damaged_scan_is_reported_as_unreadable(monkeypatch, tmp_path):
    """A cut-off scan renders white because its image is incomplete: not a blank page."""
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path))
    from backend.engine.document_parser import DAMAGED_PAGE_MESSAGE, inspect_pdf

    raw = _scan_like_pdf()
    cut = raw[: int(len(raw) * 0.9)]
    assert pymupdf.open(stream=cut, filetype="pdf").is_repaired
    _fake_ocr(monkeypatch, {})
    result = inspect_pdf(cut, run_ocr=True)
    page = result["pages"][0]
    assert page["table_extraction_status"] == "ocr_failed"
    assert page["ocr_error"] == DAMAGED_PAGE_MESSAGE
    assert result["document_repaired"] is True


def test_job_cut_off_by_a_server_restart_says_so():
    """After a restart the unfinished job is failed; its result says why at once."""
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from backend.main import app
    from backend.sessions.store import initialize_database

    with TestClient(app) as client:
        session = client.get("/api/session")
        assert session.status_code == 200, session.text
        csrf = {"X-DocuFlow-CSRF": session.json()["csrf_token"]}
        job_id = str(uuid4())
        started = client.post(f"/api/documents/inspect/progress/{job_id}/start", headers=csrf)
        assert started.status_code == 200, started.text
        initialize_database()  # what the backend does on startup
        progress = client.get(f"/api/documents/inspect/progress/{job_id}").json()
        assert progress["status"] == "failed" and progress["phase"] == "interrupted"
        result = client.get(f"/api/documents/inspect/jobs/{job_id}/result")
        assert result.status_code == 410
        assert "dimulai ulang" in result.json()["detail"]
