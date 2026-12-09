"""Regressions from a real-model OCR recording (vendor scan, Windows, en PP-OCRv5).

A weaker OCR reading drops faint words inside a description cell. That left
whitespace "lanes" which (1) were taken as extra table columns and (2) let
text-gap candidates (a strip of the item table, a box gluing the ruled info
grid onto the item table) compete with, and hide, the physically ruled grids.
"""
from __future__ import annotations

import pymupdf

from backend.engine.table_extraction.ocr_raster_detector import (
    _infer_column_edges_from_ocr_gaps,
    _merge_ocr_raster_grid_tables,
)


def _word(x0: float, x1: float, y: float, text: str) -> tuple:
    return (x0, y - 6, x1, y + 6, text, 0, 0, 0)


def _rows(description_for_row) -> list[tuple]:
    words: list[tuple] = []
    for row in range(10):
        y = 20 + row * 25
        words.append(_word(10, 40, y, f"{row:03d}"))
        words.extend(description_for_row(row, y))
        words.append(_word(420, 450, y, "PCS"))
    return words


def _continuous(y: float) -> list[tuple]:
    # "Non asbestos gasket sheet 1000 x 3 mm": word gaps of a few points only.
    spans = [(110, 150), (154, 200), (204, 240), (244, 280), (284, 320), (324, 335), (339, 380)]
    return [_word(a, b, y, "w") for a, b in spans]


REGION = (0, 0, 600, 300)
PHYSICAL = [0.0, 100.0, 400.0, 599.0]
RECT = pymupdf.Rect(0, 0, 600, 300)


def test_gap_from_dropped_ocr_words_is_not_a_column_when_other_rows_run_through_it() -> None:
    def description(row: int, y: float) -> list[tuple]:
        if row < 2:  # OCR lost the middle of these two descriptions
            return [_word(110, 140, y, "Ball"), _word(143, 165, y, "val"), _word(230, 270, y, "steel")]
        return _continuous(y)

    edges = _infer_column_edges_from_ocr_gaps(_rows(description), RECT, REGION, PHYSICAL, 1.0, 1.0)

    assert edges is None  # the three ruled columns stay as they are


def test_real_unruled_gutter_is_still_recovered() -> None:
    def description(row: int, y: float) -> list[tuple]:
        # Two separate values in every row with the same empty gutter: a
        # column whose vertical rule did not survive the scan.
        return [_word(110, 180, y, "Ball valve"), _word(240, 300, y, "316 SS")]

    edges = _infer_column_edges_from_ocr_gaps(_rows(description), RECT, REGION, PHYSICAL, 1.0, 1.0)

    assert edges is not None and len(edges) - 1 == 4
    assert any(180 < edge < 240 for edge in edges)


def _table(bbox, rows, headers=None, strategy="geometry_header_anchored") -> dict:
    headers = list(headers or [])
    return {
        "source_bbox": list(bbox),
        "headers": headers,
        "rows": [list(row) for row in rows],
        "row_count": len(rows),
        "column_count": max([len(headers), *(len(row) for row in rows)]),
        "header_detected": bool(headers),
        "detection_strategy": strategy,
        **({"source_grid_evidence": "raster_lines_and_ocr_cells"} if strategy == "ocr_raster_grid" else {}),
    }


def test_text_gap_candidates_inside_ruled_grids_do_not_hide_the_grids() -> None:
    items = [[f"{n:03d}", "CODE", "desc", "1", "1", "1", "PCS", "10", "10", "OK"] for n in range(1, 10)]
    info = _table([157, 103, 684, 146], [["DOC", "1", "REV", "01"], ["SUPPLIER", "PT X", "PORT", "Y"]], strategy="ocr_raster_grid")
    item_grid = _table([58, 167, 784, 476], items, headers=[f"H{i}" for i in range(10)], strategy="ocr_raster_grid")
    summary = _table([200, 482, 642, 502], [["COUNT", "9", "VALUE", "90"]], strategy="ocr_raster_grid")
    # A box that glued the supplier row onto the item rows (16 word lanes) ...
    glued = _table(
        [58, 117, 746, 499],
        [[f"{n:03d} CODE", *[""] * 14, "10 OK"] for n in range(1, 10)],
        headers=["SUPPLIER", "PT", "X", *[f"w{i}" for i in range(13)]],
    )
    # ... and a strip of the item table cut out along whitespace lanes.
    strip = _table([387, 191, 547, 499], [["1", "1", "1", "PCS"] for _ in range(9)], headers=["Requested", "Approved", "Received", "UOM"])

    result = _merge_ocr_raster_grid_tables([glued, strip], [info, item_grid, summary])

    assert [table["detection_strategy"] for table in result] == ["ocr_raster_grid"] * 3
    assert [table["source_bbox"] for table in result] == [info["source_bbox"], item_grid["source_bbox"], summary["source_bbox"]]
    codes = {
        issue["code"]
        for table in result for issue in table.get("review_issues") or []
    }
    assert "candidate_explained_by_ruled_grid" in codes
    kept = [alt["headers"] for table in result for alt in table.get("candidate_alternatives") or []]
    assert glued["headers"] in kept and strip["headers"] in kept


def test_same_outline_candidate_still_competes_with_the_grid() -> None:
    rows = [["1", "Router", "100"], ["2", "Switch", "200"]]
    current = _table([10, 10, 210, 90], rows, headers=["No", "Description", "Amount"])
    raster = _table([11, 11, 209, 89], rows, headers=["No", "Description", "Amount"], strategy="ocr_raster_grid")

    result = _merge_ocr_raster_grid_tables([current], [raster])

    assert len(result) == 1
    assert not any(
        issue.get("code") == "candidate_explained_by_ruled_grid"
        for issue in result[0].get("review_issues") or []
    )


def _ruled_candidate() -> dict:
    """Scan grid of a two-level header with a thin unlabeled band in between.

    Rows: group band ("ORDER QUANTITY" spanning two lanes), a thin band where
    the vertically centred labels land, the sub-label band, then items.
    """
    from backend.engine.table_extractor import _extract_from_native_candidates  # noqa: F401

    xs = [40, 80, 160, 400, 470, 540, 620]
    ys = [100, 112, 116, 130, 148, 166]
    texts = [
        ["", "", "", "ORDER QUANTITY", "", ""],
        ["LINE", "MATERIAL", "SPECIFICATION", "", "", "UNIT COST"],
        ["NO", "CODE", "", "Requested", "Approved", "(IDR)"],
        ["001", "NKO-FLT-220", "Fuel oil filter element", "24", "24", "185,000"],
        ["002", "NKO-VLV-316", "Ball valve, stainless 316", "8", "8", "725,000"],
    ]
    cells = []
    for r in range(len(texts)):
        row = []
        for c in range(6):
            if r == 0 and c == 4:
                row.append(None)  # spanned by ORDER QUANTITY
            elif r == 0 and c == 3:
                row.append((xs[3], ys[0], xs[5], ys[1]))
            else:
                row.append((xs[c], ys[r], xs[c + 1], ys[r + 1]))
        cells.append(row)
    return {
        "rows": texts,
        "cell_bboxes": cells,
        "row_bboxes": [(xs[0], ys[r], xs[-1], ys[r + 1]) for r in range(len(texts))],
        "bbox": (xs[0], ys[0], xs[-1], ys[-1]),
        "column_count": 6,
        "strategy": "ocr_raster_grid",
    }


def test_sub_labels_below_a_thin_band_still_join_the_group_header() -> None:
    from backend.engine.table_extractor import _extract_from_native_candidates

    tables, _bottom = _extract_from_native_candidates([_ruled_candidate()])

    table = tables[0]
    assert table["headers"] == [
        "LINE NO", "MATERIAL CODE", "SPECIFICATION",
        "ORDER QUANTITY Requested", "ORDER QUANTITY Approved", "UNIT COST (IDR)",
    ]
    assert [row[0] for row in table["rows"]] == ["001", "002"]


def test_text_only_first_row_under_a_blank_header_cell_is_not_pulled_into_the_header() -> None:
    from backend.engine.table_extractor import _extract_from_native_candidates

    candidate = _ruled_candidate()
    # No group label above: the blank header cells are just blank.
    candidate["rows"][0] = ["", "", "", "", "", ""]
    candidate["cell_bboxes"][0][4] = (470, 100, 540, 112)
    candidate["rows"][3] = ["A", "Router", "Spare", "Each", "Box", "Ok"]

    tables, _bottom = _extract_from_native_candidates([candidate])

    assert any(row[:2] == ["A", "Router"] for row in tables[0]["rows"])


def test_overlong_word_box_crossing_a_rule_is_anchored_at_its_start() -> None:
    from backend.engine.table_extraction.ocr_raster_detector import _anchored_word_center

    edges = [0.0, 60.0, 215.0, 400.0]
    # "CODE" read with a box running from its own column far into the next one.
    assert _anchored_word_center("CODE", 168, 274, 26, 0, edges, 221) < 215
    # A normal-width word that genuinely sits across nothing keeps its centre.
    assert _anchored_word_center("MATERIAL", 105, 177, 27, 0, edges, 141) == 141
    # A long phrase whose box is as wide as its text is not moved.
    assert _anchored_word_center("Ball valve stainless", 150, 290, 26, 0, edges, 220) == 220


def test_stacked_label_lines_keep_top_to_bottom_order_in_a_cell() -> None:
    """Padded OCR boxes of 'VESSEL /' over 'PROJECT' overlap vertically; they
    are still two lines because they occupy the same horizontal span."""
    import numpy as np

    from backend.engine.table_extraction.ocr_raster_detector import _words_in_raster_grid_cells

    horizontal = np.zeros((100, 400), dtype=np.uint8)
    vertical = np.zeros((100, 400), dtype=np.uint8)
    for y in (0, 50, 99):
        horizontal[y, :] = 255
    for x in (0, 200, 399):
        vertical[:, x] = 255

    class Page:
        rect = pymupdf.Rect(0, 0, 400, 100)

        def get_text(self, _kind, sort=True):
            return [
                (19, 8, 85, 31, "PROJECT", 0, 0, 0),   # listed first, starts 1pt further left
                (20, 0, 80, 22, "VESSEL /", 0, 0, 1),
                (220, 10, 300, 30, "MV Samudra", 0, 0, 2),
                (20, 60, 80, 80, "SUPPLIER", 0, 1, 0),
                (220, 60, 300, 80, "PT Bahari", 0, 1, 1),
            ]

    candidate = _words_in_raster_grid_cells(Page(), (0, 0, 400, 100), horizontal, vertical, 1.0, 1.0)

    assert candidate is not None
    assert candidate["rows"][0][0] == "VESSEL / PROJECT"


def test_default_mobile_recognizer_is_latin_and_cache_identity_follows_it(monkeypatch) -> None:
    from backend.config.config import Settings

    monkeypatch.delenv("OCR_REC_LANG", raising=False)
    # v2.23: PP-OCRv6 is the default recognizer; these identities describe the
    # PP-OCRv5 setup (OCR_MODEL=ppocrv5), whose rules are unchanged.
    v5 = {"ocr_model": "ppocrv5"}
    default = Settings(ocr_model_tier="mobile", ocr_rec_lang="", ocr_use_cls=True, **v5)
    assert default.ocr_effective_rec_lang == "latin"
    # v2.15: with the classifier on, orientation is decided per page instead of
    # per text line, so readings cached under the per-line setup are retired.
    assert default.ocr_model_identity == "ppocrv5-mobile-latin-pageorient"
    assert Settings(ocr_model_tier="mobile", ocr_rec_lang="en", ocr_use_cls=True, **v5).ocr_model_identity == "ppocrv5-mobile-en-pageorient"
    assert Settings(ocr_model_tier="server", ocr_rec_lang="", ocr_use_cls=True, **v5).ocr_model_identity == "ppocrv5-server-pageorient"
    assert Settings(ocr_model_tier="mobile", ocr_rec_lang="ch", ocr_use_cls=False, **v5).ocr_model_identity == "ppocrv5-mobile-ch-nocls"
