"""v2.27 cross-checks: line arithmetic and column patterns (fictional data)."""
import copy

from backend.engine.table_extraction.consistency_checks import (
    check_column_patterns,
    check_line_arithmetic,
    number_readings,
)

HEADERS = ["No", "Code", "Description", "Qty", "Unit", "Unit Price", "Disc%", "Amount"]
ROWS = [
    ["1", "31000000012", "PAIL GALVANISED 12LTR", "8", "PC", "2.40", "0", "19.20"],
    ["2", "31000000027", "HULL SURVEY KIT", "5", "PC", "0.90", "0", "4.50"],
    ["3", "62100000004", "SCRAPER BLADE 30MM", "50", "PC", "0.35", "0", "17.50"],
    ["4", "62100000005", "SCRAPER BLADE 45MM", "50", "PC", "0.42", "0", "21.00"],
    ["5", "62100000011", "SCRAPER FLAT 8MM", "12", "PC", "0.28", "0", "3.36"],
    ["6", "44002000310", "SEALINE NYLON 3STRAND", "2", "COIL", "86.00", "10", "154.80"],
    ["7", "44002000318", "MOORING LINE HOLDER", "4", "PC", "12.50", "0", "50.00"],
    ["8", "51800000077", "GLOVES COTTON KNITTED", "120", "PR", "0.30", "0", "36.00"],
]


def _table(rows, headers=HEADERS):
    return {"headers": list(headers), "rows": copy.deepcopy(rows), "column_count": len(headers)}


def test_numbers_are_read_in_both_common_formats():
    assert number_readings("1,234.50") == [number_readings("1234.50")[0]]
    assert number_readings("1.234,50") == [number_readings("1234.50")[0]]
    assert [str(v) for v in number_readings("15.000")] == ["15.000", "15000"]
    assert number_readings("PC") == [] and number_readings("12 PC") == []


def test_a_correct_invoice_gets_no_marks():
    table = _table(ROWS)
    assert check_line_arithmetic(table, scanned=True) == 0
    assert check_column_patterns(table) == 0
    assert "review_issues" not in table


def test_a_misread_amount_is_marked_with_the_calculation():
    rows = copy.deepcopy(ROWS)
    rows[0][7] = "19.80"
    table = _table(rows)
    assert check_line_arithmetic(table, scanned=True) == 1
    issue = table["review_issues"][0]
    assert issue["code"] == "line_arithmetic_mismatch"
    assert issue["cells"] == [[0, 3], [0, 5], [0, 7]]
    assert "8 × 2.40 = 19.20" in issue["message"] and "19.80" in issue["message"]
    assert "salah baca" in issue["message"]
    assert table["cell_review_flags"][0][7] is True and table["rows_need_review"][0] is True
    # Values are never changed.
    assert table["rows"][0][7] == "19.80"


def test_digital_pages_point_at_the_document_not_the_reader():
    rows = copy.deepcopy(ROWS)
    rows[2][3] = "60"
    table = _table(rows)
    assert check_line_arithmetic(table, scanned=False) == 1
    assert "tidak cocok" in table["review_issues"][0]["message"]


def test_a_discount_in_the_same_row_explains_the_difference():
    table = _table(ROWS)  # row 6: 2 x 86.00 less 10% = 154.80
    assert check_line_arithmetic(table, scanned=True) == 0


def test_indonesian_number_format_and_rounded_prices():
    rows = [
        ["1", "A-01", "Kabel", "3", "M", "15.000", "45.000"],
        ["2", "A-02", "Klem", "2", "PCS", "12.500", "25.000"],
        ["3", "A-03", "Baut", "10", "PCS", "1.250,50", "12.505,00"],
        ["4", "A-04", "Mur", "300", "PCS", "0,33", "99,90"],
        ["5", "A-05", "Ring", "4", "PCS", "7.000", "28.000"],
    ]
    table = _table(rows, ["No", "Kode", "Uraian", "Qty", "Sat", "Harga", "Jumlah"])
    assert check_line_arithmetic(table, scanned=False) == 0
    rows[4][6] = "26.000"
    table = _table(rows, ["No", "Kode", "Uraian", "Qty", "Sat", "Harga", "Jumlah"])
    assert check_line_arithmetic(table, scanned=True) == 1
    assert "4 × 7.000 = 28.000" in table["review_issues"][0]["message"]


def test_no_relation_no_marks():
    # Quantity 1 everywhere proves nothing; a short table proves nothing.
    rows = [[str(n), f"C{n}", "ITEM", "1", "PC", f"{n}.00", f"{n}.00"] for n in range(1, 9)]
    rows[3][6] = "9.00"
    table = _table(rows, ["No", "Code", "Desc", "Qty", "Unit", "Price", "Amount"])
    assert check_line_arithmetic(table, scanned=True) == 0
    assert check_line_arithmetic(_table(ROWS[:3]), scanned=True) == 0


def test_words_in_a_code_column_are_marked():
    rows = copy.deepcopy(ROWS)
    rows[1][1] = "SO.NO.SXO-00012345 31000000027"
    rows[5][1] = "44002000310 SEALINE"
    table = _table(rows)
    assert check_column_patterns(table) == 2
    assert [issue["cells"] for issue in table["review_issues"]] == [[[1, 1]], [[5, 1]]]
    assert all(issue["code"] == "cell_differs_from_column_pattern" for issue in table["review_issues"])


def test_text_columns_and_spaced_numbers_are_left_alone():
    rows = copy.deepcopy(ROWS)
    rows[4][7] = "1 003.36"  # a space as thousands separator, no words
    table = _table(rows)
    assert check_column_patterns(table) == 0


def test_a_code_column_where_most_cells_went_wrong_is_still_marked():
    # Header-driven: every code cell carries description words.
    rows = [
        ["9", "990401 COUPLER 25SH 3/8\", Ordered from catalog", "QUICK-JOINT", "12", "PC"],
        ["10", "Remarks: 990402 COUPLER 35SH 1/2\"", "QUICK-JOINT", "12", "PC"],
        ["11", "990415 HOSE CLAMP", "WORM DRIVE", "40", "PC"],
    ]
    table = _table(rows, ["NO", "CODE", "Description", "Qty", "Unit"])
    assert check_column_patterns(table) == 3
    assert [issue["cells"] for issue in table["review_issues"]] == [[[0, 1]], [[1, 1]], [[2, 1]]]


def test_code_prefixes_units_and_currencies_are_not_marked():
    rows = [
        ["1", "IMPA 990501", "COUPLER", "2 PCS", "USD 10.00"],
        ["2", "PN 12-345", "VALVE", "1 SET", "USD 4.00"],
        ["3", "IMPA 990502", "HOSE", "3 PCS", "USD 6.00"],
    ]
    table = _table(rows, ["No", "Code", "Description", "Qty", "Amount"])
    assert check_column_patterns(table) == 0


def test_words_in_a_number_column_are_marked():
    rows = [
        ["13", "990433", "TAPE PTFE 12MM", "IMPA: 50", "RL"],
        ["14", "990440", "NIPPLE HEX", "10", "PC"],
        ["15", "990452", "GASKET SHEET", "from 2", "SHT"],
    ]
    table = _table(rows, ["NO", "CODE", "Description", "Qty", "Unit"])
    assert check_column_patterns(table) == 2
    assert [issue["cells"] for issue in table["review_issues"]] == [[[0, 3]], [[2, 3]]]


def test_two_codes_in_one_code_cell_are_marked():
    rows = copy.deepcopy(ROWS)
    rows[0][1] = "SO.NO.SXO-00012345 31000000012"
    rows[1][1] = "SO.NO.SXO-00012346 31000000027"
    rows[2][1] = "SO.NO.SXO-00012347 62100000004"
    table = _table(rows)
    assert check_column_patterns(table) == 3
