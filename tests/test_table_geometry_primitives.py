"""Unit tests for the pure geometry primitives used by table extraction."""
from __future__ import annotations

import math

import pytest

from backend.engine.table_geometry import (
    _bbox_intersects,
    _bbox_overlap_ratio,
    _bbox_union,
    _cell_area,
    _cluster_boundaries,
    _horizontal_source_overlap_ratio,
    page_height_from_bbox,
)


def test_bbox_overlap_ratio_uses_smaller_rectangle_as_denominator() -> None:
    assert _bbox_overlap_ratio((0, 0, 100, 100), (20, 20, 40, 40)) == pytest.approx(1.0)
    assert _bbox_overlap_ratio((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(0.5)


def test_bbox_overlap_ratio_rejects_invalid_or_zero_area_boxes() -> None:
    assert _bbox_overlap_ratio((0, 0, 10), (0, 0, 10, 10)) == 0.0
    assert _bbox_overlap_ratio((2, 2, 2, 8), (0, 0, 10, 10)) == 0.0


def test_cluster_boundaries_merges_coordinate_noise_without_collapsing_distinct_edges() -> None:
    assert _cluster_boundaries([20.2, 10.0, 20.8, 10.7, 60.0]) == pytest.approx([10.35, 20.5, 60.0])
    assert _cluster_boundaries([]) == []


def test_cell_area_and_page_height_handle_invalid_dimensions() -> None:
    assert _cell_area((1, 2, 11, 12)) == 100.0
    assert math.isinf(_cell_area((1, 2, 3)))
    assert page_height_from_bbox((0, 10, 100, 90)) == 80.0
    assert page_height_from_bbox((0, 90, 100, 10)) == 0.0
    assert page_height_from_bbox((0, 1, 2)) == 0.0


def test_bbox_intersection_uses_material_horizontal_overlap() -> None:
    assert _bbox_intersects((0, 0, 100, 20), (10, 10, 80, 30))
    assert not _bbox_intersects((0, 0, 100, 20), (90, 10, 120, 30))
    assert not _bbox_intersects((0, 0, 100, 20), (10, 20, 80, 30))


def test_bbox_union_ignores_malformed_and_nonpositive_boxes() -> None:
    assert _bbox_union([
        (10, 20, 30, 40),
        [0, 5, 12, 25],
        (1, 1, 1, 3),
        ("bad", 0, 1, 1),
        None,
    ]) == [0.0, 5.0, 30.0, 40.0]
    assert _bbox_union([None, (1, 1, 1, 3)]) is None


def test_horizontal_source_overlap_is_relative_to_narrower_region() -> None:
    assert _horizontal_source_overlap_ratio((0, 0, 100, 10), (20, 5, 60, 15)) == pytest.approx(1.0)
    assert _horizontal_source_overlap_ratio((0, 0, 100, 10), (80, 5, 120, 15)) == pytest.approx(0.5)
    assert _horizontal_source_overlap_ratio((0, 0, 0, 10), (0, 0, 10, 10)) == 0.0
