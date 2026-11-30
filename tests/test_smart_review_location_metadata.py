from backend.engine.table_extraction.structural_recognition import annotate_table_structure


def _table():
    return {
        "source_page": 16,
        "table_index": 1,
        "headers": ["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"],
        "header_rows": [["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"]],
        "header_detected": True,
        "column_count": 5,
        "rows": [
            ["21", "BROOM", "510801", "2", "PCS"],
            ["22", "OTHER ITEM", "510702", "1", "SET"],
        ],
        "row_source_bboxes": [
            [10, 90, 500, 110],
            [10, 112, 500, 132],
        ],
        "cell_source_bboxes": [
            [ [10, 90, 30, 110], [35, 90, 250, 110], [300, 90, 350, 110], [370, 90, 400, 110], [420, 90, 460, 110] ],
            [ [10, 112, 30, 132], [35, 112, 250, 132], [300, 112, 350, 132], [370, 112, 400, 132], [420, 112, 460, 132] ],
        ],
        "review_issues": [
            {
                "code": "possible_colored_stamp_overlap",
                "message": "Check source",
                "row_index": 0,
                "column_index": 2,
                "value": "510801",
                "source_bbox": [300, 90, 350, 110],
            },
            {
                "code": "row_alignment_uncertain",
                "message": "Check row alignment",
                "row_index": 1,
                "source_bbox": [10, 112, 500, 132],
            },
            {
                "code": "possible_sequence_gap",
                "message": "Check missing sequence",
                "row_indices": [0, 1],
            },
        ],
    }


def test_review_issue_gets_page_row_item_column_and_cell_location():
    table = _table()
    original_rows = [list(row) for row in table["rows"]]

    annotate_table_structure(table)

    issue = table["review_issues"][0]
    assert issue["page_number"] == 16
    assert issue["table_index"] == 1
    assert issue["row_index"] == 0  # backward compatible, zero-based
    assert issue["row_number"] == 1  # user-facing, one-based
    assert issue["item_identifier"] == "21"
    assert issue["column_index"] == 2
    assert issue["column_number"] == 3
    assert issue["column_name"] == "CODE"
    assert issue["cell_value"] == "510801"
    assert issue["cell_source_bbox"] == [300.0, 90.0, 350.0, 110.0]
    assert issue["row_source_bbox"] == [10.0, 90.0, 500.0, 110.0]
    assert table["rows"] == original_rows


def test_row_level_issue_gets_table_row_and_item_identifier_without_fake_column():
    table = _table()
    annotate_table_structure(table)

    issue = table["review_issues"][1]
    assert issue["row_number"] == 2
    assert issue["item_identifier"] == "22"
    assert "column_name" not in issue
    assert "cell_value" not in issue


def test_multi_row_issue_maps_each_affected_row_and_item_identifier():
    table = _table()
    annotate_table_structure(table)

    issue = table["review_issues"][2]
    assert issue["affected_rows"] == [
        {
            "row_index": 0,
            "row_number": 1,
            "item_identifier": "21",
            "source_bbox": [10.0, 90.0, 500.0, 110.0],
        },
        {
            "row_index": 1,
            "row_number": 2,
            "item_identifier": "22",
            "source_bbox": [10.0, 112.0, 500.0, 132.0],
        },
    ]


def test_item_identifier_is_not_guessed_when_header_does_not_identify_it():
    table = _table()
    table["headers"] = ["Reference text", "Description", "Code", "Qty", "Unit"]
    table["review_issues"] = [{"code": "row_alignment_uncertain", "row_index": 0}]

    annotate_table_structure(table)

    issue = table["review_issues"][0]
    assert issue["row_number"] == 1
    assert "item_identifier" not in issue
