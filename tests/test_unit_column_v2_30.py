"""v2.30: a Unit column printed tight against its neighbours (fictional data)."""
import copy

from backend.engine.layout_xlsx import _to_number
from backend.engine.table_extraction.column_split import split_label_packed_columns

ROWS = [
    ["70.00", "1441745", "12.00", "12.00 CAN TUNA CHUNKS IN OIL"],
    ["71.00", "1016615", "5.00", "4.99 KG BEAN SPROUT FRESH"],
    ["72.00", "1017224", "30.00", "29.94 KG BOK CHOY FRESH"],
    ["73.00", "1016614", "30.00", "29.94 KG BROCCOLI FRESH"],
]


def _table(headers, rows, bounds):
    width = len(headers)
    return {
        "headers": list(headers),
        "header_rows": [list(headers)],
        "rows": copy.deepcopy(rows),
        "column_source_bounds": bounds,
        "cell_source_bboxes": [[[b[0], 100 + 10 * i, b[1], 108 + 10 * i] for b in bounds] for i in range(len(rows))],
        "cell_review_flags": [[False] * width for _ in rows],
        "column_count": width,
    }


def test_number_unit_and_description_packed_in_one_scanned_column_are_split():
    table = _table(["Line", "Our item", "Ordered", "Delivered Unit Description"], ROWS,
                   [[40, 60], [90, 130], [200, 240], [250, 420]])
    assert split_label_packed_columns(table)
    assert table["headers"] == ["Line", "Our item", "Ordered", "Delivered", "Unit", "Description"]
    assert table["rows"][1] == ["71.00", "1016615", "5.00", "4.99", "KG", "BEAN SPROUT FRESH"]
    assert table["column_count"] == 6 and len(table["column_source_bounds"]) == 6
    assert all(len(row) == 6 for row in table["cell_source_bboxes"])


def test_unit_left_in_the_quantity_cells_moves_to_its_own_column():
    rows = [[r[0], r[1], r[2], r[3].split()[0] + " " + r[3].split()[1], " ".join(r[3].split()[2:])] for r in ROWS]
    table = _table(["Line", "Our item", "Ordered", "Delivered", "Unit Description"], rows,
                   [[40, 60], [90, 130], [200, 240], [250, 285], [285, 420]])
    assert split_label_packed_columns(table)
    assert table["headers"] == ["Line", "Our item", "Ordered", "Delivered", "Unit", "Description"]
    assert table["rows"][0] == ["70.00", "1441745", "12.00", "12.00", "CAN", "TUNA CHUNKS IN OIL"]


def test_a_unit_price_column_is_not_split():
    rows = [["1", "Bolt", "4", "12.50"], ["2", "Nut", "6", "0.80"], ["3", "Washer", "10", "0.25"], ["4", "Pin", "2", "1.10"]]
    table = _table(["No", "Description", "Qty", "Unit Price"], rows, [[40, 60], [60, 200], [200, 240], [240, 300]])
    assert not split_label_packed_columns(table)
    assert table["headers"] == ["No", "Description", "Qty", "Unit Price"]


def test_plain_numbers_keep_their_printed_look_in_excel():
    assert _to_number("1441745", "plain") == (1441745, "0")
    assert _to_number("29.94", "en") == (29.94, "0.00")
    assert _to_number("1,250.50", "en") == (1250.5, "#,##0.00")
    assert _to_number("1.250.000", "id") == (1250000, "#,##0")
