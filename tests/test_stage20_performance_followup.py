from __future__ import annotations

from types import SimpleNamespace

import pymupdf

from backend.engine import document_parser
from backend.engine.table_extraction.native_detector import build_native_detector


def test_ruled_header_only_detection_reuses_page_rules_and_header_candidates() -> None:
    candidate_calls = 0
    page_drawings_calls = 0

    def make_header(y: float) -> dict:
        labels = ["No.", "Description", "Quantity", "Unit", "Amount"]
        starts = [40.0, 85.0, 170.0, 210.0, 250.0]
        runs = [
            {
                "text": label,
                "x0": x,
                "y0": y - 5.0,
                "x1": x + max(20.0, len(label) * 4.0),
                "y1": y + 5.0,
            }
            for label, x in zip(labels, starts)
        ]
        return {
            "y": y,
            "runs": runs,
            "x0": 40.0,
            "x1": 285.0,
            "coverage": 0.82,
        }

    headers = [make_header(105.0), make_header(205.0)]

    def candidate_header_records(*_args, **_kwargs):
        nonlocal candidate_calls
        candidate_calls += 1
        return headers

    helpers = {
        "_bbox_overlap_ratio": lambda *_args: 0.0,
        "_clean_rows": lambda rows: rows,
        "logger": SimpleNamespace(exception=lambda *_a, **_k: None, debug=lambda *_a, **_k: None),
        "_candidate_header_records": candidate_header_records,
        "_is_probable_column_header_line": lambda *_args, **_kwargs: True,
        "_normalize_header_label": lambda value: str(value or "").strip(),
        "_is_numeric_token": lambda value: str(value or "").isdigit(),
        "_effective_candidate_column_count": lambda *_args: 5,
        "_find_header_index": lambda _rows: 0,
        "_is_alternating_label_value_grid_candidate": lambda *_args: False,
        "_looks_like_label_value_region": lambda *_args: False,
        "_looks_like_sparse_form_band": lambda *_args: False,
        "_row_population_threshold": lambda _count: 2,
        "page_height_from_bbox": lambda bbox: float(bbox[3] - bbox[1]),
        "_clean_cell": lambda value: str(value or "").strip(),
        "_cell_area": lambda bbox: max(0, bbox[2] - bbox[0]) * max(0, bbox[3] - bbox[1]),
        "_cluster_boundaries": lambda values: sorted(set(values)),
    }
    detector = build_native_detector(helpers)

    class FakePoint:
        def __init__(self, x: float, y: float):
            self.x = x
            self.y = y

    class FakePage:
        rect = SimpleNamespace(width=300.0, height=400.0)
        ocr_word_count = 0
        number = 0

        def get_drawings(self):
            nonlocal page_drawings_calls
            page_drawings_calls += 1
            return [{"items": [
                ("l", FakePoint(35.0, 95.0), FakePoint(290.0, 95.0)),
                ("l", FakePoint(35.0, 115.0), FakePoint(290.0, 115.0)),
                ("l", FakePoint(35.0, 195.0), FakePoint(290.0, 195.0)),
                ("l", FakePoint(35.0, 215.0), FakePoint(290.0, 215.0)),
            ]}]

    result = detector["_extract_ruled_header_only_tables"](FakePage(), [], [])

    assert len(result) == 2
    assert [table["headers"][0] for table in result] == ["No.", "No."]
    # One page-level candidate pass and one page-level drawing pass, regardless
    # of how many candidate headers need to be checked.
    assert candidate_calls == 1
    assert page_drawings_calls == 1


def test_literal_bi_text_does_not_trigger_pathological_inline_image_fallback() -> None:
    document = pymupdf.open()
    try:
        page = document.new_page(width=300, height=200)
        page.insert_text((30, 40), "6 BIT HEXAGON TOOL SET FROM CATALOG", fontsize=11)
        page.draw_rect(pymupdf.Rect(20, 60, 280, 160), color=(0, 0, 0), width=0.5)
        assert page.get_images(full=True) == []

        image_count, image_info = document_parser._page_image_info_for_classification(page)

        assert image_count == 0
        assert image_info == []
    finally:
        document.close()
