"""v2.38: short headerless item lists and text-strategy tables that cut words.

All names and numbers are invented.
"""
from __future__ import annotations

from types import SimpleNamespace

import fitz

from backend.engine.table_extraction.row_reconstructor import (
    _extract_ocr_rows_by_repeated_numeric_lanes,
)


def _word(text, x0, y0, x1, y1):
    return {"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def _item_lines(rows, *, number_x=None):
    """OCR-like lines: optional item number, description, then value tokens."""
    lines = []
    for y, number, description, unit_price, amount, code in rows:
        runs = []
        if number_x is not None and number:
            item = _word(number, number_x, y, number_x + 5.0, y + 11.0)
            runs.append({"text": number, "x0": item["x0"], "y0": y, "x1": item["x1"], "y1": y + 11.0, "words": [item]})
        words, x = [], 168.0
        for token in description.split():
            words.append(_word(token, x, y, x + len(token) * 5.0, y + 11.0))
            x += len(token) * 5.0 + 3.0
        runs.append({"text": description, "x0": words[0]["x0"], "y0": y, "x1": words[-1]["x1"], "y1": y + 11.0, "words": words})
        for token_x, text, width in ((330.0, "2", 6.0), (342.0, "sets", 18.0), (385.0, unit_price, 38.0), (445.0, amount, 38.0), (489.0, code, 42.0)):
            item = _word(text, token_x, y, token_x + width, y + 11.0)
            runs.append({"text": text, "x0": token_x, "y0": y, "x1": token_x + width, "y1": y + 11.0, "words": [item]})
        lines.append({"y": y + 5.5, "runs": runs})
    label = [_word("HS", 492.0, 320.0, 503.0, 331.0), _word("code", 505.0, 320.0, 525.0, 331.0)]
    lines.insert(0, {"y": 325.5, "runs": [{"text": "HS code", "x0": 492.0, "y0": 320.0, "x1": 525.0, "y1": 331.0, "words": label}]})
    return lines


ROWS = [
    (340.0, "1", "Main Body Spare Kit", "310,000", "620,000", "99001100"),
    (357.0, "2", "Pilot Valve Spare Kit", "150,000", "300,000", "99001100"),
]


def test_item_numbers_before_the_description_keep_the_rows():
    # Before v2.38 the item number counted as a value lane left of the
    # description, so both rows were dropped and the page showed no table.
    result = _extract_ocr_rows_by_repeated_numeric_lanes(SimpleNamespace(number=0), _item_lines(ROWS, number_x=118.0))

    assert result is not None
    assert result["rows"] == [
        ["1", "Main Body Spare Kit", "2 sets", "310,000", "620,000", "99001100"],
        ["2", "Pilot Valve Spare Kit", "2 sets", "150,000", "300,000", "99001100"],
    ]
    assert result["headers"] == ["", "", "", "", "", "HS code"]
    assert all(len(row) == 6 for row in result["cell_source_bboxes"])
    assert result["cell_source_bboxes"][0][0] is not None
    assert result["review_required"] is True


def test_rows_without_item_numbers_are_unchanged():
    result = _extract_ocr_rows_by_repeated_numeric_lanes(SimpleNamespace(number=0), _item_lines(ROWS))

    assert result is not None
    assert result["rows"] == [
        ["Main Body Spare Kit", "2 sets", "310,000", "620,000", "99001100"],
        ["Pilot Valve Spare Kit", "2 sets", "150,000", "300,000", "99001100"],
    ]
    assert result["headers"] == ["", "", "", "", "HS code"]


def test_one_numbered_row_out_of_three_does_not_add_a_number_column():
    rows = ROWS + [(374.0, "", "Seal Ring Spare Kit", "90,000", "180,000", "99001100")]
    lines = _item_lines(rows, number_x=118.0)
    # Remove the number from the second row as well: only 1 of 3 is numbered.
    second = lines[2]
    second["runs"] = [run for run in second["runs"] if run["text"] != "2" or run["x0"] != 118.0]

    result = _extract_ocr_rows_by_repeated_numeric_lanes(SimpleNamespace(number=0), lines)

    assert result is not None
    assert [row[0] for row in result["rows"]] == ["Main Body Spare Kit", "Pilot Valve Spare Kit", "Seal Ring Spare Kit"]


def _letterhead_quotation_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    def text(x, y, s, font="tiro", size=10.5):
        page.insert_text((x, y), s, fontname=font, fontsize=size)

    def right(x, y, s, font="tiro"):
        page.insert_text((x - fitz.get_text_length(s, fontname=font, fontsize=10.5), y), s, fontname=font, fontsize=10.5)

    text(72, 60, "SAMPLE VALVE WORKS CO., LTD.", "tibo", 14)
    text(72, 75, "1-2-3 Example-cho, Sample City   Tel +00 0 0000 0000", "tiro", 9)
    text(400, 105, "QUOTATION", "tibo", 13)
    text(400, 120, "No. QT-0000-17")
    text(400, 134, "Date : 3 Nov 2026")
    text(72, 160, "order from")
    text(170, 160, "Example Marine Services Pte Ltd,")
    text(170, 175, "Ms JANE DOE")
    text(170, 190, "email jane.doe@example.com, M: +00 000 0000 0000")
    page.draw_line((72, 203), (470, 201), width=1.3)
    text(110, 222, "1)", "tibo")
    text(170, 222, "Spare Parts For Relief Valves", "tibo")
    for index, line in enumerate(["Model : XQ-00-264(B),", 'Size : 6" x 8"', "Set Pressure : 12.75 Bar", "Auxiliary Set Pressure : 17.65 Bar"]):
        text(170, 237 + 15 * index, line)
    text(170, 297, "Tag No. 1SV1, 1SV2, 2SV1, 2SV2", "tibi")
    page.draw_line((60, 305), (520, 306), width=0.4, dashes="[1 1] 0")
    text(492, 330, "HS code")
    for index, (number, description, unit_price, amount) in enumerate(
        [("1", "Main Body Spare Kit", "310,000", "620,000"), ("2", "Pilot Valve Spare Kit", "150,000", "300,000")]
    ):
        y = 348 + 17 * index
        text(118, y, number)
        text(168, y, description)
        text(330, y, "2")
        text(342, y, "sets")
        text(370, y, "\u00a5")
        right(424, y, unit_price)
        text(430, y, "\u00a5")
        right(482, y, amount)
        text(489, y, "99001100")
    text(380, 382, "Less :")
    text(430, 382, "\u00a5")
    right(482, 382, "120,000")
    text(375, 399, "Total :", "tibo")
    text(430, 399, "\u00a5", "tibo")
    right(482, 399, "800,000", "tibo")
    text(100, 425, "Country of origin : Sample")
    text(100, 441, "Dimension")
    text(160, 441, "48 x 40 x 16 cm, weight 1.9 kg")
    return doc.tobytes()


def test_text_strategy_table_that_cuts_words_is_rejected():
    from backend.engine.document_parser import inspect_pdf

    pdf = _letterhead_quotation_pdf()
    printed_words = {word[4] for word in fitz.open(stream=pdf, filetype="pdf")[0].get_text("words")}
    result = inspect_pdf(pdf, run_ocr=False)
    tables = result["pages"][0]["tables"]
    cells = [str(value) for table in tables for value in table.get("headers", [])]
    cells += [str(value) for table in tables for row in table.get("rows", []) for value in row]
    # v2.37 built a "table" over the letterhead whose columns ran through
    # words ("Sampl" | "e City", "Pa" | "rts For"). Every token in a cell must
    # be a word as printed.
    broken = sorted({token for value in cells for token in value.split() if token not in printed_words})
    assert broken == []
