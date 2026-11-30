"""Scanned multi-row headers must render like the printed header (vendor scan)."""
from __future__ import annotations

import copy

from backend.engine.table_extraction.pipeline import _compact_header_layout


def _cell(row, column, text, rowspan=1, colspan=1):
    return {"row": row, "column": column, "text": text, "rowspan": rowspan, "colspan": colspan, "source_bbox": None}


HEADERS = ["LINE NO", "SPEC", "QTY Requested", "QTY Approved", "UNIT COST (IDR)"]


def test_three_scan_bands_become_the_two_printed_header_rows() -> None:
    table = {
        "headers": list(HEADERS),
        "header_cells": [
            _cell(0, 0, ""), _cell(0, 1, ""), _cell(0, 2, "QTY", colspan=2), _cell(0, 4, ""),
            _cell(1, 0, "LINE"), _cell(1, 1, "SPEC", rowspan=2), _cell(1, 4, "UNIT COST"),
            _cell(2, 0, "NO"), _cell(2, 2, "Requested"), _cell(2, 3, "Approved"), _cell(2, 4, "(IDR)"),
        ],
    }

    _compact_header_layout(table)

    assert table["header_rows"] == [
        ["LINE", "SPEC", "QTY", "QTY", "UNIT COST"],
        ["NO", "", "Requested", "Approved", "(IDR)"],
    ]
    placed = {(c["row"], c["column"]): (c["text"], c["rowspan"], c["colspan"]) for c in table["header_cells"]}
    assert placed == {
        (0, 0): ("LINE", 1, 1), (0, 1): ("SPEC", 2, 1), (0, 2): ("QTY", 1, 2), (0, 4): ("UNIT COST", 1, 1),
        (1, 0): ("NO", 1, 1), (1, 2): ("Requested", 1, 1), (1, 3): ("Approved", 1, 1), (1, 4): ("(IDR)", 1, 1),
    }
    assert table["headers"] == HEADERS  # flattened Excel headers untouched


def test_compact_digital_header_is_left_exactly_as_is() -> None:
    table = {
        "headers": list(HEADERS),
        "header_rows": [["LINE", "SPEC", "QTY", "QTY", "UNIT COST"], ["NO", "", "Requested", "Approved", "(IDR)"]],
        "header_cells": [
            _cell(0, 0, "LINE"), _cell(0, 1, "SPEC", rowspan=2), _cell(0, 2, "QTY", colspan=2), _cell(0, 4, "UNIT COST"),
            _cell(1, 0, "NO"), _cell(1, 2, "Requested"), _cell(1, 3, "Approved"), _cell(1, 4, "(IDR)"),
        ],
    }
    before = copy.deepcopy(table)

    _compact_header_layout(table)

    assert table == before


def test_group_that_cannot_sit_on_one_level_keeps_the_source_layout() -> None:
    table = {
        "headers": ["A x", "B", "C"],
        "header_cells": [
            _cell(0, 0, "TOP"), _cell(1, 0, "GROUP", colspan=2), _cell(2, 0, "x"),
            _cell(1, 2, "C", rowspan=2),
        ],
    }
    # column 1 has GROUP at level 0 but column 0 has it at level 1
    before = copy.deepcopy(table)

    _compact_header_layout(table)

    assert table == before
