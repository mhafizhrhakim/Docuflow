from backend.engine.table_extractor import (
    _compact_identifier_lane_profile,
    _is_repeated_identifier_data_line,
    _repeated_identifier_table_is_structurally_better,
    _split_repeated_quantity_measure,
    _tables_share_recovered_row_geometry,
)


def _row_line(y, identifier, price, total):
    values = [
        (identifier, 56.0, 62.0),
        ("2", 74.0, 79.0),
        ("sets", 86.0, 104.0),
        ("Replacement part description", 125.0, 260.0),
        (price, 423.0, 458.0),
        (total, 515.0, 551.0),
    ]
    runs = [
        {"text": text, "x0": x0, "x1": x1, "y0": y - 4, "y1": y + 4}
        for text, x0, x1 in values
    ]
    return {"y": float(y), "x0": 56.0, "x1": 551.0, "runs": runs}


def test_two_child_identifier_rows_are_recognized_symmetrically():
    first = _row_line(438.0, "a", "320,000", "640,000")
    second = _row_line(464.0, "b", "160,000", "320,000")
    lines = [first, second]

    assert _is_repeated_identifier_data_line(first, lines, 595.0)
    assert _is_repeated_identifier_data_line(second, lines, 595.0)


def test_repeated_identifier_recovery_wins_over_parent_context_merged_geometry():
    merged_geometry = {
        "row_count": 3,
        "column_count": 5,
        "headers": ["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"],
        "rows": [
            ["1", "", "Parent description and details", "(YEN)", "(YEN)"],
            ["a 2", "sets", "Detail and child description", "320,000", "640,000"],
            ["b 2", "sets", "Pilot description", "160,000", "320,000"],
        ],
        "row_source_bboxes": [
            [56.0, 247.0, 551.0, 393.0],
            [56.0, 397.0, 551.0, 444.0],
            [56.0, 459.0, 551.0, 469.0],
        ],
    }
    recovered = {
        "row_count": 2,
        "column_count": 5,
        "header_detected": True,
        "headers": ["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"],
        "rows": [
            ["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
            ["b", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
        ],
        "row_source_bboxes": [
            [56.0, 434.0, 551.0, 444.0],
            [56.0, 459.0, 551.0, 469.0],
        ],
    }

    assert _compact_identifier_lane_profile(merged_geometry) == (1 / 3, 1)
    assert _compact_identifier_lane_profile(recovered) == (1.0, 2)
    assert _repeated_identifier_table_is_structurally_better(merged_geometry, recovered)
    assert _tables_share_recovered_row_geometry(merged_geometry, recovered)


def test_quantity_and_unit_text_stay_in_one_source_cell_when_cell_geometry_exists():
    table = {
        "headers": ["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"],
        "header_rows": [["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"]],
        "rows": [
            ["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
            ["b", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
        ],
        "cell_source_bboxes": [
            [
                [56, 434, 62, 444], [74, 434, 104, 444],
                [125, 434, 260, 444], [423, 434, 458, 444], [515, 434, 551, 444],
            ],
            [
                [56, 459, 62, 469], [74, 459, 104, 469],
                [125, 459, 260, 469], [423, 459, 458, 469], [515, 459, 551, 469],
            ],
        ],
        "column_count": 5,
        "row_count": 2,
    }

    _split_repeated_quantity_measure(table)

    assert table["headers"] == ["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"]
    assert table["rows"][0][1] == "2 sets"
    assert table["rows"][1][1] == "2 sets"
    assert table["column_count"] == 5


def test_quantity_unit_fallback_remains_available_without_cell_geometry():
    table = {
        "headers": ["ITEM", "QTY", "DESCRIPTION"],
        "header_rows": [["ITEM", "QTY", "DESCRIPTION"]],
        "rows": [["a", "2 sets", "Main valve"], ["b", "3 pcs", "Pilot valve"]],
        "column_count": 3,
        "row_count": 2,
    }

    _split_repeated_quantity_measure(table)

    assert table["headers"] == ["ITEM", "QTY", "QTY unit", "DESCRIPTION"]
    assert table["header_rows"] == [["ITEM", "QTY", "", "DESCRIPTION"]]  # no invented or duplicated label
    assert table["rows"] == [["a", "2", "sets", "Main valve"], ["b", "3", "pcs", "Pilot valve"]]
