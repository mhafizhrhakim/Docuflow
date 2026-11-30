from types import SimpleNamespace

from backend.engine.table_extractor import (
    _attach_parent_item_context,
    _infer_context_column_index,
    _infer_item_identifier_column_index,
    _infer_text_column_index,
)


def _table_without_headers():
    rows = [
        ["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
        ["b", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
    ]
    cell_boxes = [
        [
            [40, 200, 52, 212],
            [70, 200, 96, 212],
            [120, 200, 270, 212],
            [320, 200, 360, 212],
            [400, 200, 450, 212],
        ],
        [
            [40, 240, 52, 252],
            [70, 240, 96, 252],
            [120, 240, 278, 252],
            [320, 240, 360, 252],
            [400, 240, 450, 252],
        ],
    ]
    return {
        "column_count": 5,
        "headers": ["", "", "", "", ""],
        "rows": rows,
        "source_bbox": [40, 140, 450, 260],
        "row_source_bboxes": [[40, 200, 450, 220], [40, 240, 450, 260]],
        "cell_source_bboxes": cell_boxes,
    }


def test_headerless_parent_description_column_comes_from_content_and_geometry():
    table = _table_without_headers()

    assert _infer_text_column_index(table) == 2
    assert _infer_context_column_index(table, [120, 150, 290, 165]) == 2


def test_parent_context_without_readable_identifier_uses_inferred_column_not_fixed_index_or_token():
    table = _table_without_headers()

    class FakePage:
        rect = SimpleNamespace(width=500, height=800)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            assert sort is True
            return [
                (40, 200, 52, 212, "a", 0, 0, 0),
                (40, 240, 52, 252, "b", 0, 0, 1),
            ]

    visual_lines = [
        {
            "y": 155,
            "runs": [{"text": "Cargo Tank Safety Relief Valve Spares", "x0": 120, "x1": 292, "y0": 150, "y1": 160}],
        },
        {
            "y": 174,
            "runs": [{"text": "Model: PSL-MP21-264(B)", "x0": 120, "x1": 230, "y0": 169, "y1": 179}],
        },
        {
            "y": 188,
            "runs": [{"text": "Size: 6 x 8", "x0": 120, "x1": 180, "y0": 183, "y1": 193}],
        },
    ]

    _attach_parent_item_context(FakePage(), table, visual_lines)

    parent = table["parent_item_context"]
    assert parent["identifier"] is None
    assert parent["description"] == "Cargo Tank Safety Relief Valve Spares"
    assert parent["detail_lines"] == ["Model: PSL-MP21-264(B)", "Size: 6 x 8"]
    assert parent["column_index"] == 2
    assert parent["child_item_ids"] == ["a", "b"]
    assert [link["child_identifier"] for link in table["row_parent_links"]] == ["a", "b"]
    assert table["review_required"] is True



def test_parent_context_recovers_multiline_details_after_parent_heading():
    table = _table_without_headers()
    table["rows"] = [
        ["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
        ["b", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
    ]
    table["row_source_bboxes"] = [[40, 300, 450, 320], [40, 340, 450, 360]]
    table["cell_source_bboxes"] = [
        [[40, 300, 52, 312], [70, 300, 96, 312], [120, 300, 270, 312], [320, 300, 360, 312], [400, 300, 450, 312]],
        [[40, 340, 52, 352], [70, 340, 96, 352], [120, 340, 278, 352], [320, 340, 360, 352], [400, 340, 450, 352]],
    ]

    class FakePage:
        rect = SimpleNamespace(width=500, height=1000)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            return [
                (40, 304, 52, 316, "a", 0, 0, 0),
                (40, 344, 52, 356, "b", 0, 0, 1),
            ]

    visual_lines = [
        {"y": 80, "runs": [
            {"text": "1", "x0": 40, "x1": 48, "y0": 75, "y1": 85},
            {"text": "Cargo Tank Safety Relief Valve Spares", "x0": 120, "x1": 292, "y0": 75, "y1": 85},
        ]},
        {"y": 110, "runs": [{"text": "Model: PSL-MP21-264(B)", "x0": 120, "x1": 240, "y0": 105, "y1": 115}]},
        {"y": 140, "runs": [{"text": "Size: 6 x 8", "x0": 120, "x1": 185, "y0": 135, "y1": 145}]},
        {"y": 170, "runs": [{"text": "Set Pressure: 12.75 Bar", "x0": 120, "x1": 245, "y0": 165, "y1": 175}]},
    ]

    _attach_parent_item_context(FakePage(), table, visual_lines)

    parent = table["parent_item_context"]
    assert parent["identifier"] == "1"
    assert parent["detail_lines"] == [
        "Model: PSL-MP21-264(B)", "Size: 6 x 8", "Set Pressure: 12.75 Bar",
    ]
    assert parent["description"] == "Cargo Tank Safety Relief Valve Spares"
    assert parent["detail_lines"] == [
        "Model: PSL-MP21-264(B)", "Size: 6 x 8", "Set Pressure: 12.75 Bar",
    ]



def test_parent_child_identifier_lane_supports_hierarchical_tokens_without_letter_only_rule():
    table = _table_without_headers()
    table["rows"] = [
        ["2.1", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
        ["2.2", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
    ]
    assert _infer_item_identifier_column_index(table) == 0

    class FakePage:
        rect = SimpleNamespace(width=500, height=800)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            return [
                (40, 200, 56, 212, "2.1", 0, 0, 0),
                (40, 240, 56, 252, "2.2", 0, 0, 1),
            ]

    visual_lines = [
        {
            "y": 155,
            "runs": [
                {"text": "2", "x0": 40, "x1": 48, "y0": 150, "y1": 160},
                {"text": "Cargo Tank Safety Relief Valve Spares", "x0": 120, "x1": 292, "y0": 150, "y1": 160},
            ],
        }
    ]
    _attach_parent_item_context(FakePage(), table, visual_lines)
    parent = table["parent_item_context"]
    assert parent["identifier"] == "2"
    assert parent["identifier_column_index"] == 0
    assert parent["column_index"] == 2
    assert parent["child_item_ids"] == ["2.1", "2.2"]
    assert [link["child_identifier"] for link in table["row_parent_links"]] == ["2.1", "2.2"]


def test_column_header_token_is_not_misread_as_parent_identifier():
    table = _table_without_headers()
    table["headers"] = ["ITEM", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"]
    table["header_rows"] = [table["headers"]]
    table["header_cells"] = [
        {"row": 0, "column": 0, "text": "ITEM", "source_bbox": [40, 130, 65, 142]},
    ]

    class FakePage:
        rect = SimpleNamespace(width=500, height=800)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            return [
                (40, 200, 52, 212, "a", 0, 0, 0),
                (40, 240, 52, 252, "b", 0, 0, 1),
            ]

    visual_lines = [
        {"y": 155, "runs": [
            {"text": "ITEM", "x0": 40, "x1": 65, "y0": 150, "y1": 160},
            {"text": "Cargo Tank Safety Relief Valve Spares", "x0": 120, "x1": 292, "y0": 150, "y1": 160},
        ]},
        {"y": 174, "runs": [
            {"text": "Model: PSL-MP21-264(B)", "x0": 120, "x1": 230, "y0": 169, "y1": 179},
        ]},
        {"y": 188, "runs": [
            {"text": "Size: 6 x 8", "x0": 120, "x1": 180, "y0": 183, "y1": 193},
        ]},
    ]

    _attach_parent_item_context(FakePage(), table, visual_lines)

    parent = table["parent_item_context"]
    assert parent["identifier"] is None
    assert parent["description"] == "Cargo Tank Safety Relief Valve Spares"
    assert parent["detail_lines"] == ["Model: PSL-MP21-264(B)", "Size: 6 x 8"]
    assert parent["identifier_needs_review"] is True
    assert [link["parent_identifier"] for link in table["row_parent_links"]] == [None, None]


def test_document_header_above_table_header_is_not_attached_as_parent_context():
    table = _table_without_headers()
    table.update({
        "headers": ["NO.", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"],
        "header_rows": [["NO.", "QTY", "DESCRIPTION", "UNIT PRICE", "TOTAL"]],
        "header_source_bbox": [40, 120, 450, 132],
        "row_source_bboxes": [[40, 200, 450, 220], [40, 240, 450, 260]],
    })

    class FakePage:
        rect = SimpleNamespace(width=500, height=800)
        number = 0

        @staticmethod
        def get_text(_kind, sort=True):
            return [
                (40, 200, 52, 212, "a", 0, 0, 0),
                (40, 240, 52, 252, "b", 0, 0, 1),
            ]

    visual_lines = [
        {
            "y": 80,
            "runs": [
                {"text": "VESSEL", "x0": 40, "x1": 82, "y0": 75, "y1": 85},
                {"text": ": GAS QUILA", "x0": 120, "x1": 185, "y0": 75, "y1": 85},
            ],
        },
    ]

    _attach_parent_item_context(FakePage(), table, visual_lines)

    assert "parent_item_context" not in table
    assert "row_parent_links" not in table


def _repeated_numeric_parent_context_fixture(*, include_details: bool = True, full_header: bool = False):
    rows = [
        ["Main Body Soft Parts Set", "2 sets", "320,000", "640,000", "84819000"],
        ["Pilot Valve Soft Parts Set", "2 sets", "160,000", "320,000", "84819000"],
    ]
    cell_boxes = [
        [
            [326, 1098, 530, 1128], [630, 1096, 690, 1124],
            [728, 1095, 793, 1123], [853, 1094, 925, 1125],
            [948, 1093, 1029, 1122],
        ],
        [
            [326, 1126, 532, 1153], [631, 1124, 688, 1151],
            [730, 1124, 787, 1151], [857, 1123, 921, 1148],
            [950, 1122, 1027, 1149],
        ],
    ]
    if full_header:
        headers = ["ITEM", "QTY", "UNIT PRICE", "TOTAL", "HS code"]
        header_cells = [
            {"row": 0, "column": index, "text": value, "source_bbox": box}
            for index, (value, box) in enumerate(zip(headers, [
                [251, 1066, 326, 1096], [326, 1066, 630, 1096],
                [630, 1066, 728, 1096], [728, 1066, 853, 1096],
                [853, 1066, 1029, 1096],
            ]))
        ]
        header_bbox = [251, 1066, 1029, 1096]
    else:
        headers = ["", "", "", "", "HS code"]
        # Model the sparse structure output: placeholder geometry exists for
        # every lane, but only the rightmost header actually contains text.
        header_cells = [
            {"row": 0, "column": index, "text": "", "source_bbox": box}
            for index, box in enumerate([
                [251, 1066, 326, 1096], [326, 1066, 630, 1096],
                [630, 1066, 728, 1096], [728, 1066, 853, 1096],
            ])
        ]
        header_cells.append({
            "row": 0, "column": 4, "text": "HS code",
            "source_bbox": [955, 1066, 1026, 1096],
        })
        header_bbox = [955, 1066, 1026, 1096]

    table = {
        "column_count": 5,
        "headers": headers,
        "header_rows": [headers],
        "header_source_bbox": header_bbox,
        "header_source_bboxes": [header_bbox],
        "header_cells": header_cells,
        "rows": rows,
        "source_bbox": [251, 891, 1029, 1153],
        "row_source_bboxes": [
            [251, 1094, 1029, 1128],
            [326, 1122, 1027, 1153],
        ],
        "cell_source_bboxes": cell_boxes,
        "row_recovery_strategy": "ocr_repeated_numeric_lanes",
    }
    visual_lines = [
        {
            "y": 908.5,
            "runs": [
                {"text": "1)", "x0": 251.0, "x1": 269.0, "y0": 895.0, "y1": 922.0},
                {
                    "text": "Soft Parts For Cargo Tank Safety Valves",
                    "x0": 326.0, "x1": 680.0, "y0": 891.0, "y1": 920.0,
                },
            ],
        },
        {
            "y": 1113.0,
            "runs": [{
                "text": "Main Body Soft Parts Set",
                "x0": 326.0, "x1": 530.0, "y0": 1098.0, "y1": 1128.0,
            }],
        },
        {
            "y": 1139.5,
            "runs": [{
                "text": "Pilot Valve Soft Parts Set",
                "x0": 326.0, "x1": 532.0, "y0": 1126.0, "y1": 1153.0,
            }],
        },
    ]
    if include_details:
        visual_lines[1:1] = [
            {"y": 928.0, "runs": [{"text": "Model : ABC-21", "x0": 329.0, "x1": 470.0, "y0": 913.0, "y1": 943.0}]},
            {"y": 954.5, "runs": [{"text": "Size : 6 x 8", "x0": 330.0, "x1": 432.0, "y0": 941.0, "y1": 968.0}]},
            {"y": 981.5, "runs": [{"text": "Pressure : 12.75 Bar", "x0": 329.0, "x1": 523.0, "y0": 968.0, "y1": 995.0}]},
        ]
    page = SimpleNamespace(rect=SimpleNamespace(width=1240.0, height=1755.0), number=0)
    return page, table, visual_lines


def test_repeated_numeric_parent_is_recovered_above_sparse_header_with_aligned_details():
    page, table, visual_lines = _repeated_numeric_parent_context_fixture()

    _attach_parent_item_context(page, table, visual_lines)

    parent = table["parent_item_context"]
    assert parent["identifier"] == "1"
    assert parent["description"] == "Soft Parts For Cargo Tank Safety Valves"
    assert parent["detail_lines"] == [
        "Model : ABC-21", "Size : 6 x 8", "Pressure : 12.75 Bar",
    ]


def test_sparse_header_does_not_promote_unstructured_preceding_line_to_parent():
    page, table, visual_lines = _repeated_numeric_parent_context_fixture(include_details=False)

    _attach_parent_item_context(page, table, visual_lines)

    assert "parent_item_context" not in table


def test_full_width_header_remains_boundary_for_preceding_parent_search():
    page, table, visual_lines = _repeated_numeric_parent_context_fixture(full_header=True)

    _attach_parent_item_context(page, table, visual_lines)

    assert "parent_item_context" not in table
