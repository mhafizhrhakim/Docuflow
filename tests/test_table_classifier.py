from backend.engine import table_extractor
from backend.engine.table_extraction import table_classifier


def test_classifier_helpers_are_exposed_through_legacy_orchestrator():
    names = (
        "_effective_candidate_column_count",
        "_is_alternating_label_value_grid_candidate",
        "_looks_like_label_value_region",
        "_looks_like_sparse_form_band",
        "filter_non_data_table_regions",
    )
    for name in names:
        assert getattr(table_extractor, name) is getattr(table_classifier, name)


def test_effective_candidate_column_count_only_trims_universally_empty_trailing_lanes():
    candidate = {
        "column_count": 4,
        "rows": [["ID", "", "Description", ""], ["1", "", "Valve", ""]],
    }
    assert table_classifier._effective_candidate_column_count(candidate) == 3


def test_alternating_label_value_grid_uses_repeated_geometry_and_cell_pairs():
    rows = [
        ["Customer", "Acme Marine Ltd", "Invoice Date", "2026-04-18"],
        ["Address", "18 Harbor Road, Singapore", "Payment Terms", "Thirty days net"],
    ]
    boxes = []
    for y in (0, 20):
        boxes.append([
            [0, y, 40, y + 12], [42, y, 150, y + 12],
            [160, y, 205, y + 12], [207, y, 330, y + 12],
        ])
    candidate = {"rows": rows, "column_count": 4, "cell_bboxes": boxes}
    assert table_classifier._is_alternating_label_value_grid_candidate(candidate)


def test_alternating_grid_classifier_does_not_accept_missing_geometry():
    candidate = {
        "column_count": 4,
        "rows": [["Customer", "Acme Marine", "Invoice Date", "2026-04-18"]] * 2,
    }
    assert not table_classifier._is_alternating_label_value_grid_candidate(candidate)


def test_label_value_region_rejects_repeated_numeric_identifier_lane():
    table = {
        "headers": ["No", "Description", "Qty", "Unit"],
        "rows": [["101", "Valve assembly", "2", "PCE"], ["102", "Pump assembly", "1", "SET"]],
        "column_count": 4,
        "row_count": 2,
    }
    assert not table_classifier._looks_like_label_value_region(table)


def test_sparse_form_band_requires_spatially_separated_labels():
    assert table_classifier._looks_like_sparse_form_band(
        [], [["Supplier", "", "Invoice", ""]], 4
    )
    assert not table_classifier._looks_like_sparse_form_band(
        [], [["Item", "Valve", "2", "PCE"]], 4
    )


def test_filter_drops_overlapping_header_only_fragment_but_keeps_independent_table():
    row_backed = {
        "rows": [["1", "Valve"], ["2", "Pump"]],
        "row_count": 2,
        "column_count": 2,
        "header_detected": True,
        "source_bbox": [0, 0, 200, 100],
        "row_source_bboxes": [[0, 20, 200, 40], [0, 40, 200, 60]],
        "detection_strategy": "geometry_header_anchored",
    }
    overlapping_header_only = {
        "rows": [], "row_count": 0, "headers": ["No", "Description"],
        "source_bbox": [2, 2, 198, 98],
    }
    independent_header_only = {
        "rows": [], "row_count": 0, "headers": ["A", "B"],
        "source_bbox": [300, 0, 450, 40],
        "header_source_bbox": [300, 0, 450, 20],
        "column_count": 2,
        "header_detected": True,
        "detection_strategy": "native_ruled_header_only",
    }
    result = table_classifier.filter_non_data_table_regions(
        [overlapping_header_only, row_backed, independent_header_only]
    )
    assert result == [row_backed, independent_header_only]


def test_legacy_filter_returns_the_classifier_result_without_mutating_input():
    table = {
        "rows": [["1", "Valve"], ["2", "Pump"]],
        "row_count": 2,
        "column_count": 2,
        "header_detected": True,
        "source_bbox": [0, 0, 200, 100],
        "row_source_bboxes": [[0, 20, 200, 40], [0, 40, 200, 60]],
        "detection_strategy": "geometry_header_anchored",
    }
    snapshot = {key: value[:] if isinstance(value, list) else value for key, value in table.items()}
    result = table_extractor.filter_non_data_table_regions([table])
    assert result == [table]
    assert table == snapshot


def test_publication_gate_rejects_unheaded_free_form_label_value_prose():
    candidate = {
        "rows": [
            ["Customer", "Acme Marine Ltd", "Invoice Date", "18 April 2026"],
            ["Address", "18 Harbor Road Singapore", "Payment Terms", "Thirty days net"],
        ],
        "column_count": 4,
        "row_count": 2,
        "source_bbox": [20, 20, 560, 130],
        "row_source_bboxes": [[20, 25, 560, 65], [20, 75, 560, 115]],
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == []


def test_publication_gate_rejects_header_fragment_that_contains_no_data_row():
    candidate = {
        "headers": ["DESCRIPTION", "CODE"],
        "rows": [["NO.) DESCRIPTION", ""]],
        "column_count": 2,
        "row_count": 1,
        "header_detected": True,
        "source_bbox": [10, 10, 240, 48],
        "header_source_bbox": [10, 10, 240, 28],
        "row_source_bboxes": [[10, 29, 240, 47]],
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == []


def test_publication_gate_keeps_repeated_borderless_item_rows_with_geometry():
    candidate = {
        "headers": ["NO.", "DESCRIPTION", "QTY", "UNIT"],
        "rows": [["01", "Valve assembly", "2", "PCS"], ["02", "Pump assembly", "1", "SET"]],
        "column_count": 4,
        "row_count": 2,
        "header_detected": True,
        "source_bbox": [20, 20, 560, 130],
        "row_source_bboxes": [[20, 60, 560, 85], [20, 90, 560, 115]],
        "detection_strategy": "geometry_header_anchored",
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == [candidate]


def test_publication_gate_rejects_alternating_label_value_form_grid_as_data_table():
    candidate = {
        "table_role": "source_grid",
        "layout_type": "source_grid",
        "source_grid_kind": "alternating_label_value",
        "is_source_table": True,
        "headers": [],
        "rows": [["Vessel", "MV ARUNIKA", "Invoice Date", "10 Nov 2026"]],
        "column_count": 4,
        "row_count": 1,
        "source_bbox": [20, 20, 560, 80],
        "row_source_bboxes": [[20, 20, 560, 80]],
        "detection_strategy": "lines",
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == []


def test_publication_gate_rejects_unheaded_two_column_form_without_losing_source_text():
    candidate = {
        "rows": [
            ["Vessel", "MV ARUNIKA"],
            ["Forwarder", "PT CONTOH GUDANG LOGISTIK"],
            ["Port", "PELABUHAN CONTOH"],
        ],
        "column_count": 2,
        "row_count": 3,
        "source_bbox": [20, 20, 540, 120],
        "row_source_bboxes": [[20, 25, 540, 50], [20, 55, 540, 80], [20, 85, 540, 110]],
        "detection_strategy": "lines",
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == []


def test_publication_gate_keeps_two_column_table_with_header_and_numeric_values():
    candidate = {
        "headers": ["Indicator", "Value"],
        "rows": [["Fuel consumption", "125.5"], ["Daily average", "118.2"]],
        "column_count": 2,
        "row_count": 2,
        "header_detected": True,
        "source_bbox": [20, 20, 540, 100],
        "row_source_bboxes": [[20, 55, 540, 75], [20, 78, 540, 98]],
        "detection_strategy": "lines",
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == [candidate]


def test_publication_gate_rejects_two_column_boxed_prose_panel_with_header():
    candidate = {
        "headers": ["SHIP TO / CONSIGNEE", "DELIVERY REFERENCES"],
        "rows": [[
            "PT CAKRAWALA MARITIM\nJl. Pelabuhan Raya No. 28, Jakarta Utara 14440, Indonesia\nVessel: MV ARUNIKA\nDelivery point: Jakarta Port - Warehouse Gate 2",
            "Delivery date: 10 November 2026\nCustomer PO: PO-CM-2026-044\nQuotation ref: QTN-STP-2026-118\nInvoice ref.: INV-STP-2026-118",
        ]],
        "column_count": 2,
        "row_count": 1,
        "header_detected": True,
        "source_bbox": [90, 130, 845, 265],
        "row_source_bboxes": [[90, 150, 845, 265]],
        "detection_strategy": "lines",
        "layout_type": "source_grid",
        "is_source_table": True,
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == []


def test_publication_gate_keeps_single_row_two_column_table_with_compact_values():
    candidate = {
        "headers": ["Item", "Quantity"],
        "rows": [["Valve assembly", "12"]],
        "column_count": 2,
        "row_count": 1,
        "header_detected": True,
        "source_bbox": [20, 20, 300, 80],
        "row_source_bboxes": [[20, 45, 300, 70]],
        "detection_strategy": "lines",
        "layout_type": "source_grid",
        "is_source_table": True,
    }
    assert table_classifier.filter_non_data_table_regions([candidate]) == [candidate]


def test_region_classifier_distinguishes_physical_tables_from_document_forms_and_ambiguity():
    physical_ruled = {
        "headers": ["No", "Description", "Qty"],
        "rows": [["1", "Valve assembly", "2"], ["2", "Pump assembly", "4"]],
        "row_count": 2,
        "column_count": 3,
        "header_detected": True,
        "source_bbox": [10, 10, 300, 100],
        "row_source_bboxes": [[10, 35, 300, 60], [10, 65, 300, 90]],
        "detection_strategy": "lines",
    }
    document_form = {
        "headers": [],
        "rows": [["Customer", "Acme Marine Ltd", "Invoice Date", "18 Nov 2026"]],
        "row_count": 1,
        "column_count": 4,
        "source_bbox": [10, 120, 400, 180],
        "row_source_bboxes": [[10, 120, 400, 180]],
        "source_grid_kind": "alternating_label_value",
        "detection_strategy": "lines",
    }
    ambiguous = {
        "headers": ["Reference", "Description"],
        "rows": [["A-1", "Valve assembly"], ["A-2", "Pump assembly"]],
        "row_count": 2,
        "column_count": 2,
        "source_bbox": [10, 200, 300, 260],
        "detection_strategy": "unknown_candidate_source",
    }

    result = table_classifier.classify_table_regions([physical_ruled, document_form, ambiguous])

    assert result["physical_tables"] == [physical_ruled]
    assert [item["classification"] for item in result["regions"]] == [
        "physical_table", "document_form", "needs_review",
    ]
    assert result["summary"] == {
        "candidate_count": 3,
        "physical_table_count": 1,
        "document_form_region_count": 1,
        "non_table_region_count": 0,
        "review_candidate_count": 1,
    }
    assert "insufficient_physical_table_evidence" in result["review_candidates"][0]["reason_codes"]
    # Region diagnostics must not duplicate or mutate candidate cell content.
    assert "rows" not in result["review_candidates"][0]
    assert ambiguous["rows"][0] == ["A-1", "Valve assembly"]


def test_region_classifier_marks_free_form_text_as_review_not_published_table():
    candidate = {
        "headers": ["Reference", "Description"],
        "rows": [["A-1", "Valve assembly"], ["A-2", "Pump assembly"]],
        "row_count": 2,
        "column_count": 2,
        "source_bbox": [10, 10, 300, 100],
        # No row/cell geometry and no recognized source detector provenance.
        "detection_strategy": "unknown_candidate_source",
    }

    result = table_classifier.classify_table_regions([candidate])

    assert result["physical_tables"] == []
    assert len(result["review_candidates"]) == 1
    assert "missing_row_or_cell_geometry" in result["review_candidates"][0]["reason_codes"]


def test_region_classifier_keeps_header_only_region_when_physical_rules_are_proven():
    candidate = {
        "headers": ["Item", "Description"],
        "rows": [],
        "row_count": 0,
        "column_count": 2,
        "header_detected": True,
        "source_bbox": [10, 10, 300, 40],
        "header_source_bbox": [10, 15, 300, 35],
        "detection_strategy": "native_ruled_header_only",
    }

    result = table_classifier.classify_table_regions([candidate])

    assert result["physical_tables"] == [candidate]
    assert result["regions"][0]["classification"] == "physical_table"


def test_region_classifier_marks_explicit_non_source_candidates_without_publishing():
    candidate = {
        "rows": [["A", "B"]],
        "row_count": 1,
        "column_count": 2,
        "source_bbox": [10, 10, 200, 40],
        "is_source_table": False,
    }

    result = table_classifier.classify_table_regions([candidate])

    assert result["physical_tables"] == []
    assert result["non_table_regions"][0]["classification"] == "non_table"
    assert result["non_table_regions"][0]["reason_codes"] == ["explicitly_not_a_source_table"]


def test_region_classifier_rejects_geometry_candidate_that_spans_two_independent_ruled_tables():
    left = {
        "headers": ["Item", "Description", "Qty"],
        "rows": [["A-01", "Hydraulic pump", "2"], ["A-02", "Seal kit", "5"]],
        "row_count": 2,
        "column_count": 3,
        "header_detected": True,
        "source_bbox": [30, 100, 277, 172],
        "row_source_bboxes": [[30, 124, 277, 148], [30, 148, 277, 172]],
        "detection_strategy": "lines",
    }
    right = {
        "headers": ["Code", "Work scope", "Hours"],
        "rows": [["W-01", "Inspection", "3"], ["W-02", "Load testing", "4"]],
        "row_count": 2,
        "column_count": 3,
        "header_detected": True,
        "source_bbox": [410, 100, 675, 172],
        "row_source_bboxes": [[410, 124, 675, 148], [410, 148, 675, 172]],
        "detection_strategy": "lines",
    }
    merged_geometry = {
        "headers": ["Item", "Description", "Qty", "Code", "Work scope", "Hours"],
        "rows": [
            ["A-01", "Hydraulic pump", "2", "W-01", "Inspection", "3"],
            ["A-02", "Seal kit", "5", "W-02", "Load testing", "4"],
        ],
        "row_count": 2,
        "column_count": 6,
        "header_detected": True,
        "source_bbox": [34, 107.4, 640.34, 166.39],
        "row_source_bboxes": [[34, 131.4, 623.45, 142.39], [34, 155.4, 623.45, 166.39]],
        "detection_strategy": "geometry_header_anchored",
    }

    result = table_classifier.classify_table_regions([left, right, merged_geometry])

    assert result["physical_tables"] == [left, right]
    assert result["regions"][2]["classification"] == "non_table"
    assert result["regions"][2]["reason_codes"] == [
        "composite_candidate_spans_multiple_ruled_regions"
    ]
