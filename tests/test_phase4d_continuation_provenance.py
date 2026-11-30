from types import SimpleNamespace

from backend.engine.table_extraction.reconciliation import _append_source_continuations_to_rows


class _SourcePage:
    rect = SimpleNamespace(width=300.0, height=260.0)


def _table():
    return {
        "headers": ["Item", "Description", "Qty"],
        "column_count": 3,
        "rows": [["1", "Safety valve", "2"], ["2", "Filter", "4"]],
        "row_count": 2,
        "source_bbox": [10, 70, 260, 190],
        "header_cells": [
            {"row": 0, "column": 0, "text": "Item", "source_bbox": [10, 70, 25, 85]},
            {"row": 0, "column": 1, "text": "Description", "source_bbox": [30, 70, 190, 85]},
            {"row": 0, "column": 2, "text": "Qty", "source_bbox": [220, 70, 260, 85]},
        ],
        "row_source_bboxes": [[10, 90, 260, 110], [10, 160, 260, 180]],
        "row_continuations": [[], []],
    }


def test_reconciled_wrapped_text_keeps_row_column_and_source_bbox_provenance():
    table = _table()
    visual_lines = [{
        "y": 130.0,
        "runs": [{
            "text": "including mounting gasket",
            "x0": 32.0, "y0": 124.0, "x1": 158.0, "y1": 136.0,
        }],
    }]

    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)

    assert table["rows"][0][1] == "Safety valve\nincluding mounting gasket"
    assert table["rows"][1][1] == "Filter"
    assert table["row_continuations"] == [[], []]
    record = table["row_continuation_evidence"][0][0]
    assert record == {
        "column_index": 1,
        "text": "including mounting gasket",
        "kind": "source_continuation",
        "source_bbox": [32.0, 124.0, 158.0, 136.0],
    }


def test_labelled_attribute_continuation_is_kept_out_of_primary_cell_and_linked_to_row():
    table = _table()
    visual_lines = [{
        "y": 130.0,
        "runs": [
            {"text": "Part No:", "x0": 32.0, "y0": 124.0, "x1": 78.0, "y1": 136.0},
            {"text": "615006", "x0": 84.0, "y0": 124.0, "x1": 122.0, "y1": 136.0},
        ],
    }]

    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)

    assert table["rows"][0][1] == "Safety valve"
    context = table["context_rows"][0]
    assert context["type"] == "item_attribute_continuation"
    assert context["row_index"] == 0
    assert context["column_index"] == 1
    assert context["text"] == "Part No: 615006"
    assert context["source_bbox"] == [32.0, 124.0, 122.0, 136.0]


def test_reconciliation_preserves_legacy_shape_and_records_additive_evidence_idempotently():
    table = _table()
    table["row_continuations"] = [
        {
            "column_index": 1,
            "text": "legacy continuation",
            "kind": "source_continuation",
            "source_bbox": [32, 115, 80, 127],
        },
        None,
    ]
    visual_lines = [{
        "y": 130.0,
        "runs": [{
            "text": "including mounting gasket",
            "x0": 32.0, "y0": 124.0, "x1": 158.0, "y1": 136.0,
        }],
    }]

    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)
    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)

    # Existing continuation records remain untouched; newly reconciled
    # wrapped fragments are stored in the additive evidence field.
    assert table["row_continuations"][0] == {
        "column_index": 1,
        "text": "legacy continuation",
        "kind": "source_continuation",
        "source_bbox": [32, 115, 80, 127],
    }
    records = table["row_continuation_evidence"][0]
    assert isinstance(records, list)
    assert sum(record["text"] == "including mounting gasket" for record in records) == 1
    assert len(table["rows"][0][1].splitlines()) == 2


def test_single_row_table_receives_labelled_source_continuations_and_skips_page_footer():
    table = {
        "headers": ["No", "Description", "Qty"],
        "column_count": 3,
        "rows": [["1", "Wiping Rags", "250"]],
        "row_count": 1,
        "source_bbox": [10, 70, 260, 220],
        "header_cells": [
            {"row": 0, "column": 0, "text": "No", "source_bbox": [10, 70, 25, 85]},
            {"row": 0, "column": 1, "text": "Description", "source_bbox": [30, 70, 190, 85]},
            {"row": 0, "column": 2, "text": "Qty", "source_bbox": [220, 70, 260, 85]},
        ],
        "row_source_bboxes": [[10, 90, 260, 110]],
        "row_continuations": [[]],
    }
    visual_lines = [
        {
            "y": 130.0,
            "runs": [
                {"text": "Suppliers Ref:", "x0": 32.0, "y0": 124.0, "x1": 95.0, "y1": 136.0},
                {"text": "232905", "x0": 100.0, "y0": 124.0, "x1": 140.0, "y1": 136.0},
            ],
        },
        {
            "y": 242.0,
            "runs": [
                {"text": "TM Master V2 Friday 24 April 2026 2/30", "x0": 12.0, "y0": 236.0, "x1": 240.0, "y1": 248.0},
            ],
        },
    ]

    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)

    assert table["rows"][0][1] == "Wiping Rags"
    assert table["context_rows"] == [
        {
            "type": "item_attribute_continuation",
            "row_index": 0,
            "column_index": 1,
            "text": "Suppliers Ref: 232905",
            "source_y": 130.0,
            "source_bbox": [32.0, 124.0, 140.0, 136.0],
            "kind": "item_attribute_continuation",
            "source_page": 1,
        }
    ]


def test_financial_summary_is_attached_as_table_footer_not_as_item_row():
    from backend.engine.table_extraction.pipeline import _attach_financial_summaries_to_tables

    table = {
        "table_index": 1,
        "source_bbox": [20.0, 100.0, 500.0, 300.0],
        "row_source_bboxes": [[20.0, 160.0, 500.0, 180.0], [20.0, 210.0, 500.0, 230.0]],
        "rows": [["a", "2 sets", "320,000"], ["b", "2 sets", "160,000"]],
    }
    evidence = [{
        "evidence_id": "p1-value-1",
        "label": "C/F",
        "value": "960,000",
        "source_page": 1,
        "source_bbox": [420.0, 310.0, 480.0, 322.0],
        "eligible_for_financial_summary": True,
    }]

    _attach_financial_summaries_to_tables(
        SimpleNamespace(rect=SimpleNamespace(height=800.0)), evidence, [table],
    )

    assert table["rows"] == [["a", "2 sets", "320,000"], ["b", "2 sets", "160,000"]]
    assert table["financial_summary_items"] == [{
        "label": "C/F",
        "value": "960,000",
        "source_page": 1,
        "source_bbox": [420.0, 310.0, 480.0, 322.0],
        "evidence_id": "p1-value-1",
        "association_status": "source_positioned_attached",
        "placement": "table_footer",
    }]
    assert evidence[0]["association_status"] == "attached_to_table_footer"


def test_financial_summary_is_not_attached_to_a_distant_or_unrelated_table():
    from backend.engine.table_extraction.pipeline import _attach_financial_summaries_to_tables

    table = {
        "table_index": 1,
        "source_bbox": [20.0, 100.0, 500.0, 200.0],
        "row_source_bboxes": [[20.0, 160.0, 500.0, 180.0]],
        "rows": [["1", "Item", "100"]],
    }
    evidence = [{
        "evidence_id": "p1-value-1",
        "label": "B/F",
        "value": "960,000",
        "source_page": 1,
        "source_bbox": [420.0, 640.0, 480.0, 652.0],
        "eligible_for_financial_summary": True,
    }]

    _attach_financial_summaries_to_tables(
        SimpleNamespace(rect=SimpleNamespace(height=800.0)), evidence, [table],
    )

    assert table["financial_summary_items"] == []
    assert "association_status" not in evidence[0]


def test_contiguous_horizontal_table_fragments_merge_only_with_shared_row_and_header_geometry():
    from backend.engine.table_extraction.reconciliation import _reconcile_overlapping_row_fragments

    left = {
        "table_index": 1,
        "headers": ["No", "Deskripsi"],
        "header_rows": [["No", "Deskripsi"]],
        "header_detected": True,
        "column_count": 2,
        "rows": [["1", "Jasa pengiriman"], ["2", "Biaya dokumen"]],
        "row_count": 2,
        "source_bbox": [20.0, 100.0, 250.0, 260.0],
        "header_source_bbox": [20.0, 100.0, 250.0, 125.0],
        "row_source_bboxes": [[20.0, 140.0, 250.0, 160.0], [20.0, 220.0, 250.0, 240.0]],
        "header_cells": [
            {"row": 0, "column": 0, "text": "No", "source_bbox": [20, 100, 55, 125]},
            {"row": 0, "column": 1, "text": "Deskripsi", "source_bbox": [55, 100, 250, 125]},
        ],
        "cell_source_bboxes": [
            [[20, 140, 55, 160], [55, 140, 250, 160]],
            [[20, 220, 55, 240], [55, 220, 250, 240]],
        ],
        "row_continuation_evidence": [[{
            "column_index": 1, "text": "parent detail", "kind": "source_continuation"
        }], []],
        "context_rows": [],
        "detection_confidence": 0.8,
    }
    right = {
        "table_index": 2,
        "headers": ["Qty", "Satuan", "Harga Satuan", "Jumlah"],
        "header_rows": [["Qty", "Satuan", "Harga Satuan", "Jumlah"]],
        "header_detected": True,
        "column_count": 4,
        "rows": [["12", "Rit", "Rp450.000", "Rp5.400.000"], ["1", "Paket", "Rp275.000", "Rp275.000"]],
        "row_count": 2,
        "source_bbox": [252.0, 100.0, 600.0, 260.0],
        "header_source_bbox": [252.0, 100.0, 600.0, 125.0],
        "row_source_bboxes": [[252.0, 140.0, 600.0, 160.0], [252.0, 220.0, 600.0, 240.0]],
        "header_cells": [
            {"row": 0, "column": 0, "text": "Qty", "source_bbox": [252, 100, 300, 125]},
            {"row": 0, "column": 1, "text": "Satuan", "source_bbox": [300, 100, 350, 125]},
            {"row": 0, "column": 2, "text": "Harga Satuan", "source_bbox": [350, 100, 470, 125]},
            {"row": 0, "column": 3, "text": "Jumlah", "source_bbox": [470, 100, 600, 125]},
        ],
        "cell_source_bboxes": [
            [[252, 140, 300, 160], [300, 140, 350, 160], [350, 140, 470, 160], [470, 140, 600, 160]],
            [[252, 220, 300, 240], [300, 220, 350, 240], [350, 220, 470, 240], [470, 220, 600, 240]],
        ],
        "row_continuation_evidence": [[], [{
            "column_index": 2, "text": "amount detail", "kind": "source_continuation"
        }]],
        "context_rows": [{"type": "item_attribute_continuation", "row_index": 0, "column_index": 1, "text": "Qty note"}],
        "detection_confidence": 0.82,
    }
    page = SimpleNamespace(rect=SimpleNamespace(width=620.0, height=800.0))

    merged = _reconcile_overlapping_row_fragments([left, right], page, [])

    assert len(merged) == 1
    assert merged[0]["headers"] == ["No", "Deskripsi", "Qty", "Satuan", "Harga Satuan", "Jumlah"]
    assert merged[0]["rows"] == [
        ["1", "Jasa pengiriman", "12", "Rit", "Rp450.000", "Rp5.400.000"],
        ["2", "Biaya dokumen", "1", "Paket", "Rp275.000", "Rp275.000"],
    ]
    assert merged[0]["horizontal_fragment_reconciliation"]["status"] == "merged"
    assert merged[0]["header_source_bbox"] == [20.0, 100.0, 600.0, 125.0]
    assert merged[0]["row_source_bboxes"][0] == [20.0, 140.0, 600.0, 160.0]
    assert merged[0]["row_continuation_evidence"][1][0]["column_index"] == 4
    assert merged[0]["context_rows"][0]["column_index"] == 3


def test_side_by_side_tables_with_a_real_gutter_remain_separate():
    from backend.engine.table_extraction.reconciliation import _reconcile_overlapping_row_fragments

    def candidate(index, left, right, header):
        return {
            "table_index": index,
            "headers": [header, "Description"],
            "header_detected": True,
            "column_count": 2,
            "rows": [["1", f"Item {index}"], ["2", f"Item {index}B"]],
            "row_count": 2,
            "source_bbox": [left, 100.0, right, 260.0],
            "header_source_bbox": [left, 100.0, right, 125.0],
            "row_source_bboxes": [[left, 140.0, right, 160.0], [left, 220.0, right, 240.0]],
            "detection_confidence": 0.8,
        }

    page = SimpleNamespace(rect=SimpleNamespace(width=620.0, height=800.0))
    result = _reconcile_overlapping_row_fragments(
        [candidate(1, 20.0, 250.0, "No"), candidate(2, 280.0, 600.0, "Qty")],
        page,
        [],
    )
    assert len(result) == 2


def test_alphanumeric_page_reference_is_not_appended_to_numeric_lane():
    table = _table()
    visual_lines = [{
        "y": 200.0,
        "runs": [{
            "text": "A202604-008525",
            "x0": 226.0, "y0": 194.0, "x1": 258.0, "y1": 206.0,
        }],
    }]

    _append_source_continuations_to_rows(_SourcePage(), table, visual_lines)

    assert table["rows"][0][2] == "2"
    assert table["rows"][1][2] == "4"
