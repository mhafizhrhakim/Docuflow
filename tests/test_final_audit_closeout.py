from __future__ import annotations

from types import SimpleNamespace

from backend.engine.table_extraction.native_cell_reconstruction import (
    attach_native_cell_geometry_from_words,
)
from backend.engine.ocr_adapter import _dedupe_normalized_stamp_regions
from backend.engine.table_extraction.pipeline import (
    _attach_post_table_context,
    _build_document_metric_evidence,
    _build_document_value_evidence,
)
from backend.engine.table_extraction.structural_recognition import annotate_table_structure


class _FakeNativePage:
    ocr_word_count = 0

    def __init__(self, words):
        self._words = words

    def get_text(self, mode):
        if mode == "words":
            return self._words
        return {"blocks": []}


class _FakeContextPage:
    number = 0
    rect = SimpleNamespace(height=842.0)

    def __init__(self, stamps):
        self._stamps = stamps

    def get_stamp_regions(self):
        return self._stamps


def test_financial_candidates_are_separated_from_item_row_amounts():
    page = SimpleNamespace(number=0)
    table = {
        "table_index": 1,
        "row_source_bboxes": [
            [100, 100, 500, 115],
            [100, 116, 500, 131],
        ],
    }
    candidates = [
        {"label": "160,000 A", "value": "320,000", "source_bbox": [340, 123, 442, 130]},
        {"label": "Less", "value": "144,000", "source_bbox": [340, 129, 442, 138]},
        {"label": "Total", "value": "816,000", "source_bbox": [340, 140, 442, 149]},
    ]

    result = _build_document_value_evidence(page, candidates, [table])

    assert result[0]["classification"] == "inside_or_overlapping_data_row"
    assert result[0]["eligible_for_financial_summary"] is False
    assert result[1]["classification"] == "financial_summary_candidate"
    assert result[1]["eligible_for_financial_summary"] is True
    assert result[1]["table_relation"] == "below_data_rows"
    assert result[2]["eligible_for_financial_summary"] is True


def test_packing_measurements_are_extracted_as_separate_metric_evidence():
    page = SimpleNamespace(number=0)
    visual_lines = [
        {
            "y": 676.9,
            "runs": [
                {"text": "Packing:", "x0": 44.5, "y0": 671.6, "x1": 76.2, "y1": 682.2},
                {"text": "1 Colli", "x0": 139.3, "y0": 671.6, "x1": 161.3, "y1": 682.2},
                {"text": "0,8 Kg. Gross", "x0": 369.1, "y0": 671.6, "x1": 414.7, "y1": 682.2},
                {"text": "0,61 Kg. Nett", "x0": 433.0, "y0": 671.6, "x1": 478.8, "y1": 682.2},
                {"text": "0,008 Cbm", "x0": 527.0, "y0": 671.6, "x1": 564.7, "y1": 682.2},
            ],
        },
        {
            "y": 492.0,
            "runs": [
                {"text": "WEIGHT APX. 1 KG", "x0": 140.0, "y0": 486.0, "x1": 205.0, "y1": 497.0},
            ],
        },
    ]
    tables = [{"row_source_bboxes": [[44.5, 471.4, 562.3, 503.9]]}]

    result = _build_document_metric_evidence(page, visual_lines, tables)

    assert [item["metric_name"] for item in result] == ["Gross Weight", "Net Weight", "Volume"]
    assert [item["value"] for item in result] == ["0,8 Kg", "0,61 Kg", "0,008 Cbm"]
    assert all(item["kind"] == "document_metric_candidate" for item in result)


def test_stamp_adjacent_text_is_not_promoted_to_post_table_context_and_duplicate_boxes_collapse():
    page = _FakeContextPage([
        [150, 130, 190, 170],
        [150.1, 130.1, 190.1, 170.1],
    ])
    table = {
        "source_bbox": [100, 100, 300, 120],
        "row_source_bboxes": [[100, 100, 300, 120]],
    }
    lines = [
        {"y": 145, "runs": [{"text": "GAS SUASA", "x0": 154, "y0": 140, "x1": 182, "y1": 150}]},
        {"y": 145, "runs": [{"text": "COUNTRY ORIGIN JAPAN", "x0": 220, "y0": 140, "x1": 290, "y1": 150}]},
    ]

    _attach_post_table_context(page, table, lines, [])

    assert table.get("context_rows") == [
        {
            "type": "post_table_context",
            "text": "COUNTRY ORIGIN JAPAN",
            "source_bbox": [220.0, 140.0, 290.0, 150.0],
        }
    ]
    assert len(table.get("excluded_context_evidence") or []) == 1
    assert table["excluded_context_evidence"][0]["type"] == "possible_stamp_or_handwriting"
    assert table["review_required"] is True
    assert table["review_issues"][0]["code"] == "possible_stamp_or_handwriting_context"
    assert table["review_issues"][0]["stamp_bbox"] == [150.0, 130.0, 190.0, 170.0]
    assert table["review_issues"][0]["region_bbox"] == [150.0, 130.0, 190.0, 170.0]
    assert table["review_issues"][0]["location_status"] == "available"


def test_embedded_continuation_evidence_is_not_appended_twice():
    table = {
        "headers": ["Item No.", "Description"],
        "rows": [["57K4012", "FLAME CONTROL BOX RECOMMEND 57K4022 (BASE)"]],
        "row_continuation_evidence": [[
            {
                "column_index": 1,
                "text": "RECOMMEND 57K4022 (BASE)",
                "source_bbox": [140, 350, 255, 361],
            }
        ]],
        "row_source_bboxes": [[44, 340, 562, 372]],
        "source_page": 1,
        "table_index": 1,
    }

    annotate_table_structure(table)

    segment = table["continuation_segments"][0]
    assert segment["representation_status"] == "embedded_in_row_cell"
    assert segment["render_policy"] == "do_not_append"
    assert segment["text"] == "RECOMMEND 57K4022 (BASE)"


def test_native_word_geometry_supports_more_than_three_rows_and_split_header_spans():
    # The header is deliberately represented as separate words, including the
    # adjacent Qty./Unit labels that may share one underlying PDF text span.
    words = []
    header_items = [
        (45, "Item"), (64, "No."), (141, "Description"),
        (381, "Qty."), (400, "Unit"), (442, "Unit"), (460, "Price"), (531, "Amount"),
    ]
    for x, text in header_items:
        words.append((x, 280, x + max(8, len(text) * 3), 291, text, 0, 0, 0))

    headers = ["Item No.", "Description", "Qty.", "Unit", "Unit Price", "Amount"]
    rows = []
    row_boxes = []
    for index in range(5):
        top = 310 + index * 20
        row_boxes.append([44, top, 562, top + 14])
        row = [f"A{index + 1}", f"PRODUCT DESCRIPTION {index + 1}", "1", "PC", "10.00", "10.00"]
        rows.append(row)
        positions = [45, 141, 381, 401, 442, 531]
        for x, value in zip(positions, row):
            words.append((x, top, x + max(8, len(value) * 3), top + 10, value, 0, index, 0))

    page = _FakeNativePage(words)
    table = {
        "headers": headers,
        "rows": rows,
        "row_source_bboxes": row_boxes,
        "header_source_bbox": [44, 280, 562, 291],
        "column_count": 6,
    }

    assert attach_native_cell_geometry_from_words(page, table) is True
    assert len(table["cell_source_bboxes"]) == 5
    assert all(len(row) == 6 for row in table["cell_source_bboxes"])
    assert sum(box is not None for row in table["cell_source_bboxes"] for box in row) >= 25
    assert table["cell_geometry_evidence"]["row_values_modified"] is False


def test_packing_measurement_pair_is_not_emitted_as_financial_document_value():
    page = SimpleNamespace(number=0)
    candidates = [{
        "label": "0,61 Kg. Nett",
        "value": "0,008 Cbm",
        "source_bbox": [430, 670, 565, 683],
    }]
    assert _build_document_value_evidence(page, candidates, []) == []


def test_duplicate_colored_stamp_components_are_deduplicated_but_distinct_marks_remain():
    result = _dedupe_normalized_stamp_regions([
        [0.10, 0.10, 0.30, 0.30],
        [0.1001, 0.1001, 0.3001, 0.3001],
        [0.55, 0.55, 0.72, 0.72],
    ])
    assert result == [[0.10, 0.10, 0.30, 0.30], [0.55, 0.55, 0.72, 0.72]]


def test_repeated_numeric_lane_fallback_emits_per_cell_ocr_geometry_without_inference():
    from backend.engine.table_extraction.row_reconstructor import (
        _extract_ocr_rows_by_repeated_numeric_lanes,
    )

    def word(text, x0, y0, x1, y1):
        return {"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y1}

    visual_lines = []
    source_rows = [
        (525.0, "Main Body Soft Parts Set", "320,000", "640,000", "84819000"),
        (537.0, "Pilot Valve Soft Parts Set", "160,000", "320,000", "84819000"),
    ]
    for y, description, unit_price, amount, hs_code in source_rows:
        description_words = []
        x = 156.0
        for token in description.split():
            item = word(token, x, y, x + len(token) * 5.2, y + 12.0)
            description_words.append(item)
            x += len(token) * 5.2 + 3.0
        runs = [{
            "text": description,
            "x0": description_words[0]["x0"], "y0": y,
            "x1": description_words[-1]["x1"], "y1": y + 12.0,
            "words": description_words,
        }]
        tokens = [
            (304.0, "2", 7.0), (315.0, "sets", 20.0),
            (370.0, unit_price, 45.0), (450.0, amount, 45.0),
            (520.0, hs_code, 45.0),
        ]
        for token_x, token_text, token_width in tokens:
            item = word(token_text, token_x, y, token_x + token_width, y + 12.0)
            runs.append({
                "text": token_text, "x0": token_x, "y0": y,
                "x1": token_x + token_width, "y1": y + 12.0,
                "words": [item],
            })
        visual_lines.append({"y": y + 6.0, "runs": runs})

    header_word_a = word("HS", 520.0, 510.0, 532.0, 522.0)
    header_word_b = word("code", 535.0, 510.0, 560.0, 522.0)
    visual_lines.append({
        "y": 516.0,
        "runs": [{
            "text": "HS code", "x0": 520.0, "y0": 510.0,
            "x1": 560.0, "y1": 522.0,
            "words": [header_word_a, header_word_b],
        }],
    })

    result = _extract_ocr_rows_by_repeated_numeric_lanes(
        SimpleNamespace(number=0), visual_lines,
    )

    assert result is not None
    assert result["rows"] == [
        ["Main Body Soft Parts Set", "2 sets", "320,000", "640,000", "84819000"],
        ["Pilot Valve Soft Parts Set", "2 sets", "160,000", "320,000", "84819000"],
    ]
    assert len(result["cell_source_bboxes"]) == 2
    assert all(len(row) == 5 for row in result["cell_source_bboxes"])
    assert all(box is not None for row in result["cell_source_bboxes"] for box in row)
    assert result["cell_assignment_source"] == "observed_ocr_word_geometry"
    assert result["cell_geometry_evidence"]["row_values_modified"] is False
    # Only the one observed source label is retained. No column label is guessed.
    assert result["headers"] == ["", "", "", "", "HS code"]
    assert result["header_completeness"] == "partial"
    assert result["header_source"] == "partial_observed_labels"


def test_partial_observed_header_is_not_reported_as_ocr_failure_or_inferred():
    from backend.engine.table_extraction.validation import _annotate_ocr_table_review

    table = {
        "headers": ["", "", "", "", "HS code"],
        "header_detected": False,
        "header_source": "partial_observed_labels",
        "rows": [
            ["Main Body Soft Parts Set", "2 sets", "320,000", "640,000", "84819000"],
            ["Pilot Valve Soft Parts Set", "2 sets", "160,000", "320,000", "84819000"],
        ],
        "column_count": 5,
        "row_source_bboxes": [[156, 525, 565, 537], [156, 537, 565, 549]],
        "cell_source_bboxes": [
            [[156, 525, 272, 537], [304, 525, 335, 537], [370, 525, 415, 537], [450, 525, 495, 537], [520, 525, 565, 537]],
            [[156, 537, 282, 549], [304, 537, 335, 549], [370, 537, 415, 549], [450, 537, 495, 549], [520, 537, 565, 549]],
        ],
        "rows_need_review": [True, True],
        "row_review_reasons": [["headerless_repeated_numeric_lanes"] for _ in range(2)],
    }
    page = SimpleNamespace(items=[])

    _annotate_ocr_table_review(page, table)

    issue_codes = {issue["code"] for issue in table["review_issues"]}
    assert "partial_header_labels_observed" in issue_codes
    assert "header_not_detected" not in issue_codes
    assert table["headers"] == ["", "", "", "", "HS code"]
    assert table["header_completeness"] == "partial"
    assert table["rows_need_review"] == [True, True]


def test_sparse_rectangular_colored_stamp_is_detected_as_review_hint():
    import cv2
    import numpy as np
    from backend.engine.ocr_adapter import _detect_colored_stamp_regions

    image = np.full((1200, 1000, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (350, 500), (600, 635), (255, 0, 0), 4)
    cv2.putText(image, "PORT ENTRY", (380, 555), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 0), 2, cv2.LINE_AA)
    cv2.putText(image, "JAKARTA", (395, 600), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".png", image)
    assert ok

    regions = _detect_colored_stamp_regions(encoded.tobytes(), decoded_image=image)

    assert regions
    assert any(
        box[0] <= 0.35 and box[1] <= 0.42 and box[2] >= 0.60 and box[3] >= 0.53
        for box in regions
    )


def test_stamp_lines_are_excluded_from_post_table_context():
    # Coordinates mirror the detected blue rectangular seal area in the scan:
    # a sparse box can be larger than the OCR words printed inside it.
    stamp_bbox = [421.7, 624.5, 498.7, 687.6]
    page = _FakeContextPage([stamp_bbox])
    table = {
        "source_bbox": [156, 511, 494, 552],
        "row_source_bboxes": [[156, 525, 494, 541], [156, 537, 494, 552]],
    }
    lines = [
        {"y": 627.0, "runs": [{"text": "RecretEy", "x0": 391.0, "y0": 621.9, "x1": 445.6, "y1": 632.5}]},
        {"y": 635.0, "runs": [{"text": "GAS SUASA!YCGD2", "x0": 389.4, "y0": 624.6, "x1": 493.9, "y1": 646.9}]},
        {"y": 589.0, "runs": [{"text": "Country of origin Japan", "x0": 91.2, "y0": 578.4, "x1": 186.1, "y1": 593.1}]},
    ]

    _attach_post_table_context(page, table, lines, [])

    context_texts = [item["text"] for item in table.get("context_rows", [])]
    excluded_texts = [item["text"] for item in table.get("excluded_context_evidence", [])]
    assert "Country of origin Japan" in context_texts
    assert "RecretEy" not in context_texts
    assert "GAS SUASA!YCGD2" not in context_texts
    assert set(excluded_texts) == {"RecretEy", "GAS SUASA!YCGD2"}
    assert all(item["type"] == "possible_stamp_or_handwriting" for item in table["excluded_context_evidence"])


def test_ocr_cache_keeps_word_entries_but_invalidates_old_stamp_detector_results(tmp_path):
    import json
    import time
    from backend.engine.ocr_adapter import (
        _OCR_CACHE_VERSION,
        _STAMP_DETECTOR_VERSION,
        _read_ocr_cache,
    )

    cache_path = tmp_path / "legacy-stamp-detector-cache.json"
    payload = {
        "version": _OCR_CACHE_VERSION,
        "stamp_detector_version": _STAMP_DETECTOR_VERSION - 1,
        "created_at": time.time(),
        "image_width": 1000,
        "image_height": 1200,
        "entries": [{
            "text": "source",
            "raw_text": "source",
            "confidence": 0.99,
            "points": [[10, 10], [50, 10], [50, 25], [10, 25]],
        }],
        "stamp_regions": [],
    }
    cache_path.write_text(json.dumps(payload), encoding="utf-8")

    cached = _read_ocr_cache(cache_path)

    assert cached is not None
    assert cached["entries"] == payload["entries"]
    assert "stamp_regions" not in cached


def test_partial_header_recovery_does_not_spend_crop_ocr_on_unlabelled_columns():
    from backend.engine.table_geometry import _bbox_overlap_ratio
    from backend.engine.table_extraction.ocr_text_recovery import build_ocr_text_recovery
    from backend.engine.table_extraction.text_utils import _clean_cell, _is_numeric_token

    def forbidden_crop_reader(*_args, **_kwargs):
        raise AssertionError("Unlabelled source header lanes must not be crop-inferred")

    services = build_ocr_text_recovery({
        "_bbox_overlap_ratio": _bbox_overlap_ratio,
        "_clean_cell": _clean_cell,
        "_is_numeric_token": _is_numeric_token,
        "recognize_ocr_header_crop": forbidden_crop_reader,
    })
    page = SimpleNamespace(
        ocr_word_count=20,
        items=[],
        rect=SimpleNamespace(x0=0, y0=0, x1=595, y1=842, width=595, height=842),
    )
    table = {
        "table_role": "line_items",
        "layout_type": "item_table",
        "detection_strategy": "ocr_repeated_numeric_lanes",
        "header_source": "partial_observed_labels",
        "headers": ["", "", "", "", "HS code"],
        "header_rows": [["", "", "", "", "HS code"]],
        "header_cells": [{
            "row": 0, "column": 4, "text": "HS code",
            "rowspan": 1, "colspan": 1,
            "source_bbox": [520, 510, 560, 522],
        }],
        "rows": [["Main Body Soft Parts Set", "2 sets", "320,000", "640,000", "84819000"]],
        "column_count": 5,
        "header_source_bbox": [520, 510, 560, 522],
        "header_source_bboxes": [[520, 510, 560, 522]],
        "cell_source_bboxes": [[[156, 525, 272, 537], [304, 525, 335, 537], [370, 525, 415, 537], [450, 525, 495, 537], [520, 525, 565, 537]]],
    }

    services["_recover_missing_ocr_header_from_geometry"](page, table)

    statuses = {
        item["status"] for item in table.get("header_ocr_diagnostics", [])
        if isinstance(item, dict)
    }
    assert statuses == {"no_source_label_observed"}
    assert table["header_recovery_policy"] == "preserve_unlabelled_source_columns"
    assert table["headers"] == ["", "", "", "", "HS code"]


def test_high_resolution_sparse_rectangular_stamp_survives_preview_scaling():
    import cv2
    import numpy as np
    from backend.engine.ocr_adapter import _detect_colored_stamp_regions

    # Mirrors the relative scale of a rectangular blue seal on a vendor scan.
    image = np.full((2339, 1653, 3), 255, dtype=np.uint8)
    color = (255, 0, 0)
    cv2.rectangle(image, (1155, 1735), (1385, 1910), color, 5)
    cv2.putText(image, "GAS SUASA", (1175, 1790), cv2.FONT_HERSHEY_SIMPLEX, 1.0, color, 3, cv2.LINE_AA)
    cv2.putText(image, "JAKARTA", (1200, 1845), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 3, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".png", image)
    assert ok

    regions = _detect_colored_stamp_regions(encoded.tobytes(), decoded_image=image)

    assert any(
        box[0] <= 0.70 and box[1] <= 0.75 and box[2] >= 0.83 and box[3] >= 0.81
        for box in regions
    )


def test_page_visual_review_issue_is_created_even_without_data_tables():
    from backend.engine.table_extraction.pipeline import _build_page_visual_review_issues

    page = _FakeNativePage([
        (155, 142, 180, 150, "GAS", 0, 0, 0),
        (181, 142, 195, 150, "SUASA", 0, 0, 1),
    ])
    page.number = 2
    findings = _build_page_visual_review_issues(
        page, [[150, 130, 205, 160]], [],
    )
    assert len(findings) == 1
    assert findings[0]["page_number"] == 3
    assert findings[0]["code"] == "possible_visual_annotation_region"
    assert findings[0]["stamp_bbox"] == [150.0, 130.0, 205.0, 160.0]
    assert findings[0]["matched_text"] == "GAS SUASA"


def test_page_visual_review_deduplicates_region_already_in_table_findings():
    from backend.engine.table_extraction.pipeline import _build_page_visual_review_issues

    page = _FakeNativePage([(155, 142, 180, 150, "GAS", 0, 0, 0)])
    page.number = 0
    tables = [{
        "source_bbox": [100, 100, 300, 200],
        "review_issues": [{"code": "possible_stamp_or_handwriting_context", "stamp_bbox": [150, 130, 205, 160]}],
    }]
    assert _build_page_visual_review_issues(page, [[150, 130, 205, 160]], tables) == []


def test_native_page_stamp_regions_use_same_detector_and_cache(monkeypatch):
    from types import SimpleNamespace
    import backend.engine.ocr_adapter as adapter

    class FakePixmap:
        def tobytes(self, _kind):
            return b"fake-png"

    class FakePage:
        rect = SimpleNamespace(x0=10.0, y0=20.0, width=200.0, height=100.0)
        def __init__(self):
            self.render_calls = 0
        def get_pixmap(self, **_kwargs):
            self.render_calls += 1
            return FakePixmap()

    page = FakePage()
    calls = []
    monkeypatch.setattr(
        adapter, "_detect_colored_stamp_regions",
        lambda raw: calls.append(raw) or [[0.25, 0.20, 0.75, 0.80]],
    )

    first = adapter.get_page_stamp_regions(page)
    second = adapter.get_page_stamp_regions(page)

    assert first == [[60.0, 40.0, 160.0, 100.0]]
    assert second == first
    assert page.render_calls == 1
    assert calls == [b"fake-png"]


def test_page_stamp_regions_prefer_existing_ocr_proxy_provider():
    class Proxy:
        def __init__(self):
            self.calls = 0
        def get_stamp_regions(self):
            self.calls += 1
            return [[1, 2, 30, 40]]

    from backend.engine.ocr_adapter import get_page_stamp_regions
    page = Proxy()
    assert get_page_stamp_regions(page) == [[1.0, 2.0, 30.0, 40.0]]
    assert page.calls == 1


def test_inspect_pdf_emits_document_level_visual_warning_for_digital_page_without_table():
    import pymupdf
    from backend.engine.document_parser import inspect_pdf

    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((48, 72), "Digital source document", fontsize=12)
    page.draw_circle((150, 400), 34, color=(1, 0, 0), fill=(1, 0, 0))
    page.insert_text((128, 404), "STAMP", fontsize=11, color=(1, 1, 1))
    payload = document.tobytes()
    document.close()

    result = inspect_pdf(payload, run_ocr=False)

    assert result["pages"][0]["table_extraction_status"] == "no_table_detected"
    page_result = result["pages"][0]
    assert page_result["page_visual_regions"]
    assert len(page_result["page_review_issues"]) == 1
    issue = page_result["page_review_issues"][0]
    assert issue["code"] == "possible_visual_annotation_region"
    assert issue["matched_text"] == "STAMP"
    assert issue["stamp_bbox"] == issue["region_bbox"]
    assert page_result["smart_review_summary"]["pending_count"] == 1
    assert result["smart_review_summary"]["pending_count"] == 1
    assert result["review_required"] is True


def test_inspect_pdf_native_only_scan_still_surfaces_visual_regions_for_review():
    import io
    import pymupdf
    from PIL import Image, ImageDraw
    from backend.engine.document_parser import inspect_pdf

    image = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((350, 500, 550, 700), fill=(220, 20, 35))
    output = io.BytesIO()
    image.save(output, format="PNG")

    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=output.getvalue())
    payload = document.tobytes()
    document.close()

    result = inspect_pdf(payload, run_ocr=False)

    page_result = result["pages"][0]
    assert page_result["source_candidate"] in {"scan_candidate", "scan_with_text_layer"}
    assert page_result["table_extraction_status"] == "ocr_pending"
    assert page_result["page_visual_regions"]
    assert page_result["page_review_issues"]
    assert page_result["page_review_issues"][0]["location_status"] == "available"
    assert result["smart_review_summary"]["pending_count"] >= 1
