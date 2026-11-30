from __future__ import annotations

import fitz

from backend.engine.document_parser import _link_cross_page_value_evidence
from backend.engine.table_extraction.native_cell_reconstruction import (
    reconstruct_native_table_cells_from_spans,
)
from backend.engine.table_extraction.pipeline import _attach_post_table_context
from backend.engine.table_extraction.table_classifier import classify_table_regions


def _candidate_reusing_two_peer_rows() -> tuple[dict, dict]:
    peer = {
        "headers": ["", "", "", "", "HS code"],
        "rows": [
            ["Main Body Soft Parts Set", "2 sets", "320,000", "640,000", "84819000"],
            ["Pilot Valve Soft Parts Set", "2 sets", "160,000", "320,000", "84819000"],
        ],
        "row_count": 2,
        "column_count": 5,
        "source_bbox": [156.29, 511.50, 494.23, 552.31],
        "row_source_bboxes": [
            [156.97, 525.22, 494.23, 541.33],
            [156.29, 537.56, 492.86, 552.31],
        ],
        "header_source_bbox": [457.21, 511.50, 491.49, 524.88],
        "detection_strategy": "ocr_repeated_numeric_lanes",
        "header_detected": False,
    }
    false_candidate = {
        "headers": ["Main Body Soft Parts Set (Pilot Valve Soft Parts)", "2 sets"],
        "rows": [["Pilot Valve Soft Parts Set Country of origin : Japan", "2 sets 160,000 320,000 84819000 Less 144,000 Total 816,000"]],
        "row_count": 1,
        "column_count": 2,
        "source_bbox": [156.98, 526.25, 330.75, 677.44],
        "header_source_bbox": [156.98, 526.25, 330.75, 541.33],
        "header_source_bboxes": [
            [156.98, 526.25, 330.75, 541.33],
            [156.29, 540.99, 238.55, 552.31],
        ],
        "row_source_bboxes": [[89.11, 537.56, 493.89, 677.44]],
        "detection_strategy": "geometry_header_anchored",
        "header_detected": True,
    }
    return peer, false_candidate


def test_geometry_candidate_reusing_peer_rows_is_not_published_as_second_table():
    peer, false_candidate = _candidate_reusing_two_peer_rows()
    result = classify_table_regions([peer, false_candidate])

    assert result["physical_tables"] == [peer]
    false_region = result["regions"][1]
    assert false_region["classification"] == "non_table"
    assert "candidate_reuses_existing_table_rows_as_header_and_body" in false_region["reason_codes"]


def test_native_positioned_spans_reconstruct_multiline_package_columns_without_losing_tokens():
    document = fitz.open()
    page = document.new_page(width=612, height=260)
    page.insert_text((100, 100), "Package", fontsize=7)
    page.insert_text((100, 109), "No.", fontsize=7)
    page.insert_text((145, 100), "Description", fontsize=7)
    page.insert_text((300, 100), "Gross Weight", fontsize=7)
    page.insert_text((312, 109), "total kg.", fontsize=7)
    page.insert_text((355, 100), "Net Weight total", fontsize=7)
    page.insert_text((390, 109), "kg.", fontsize=7)
    page.insert_text((430, 100), "Dimensions", fontsize=7)
    page.insert_text((444, 109), "Cm.", fontsize=7)
    page.insert_text((100, 124), "1", fontsize=7)
    page.insert_text((145, 124), "CARDBOARD BOX", fontsize=7)
    page.insert_text((320, 124), "0,8", fontsize=7)
    page.insert_text((385, 124), "0,61", fontsize=7)
    page.insert_text((440, 124), "40x14x14", fontsize=7)

    spans = [
        span["bbox"]
        for block in page.get_text("dict")["blocks"] if block.get("type", 0) == 0
        for line in block.get("lines", [])
        for span in line.get("spans", [])
        if span.get("text", "").strip() and span["bbox"][1] < 111
    ]
    row_box = [
        min(span[0] for span in page.get_text("words") if span[4] == "1"),
        116.0,
        565.0,
        132.0,
    ]
    table = {
        "headers": ["Package No.", "Gross Weight total kg.", "kg.", "Dimensions Cm. (40x14x14)"],
        "rows": [["1 CARDBOARD BOX", "0,8", "0,61", "40x14x14"]],
        "row_count": 1,
        "column_count": 4,
        "source_bbox": [100.0, 90.0, 565.0, 132.0],
        "header_source_bboxes": spans,
        "row_source_bboxes": [row_box],
        "header_detected": True,
    }
    try:
        changed = reconstruct_native_table_cells_from_spans(page, table)
    finally:
        document.close()

    assert changed is True
    assert table["headers"] == [
        "Package No.",
        "Description",
        "Gross Weight total kg.",
        "Net Weight total kg.",
        "Dimensions Cm.",
    ]
    assert table["rows"] == [["1", "CARDBOARD BOX", "0,8", "0,61", "40x14x14"]]
    assert table["cell_reconstruction_evidence"]["token_conservation"] == "passed"


def test_post_table_context_is_retained_but_summary_and_stamp_text_are_excluded():
    class FakeRect:
        height = 800.0

    class FakePage:
        rect = FakeRect()

        @staticmethod
        def get_stamp_regions():
            return [[250.0, 575.0, 350.0, 615.0]]

    table = {
        "source_bbox": [80.0, 400.0, 500.0, 550.0],
        "row_source_bboxes": [[80.0, 520.0, 500.0, 550.0]],
        "context_rows": [],
    }
    visual_lines = [
        {"y": 566.0, "runs": [{"text": "Country of origin : Japan", "x0": 90, "y0": 560, "x1": 220, "y1": 570}]},
        {"y": 579.0, "runs": [{"text": "Dimension 48 x 40 x 16 cm, weight 1.9 kg", "x0": 90, "y0": 573, "x1": 240, "y1": 585}]},
        {"y": 594.0, "runs": [{"text": "STAMP TEXT 123456", "x0": 260, "y0": 586, "x1": 340, "y1": 601}]},
        {"y": 606.0, "runs": [{"text": "Total 816,000", "x0": 390, "y0": 600, "x1": 480, "y1": 612}]},
    ]
    summaries = [{"label": "Total", "value": "816,000", "source_bbox": [390, 600, 480, 612]}]

    _attach_post_table_context(FakePage(), table, visual_lines, summaries)

    texts = [item["text"] for item in table["context_rows"]]
    assert texts == [
        "Country of origin : Japan",
        "Dimension 48 x 40 x 16 cm, weight 1.9 kg",
    ]


def test_cross_page_carry_forward_link_requires_adjacent_pages_and_exact_value_match():
    pages = [
        {
            "page_number": 1,
            "document_value_evidence": [
                {"evidence_id": "p1-value-1", "label": "C/F", "value": "960,000", "source_page": 1}
            ],
        },
        {
            "page_number": 2,
            "document_value_evidence": [
                {"evidence_id": "p2-value-1", "label": "B/F", "value": "960,000", "source_page": 2}
            ],
        },
    ]
    links = _link_cross_page_value_evidence(pages)

    assert len(links) == 1
    assert links[0]["value_match"] is True
    assert pages[0]["document_value_evidence"][0]["linked_evidence_id"] == "p2-value-1"
    assert pages[1]["document_value_evidence"][0]["linked_evidence_id"] == "p1-value-1"


def test_cross_page_carry_forward_does_not_link_mismatched_amounts():
    pages = [
        {"page_number": 1, "document_value_evidence": [{"evidence_id": "a", "label": "C/F", "value": "960,000"}]},
        {"page_number": 2, "document_value_evidence": [{"evidence_id": "b", "label": "B/F", "value": "950,000"}]},
    ]
    assert _link_cross_page_value_evidence(pages) == []
    assert "linked_evidence_id" not in pages[0]["document_value_evidence"][0]


def test_document_value_evidence_is_separate_from_legacy_summary_items():
    from backend.engine.table_extractor import extract_tables_from_page

    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((48, 120), "C/F", fontsize=10)
    page.insert_text((500, 120), "960,000", fontsize=10)
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["summary_items"] == []
    assert result["tables"] == []
    assert len(result["document_value_evidence"]) == 1
    evidence = result["document_value_evidence"][0]
    assert evidence["label"] == "C/F"
    assert evidence["value"] == "960,000"
    assert evidence["source_page"] == 1
    assert evidence["source_bbox"] is not None


def test_carry_forward_value_normalization_handles_locale_separators_conservatively():
    from backend.engine.document_parser import _normalized_financial_value

    assert _normalized_financial_value("960,000") == _normalized_financial_value("960.000")
    assert _normalized_financial_value("1,0") != _normalized_financial_value("10")
