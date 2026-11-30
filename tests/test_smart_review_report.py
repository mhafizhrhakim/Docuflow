from __future__ import annotations

from copy import deepcopy

from backend.engine.table_extraction.smart_review import build_smart_review_report
from backend.engine.table_extraction.structural_recognition import annotate_table_structure


def _table():
    return {
        "source_page": 16,
        "table_index": 1,
        "headers": ["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"],
        "rows": [
            ["34.", "SIKAT PIPA CONTOH", "900701", "6", "PCS"],
            ["35.", "SIKAT PIPA CONTOH", "900702", "4", "PCS"],
            ["36.", "SAPU GAGANG CONTOH", "", "6", "PCS"],
        ],
        "row_source_bboxes": [
            [20, 603, 566, 627],
            [20, 626, 566, 649],
            [20, 648, 566, 661],
        ],
        "cell_source_bboxes": [
            [[20, 603, 40, 627], [50, 603, 300, 627], [430, 603, 470, 627], [500, 603, 530, 627], [540, 603, 566, 627]],
            [[20, 626, 40, 649], [50, 626, 300, 649], [430, 626, 470, 649], [500, 626, 530, 649], [540, 626, 566, 649]],
            [[20, 648, 40, 661], [50, 648, 300, 661], None, [500, 648, 530, 661], [540, 648, 566, 661]],
        ],
        "review_issues": [
            {
                "code": "possible_colored_stamp_overlap",
                "message": "The code is partly overlapped by a stamp.",
                "row_index": 0,
                "column_index": 2,
                "value": "900701",
                "stamp_bbox": [421, 608, 479, 668],
            },
            {
                "code": "possible_colored_stamp_overlap",
                "message": "The code is covered by a stamp.",
                "row_index": 1,
                "column_index": 2,
                "value": "900702",
                "stamp_bbox": [421, 608, 479, 668],
            },
            {
                "code": "possible_missing_numeric_cell",
                "message": "The code cell is empty.",
                "row_index": 2,
                "column_index": 2,
                "value": "",
                "stamp_bbox": [421, 608, 479, 668],
            },
            {
                "code": "possible_colored_stamp_overlap",
                "message": "The full row may overlap the stamp.",
                "row_index": 2,
                "stamp_bbox": [421, 608, 479, 668],
            },
        ],
    }


def test_multiple_findings_for_same_row_become_one_review_item_without_merging_codes():
    table = _table()
    report = build_smart_review_report(table)

    assert report["summary"]["review_item_count"] == 3
    item36 = next(item for item in report["items"] if item["item_identifier"] == "36.")
    assert item36["row_number"] == 3
    assert item36["category"] == "multiple_findings"
    assert {finding["code"] for finding in item36["findings"]} == {
        "possible_missing_numeric_cell", "possible_colored_stamp_overlap",
    }
    assert item36["priority"] == "high"
    assert item36["status"] == "pending"
    assert item36["requires_source_verification"] is True
    assert item36["auto_corrected"] is False


def test_review_locations_map_item_number_and_column_without_guessing():
    table = _table()
    annotate_table_structure(table)
    report = table["smart_review_report"]

    item34 = next(item for item in report["items"] if item["item_identifier"] == "34.")
    finding = item34["findings"][0]
    assert item34["page_number"] == 16
    assert item34["table_index"] == 1
    assert item34["row_number"] == 1
    assert finding["column_name"] == "CODE"
    assert finding["cell_value"] == "900701"
    assert finding["cell_source_bbox"] == [430.0, 603.0, 470.0, 627.0]


def test_missing_identifier_header_does_not_guess_item_identifier_from_digits():
    table = _table()
    table["headers"] = ["Reference text", "Description", "Code", "Qty", "Unit"]
    report = build_smart_review_report(table)

    assert all(item["item_identifier"] is None for item in report["items"])
    assert [item["row_number"] for item in report["items"]] == [1, 2, 3]


def test_multi_row_issue_is_attached_to_each_explicitly_affected_row():
    table = _table()
    table["review_issues"] = [{
        "code": "possible_sequence_gap",
        "message": "One or more sequence numbers may be missing.",
        "row_indices": [0, 2],
    }]
    report = build_smart_review_report(table)

    assert [item["row_number"] for item in report["items"]] == [1, 3]
    assert [item["item_identifier"] for item in report["items"]] == ["34.", "36."]
    assert all(item["findings"][0]["category"] == "sequence_gap" for item in report["items"])


def test_unresolved_issue_stays_unresolved_instead_of_being_guessed_from_bbox():
    table = _table()
    table["review_issues"] = [{
        "code": "source_row_order_mismatch",
        "message": "Order conflict.",
        "source_bbox": [20, 600, 566, 660],
    }]
    report = build_smart_review_report(table)

    assert len(report["items"]) == 1
    assert report["items"][0]["row_number"] is None
    assert report["items"][0]["item_identifier"] is None
    assert report["summary"]["unresolved_location_count"] == 0
    assert report["summary"]["unresolved_row_association_count"] == 1
    assert report["items"][0]["location_status"] == "available"
    assert report["items"][0]["findings"][0]["location_bbox"] == [20.0, 600.0, 566.0, 660.0]


def test_review_report_is_deterministic_and_does_not_mutate_source_table():
    table = _table()
    before = deepcopy(table)

    first = build_smart_review_report(table)
    second = build_smart_review_report(table)

    assert first == second
    assert table == before
    assert len({item["review_id"] for item in first["items"]}) == len(first["items"])


def test_stamped_page_known_findings_map_to_items_34_35_and_36_without_document_rules():
    table = _table()
    report = build_smart_review_report(table)
    by_code = {
        item["item_identifier"]: item
        for item in report["items"]
    }

    assert by_code["34."]["findings"][0]["cell_value"] == "900701"
    assert by_code["35."]["findings"][0]["cell_value"] == "900702"
    assert by_code["36."]["row_number"] == 3
    assert {finding["code"] for finding in by_code["36."]["findings"]} == {
        "possible_missing_numeric_cell", "possible_colored_stamp_overlap",
    }


def test_page_level_smart_review_summary_aggregates_table_reports_without_mutation():
    from backend.engine.table_extraction.smart_review import build_smart_review_summary

    first = _table()
    second = _table()
    second["table_index"] = 2
    second["source_page"] = 17
    before_first = deepcopy(first)
    before_second = deepcopy(second)
    first["smart_review_report"] = build_smart_review_report(first)
    second["smart_review_report"] = build_smart_review_report(second)

    summary = build_smart_review_summary([first, second])

    assert summary["review_item_count"] == 6
    assert summary["finding_count"] == 8
    assert summary["tables_with_review_items"] == 2
    assert summary["correction_suggestions_separate"] is True
    assert first["rows"] == before_first["rows"]
    assert second["rows"] == before_second["rows"]


def test_empty_page_smart_review_summary_is_explicitly_empty():
    from backend.engine.table_extraction.smart_review import build_smart_review_summary

    assert build_smart_review_summary([]) == {
        "schema_version": 2,
        "review_item_count": 0,
        "finding_count": 0,
        "pending_count": 0,
        "unresolved_location_count": 0,
        "unresolved_row_association_count": 0,
        "tables_with_review_items": 0,
        "page_review_item_count": 0,
        "category_counts": {},
        "correction_suggestions_separate": True,
    }


def test_unresolved_location_counts_missing_geometry_not_missing_row_link():
    table = _table()
    table["review_issues"] = [{
        "code": "possible_visual_annotation_region",
        "message": "A visual warning has no reliable geometry.",
    }]
    report = build_smart_review_report(table)
    assert report["summary"]["unresolved_location_count"] == 1
    assert report["summary"]["unresolved_row_association_count"] == 1
    assert report["items"][0]["location_status"] == "unresolved"


def test_location_bbox_prefers_detected_region_and_preserves_stamp_bbox():
    table = _table()
    table["review_issues"] = [{
        "code": "possible_stamp_or_handwriting_context",
        "message": "Check stamp text.",
        "source_bbox": [390, 620, 445, 633],
        "stamp_bbox": [380, 610, 495, 650],
        "region_bbox": [380, 610, 495, 650],
        "location_source": "colored_ink_region_overlap",
    }]
    report = build_smart_review_report(table)
    finding = report["items"][0]["findings"][0]
    assert finding["location_status"] == "available"
    assert finding["location_bbox"] == [380.0, 610.0, 495.0, 650.0]
    assert finding["stamp_bbox"] == [380.0, 610.0, 495.0, 650.0]


def test_page_visual_review_findings_are_included_in_page_summary_without_tables():
    from backend.engine.table_extraction.smart_review import build_smart_review_summary

    summary = build_smart_review_summary([], page_review_issues=[{
        "code": "possible_visual_annotation_region",
        "message": "Check colored region.",
        "region_bbox": [10, 20, 50, 70],
        "stamp_bbox": [10, 20, 50, 70],
    }])
    assert summary["review_item_count"] == 1
    assert summary["finding_count"] == 1
    assert summary["page_review_item_count"] == 1
    assert summary["unresolved_location_count"] == 0
    assert summary["category_counts"] == {"visual_annotation": 1}


def test_document_smart_review_summary_aggregates_every_page():
    from backend.engine.table_extraction.smart_review import aggregate_smart_review_summaries

    result = aggregate_smart_review_summaries([
        {"smart_review_summary": {
            "review_item_count": 2, "finding_count": 3, "pending_count": 2,
            "unresolved_location_count": 1, "unresolved_row_association_count": 0,
            "tables_with_review_items": 1, "page_review_item_count": 1,
            "category_counts": {"stamp_overlap": 2, "visual_annotation": 1},
        }},
        {"smart_review_summary": {
            "review_item_count": 1, "finding_count": 1, "pending_count": 1,
            "unresolved_location_count": 0, "unresolved_row_association_count": 1,
            "tables_with_review_items": 0, "page_review_item_count": 1,
            "category_counts": {"visual_annotation": 1},
        }},
    ])
    assert result["review_item_count"] == 3
    assert result["finding_count"] == 4
    assert result["unresolved_location_count"] == 1
    assert result["unresolved_row_association_count"] == 1
    assert result["category_counts"] == {"stamp_overlap": 2, "visual_annotation": 2}


def test_distinct_stamp_words_in_one_shared_region_are_not_deduplicated():
    table = {
        "source_page": 1,
        "table_index": 1,
        "headers": ["Description"],
        "rows": [],
        "review_issues": [
            {
                "code": "possible_stamp_or_handwriting_context",
                "message": "Text overlaps a colored stamp region.",
                "value": "RecretEy",
                "source_bbox": [391.07, 621.9, 445.56, 632.53],
                "stamp_bbox": [388.76, 624.99, 498.96, 690.44],
                "region_bbox": [388.76, 624.99, 498.96, 690.44],
                "location_source": "colored_ink_region_overlap",
            },
            {
                "code": "possible_stamp_or_handwriting_context",
                "message": "Text overlaps a colored stamp region.",
                "value": "GAS SUASA!YCGD2",
                "source_bbox": [389.35, 624.64, 493.89, 646.93],
                "stamp_bbox": [388.76, 624.99, 498.96, 690.44],
                "region_bbox": [388.76, 624.99, 498.96, 690.44],
                "location_source": "colored_ink_region_overlap",
            },
        ],
    }

    report = build_smart_review_report(table)

    assert report["summary"]["finding_count"] == 2
    findings = report["items"][0]["findings"]
    assert {finding["cell_value"] for finding in findings} == {
        "RecretEy", "GAS SUASA!YCGD2",
    }
    assert {
        tuple(finding["source_bbox"]) for finding in findings
    } == {
        (391.07, 621.9, 445.56, 632.53),
        (389.35, 624.64, 493.89, 646.93),
    }
    assert all(finding["stamp_bbox"] == [388.76, 624.99, 498.96, 690.44] for finding in findings)


def test_exact_duplicate_stamp_finding_is_still_deduplicated():
    issue = {
        "code": "possible_stamp_or_handwriting_context",
        "message": "Text overlaps a colored stamp region.",
        "value": "RecretEy",
        "source_bbox": [391.07, 621.9, 445.56, 632.53],
        "stamp_bbox": [388.76, 624.99, 498.96, 690.44],
        "region_bbox": [388.76, 624.99, 498.96, 690.44],
    }
    table = {"source_page": 1, "table_index": 1, "rows": [], "review_issues": [issue, dict(issue)]}
    report = build_smart_review_report(table)
    assert report["summary"]["finding_count"] == 1
