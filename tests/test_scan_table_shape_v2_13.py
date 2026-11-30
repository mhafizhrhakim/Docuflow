"""v2.13: one table stays one table; info blocks never become tables.

All documents are generated here with fictional values.
"""
from types import SimpleNamespace

import pymupdf

from backend.engine.document_parser import inspect_pdf
from backend.engine.table_extractor import (
    _extract_geometry_tables,
    _merge_ocr_raster_grid_tables,
    _word_runs_on_visual_baselines,
)
from backend.engine.table_extraction.geometry_extraction import (
    _header_carries_document_values,
    _is_document_value,
)


class _WordsPage:
    """Scan-like page from (y, [(text, x0, x1)]) word lines."""

    rect = SimpleNamespace(width=595.0, height=842.0, x0=0.0, y0=0.0, x1=595.0, y1=842.0)
    number = 0
    ocr_elapsed_seconds = 0.01

    def __init__(self, lines, height=9.6):
        self.words = []
        for line_index, (y, words) in enumerate(lines):
            for text, x0, x1 in words:
                self.words.append((float(x0), y - height / 2, float(x1), y + height / 2, text, 0, line_index, len(self.words)))
        self.ocr_word_count = len(self.words)

    def get_text(self, option="text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "dict":
            return {"width": self.rect.width, "height": self.rect.height, "blocks": [
                {"type": 0, "bbox": list(w[:4]), "lines": [{"spans": [{"text": w[4], "bbox": list(w[:4])}]}]}
                for w in self.words
            ]}
        return "\n".join(w[4] for w in self.words)

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])

    def get_drawings(self):
        return []


def _receipt_lines():
    # "Line | Delivered item / description | Qty | Unit | Condition / remarks":
    # a wide description gap, quantities 10, 2, 12, 5 in the first right lane.
    rows = [
        ("1", "A4 copy paper, 80 gsm; sealed cartons", "10", "Pack", "Outer cartons intact"),
        ("2", "USB-C docking station; 8-in-1 adapter", "2", "Each", "One carton slightly dented"),
        ("3", "Thermal label roll, 100 x 150 mm", "12", "Roll", "Quantity verified"),
        ("4", "Ergonomic keyboard, full size; wired USB", "5", "Set", "All units received"),
    ]
    xs = [52, 92, 337, 379, 432]

    def words(x, phrase):
        out, cursor = [], float(x)
        for token in phrase.split():
            width = len(token) * 4.7
            out.append((token, cursor, cursor + width))
            cursor += width + 2.4
        return out

    lines = [(166.0, [w for x, h in zip(xs, ["Line", "Delivered item / description", "Qty", "Unit",
                                             "Condition / remarks"]) for w in words(x, h)])]
    for index, row in enumerate(rows):
        lines.append((210.0 + index * 30.0, [w for x, v in zip(xs, row) for w in words(x, v)]))
    return lines


def test_quantity_lane_is_not_read_as_a_second_side_by_side_table():
    page = _WordsPage(_receipt_lines())
    tables, _bottom = _extract_geometry_tables(page, _word_runs_on_visual_baselines(page), [])

    assert len(tables) == 1
    assert tables[0]["headers"] == ["Line", "Delivered item / description", "Qty", "Unit", "Condition / remarks"]
    assert [row[0] for row in tables[0]["rows"]] == ["1", "2", "3", "4"]
    assert [row[2] for row in tables[0]["rows"]] == ["10", "2", "12", "5"]


def _two_block_pdf(*, rules_across: bool) -> bytes:
    """Left "No | Item" block and right "Pos | Unit | Note" block whose first
    right lane counts up, so only the printed rules decide the split."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    left, right = [50, 80], [330, 380, 430]
    rows = [("1", "Steel bracket type A", "1", "PCS", "Checked"),
            ("2", "Steel bracket type B", "2", "PCS", "Checked"),
            ("3", "Mounting plate small", "3", "SET", "Checked"),
            ("4", "Mounting plate large", "4", "SET", "Pending")]
    for x, label in zip(left + right, ["No", "Item", "Pos", "Unit", "Note"]):
        page.insert_text((x, 160), label, fontsize=9, fontname="hebo")
    for index, row in enumerate(rows):
        y = 185 + index * 20
        for x, value in zip(left + right, row):
            page.insert_text((x, y), value, fontsize=9)
    rule_ys = [148, 166] + [190 + index * 20 for index in range(4)]
    for y in rule_ys:
        if rules_across:
            page.draw_line((45, y), (545, y), width=0.6)
        else:
            page.draw_line((45, y), (250, y), width=0.6)
            page.draw_line((320, y), (545, y), width=0.6)
    return doc.tobytes()


def _geometry_tables_of(pdf_bytes: bytes):
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    page = doc[0]
    return _extract_geometry_tables(page, _word_runs_on_visual_baselines(page), [])[0]


def test_rules_running_through_the_gap_keep_one_table():
    tables = _geometry_tables_of(_two_block_pdf(rules_across=True))
    assert [table["headers"] for table in tables] == [["No", "Item", "Pos", "Unit", "Note"]]


def test_rules_ending_at_the_gap_keep_two_side_by_side_tables():
    tables = _geometry_tables_of(_two_block_pdf(rules_across=False))
    assert sorted(len(table["headers"]) for table in tables) == [2, 3]


def test_document_values_mark_an_info_block_not_a_header():
    for value in ("CH-0000-26-01", "2026-07-25", "25/07/2026", "16. July 2026", "100200300",
                  "ship@example.test", "ORD-0001-2026"):
        assert _is_document_value(value), value
    for label in ("Qty", "Amount 2026", "Price USD", "No", "Unit of Measure", "PPN 11%", "Item No."):
        assert not _is_document_value(label), label

    def header(*texts):
        return {"runs": [{"text": text} for text in texts]}

    assert _header_carries_document_values(header("M/V. SEA", "HARMONY", "Invoice No", "CH-0000-26-01"))
    assert not _header_carries_document_values(header("No", "Description", "Type", "Requested Qty", "Price USD"))


def test_text_table_under_an_info_header_does_not_take_rows_from_a_ruled_grid():
    grid = {
        "detection_strategy": "ocr_raster_grid", "source_bbox": [60, 290, 565, 520],
        "headers": ["No", "Description", "Type", "Qty", "Price", "Amount"],
        "rows": [[str(i), f"Item {i}", "PKT", "1", "1.00", "1.00"] for i in range(1, 13)],
        "row_count": 12, "column_count": 6, "header_detected": True,
    }
    text_table = {
        "detection_strategy": "geometry_header_anchored", "source_bbox": [60, 150, 520, 400],
        "header_source_bbox": [60, 150, 520, 160],
        "row_source_bboxes": [[60, 170, 520, 180], [60, 300, 520, 310], [60, 320, 520, 330], [60, 340, 520, 350]],
        "headers": ["Ship name", "Owner", "Invoice", "Number"],
        "rows": [["a", "b", "c", "d"]] * 4, "row_count": 4, "column_count": 4, "header_detected": True,
    }
    published = _merge_ocr_raster_grid_tables([text_table], [grid])

    assert [table["detection_strategy"] for table in published] == ["ocr_raster_grid"]
    assert any(
        alternative.get("detection_strategy") == "geometry_header_anchored"
        for alternative in published[0].get("candidate_alternatives", [])
    )


def test_prose_word_spacing_never_splits_a_description_column():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [50, 85, 165, 365, 405, 450]
    for x, label in zip(xs, ["No", "Code", "Item description", "Qty", "UoM", "Amount"]):
        page.insert_text((x + 5, 173), label, fontsize=8.5, fontname="hebo")
    rows = [("1", "MT-0101", "Hex bolt M12 x 50, zinc plated", "200", "PCS", "1.200.000"),
            ("2", "MT-0102", "Flat washer M12", "200", "PCS", "180.000"),
            ("3", "EL-0230", "Cable gland PG16 nylon", "35", "PCS", "262.500"),
            ("4", "EL-0231", "Cable tie 300 mm black", "6", "PAK", "150.000")]
    for index, row in enumerate(rows):
        y = 192 + index * 18
        for x, value in zip(xs, row):
            page.insert_text((x + 5, y), value, fontsize=8.5)
    for y in [160, 180] + [198 + index * 18 for index in range(4)]:
        page.draw_line((50, y), (545, y), width=0.6)
    result = inspect_pdf(doc.tobytes(), run_ocr=False)
    table = result["pages"][0]["tables"][0]

    assert table["headers"] == ["No", "Code", "Item description", "Qty", "UoM", "Amount"]
    assert table["rows"][0] == ["1", "MT-0101", "Hex bolt M12 x 50, zinc plated", "200", "PCS", "1.200.000"]
