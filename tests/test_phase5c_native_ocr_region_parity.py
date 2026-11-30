from __future__ import annotations

from backend.engine.table_extraction.ocr_raster_detector import (
    _merge_ocr_raster_grid_tables,
)


def _table(
    *,
    bbox: list[float],
    rows: list[list[str]],
    headers: list[str] | None = None,
    strategy: str = "geometry_header_anchored",
    columns: int | None = None,
) -> dict:
    headers = list(headers or [])
    return {
        "source_bbox": list(bbox),
        "headers": headers,
        "rows": [list(row) for row in rows],
        "row_count": len(rows),
        "column_count": columns or max(
            [len(headers), *(len(row) for row in rows)], default=0,
        ),
        "header_detected": bool(headers),
        "detection_strategy": strategy,
        **(
            {"source_grid_evidence": "raster_lines_and_ocr_cells"}
            if strategy == "ocr_raster_grid" else {}
        ),
    }


def test_one_broad_candidate_does_not_suppress_two_disjoint_raster_regions() -> None:
    broad = _table(
        bbox=[0, 0, 200, 120],
        headers=["Ref", "Description", "Qty"],
        rows=[
            ["A1", "Router", "2"],
            ["A2", "Switch", "1"],
            ["B1", "Cable", "5"],
            ["B2", "Adapter", "3"],
        ],
    )
    upper = _table(
        bbox=[0, 0, 200, 52],
        headers=["Ref", "Description", "Qty"],
        rows=[["A1", "Router", "2"], ["A2", "Switch", "1"]],
        strategy="ocr_raster_grid",
    )
    lower = _table(
        bbox=[0, 68, 200, 120],
        headers=["Ref", "Description", "Qty"],
        rows=[["B1", "Cable", "5"], ["B2", "Adapter", "3"]],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([broad], [upper, lower])

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["A1", "B1"]
    assert all(table["detection_strategy"] == "ocr_raster_grid" for table in result)
    assert all(table["review_required"] is True for table in result)
    assert all(
        table["candidate_alternatives"][0]["rows"] == broad["rows"]
        for table in result
    )
    assert all(
        table["region_reconciliation"]["decision"] == "multiple_disjoint_raster_regions"
        for table in result
    )
    assert [table["table_index"] for table in result] == [1, 2]


def test_one_to_one_assignment_keeps_two_native_tables_and_two_raster_matches() -> None:
    current = [
        _table(
            bbox=[0, 0, 180, 50],
            headers=["Code", "Service", "Amount"],
            rows=[["S1", "Install", "100"], ["S2", "Repair", "200"]],
        ),
        _table(
            bbox=[0, 70, 180, 120],
            headers=["Ref", "Material", "Count"],
            rows=[["M1", "Copper", "5"], ["M2", "Fiber", "8"]],
        ),
    ]
    raster = [
        _table(
            bbox=[1, 1, 179, 49],
            headers=["Code", "Service", "Amount"],
            rows=[["S1", "Install", "100"], ["S2", "Repair", "200"]],
            strategy="ocr_raster_grid",
        ),
        _table(
            bbox=[1, 71, 179, 119],
            headers=["Ref", "Material", "Count"],
            rows=[["M1", "Copper", "5"], ["M2", "Fiber", "8"]],
            strategy="ocr_raster_grid",
        ),
    ]

    result = _merge_ocr_raster_grid_tables(current, raster)

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["S1", "M1"]
    assert all(table["detection_strategy"] == "ocr_raster_grid" for table in result)
    assert all(table["table_index"] in (1, 2) for table in result)


def test_overlapping_raster_interpretations_publish_once_and_keep_alternative() -> None:
    current = _table(
        bbox=[10, 10, 210, 90],
        headers=["No", "Description", "Amount"],
        rows=[["1", "Router", "100"], ["2", "Switch", "200"]],
    )
    raster_best = _table(
        bbox=[11, 11, 209, 89],
        headers=["No", "Description", "Amount"],
        rows=[["1", "Router", "100"], ["2", "Switch", "200"]],
        strategy="ocr_raster_grid",
    )
    raster_alternative = _table(
        bbox=[12, 12, 208, 88],
        headers=["No", "Description", "Unit", "Amount"],
        rows=[["1", "Router", "", "100"], ["2", "Switch", "", "200"]],
        strategy="ocr_raster_grid",
        columns=4,
    )

    result = _merge_ocr_raster_grid_tables(
        [current], [raster_best, raster_alternative],
    )

    assert len(result) == 1
    assert result[0]["detection_strategy"] == "ocr_raster_grid"
    assert result[0]["review_required"] is True
    alternatives = result[0]["candidate_alternatives"]
    assert len(alternatives) == 2
    assert {item["column_count"] for item in alternatives} == {3, 4}


def test_close_but_distinct_raster_regions_are_not_collapsed_by_overlap_with_a_container() -> None:
    # The broad candidate is an untrusted page-level interpretation. The two
    # physical raster regions are adjacent, but their boxes do not overlap.
    broad = _table(
        bbox=[0, 0, 200, 100],
        headers=["ID", "Value"],
        rows=[["A", "10"], ["B", "20"], ["C", "30"], ["D", "40"]],
    )
    first = _table(
        bbox=[0, 0, 200, 46],
        headers=["ID", "Value"],
        rows=[["A", "10"], ["B", "20"]],
        strategy="ocr_raster_grid",
    )
    second = _table(
        bbox=[0, 54, 200, 100],
        headers=["ID", "Value"],
        rows=[["C", "30"], ["D", "40"]],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([broad], [first, second])

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["A", "C"]


def test_unmatched_independent_raster_region_is_preserved_even_when_page_candidate_overlaps() -> None:
    current = _table(
        bbox=[0, 0, 200, 50],
        headers=["ID", "Value"],
        rows=[["A", "10"], ["B", "20"]],
    )
    matching = _table(
        bbox=[1, 1, 199, 49],
        headers=["ID", "Value"],
        rows=[["A", "10"], ["B", "20"]],
        strategy="ocr_raster_grid",
    )
    independent = _table(
        bbox=[0, 35, 200, 90],
        headers=["Code", "Item", "Qty"],
        rows=[["X1", "Cable", "2"], ["X2", "Adapter", "3"]],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([current], [matching, independent])

    assert len(result) == 2
    assert result[0]["detection_strategy"] == "ocr_raster_grid"
    assert result[1]["rows"][0][0] == "X1"
    assert result[1]["review_required"] is True


def test_one_broad_raster_candidate_does_not_merge_two_disjoint_native_regions() -> None:
    upper = _table(
        bbox=[0, 0, 200, 52],
        headers=["Code", "Service", "Amount"],
        rows=[["S1", "Install", "100"], ["S2", "Repair", "200"]],
    )
    lower = _table(
        bbox=[0, 68, 200, 120],
        headers=["Ref", "Material", "Count"],
        rows=[["M1", "Copper", "5"], ["M2", "Fiber", "8"]],
    )
    broad_raster = _table(
        bbox=[0, 0, 200, 120],
        headers=["Code", "Service", "Amount"],
        rows=[
            ["S1", "Install", "100"],
            ["S2", "Repair", "200"],
            ["M1", "Copper", "5"],
            ["M2", "Fiber", "8"],
        ],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([upper, lower], [broad_raster])

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["S1", "M1"]
    assert all(table["review_required"] is True for table in result)
    assert all(
        table["region_reconciliation"]["decision"]
        == "multiple_native_regions_within_raster_candidate"
        for table in result
    )
    assert all(len(table["candidate_alternatives"]) == 1 for table in result)
    assert all(
        table["candidate_alternatives"][0]["rows"] == broad_raster["rows"]
        for table in result
    )


def test_one_broad_raster_candidate_preserves_native_regions_below_coverage_threshold() -> None:
    upper = _table(
        bbox=[0, 0, 200, 40],
        headers=["Code", "Service", "Amount"],
        rows=[["S1", "Install", "100"], ["S2", "Repair", "200"]],
    )
    lower = _table(
        bbox=[0, 160, 200, 200],
        headers=["Ref", "Material", "Count"],
        rows=[["M1", "Copper", "5"], ["M2", "Fiber", "8"]],
    )
    broad_raster = _table(
        bbox=[0, 0, 200, 200],
        headers=["Code", "Service", "Amount"],
        rows=[
            ["S1", "Install", "100"],
            ["S2", "Repair", "200"],
            ["M1", "Copper", "5"],
            ["M2", "Fiber", "8"],
        ],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([upper, lower], [broad_raster])

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["S1", "M1"]
    assert all(
        table["region_reconciliation"]["decision"]
        == "multiple_native_regions_within_raster_candidate"
        for table in result
    )


def test_same_region_alternatives_with_different_cell_content_are_all_retained() -> None:
    current = _table(
        bbox=[10, 10, 210, 90],
        headers=["No", "Description", "Amount"],
        rows=[["1", "Router", "100"], ["2", "Switch", "200"]],
    )
    raster_first = _table(
        bbox=[11, 11, 209, 89],
        headers=["No", "Description", "Amount"],
        rows=[["1", "Router", "100"], ["2", "Switch", "200"]],
        strategy="ocr_raster_grid",
    )
    raster_second = _table(
        bbox=[11, 11, 209, 89],
        headers=["No", "Description", "Amount"],
        rows=[["1", "Router", "100"], ["2", "Switch", "2OO"]],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([current], [raster_first, raster_second])

    assert len(result) == 1
    alternatives = result[0]["candidate_alternatives"]
    assert len(alternatives) == 2
    interpretations = {
        tuple(tuple(row) for row in result[0]["rows"]),
        *(tuple(tuple(row) for row in item["rows"]) for item in alternatives),
    }
    assert interpretations == {
        tuple(tuple(row) for row in current["rows"]),
        tuple(tuple(row) for row in raster_second["rows"]),
    }


def test_overlapping_broad_candidates_do_not_publish_the_same_split_raster_regions_twice() -> None:
    broad_one = _table(
        bbox=[0, 0, 200, 200],
        headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
    )
    broad_two = _table(
        bbox=[0, 0, 200, 200],
        headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
    )
    upper = _table(
        bbox=[0, 0, 200, 80], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]], strategy="ocr_raster_grid",
    )
    lower = _table(
        bbox=[0, 120, 200, 200], headers=["ID", "Value"],
        rows=[["C", "3"], ["D", "4"]], strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([broad_one, broad_two], [upper, lower])

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["A", "C"]


def test_final_row_reconciliation_does_not_collapse_explicitly_distinct_regions() -> None:
    from backend.engine.table_extraction.reconciliation import (
        _reconcile_overlapping_row_fragments,
    )

    first = _table(
        bbox=[10, 10, 210, 90],
        headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]],
    )
    second = _table(
        bbox=[10, 10, 210, 90],
        headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]],
    )
    row_boxes = [[10, 20, 210, 40], [10, 50, 210, 70]]
    first["row_source_bboxes"] = [list(box) for box in row_boxes]
    second["row_source_bboxes"] = [list(box) for box in row_boxes]
    first["region_reconciliation"] = {
        "physical_region_id": "native:0",
        "separate_physical_region": True,
    }
    second["region_reconciliation"] = {
        "physical_region_id": "native:1",
        "separate_physical_region": True,
    }

    result = _reconcile_overlapping_row_fragments([first, second], None, [])

    assert len(result) == 2


def test_inverse_split_deduplicates_multiple_broad_raster_candidates() -> None:
    upper = _table(
        bbox=[0, 0, 200, 40], headers=["Code", "Service", "Amount"],
        rows=[["S1", "Install", "100"], ["S2", "Repair", "200"]],
    )
    lower = _table(
        bbox=[0, 160, 200, 200], headers=["Ref", "Material", "Count"],
        rows=[["M1", "Copper", "5"], ["M2", "Fiber", "8"]],
    )
    broad_first = _table(
        bbox=[0, 0, 200, 200], headers=["Code", "Service", "Amount"],
        rows=[
            ["S1", "Install", "100"], ["S2", "Repair", "200"],
            ["M1", "Copper", "5"], ["M2", "Fiber", "8"],
        ], strategy="ocr_raster_grid",
    )
    broad_second = _table(
        bbox=[0, 0, 200, 200], headers=["Code", "Service", "Amount"],
        rows=[
            ["S1", "Install", "100"], ["S2", "Repair", "200"],
            ["M1", "Copper", "5"], ["M2", "Fiber", "8O"],
        ], strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables(
        [upper, lower], [broad_first, broad_second],
    )

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["S1", "M1"]
    assert all(table["region_reconciliation"]["separate_physical_region"] for table in result)
    assert all(len(table["candidate_alternatives"]) == 2 for table in result)


def test_alternative_snapshots_are_deep_copied() -> None:
    current = _table(
        bbox=[10, 10, 210, 90], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]],
    )
    raster = _table(
        bbox=[11, 11, 209, 89], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]], strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables([current], [raster])
    current["rows"][0][0] = "MUTATED"

    assert result[0]["candidate_alternatives"][0]["rows"][0][0] == "A"


def test_global_assignment_avoids_greedy_local_optimum() -> None:
    from backend.engine.table_extraction.ocr_raster_detector import (
        _maximum_weight_bipartite_assignment,
    )

    # Greedy would take 0.90 first, then 0.10 (total 1.00). The global optimum
    # is 0.80 + 0.85 (total 1.65).
    weights = [
        [0.90, 0.80],
        [0.85, 0.10],
    ]

    assert _maximum_weight_bipartite_assignment(weights) == [(0, 1), (1, 0)]


def test_global_assignment_leaves_ineligible_candidates_unmatched() -> None:
    from backend.engine.table_extraction.ocr_raster_detector import (
        _maximum_weight_bipartite_assignment,
    )

    weights = [
        [None, None],
        [0.7, None],
    ]

    assert _maximum_weight_bipartite_assignment(weights) == [(1, 0)]


def test_partially_overlapping_split_groups_publish_each_raster_region_once() -> None:
    broad_upper = _table(
        bbox=[0, 0, 200, 120], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
    )
    broad_lower = _table(
        bbox=[0, 80, 200, 200], headers=["ID", "Value"],
        rows=[["C", "3"], ["D", "4"], ["E", "5"], ["F", "6"]],
    )
    raster_regions = [
        _table(
            bbox=[0, 0, 200, 40], headers=["ID", "Value"],
            rows=[["A", "1"], ["B", "2"]], strategy="ocr_raster_grid",
        ),
        _table(
            bbox=[0, 80, 200, 120], headers=["ID", "Value"],
            rows=[["C", "3"], ["D", "4"]], strategy="ocr_raster_grid",
        ),
        _table(
            bbox=[0, 160, 200, 200], headers=["ID", "Value"],
            rows=[["E", "5"], ["F", "6"]], strategy="ocr_raster_grid",
        ),
    ]

    result = _merge_ocr_raster_grid_tables(
        [broad_upper, broad_lower], raster_regions,
    )

    assert len(result) == 3
    assert [table["rows"][0][0] for table in result] == ["A", "C", "E"]
    assert len({table["region_reconciliation"]["physical_region_id"] for table in result}) == 3


def test_partially_overlapping_inverse_split_groups_publish_each_native_region_once() -> None:
    native_regions = [
        _table(
            bbox=[0, 0, 200, 40], headers=["ID", "Value"],
            rows=[["A", "1"], ["B", "2"]],
        ),
        _table(
            bbox=[0, 80, 200, 120], headers=["ID", "Value"],
            rows=[["C", "3"], ["D", "4"]],
        ),
        _table(
            bbox=[0, 160, 200, 200], headers=["ID", "Value"],
            rows=[["E", "5"], ["F", "6"]],
        ),
    ]
    broad_raster_regions = [
        _table(
            bbox=[0, 0, 200, 120], headers=["ID", "Value"],
            rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
            strategy="ocr_raster_grid",
        ),
        _table(
            bbox=[0, 80, 200, 200], headers=["ID", "Value"],
            rows=[["C", "3"], ["D", "4"], ["E", "5"], ["F", "6"]],
            strategy="ocr_raster_grid",
        ),
    ]

    result = _merge_ocr_raster_grid_tables(native_regions, broad_raster_regions)

    assert len(result) == 3
    assert [table["rows"][0][0] for table in result] == ["A", "C", "E"]
    assert len({table["region_reconciliation"]["physical_region_id"] for table in result}) == 3


def test_raster_variants_for_same_region_do_not_block_other_region_split() -> None:
    broad = _table(
        bbox=[0, 0, 200, 200], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
    )
    upper_first = _table(
        bbox=[0, 0, 200, 40], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]], strategy="ocr_raster_grid",
    )
    upper_alternative = _table(
        bbox=[1, 1, 199, 39], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2O"]], strategy="ocr_raster_grid",
    )
    lower = _table(
        bbox=[0, 160, 200, 200], headers=["ID", "Value"],
        rows=[["C", "3"], ["D", "4"]], strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables(
        [broad], [upper_first, upper_alternative, lower],
    )

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["A", "C"]
    assert len(result[0]["candidate_alternatives"]) == 2


def test_native_variants_for_same_region_do_not_block_inverse_split() -> None:
    upper_first = _table(
        bbox=[0, 0, 200, 40], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"]],
    )
    upper_alternative = _table(
        bbox=[1, 1, 199, 39], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2O"]],
    )
    lower = _table(
        bbox=[0, 160, 200, 200], headers=["ID", "Value"],
        rows=[["C", "3"], ["D", "4"]],
    )
    broad_raster = _table(
        bbox=[0, 0, 200, 200], headers=["ID", "Value"],
        rows=[["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
        strategy="ocr_raster_grid",
    )

    result = _merge_ocr_raster_grid_tables(
        [upper_first, upper_alternative, lower], [broad_raster],
    )

    assert len(result) == 2
    assert [table["rows"][0][0] for table in result] == ["A", "C"]
    assert len(result[0]["candidate_alternatives"]) == 2
