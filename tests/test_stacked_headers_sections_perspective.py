"""Stacked headers, section banners, perspective scans (fictional replicas of vendor scans).

Synthetic fixtures only: the user's documents stay local.
"""
from __future__ import annotations

import numpy as np
import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


def _grid(page, xs, ys):
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)


def test_two_row_header_keeps_every_column_and_group_labels():
    """'ORDER QUANTITY' over 'Requested | Approved'; the description column
    has its label only in the upper band. No column may be dropped."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    xs = [40, 80, 160, 400, 470, 540, 620]
    ys = [100, 118, 136, 156, 176]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        if x == 470:   # no divider inside the group header's upper band
            page.draw_line((x, ys[1]), (x, ys[-1]), width=0.6)
        else:
            page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    page.insert_text((44, 112), "LINE", fontsize=7)
    page.insert_text((44, 130), "NO", fontsize=7)
    page.insert_text((84, 112), "MATERIAL", fontsize=7)
    page.insert_text((84, 130), "CODE", fontsize=7)
    page.insert_text((164, 112), "SPECIFICATION", fontsize=7)
    page.insert_text((404, 112), "ORDER QUANTITY", fontsize=7)
    page.insert_text((404, 130), "Requested", fontsize=7)
    page.insert_text((474, 130), "Approved", fontsize=7)
    page.insert_text((544, 112), "UNIT COST", fontsize=7)
    page.insert_text((544, 130), "(IDR)", fontsize=7)
    for r, row in enumerate([["001", "NKO-FLT-220", "Fuel oil filter element", "24", "24", "185,000"],
                             ["002", "NKO-VLV-316", "Ball valve, stainless 316", "8", "8", "725,000"]]):
        for c, value in enumerate(row):
            page.insert_text((xs[c] + 4, ys[2 + r] + 13), value, fontsize=7)
    try:
        table = extract_tables_from_page(page)["tables"][0]
    finally:
        doc.close()
    assert table["headers"] == [
        "LINE NO", "MATERIAL CODE", "SPECIFICATION",
        "ORDER QUANTITY Requested", "ORDER QUANTITY Approved", "UNIT COST (IDR)",
    ]
    assert table["rows"][0] == ["001", "NKO-FLT-220", "Fuel oil filter element", "24", "24", "185,000"]
    group = [cell for cell in table["header_cells"] if cell["text"] == "ORDER QUANTITY"]
    assert group and group[0]["colspan"] == 2


def test_section_banners_and_repeated_headers_never_glue_onto_items():
    """Banner rows ('Equipment Section ...') and a repeated header between
    sections are context, not text of the item above (PO page 1)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [20, 40, 120, 380, 420, 460, 520]
    ys = [600, 616, 632, 650, 666, 682, 700]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
    for x in (xs[0], xs[-1]):
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.5)
    for band in (1, 2, 4, 5):
        for x in xs[1:-1]:
            page.draw_line((x, ys[band]), (x, ys[band + 1]), width=0.5)
    header = ["#", "Part Number", "Description", "UoM", "Qty", "Total Cost"]
    page.insert_text((24, 611), "Equipment Section Name: PART INFORMATION Serial #: 232907", fontsize=7)
    for c, value in enumerate(header):
        page.insert_text((xs[c] + 3, 627), value, fontsize=7)
    for c, value in enumerate(["1", "232905", "WIPING RAGS, ORDERED FROM CATALOG", "KGM", "300", "345.00"]):
        page.insert_text((xs[c] + 3, 644), value, fontsize=7)
    page.insert_text((24, 661), "Equipment Section Name: PART INFORMATION Serial #: 615006", fontsize=7)
    for c, value in enumerate(header):
        page.insert_text((xs[c] + 3, 677), value, fontsize=7)
    for c, value in enumerate(["2", "615006", "HOIST CHAIN SPUR-GEAR 1/2TON", "SET", "2", "99.42"]):
        page.insert_text((xs[c] + 3, 694), value, fontsize=7)
    try:
        table = extract_tables_from_page(page)["tables"][0]
    finally:
        doc.close()
    assert table["headers"] == header
    assert table["rows"] == [
        ["1", "232905", "WIPING RAGS, ORDERED FROM CATALOG", "KGM", "300", "345.00"],
        ["2", "615006", "HOIST CHAIN SPUR-GEAR 1/2TON", "SET", "2", "99.42"],
    ]
    kinds = [item.get("type") for item in table.get("context_rows") or []]
    assert kinds.count("possible_section_heading") == 2
    assert "repeated_header" in kinds


def _photo_of(page_image: np.ndarray) -> np.ndarray:
    import cv2

    h, w = page_image.shape[:2]
    canvas = np.full((h, w, 3), 90, dtype=np.uint8)
    source = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    target = np.float32([[w * 0.12, h * 0.10], [w * 0.88, h * 0.07], [w * 0.94, h * 0.92], [w * 0.05, h * 0.95]])
    matrix = cv2.getPerspectiveTransform(source, target)
    return cv2.warpPerspective(page_image, matrix, (w, h), dst=canvas, borderMode=cv2.BORDER_TRANSPARENT)


def test_paper_quad_found_only_on_photographed_pages_and_geometry_maps_back():
    import cv2

    from backend.engine.ocr_adapter import _detect_page_quad, _perspective_matrix, map_rectified_geometry

    paper = np.full((1100, 1500, 3), 255, dtype=np.uint8)
    cv2.rectangle(paper, (200, 300), (1300, 800), (0, 0, 0), 3)
    assert _detect_page_quad(paper) is None, "an ordinary scan must stay untouched"
    photo = _photo_of(paper)
    quad = _detect_page_quad(photo)
    assert quad is not None
    matrix = _perspective_matrix(quad, photo.shape[1], photo.shape[0]).tolist()
    # A box in the straightened frame maps back inside the photographed paper.
    mapped = map_rectified_geometry({"source_bbox": [100.0, 100.0, 200.0, 150.0]}, matrix, 72)
    x0, y0, x1, y1 = mapped["source_bbox"]
    assert 100 < x0 < x1 < 400 and 100 < y0 < y1 < 300


def test_group_header_lanes_merge_only_above_sub_labels():
    from backend.engine.table_extraction.ocr_raster_detector import _merge_spanned_header_lanes

    def word(text, x0, x1, cy=10):
        return {"text": text, "x0": x0, "x1": x1, "y0": cy - 6, "y1": cy + 6, "cy": cy}

    edges = [0, 100, 200, 300]
    row_edges = [0, 20, 40, 60, 80]
    vertical = np.zeros((80, 300), dtype=np.uint8)   # dividers invisible (dark bar)

    def run(below_left, below_right):
        rows = [["", "ORDER", "QUANTITY"], ["", below_left[0]["text"], below_right[0]["text"]]]
        multi = [list(r) for r in rows]
        boxes = [[[0, 0, 1, 1], [1, 0, 2, 1], [2, 0, 3, 1]], [[0, 1, 1, 2], [1, 1, 2, 2], [2, 1, 3, 2]]]
        words = [
            [[], [word("ORDER", 150, 196)], [word("QUANTITY", 201, 260)]],
            [[], below_left, below_right],
        ]
        _merge_spanned_header_lanes(vertical, (0, 0), row_edges, edges, rows, multi, boxes, [0, 1], words)
        return rows, boxes

    rows, boxes = run([word("Requested", 110, 180, 30)], [word("Approved", 210, 280, 30)])
    assert rows[0] == ["", "ORDER QUANTITY", ""] and boxes[0][2] is None
    rows, _boxes = run([word("1", 110, 120, 30)], [word("24", 210, 230, 30)])
    assert rows[0] == ["", "ORDER", "QUANTITY"], "data below is not a sub-header"


def test_empty_scan_cell_reread_is_flagged_for_review(monkeypatch):
    from types import SimpleNamespace

    import backend.engine.ocr_adapter as adapter
    from backend.engine.table_extraction import pipeline

    monkeypatch.setattr(adapter, "recognize_ocr_text_line_crop",
                        lambda page, box: {"text": "Fuel oil filter element", "confidence": 0.93})
    monkeypatch.setattr(pipeline, "_trim_dark_bands", lambda page, crop: crop)
    page = SimpleNamespace(ocr_word_count=50, rect=SimpleNamespace(width=842, height=595))
    rows = [["001", ""], ["002", "Ball valve"], ["003", "Gauge"], ["004", "Hose"]]
    boxes = [[[40, y, 80, y + 20], [80, y, 300, y + 20]] for y in (100, 120, 140, 160)]
    table = {"table_role": "line_items", "rows": rows, "cell_source_bboxes": boxes}
    pipeline._recover_empty_cells_by_crop(page, table)
    assert table["rows"][0][1] == "Fuel oil filter element"
    assert table["cell_review_flags"][0][1] is True
    assert table["review_issues"][-1]["code"] == "cell_recovered_by_crop_ocr"
