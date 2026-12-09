"""Borderless scan layout: info block, item table with a section heading, and a
captioned packing table with a two-line header (v2.12).

All values are fictional. The geometry follows a real vendor packing list: the
only rules are two horizontal lines above/below the item header, no column
lines, so every table is found from text geometry alone.
"""
from types import SimpleNamespace

from backend.engine.table_extractor import (
    _extract_geometry_tables,
    _word_runs_on_visual_baselines,
)
from backend.engine.table_extraction.geometry_extraction import (
    _is_label_value_line,
    _split_header_runs_over_sub_labels,
    _without_leading_caption_label,
)

# (y, [(text, x0, x1), ...]) — one entry per word, y is the word centre.
_LINES = [
    (146.0, [("Customer", 33, 60), ("No.", 62, 77), ("1000000001", 114, 151),
             ("Document", 270, 300), ("Date", 302, 319), ("1.", 436, 442), ("July", 444, 458), ("2026", 460, 476)]),
    (155.0, [("Your", 33, 48), ("Order", 50, 68), ("No.", 70, 81), ("ORD-0001-2026", 115, 172),
             ("Our", 270, 282), ("Order", 284, 302), ("No", 304, 312), ("SO100200", 436, 475)]),
    (164.5, [("Your", 33, 48), ("Reference", 50, 83), ("SEA", 115, 130), ("PEARL", 132, 148),
             ("Contact", 271, 297), ("E-mail:", 299, 320), ("ship@example.test", 411, 475)]),
    (174.0, [("Hull", 33, 47), ("No.", 49, 61), ("H1000", 115, 135)]),
    (184.0, [("IMO", 31, 47), ("9000001", 115, 141)]),
    (194.0, [("Vessel", 33, 55), ("name", 57, 72), ("SEA", 115, 133), ("PEARL", 135, 158)]),
    # Item header: ruled above and below in print, no column lines.
    (215.0, [("Item", 32, 47), ("No.", 49, 62), ("Description", 115, 150), ("Net", 334, 345),
             ("Weight", 347, 370), ("Qty.", 404, 418), ("Unit", 420, 433), ("of", 435, 441),
             ("Measure", 443, 470)]),
    # Section heading before the first item.
    (226.0, [("MACHINE", 115, 145), ("SPARES", 147, 172), ("F.", 174, 180), ("PURIFIER", 182, 210)]),
    (235.5, [("MODEL", 114, 140), ("X-200,", 142, 165), ("SERIES", 167, 190), ("4", 192, 196)]),
    (245.0, [("AB1001", 33, 60), ("VALVE", 115, 140), ("CONTROL", 142, 175), ("UNIT", 177, 195),
             ("TYPE", 197, 215), ("4B", 217, 227), ("-", 229, 232), ("SPARE", 234, 258),
             ("REPLACEMENT", 260, 310), ("0,4", 359, 369), ("1", 413, 416), ("PIECE", 423, 439)]),
    (254.5, [("AB1002", 115, 143), ("(BASE)", 145, 167)]),
    (263.5, [("Code:", 115, 135), ("11112222", 137, 170), ("Origin:", 172, 198), ("XX", 200, 210),
             ("Net", 212, 224), ("Weight:", 226, 245), ("0,4", 247, 252)]),
    (272.5, [("AB1002", 33, 60), ("BASE", 115, 135), ("FOR", 137, 152), ("CONTROL", 154, 190),
             ("UNIT", 192, 210), ("AB1001", 212, 235), ("0,09", 357, 369), ("1", 413, 416), ("PIECE", 423, 439)]),
    (281.5, [("Code:", 115, 135), ("11112222", 137, 170), ("Origin:", 172, 198), ("XX", 200, 210),
             ("Net", 212, 224), ("Weight:", 226, 245), ("0,09", 247, 256)]),
    (291.5, [("AB1001", 33, 60), ("VALVE", 115, 140), ("CONTROL", 142, 175), ("UNIT", 177, 195),
             ("TYPE", 197, 215), ("4B", 217, 227), ("-", 229, 232), ("SPARE", 234, 258),
             ("REPLACEMENT", 260, 310), ("0,4", 361, 370), ("1", 411, 414), ("PIECE", 422, 440)]),
    (300.5, [("AB1002", 115, 143), ("(BASE)", 145, 167)]),
    (309.5, [("Code:", 115, 135), ("11112222", 137, 170), ("Origin:", 172, 198), ("XX", 200, 210),
             ("Net", 212, 224), ("Weight:", 226, 245), ("0,4", 247, 252)]),
    (319.5, [("AB1002", 31, 61), ("BASE", 114, 134), ("FOR", 136, 151), ("CONTROL", 153, 189),
             ("UNIT", 191, 209), ("AB1001", 211, 235), ("0,09", 357, 368), ("1", 412, 415), ("PIECE", 422, 439)]),
    (329.5, [("Code:", 114, 134), ("11112222", 136, 169), ("Origin:", 171, 197), ("XX", 199, 209),
             ("Net", 211, 223), ("Weight:", 225, 244), ("0,09", 246, 256)]),
    (346.0, [("Forwarder", 32, 65)]),
    (357.5, [("Package", 34, 60), ("Tracking", 62, 90), ("No.", 92, 102)]),
    (379.0, [("Packing:", 35, 63), ("1", 116, 118), ("Colli", 121, 134), ("0,9", 309, 320), ("Kg.", 322, 333),
             ("Gross", 335, 348), ("0,72", 364, 377), ("Kg.", 379, 390), ("Nett", 392, 402),
             ("0,006", 441, 460), ("Cbm", 462, 472)]),
    # Captioned packing table; "Gross Weight" and "Net Weight total" are two
    # labels that OCR groups into one run, with unit sub-labels below.
    (398.0, [("Packing", 35, 55), ("details:", 59, 79), ("Package", 115, 139), ("Description", 152, 182),
             ("Gross", 309.5, 324), ("Weight", 326, 347), ("Net", 353.7, 364), ("Weight", 365.7, 386),
             ("total", 387, 401), ("Dimensions", 442, 475)]),
    (406.5, [("No.", 114, 126), ("total", 323, 337), ("kg.", 340, 349), ("kg.", 391, 403), ("cm", 466, 471)]),
    (416.0, [("1", 115, 118.5), ("CARTON", 151, 175), ("BOX", 177, 190), ("0,9", 340, 347),
             ("0,72", 391.6, 401), ("30x20x10", 449, 475)]),
    (434.0, [("Sell-to", 33, 55), ("Customer", 57, 83), ("No.", 85, 96), ("1000000001", 115, 150),
             ("Bill-to", 252, 273), ("Customer", 275, 302), ("No.", 304, 314), ("2000000002", 354, 391)]),
    (446.0, [("Customer", 33, 62), ("Address", 64, 91), ("Bill-to", 252, 273), ("Address", 275, 300)]),
    (461.0, [("EXAMPLE", 33, 62), ("SHIPPING", 64, 92), ("LTD", 94, 108),
             ("EXAMPLE", 254, 283), ("MARINE", 285, 310), ("PTE", 312, 325), ("LTD", 327, 340)]),
]


class _PackingListScanPage:
    rect = SimpleNamespace(width=501.0, height=691.5, x0=0.0, y0=0.0, x1=501.0, y1=691.5)
    number = 0
    ocr_elapsed_seconds = 0.01

    def __init__(self) -> None:
        self.words = []
        for line_index, (y, words) in enumerate(_LINES):
            for text, x0, x1 in words:
                index = len(self.words)
                self.words.append((float(x0), y - 4.8, float(x1), y + 4.8, text, 0, line_index, index))
        self.ocr_word_count = len(self.words)

    def get_text(self, option="text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "dict":
            return {
                "width": self.rect.width,
                "height": self.rect.height,
                "blocks": [{
                    "type": 0,
                    "bbox": list(word[:4]),
                    "lines": [{"spans": [{"text": word[4], "bbox": list(word[:4])}]}],
                } for word in self.words],
            }
        if option == "text":
            return "\n".join(word[4] for word in self.words)
        return ""

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])


def _tables():
    page = _PackingListScanPage()
    lines = _word_runs_on_visual_baselines(page)
    tables, _bottom = _extract_geometry_tables(page, lines, [])
    return tables


def test_item_table_is_not_split_at_its_wide_description_gap_nor_led_by_the_info_block():
    tables = _tables()
    item = next(table for table in tables if "Description" in table["headers"] and "Net Weight" in table["headers"])

    assert item["headers"] == ["Item No.", "Description", "Net Weight", "Qty.", "Unit of Measure"]
    assert [row[0] for row in item["rows"]] == ["AB1001", "AB1002", "AB1001", "AB1002"]
    assert [row[2:] for row in item["rows"]] == [
        ["0,4", "1", "PIECE"], ["0,09", "1", "PIECE"], ["0,4", "1", "PIECE"], ["0,09", "1", "PIECE"],
    ]
    assert item["rows"][0][1].startswith("VALVE CONTROL UNIT TYPE 4B")
    # The info block above the header never becomes a table header.
    assert not any("Vessel" in " ".join(table["headers"]) for table in tables)


def test_section_heading_above_first_item_is_context_not_part_of_the_item():
    item = next(table for table in _tables() if "Net Weight" in table["headers"])

    assert "MACHINE" not in item["rows"][0][1]
    headings = [
        row for row in item["context_rows"]
        if row.get("type") == "section_context" and row.get("section_heading_before_first_item")
    ]
    assert len(headings) == 1
    assert headings[0]["text"] == "MACHINE SPARES F. PURIFIER\nMODEL X-200, SERIES 4"


def test_captioned_packing_table_keeps_both_weight_columns_and_stops_before_next_block():
    packing = next(table for table in _tables() if any("Package" in header for header in table["headers"]))

    assert packing["headers"] == [
        "Package (No.)", "Description", "Gross Weight (total kg.)", "Net Weight total (kg.)", "Dimensions (cm)",
    ]
    assert packing["rows"] == [["1", "CARTON BOX", "0,9", "0,72", "30x20x10"]]
    captions = [row for row in packing["context_rows"] if row.get("table_caption")]
    assert [row["text"] for row in captions] == ["Packing details:"]


def test_label_value_line_is_not_a_table_header():
    lines = [{"y": 10.0, "runs": [
        {"text": "Packing:", "x0": 35, "x1": 63}, {"text": "1", "x0": 116, "x1": 118},
        {"text": "Colli", "x0": 121, "x1": 134}, {"text": "0,9 Kg. Gross", "x0": 309, "x1": 348},
    ]}]
    header = {"y": 10.0, "runs": [lines[0]["runs"][0], lines[0]["runs"][2], lines[0]["runs"][3]]}
    assert _is_label_value_line(header, lines)

    lines[0]["runs"][1]["text"] = "Package"
    assert not _is_label_value_line(header, lines)


def test_caption_is_dropped_only_when_it_is_the_single_colon_label():
    def run(text, x0):
        return {"text": text, "x0": x0, "x1": x0 + 20, "y0": 0, "y1": 10}

    header = {"y": 5.0, "x0": 0.0, "x1": 400.0, "coverage": 0.8,
              "runs": [run("Items:", 0), run("No", 100), run("Name", 200), run("Qty", 300)]}
    stripped = _without_leading_caption_label(header, 500.0)
    assert [r["text"] for r in stripped["runs"]] == ["No", "Name", "Qty"]
    assert stripped["caption_label"] == "Items:"

    # Two colon labels: a key/value band, not a caption + header.
    header["runs"][2] = run("Name:", 200)
    assert _without_leading_caption_label(header, 500.0) is header
    # Too few labels after it to call the rest a header.
    short = {"y": 5.0, "x0": 0.0, "x1": 300.0, "coverage": 0.6,
             "runs": [run("Items:", 0), run("No", 100), run("Qty", 200)]}
    assert _without_leading_caption_label(short, 500.0) is short


def _word(text, x0, x1, y0=0.0, y1=10.0):
    return {"text": text, "x0": x0, "x1": x1, "y0": y0, "y1": y1}


def test_group_label_with_normal_word_spacing_is_not_split_over_its_sub_labels():
    # "ORDER QUANTITY" spans "Requested | Approved": one label, normal spacing.
    words = [_word("ORDER", 300, 330), _word("QUANTITY", 332.5, 380)]
    header = {"y": 5.0, "runs": [{"text": "ORDER QUANTITY", "x0": 300, "x1": 380, "y0": 0, "y1": 10, "words": words}]}
    lines = [{"y": 15.0, "runs": [_word("Requested", 300, 335, 10, 20), _word("Approved", 345, 380, 10, 20)]}]
    assert _split_header_runs_over_sub_labels(header, lines) is header


def test_two_labels_grouped_by_ocr_are_split_at_their_wide_gap():
    words = [_word("Gross", 309.5, 324), _word("Weight", 326, 347), _word("Net", 353.7, 364),
             _word("Weight", 365.7, 386), _word("total", 387, 401)]
    header = {"y": 5.0, "runs": [{"text": "Gross Weight Net Weight total", "x0": 309.5, "x1": 401,
                                  "y0": 0, "y1": 10, "words": words}]}
    lines = [{"y": 13.5, "runs": [_word("total kg.", 323, 349, 9, 18), _word("kg.", 391, 403, 9, 18)]}]
    split = _split_header_runs_over_sub_labels(header, lines)
    assert [run["text"] for run in split["runs"]] == ["Gross Weight", "Net Weight total"]
