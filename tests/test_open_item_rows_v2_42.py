"""v2.42: item tables that print no line between their items.

Ship suppliers, workshops and delivery notes often rule only the columns: a
header box, vertical lines down to the bottom of the sheet, and the items just
follow each other. Before v2.42 the grid reader took everything between the
header and the bottom line for one row ("1 2 3 4 5 6 7 8" in the No. column),
the same area could be published twice, and text carried over to the next page
ended up in the wrong item.

Every document here is drawn by the test itself; names and numbers are
invented. Sizes, column widths, fonts and wording vary on purpose: nothing in
the reader may depend on one supplier's form.
"""
from __future__ import annotations

import io
import math

import pymupdf
import pytest
from PIL import Image

from backend.engine import document_parser as dp
from backend.engine.ocr_adapter import OCRPageProxy
from backend.engine.table_extraction.open_rows import is_carry_note, split_open_rows
from backend.engine.table_extractor import extract_tables_from_page

SUPPLIER = [("NO.", 30, "c"), ("CODE", 50, "l"), ("DESCRIPTION", 190, "l"), ("QUANTITY", 58, "r"),
            ("UNIT", 40, "c"), ("UNIT PRICE", 70, "r"), ("AMOUNT", 80, "r")]
WORKSHOP = [("No", 26, "c"), ("Uraian Barang", 232, "l"), ("Jumlah", 50, "r"), ("Satuan", 48, "c"),
            ("Harga Satuan", 74, "r"), ("Total", 88, "r")]
DELIVERY = [("ITEM", 36, "c"), ("CODE", 52, "l"), ("DESCRIPTION", 250, "l"), ("QTY.", 48, "r"),
            ("UNIT", 44, "c"), ("REMARKS", 86, "l")]
TEXT_FIRST = [("DESCRIPTION OF GOODS", 240, "l"), ("QTY", 50, "r"), ("UNIT", 50, "c"), ("RATE", 70, "r"), ("AMOUNT", 90, "r")]
PACKING = [("CTN NO", 44, "c"), ("PART NUMBER", 84, "l"), ("DESCRIPTION", 176, "l"), ("QTY", 46, "r"),
           ("N.W. KG", 60, "r"), ("G.W. KG", 60, "r"), ("ORIGIN", 56, "c")]

GOODS = [
    ("735218", ["POLISH YELLOW 1250ML"], 8, "BTL", 4.35),
    ("624907", ["PAPER TOWEL WIDTH", "240MM", "RECYCLED MATERIAL"], 450, "PCS", 0.27),
    ("26", ["PACKING STRAP 19MMX60MTR", "COLOR: ORANGE"], 18, "RLS", 0.65),
    ("334417", ["SAFETY SHOES LEATHER TOP", "(STEEL TOE)", "(450GRMS 43EU)", "COLOR: DARK GREY"], 25, "PRS", 7.4),
    ("286640", ["PAPER ROLL WHITE", "(40PCS/CASE)"], 160, "ROL", 2.6),
    ("83", ["DOOR HINGE FOR 5/8\"", "DOOR (12 PCS)", "COLOR: 12 PCS/PACK"], 3, "SET", 5.5),
    ("418852", ["TABLE LAMP WITH WHITE BULB"], 2, "UNIT", 27.5),
    ("559036", ["LEATHER CHAIR CLEANER", "FOR USE IN HOTELS AND HOME", "LOW ODOUR"], 4, "CAN", 58.0),
]


def _money(value):
    return f"{value:,.2f}"


def _supplier_rows(goods=GOODS, first=1):
    return [[str(first + i), code, "\n".join(lines), f"{qty:.1f}", unit, _money(price), _money(qty * price)]
            for i, (code, lines, qty, unit, price) in enumerate(goods)]


def _put(page, x0, x1, y, text, size, align, font="helv"):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    x = x0 + 3 if align == "l" else x1 - 3 - width if align == "r" else (x0 + x1 - width) / 2
    page.insert_text((x, y), text, fontsize=size, fontname=font)


def _draw(pages, *, columns=SUPPLIER, size=8.0, rules="columns", left=40.0, bottom=700.0, header_gap=2.0, above=None, footer=()):
    """One table over ``pages``. A page is a list of entries: a list of cells
    (an item; "\\n" in a cell starts a new text line), a string (a line in the
    description column only), or ("bold", text), ("gap", points), ("across",
    text), ("value", label, amount). ``rules`` is "columns" (header box and
    column lines down to ``bottom``), "header line", "row lines" (a line under
    every item) or "none"; ``bottom=None`` ends the page under the last entry."""
    document = pymupdf.open()
    xs = [left]
    for _label, width, _align in columns:
        xs.append(xs[-1] + width)
    text_column = max(range(len(columns)), key=lambda index: columns[index][1])
    pitch = size + 2.2
    for entries in pages:
        page = document.new_page(width=max(595, xs[-1] + 30), height=842)
        page.insert_text((left, 50), "EXAMPLE SUPPLY", fontsize=14, fontname="hebo")
        y = 100.0
        if above:
            page.insert_text((left + 6, y - 3), above, fontsize=size, fontname="helv")
        top = y
        for index, (label, _width, _align) in enumerate(columns):
            _put(page, xs[index], xs[index + 1], y + size + 1.5, label, size, "c", "hebo")
        y += size + 5
        if rules == "columns":
            page.draw_rect(pymupdf.Rect(xs[0], top, xs[-1], y), width=0.7)
        elif rules != "none":
            page.draw_line((xs[0], y), (xs[-1], y), width=0.8)
        y += header_gap
        for entry in entries:
            if isinstance(entry, str) or entry[0] == "bold":
                text, font = (entry, "helv") if isinstance(entry, str) else (entry[1], "hebo")
                page.insert_text((xs[text_column] + 3, y + size), text, fontsize=size, fontname=font)
                y += pitch
            elif entry[0] == "gap":
                y += entry[1]
            elif entry[0] == "across":
                page.insert_text((xs[1] + 3, y + size), entry[1], fontsize=size, fontname="helv")
                y += pitch
            elif entry[0] == "value":
                page.insert_text((xs[-3] + 3, y + size), entry[1], fontsize=size, fontname="helv")
                _put(page, xs[-2], xs[-1], y + size, entry[2], size, "r")
                y += pitch * 1.6
            else:
                height = 1
                for index, value in enumerate(entry):
                    for line, text in enumerate(str(value).split("\n")):
                        _put(page, xs[index], xs[index + 1], y + size + line * pitch, text, size, columns[index][2])
                        height = max(height, line + 1)
                y += height * pitch
                if rules == "row lines":
                    y += 4
                    page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
        end = y + 4 if bottom is None else bottom
        if rules == "columns":
            for x in xs:
                page.draw_line((x, top), (x, end), width=0.6)
            page.draw_line((xs[0], end), (xs[-1], end), width=0.6)
        for offset, text in enumerate(footer):
            page.insert_text((left + 30, end + 14 + offset * 11), text, fontsize=7.5, fontname="helv")
    return document


def _inspect(document):
    try:
        return dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()


def _tables(result, role=None):
    return [(page["page_number"], table) for page in result["pages"] for table in page.get("tables") or []
            if table.get("rows") and (role is None or table.get("table_role") == role)]


def _flat(rows):
    return [[" ".join(str(value).split()) for value in row] for row in rows]


# ---- items ----------------------------------------------------------------------


@pytest.mark.parametrize("size", [7.0, 8.0, 10.0])
@pytest.mark.parametrize("rules", ["columns", "header line"])
def test_every_item_becomes_a_row_with_its_own_text(size, rules):
    columns = [(label, width * size / 8.0, align) for label, width, align in SUPPLIER]
    rows = _supplier_rows()
    tables = _tables(_inspect(_draw([rows], columns=columns, size=size, rules=rules)), "line_items")

    assert len(tables) == 1
    table = tables[0][1]
    assert [" ".join(str(header).split()) for header in table["headers"]] == [label for label, _w, _a in SUPPLIER]
    assert _flat(table["rows"]) == _flat(rows)
    assert not any(table.get("rows_need_review") or [])
    # What an auditor checks first: quantity × price is the printed amount.
    for row in table["rows"]:
        quantity, price, amount = (float(row[index].replace(",", "")) for index in (3, 5, 6))
        assert round(quantity * price, 2) == amount


def test_other_columns_and_language_are_read_the_same_way():
    goods = [("Tali kawat baja 12 mm", 4, "ROL", 1_250_000), ("Sarung tangan kulit\nukuran XL", 24, "PSG", 38_500),
             ("Cat dasar abu-abu\nkaleng 5 kg\nMERK: CONTOH", 6, "KLG", 215_000), ("Mur baut M12 x 50", 200, "PCS", 3_500),
             ("Selang air 1 inci", 2, "ROL", 640_000)]
    money = lambda value: f"{value:,}".replace(",", ".")  # noqa: E731
    rows = [[str(i), text, str(qty), unit, money(price), money(qty * price)] for i, (text, qty, unit, price) in enumerate(goods, 1)]
    (_page, table), = _tables(_inspect(_draw([rows], columns=WORKSHOP, size=9.0, left=36.0)), "line_items")
    assert _flat(table["rows"]) == _flat(rows)


def test_a_long_item_does_not_end_after_a_fixed_distance():
    # 18 lines of 10 points: further than the 112 points that were allowed.
    long_text = "\n".join(f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 19))
    rows = _supplier_rows()
    rows[2][2] = long_text
    for rules in ("columns", "header line"):
        (_page, table), = _tables(_inspect(_draw([rows], rules=rules)), "line_items")
        assert _flat(table["rows"]) == _flat(rows)


def test_a_line_above_the_table_is_not_the_header():
    rows = _supplier_rows()
    (_page, table), = _tables(_inspect(_draw([rows], above="DEPARTMENT :   (24)OFFICE MATERIALS", header_gap=0.5)), "line_items")
    assert table["headers"][:3] == ["NO.", "CODE", "DESCRIPTION"]
    assert len(table["rows"]) == len(rows)
    assert "DEPARTMENT" not in str(table["headers"])


@pytest.mark.parametrize("header_gap", [0.0, 6.0, 22.0])
def test_the_first_item_may_start_close_to_or_far_below_the_header(header_gap):
    rows = _supplier_rows()
    (_page, table), = _tables(_inspect(_draw([rows], header_gap=header_gap)), "line_items")
    assert _flat(table["rows"]) == _flat(rows)


def test_a_single_item_on_the_page_is_still_a_table():
    rows = _supplier_rows(GOODS[7:8], first=25)
    (_page, table), = _tables(_inspect(_draw([rows])), "line_items")
    assert _flat(table["rows"]) == _flat(rows)


def test_footer_notes_and_carry_notes_are_not_item_text():
    rows = _supplier_rows()
    page = [*rows, ("gap", 14.0), "- C A R R I E D    F O R W A R D -"]
    (_page, table), = _tables(_inspect(_draw([page], footer=["\"ALL GOODS CAN BE RETURNED IN MAY.\"", "CHECKED AND COMPLETE"])), "line_items")
    assert _flat(table["rows"]) == _flat(rows)


@pytest.mark.parametrize("text, expected", [
    ("- C A R R I E D  F O R W A R D -", True), ("Continued on next page", True), ("bersambung ke hal. 2", True),
    ("CARRIED FORWARD PUMP", False), ("CONTINUOUS HOSE 20M", False), ("", False),
])
def test_carry_notes_are_recognised_by_their_wording_only(text, expected):
    assert is_carry_note(text) is expected


# ---- text that belongs to the previous page ---------------------------------------


def test_text_carried_over_is_linked_to_the_last_item_of_the_previous_page():
    first, second = _supplier_rows(GOODS[:5]), _supplier_rows(GOODS[5:], first=6)
    first[-1][2] = "PAPER ROLL WHITE\n(40PCS/CASE)\n(MAKER) EXAMPLE WORKS\n(COMMENT) (MAKER): EXAMPLE -"
    result = _inspect(_draw([[*first, ("gap", 10.0), "- CARRIED FORWARD -"], ["EXAMPLE WORKS", "508 316290", "COLOR: 40PCS/CASE", *second]]))
    tables = _tables(result, "line_items")
    assert [len(table["rows"]) for _page, table in tables] == [5, 3]
    assert _flat(tables[1][1]["rows"]) == _flat(second)

    carried = [item for item in tables[1][1]["context_rows"] if item["type"] == "previous_page_continuation"]
    assert len(carried) == 1
    assert " ".join(carried[0]["text"].split()) == "EXAMPLE WORKS 508 316290 COLOR: 40PCS/CASE"
    assert carried[0]["continues"]["page_number"] == 1
    assert carried[0]["continues"]["row_index"] == 4
    groups = [table["continuation_group"] for _page, table in tables]
    assert [group["position"] for group in groups] == [0, 1]
    assert {group["total_rows"] for group in groups} == {8}


@pytest.mark.parametrize("case, joined", [("wrapped items", True), ("bold line", False), ("one-line items", False)])
def test_one_loose_line_above_the_first_item(case, joined):
    # "MARINE GRADE" is the last line of item 5 when the items of this list
    # take several lines anyway. Set in bold, or in a list where every item is
    # one line, it is a heading and stays where it is printed.
    goods = GOODS if case != "one-line items" else [(code, lines[:1], qty, unit, price) for code, lines, qty, unit, price in GOODS]
    loose = ("bold", "MARINE GRADE") if case == "bold line" else "MARINE GRADE"
    result = _inspect(_draw([_supplier_rows(goods[:5]), [loose, *_supplier_rows(goods[5:], first=6)]]))
    (_page, _first), (_second_page, second) = _tables(result, "line_items")
    assert len(second["rows"]) == 3
    kinds = [item["type"] for item in second["context_rows"] if "MARINE GRADE" in item["text"]]
    assert kinds == ["previous_page_continuation" if joined else "section_context"]


def test_a_page_with_nothing_but_carried_over_text_adds_no_item():
    first, last = _supplier_rows(GOODS[:4]), _supplier_rows(GOODS[4:6], first=5)
    first[-1][2] += "\n(COMMENT) SPECIFICATION SHEET:"
    middle = [f"CLAUSE {number} OF THE SPECIFICATION, WHICH GOES ON" for number in range(1, 9)]
    result = _inspect(_draw([first, middle, last]))
    parts = [table for _page, table in _tables(result) if table.get("continuation_group")]
    assert [bool(table.get("continues_previous_row")) for table in parts] == [False, True, False]
    assert parts[1]["continues_previous_row"]["page_number"] == 1
    assert parts[1]["continues_previous_row"]["row_index"] == 3
    assert {table["continuation_group"]["total_rows"] for table in parts} == {6}


def test_headings_between_items_stay_headings():
    rows = _supplier_rows()
    page = [("gap", 4.0), "DECK STORES", ("gap", 4.0), *rows[:4], ("gap", 10.0), "ENGINE STORES", ("gap", 4.0), *rows[4:]]
    (_page, table), = _tables(_inspect(_draw([page])), "line_items")
    assert _flat(table["rows"]) == _flat(rows)
    headings = [item["text"] for item in table["context_rows"] if item["type"] == "section_context"]
    assert [" ".join(text.split()) for text in headings] == ["DECK STORES", "ENGINE STORES"]


# ---- the same area once, and totals ------------------------------------------------


def _area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def test_one_area_of_a_page_is_published_once():
    rows = _supplier_rows()
    result = _inspect(_draw([rows, _supplier_rows(first=9)], rules="columns"))
    for page in result["pages"]:
        boxes = [table["source_bbox"] for table in page["tables"] if table.get("rows")]
        for index, box in enumerate(boxes):
            for other in boxes[index + 1:]:
                common = [max(box[0], other[0]), max(box[1], other[1]), min(box[2], other[2]), min(box[3], other[3])]
                shared = _area(common) if common[2] > common[0] and common[3] > common[1] else 0.0
                assert shared <= 0.2 * min(_area(box), _area(other))


def test_totals_in_an_otherwise_empty_grid_are_a_summary():
    rows = _supplier_rows()
    total = _money(sum(float(row[6].replace(",", "")) for row in rows))
    result = _inspect(_draw([rows, [("value", "TOTAL", total), ("value", "NET TOTAL", total)]]))
    assert [page for page, _table in _tables(result, "line_items")] == [1]
    (page_number, summary), = _tables(result, "summary")
    assert page_number == 2
    assert _flat(summary["rows"]) == [["TOTAL", total], ["NET TOTAL", total]]


# ---- tables that must stay as they are ---------------------------------------------


def test_rows_that_do_have_a_line_between_them_are_not_split():
    document = pymupdf.open()
    page = document.new_page()
    columns = [(40, 70), (70, 330), (330, 400), (400, 480)]
    rows = [["No", "Task", "Days", "Status"], ["1", "Survey of the hull\n1. frames 1-20\n2. frames 21-40", "3", "Done"],
            ["2", "Repair\n1. plates\n2. welds\n3. paint", "12", "Open"], ["3", "Class inspection", "1", "Open"]]
    y = 90.0
    for row in rows:
        height = 14.0 + 11.0 * max(len(value.split("\n")) for value in row)
        for (x0, x1), value in zip(columns, row):
            page.draw_rect(pymupdf.Rect(x0, y, x1, y + height), width=0.7)
            for line, text in enumerate(value.split("\n")):
                page.insert_text((x0 + 4, y + 14 + line * 11), text, fontsize=9)
        y += height
    (_page, table), = _tables(_inspect(document))
    assert _flat(table["rows"]) == _flat(rows[1:])


def test_a_row_without_several_items_is_returned_unchanged():
    words = [(74.0, 104.0, 120.0, 113.0, "Remarks"), (74.0, 115.0, 200.0, 124.0, "see"), (74.0, 126.0, 160.0, 135.0, "attachment")]
    candidate = {
        "headers": ["No", "Note"], "rows": [["", "Remarks\nsee\nattachment"]],
        "row_source_bboxes": [[40.0, 100.0, 300.0, 140.0]],
        "cell_source_bboxes": [[[40.0, 100.0, 70.0, 140.0], [70.0, 100.0, 300.0, 140.0]]],
        "source_bbox": [40.0, 86.0, 300.0, 140.0], "column_count": 2,
    }
    assert split_open_rows(candidate, words) is None or split_open_rows(candidate, words)["rows"] == candidate["rows"]


def test_an_address_box_with_uneven_lines_is_not_reported_as_out_of_order():
    # The value on the right starts higher than the tall address block on the
    # left has its middle: that is not a row in the wrong place.
    document = pymupdf.open()
    page = document.new_page()
    right = [("INVOICE NO.", "INV-EX-0101"), ("DATE", "03 FEB. 2024"), ("PAYMENT TERM", "30 DAYS"), ("CURRENCY", "AUSTRALIAN DOLL.")]
    top, height = 80.0, 20.0
    page.draw_rect(pymupdf.Rect(40, top, 100, top + height * 4), width=0.7)
    page.draw_rect(pymupdf.Rect(100, top, 330, top + height * 4), width=0.7)
    page.insert_text((44, top + 12), "TO", fontsize=8)
    for index, text in enumerate(["Master and Owner of MV Sample Star", "PT CONTOH PELAYARAN", "JL. CONTOH NO. 1", "JAKARTA"]):
        page.insert_text((104, top + 12 + index * 16), text, fontsize=8)
    for index, (label, value) in enumerate(right):
        y = top + index * height
        page.draw_rect(pymupdf.Rect(330, y, 420, y + height), width=0.7)
        page.draw_rect(pymupdf.Rect(420, y, 555, y + height), width=0.7)
        page.insert_text((334, y + 13), label, fontsize=8)
        page.insert_text((424, y + 13), value, fontsize=8)
    for _page, table in _tables(_inspect(document)):
        assert "source_row_order_mismatch" not in {issue.get("code") for issue in table.get("review_issues") or []}


# ---- scans ---------------------------------------------------------------------------


def _scan(document, number=0, dpi=150, tilt=0.0, unread=(), joined=()):
    """The page as a picture, with the words where OCR would report them.

    ``tilt`` is what is left of a crooked scan after it was straightened: the
    picture leans that many degrees, and the word boxes with it. ``unread``
    are row numbers OCR did not see; ``joined`` are pairs of neighbouring
    words it read as one phrase, so that only the length of the words tells
    where one ends and the next begins."""
    page = document[number]
    pixmap = page.get_pixmap(dpi=dpi)
    picture, turn = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples), math.radians(tilt)
    if tilt:
        picture = picture.rotate(tilt, resample=Image.BICUBIC, fillcolor="white")
    stream = io.BytesIO()
    picture.save(stream, "PNG")
    scan = pymupdf.open()
    scan_page = scan.new_page(width=page.rect.width, height=page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=stream.getvalue())
    scale, middle = dpi / 72.0, (pixmap.width / 2.0, pixmap.height / 2.0)
    entries, words = [], []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        if text in unread and x1 < 75.0:
            continue
        if words and (words[-1][4], text) in joined and abs(words[-1][1] - y0) < 2.0:
            words[-1] = (words[-1][0], words[-1][1], x1, y1, f"{words[-1][4]} {text}")
        else:
            words.append((x0, y0, x1, y1, text))
    spread = []
    for x0, y0, x1, y1, text in words:
        letter, start = (x1 - x0) / len(text), 0
        for word in text.split(" "):
            spread.append((x0 + start * letter, y0, x0 + (start + len(word)) * letter, y1, word))
            start += len(word) + 1
    for x0, y0, x1, y1, text in spread:
        points = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            dx, dy = x * scale - middle[0], y * scale - middle[1]
            points.append((middle[0] + dx * math.cos(turn) + dy * math.sin(turn), middle[1] - dx * math.sin(turn) + dy * math.cos(turn)))
        entries.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    return scan, OCRPageProxy(scan_page, entries, pixmap.width, pixmap.height, 0.0, dpi=dpi, stamp_regions=[])


def _scanned_items(document, tilt=0.0, **misread):
    scan, proxy = _scan(document, tilt=tilt, **misread)
    try:
        return [table for table in extract_tables_from_page(proxy)["tables"] if table.get("table_role") == "line_items"]
    finally:
        scan.close()
        document.close()


@pytest.mark.parametrize("rules", ["columns", "header line"])
@pytest.mark.parametrize("case", ["plain", "long item", "text carried over"])
def test_scanned_items_keep_their_own_text(rules, case):
    # Before v2.42 the last line of an item moved to the next one as soon as
    # the page started with carried-over text, and a long item ended the table.
    rows = _supplier_rows()
    page = list(rows)
    if case == "long item":
        rows[2][2] = "\n".join(f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 19))
    elif case == "text carried over":
        page = ["EXAMPLE WORKS", "508 316290", "COLOR: 40PCS/CASE", *rows]
    tables = _scanned_items(_draw([page], rules=rules, footer=["GOODS LISTED ABOVE CHECKED UPON ARRIVAL."]))
    assert len(tables) == 1
    assert _flat(tables[0]["rows"]) == _flat(rows)


def test_a_scanned_delivery_note_with_empty_columns_keeps_every_item():
    rows = [[str(i), code, "\n".join(lines), str(qty), unit, ""] for i, (code, lines, qty, unit, _price) in enumerate(GOODS, 1)]
    tables = _scanned_items(_draw([["EXAMPLE WORKS", "508 316290", *rows]], columns=DELIVERY, bottom=640.0))
    assert len(tables) == 1
    assert _flat(tables[0]["rows"]) == _flat(rows)
    assert tables[0]["headers"][-1] == "REMARKS"


# ---- no lines at all, digital and scanned --------------------------------------------


def _read(document, scanned, tilt=0.0):
    """Item tables of a one-page document."""
    if scanned:
        return _scanned_items(document, tilt)
    return [table for _page, table in _tables(_inspect(document), "line_items")]


both = pytest.mark.parametrize("scanned", [False, True], ids=["digital", "scan"])
NOTES = ["\"ALL MATERIALS SUPPLIED TO THE SITE CAN BE RETURNED WITHIN SEVEN WORK DAYS.\"", "GOODS LISTED ABOVE CHECKED UPON ARRIVAL."]


def _text_first_rows(goods=GOODS):
    return [["\n".join(lines), str(qty), unit, _money(price), _money(qty * price)] for _code, lines, qty, unit, price in goods]


@both
@pytest.mark.parametrize("name", ["text first", "supplier"])
def test_a_note_under_the_table_is_not_part_of_the_last_item(scanned, name):
    columns, rows = (TEXT_FIRST, _text_first_rows()) if name == "text first" else (SUPPLIER, _supplier_rows())
    table, = _read(_draw([rows], columns=columns, rules="header line", bottom=None, footer=NOTES), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_headings_between_items_without_any_lines(scanned):
    rows = _supplier_rows()
    page = [("gap", 5.0), ("bold", "DECK STORES"), ("gap", 2.0), *rows[:4], ("gap", 9.0), ("bold", "ENGINE STORES"), ("gap", 2.0), *rows[4:]]
    table, = _read(_draw([page], rules="header line"), scanned)
    assert _flat(table["rows"]) == _flat(rows)
    headings = [" ".join(item["text"].split()) for item in table["context_rows"] if item["type"] == "section_context"]
    assert sorted(headings) == ["DECK STORES", "ENGINE STORES"]


@both
def test_a_label_at_the_end_of_every_item_is_not_a_heading(scanned):
    # Three items on the page, each closed by the supplier's own "OFFER: ...".
    goods = [("735218", ["POLISH YELLOW 1250ML", "COLOR: AMBER BR"], 8, "BTL", 4.35), GOODS[3], GOODS[5]]
    rows = _supplier_rows(goods)
    page = [entry for row in rows for entry in (row, ("gap", 5.0))]
    table, = _read(_draw([page], rules="header line"), scanned)
    assert _flat(table["rows"]) == _flat(rows)
    assert not any("OFFER" in item["text"] for item in table.get("context_rows") or [])


@both
@pytest.mark.parametrize("count", [1, 2])
def test_one_or_two_items_on_a_page_without_lines(scanned, count):
    rows = _supplier_rows([GOODS[7], GOODS[1]][:count], first=25)
    table, = _read(_draw([rows], rules="header line", bottom=None, footer=NOTES), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_two_items_with_a_line_under_each(scanned):
    rows = _supplier_rows([GOODS[3], GOODS[7]])
    rows[0][2] = "\n".join(f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 15))
    table, = _read(_draw([rows], rules="row lines", bottom=None, footer=NOTES), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_a_unit_in_a_column_label_does_not_make_a_second_column(scanned):
    # "N.W. KG" stands close to "QTY"; the quantities end between the two.
    rows = [[str(i), f"{318 + i * 7}-{4021 + i * 13}-B", "\n".join(lines), str(qty), f"{price:.2f}", f"{price * 1.1:.2f}", "JAPAN"]
            for i, (_code, lines, qty, _unit, price) in enumerate(GOODS, 1)]
    table, = _read(_draw([rows], columns=PACKING, rules="header line"), scanned)
    assert [" ".join(str(header).split()) for header in table["headers"]] == [label for label, _w, _a in PACKING]
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_text_below_the_totals_is_not_item_text(scanned):
    rows = _supplier_rows()
    total = _money(sum(float(row[6].replace(",", "")) for row in rows))
    page = [*rows, ("gap", 8.0), ("value", "TOTAL", total), ("gap", 4.0), "GOODS RECEIVED IN ORDER", "SIGNED FOR THE VESSEL"]
    table, = _read(_draw([page], rules="header line"), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_the_last_word_of_a_wide_description_stays_with_it(scanned):
    # The text ends right before the quantities, past the middle between the
    # two column labels.
    rows = _supplier_rows()
    rows[2][2] = "PACKING STRAP MARINE FLANGE KNOB 45MM\nCOLOR: ORANGE"
    rows[5][2] = "DOOR HINGE COUPLING ADAPTER VALVE 14KG\n(12 PCS)"
    table, = _read(_draw([rows], rules="header line"), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@pytest.mark.parametrize("tilt", [-0.5, 0.4])
@pytest.mark.parametrize("rules", ["columns", "header line"])
def test_a_scan_that_still_leans_a_little_reads_the_same(rules, tilt):
    rows = _supplier_rows([*GOODS, *GOODS, *GOODS])
    rows[13][2] = "\n".join(f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 12))
    table, = _scanned_items(_draw([rows], rules=rules, bottom=None, footer=NOTES), tilt)
    assert _flat(table["rows"]) == _flat(rows)


# ---- what stands above, between and below the items ----------------------------------


@both
@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
def test_a_heading_in_a_list_of_one_line_items(scanned, rules):
    # Nothing wraps here, so only the blank space shows that the line belongs
    # to the items below it. On scans it used to be glued to the next item.
    rows = _supplier_rows([(code, lines[:1], *rest) for code, lines, *rest in GOODS])
    page = [("bold", "DECK STORES"), *rows[:4], ("gap", 6.0), ("bold", "ENGINE STORES"), *rows[4:]]
    table, = _read(_draw([page], rules=rules, bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)
    assert [item["text"] for item in table["context_rows"]] == ["DECK STORES", "ENGINE STORES"]


@both
@pytest.mark.parametrize("rules", ["header line", "none"])
def test_label_lines_stay_in_their_items_on_a_page_that_starts_with_one(scanned, rules):
    # The page begins with the last line of item 10. Spaced evenly, "OFFER:"
    # between the items looked like the name of the items below it.
    rows = _supplier_rows([GOODS[0], GOODS[2], GOODS[1], GOODS[7]], first=11)
    rows[0][2] += "\nOFFER: LAMP WASHER"
    table, = _read(_draw([["OFFER: SOCKET NYLON", *rows]], rules=rules, bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_the_list_goes_on_after_a_long_item_and_a_heading(scanned):
    rows = _supplier_rows()
    rows[3][2] = "\n".join(f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 13))
    page = [*rows[:4], ("gap", 16.0), ("bold", "ENGINE STORES"), ("gap", 3.0), *rows[4:]]
    table, = _read(_draw([page], rules="none", bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_a_department_line_above_an_unruled_header_is_not_a_label(scanned):
    rows = _supplier_rows()
    table, = _read(_draw([rows], rules="header line", above="DEPARTMENT : (24) OFFICE MATERIALS", bottom=None), scanned)
    assert [" ".join(str(header).split()) for header in table["headers"]] == [label for label, _w, _a in SUPPLIER]
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_short_leftover_lines_are_not_a_second_line_of_the_header(scanned):
    # "NYLON" ends left of the centred word DESCRIPTION, right below it.
    rows = _supplier_rows()
    table, = _read(_draw([["NYLON", "RED", *rows]], rules="none", bottom=None), scanned)
    assert table["headers"][2] == "DESCRIPTION"
    assert _flat(table["rows"]) == _flat(rows)


@both
@pytest.mark.parametrize("rules", ["header line", "none"])
def test_a_page_that_starts_with_a_long_leftover_keeps_all_its_items(scanned, rules):
    # The first item then stands far below the header. A second, smaller
    # reading of the last two items used to take the place of the whole table.
    rows = _supplier_rows(GOODS[:6], first=25)
    page = [f"SPECIFICATION LINE {number} OF THE KIT" for number in range(1, 16)]
    page += [("gap", 5.0), *(entry for row in rows for entry in (row, ("gap", 5.0)))]
    table, = _read(_draw([page], rules=rules, bottom=None, footer=NOTES), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_the_only_item_below_leftover_text_and_a_line(scanned):
    rows = _supplier_rows([GOODS[3]], first=9)
    document = _draw([["EXAMPLE WORKS", "508 316290", "COLOR: 40PCS/CASE", *rows]], rules="row lines", bottom=None)
    between = 100.0 + 13.0 + 2.0 + 3 * 10.2 + 1.5  # header, its gap, three lines of text
    document[0].draw_line((40.0, between), (558.0, between), width=0.5)
    table, = _read(document, scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_remarks_printed_close_to_the_amounts(scanned):
    columns = [("NO", 28, "c"), ("DESCRIPTION", 190, "l"), ("QTY", 44, "r"), ("UOM", 44, "c"), ("PRICE", 62, "r"),
               ("AMOUNT", 70, "r"), ("REMARKS", 80, "l")]
    remarks = ["", "FOR ME NO.1", "READY STOCK"]
    rows = [[str(i), "\n".join(lines), str(qty), unit, _money(price), _money(qty * price), remark]
            for i, ((_code, lines, qty, unit, price), remark) in enumerate(zip(GOODS, remarks), 1)]
    table, = _read(_draw([rows], columns=columns, rules="header line", bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_a_note_right_below_the_last_item_does_not_become_its_text(scanned):
    rows = _supplier_rows()
    page = [*rows, ("across", "GOODS ONCE DELIVERED CANNOT BE RETURNED WITHOUT NOTICE TO THE SELLER")]
    table, = _read(_draw([page], rules="header line", bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
def test_words_that_run_over_a_column_line_stay_whole(scanned):
    rows = _supplier_rows()
    rows[1][2] = "PAPER TOWEL WIDTH 240MM RECYCLED MATE\nSECOND LINE"
    rows[4][2] = "PAPER ROLL WHITE EMBOSSED SHEET NO.4\n(40PCS/CASE)"
    table, = _read(_draw([rows]), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
@pytest.mark.parametrize("header_gap", [-1.5, 0.0])
def test_a_header_rule_that_touches_the_first_item(scanned, header_gap):
    rows = _supplier_rows()
    table, = _read(_draw([rows], rules="header line", header_gap=header_gap, bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@both
@pytest.mark.parametrize("count", [1, 2])
def test_long_part_numbers_close_to_their_text_on_a_page_with_few_items(scanned, count):
    rows = [[str(i), f"{318 + i * 7}-{4021 + i * 13}-BX77", "\n".join(lines), str(qty), f"{price:.2f}", f"{price * 1.1:.2f}", "JAPAN"]
            for i, (_code, lines, qty, _unit, price) in enumerate(GOODS[1:1 + count], 1)]
    table, = _read(_draw([rows], columns=PACKING, rules="none", bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)


# ---- totals and leftover text on a page without items ---------------------------------


@both
def test_one_item_followed_by_its_total(scanned):
    rows = _supplier_rows([GOODS[3]])
    page = [*rows, ("gap", 10.0), ("value", "TOTAL", rows[0][6])]
    table, = _read(_draw([page], rules="none", bottom=None, footer=NOTES), scanned)
    assert _flat(table["rows"]) == _flat(rows)


@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
def test_a_last_sheet_with_totals_only_is_a_summary(rules):
    totals = [("gap", 8.0), ("value", "TOTAL", "1,045.60"), ("value", "NET TOTAL", "1,045.60")]
    result = _inspect(_draw([_supplier_rows(), totals], rules=rules, bottom=700.0 if rules == "columns" else None, footer=NOTES))
    last = [table for number, table in _tables(result) if number == 2]
    assert [(table["table_role"], _flat(table["rows"])) for table in last] == [
        ("summary", [["TOTAL", "1,045.60"], ["NET TOTAL", "1,045.60"]]),
    ]


@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
@pytest.mark.parametrize("ending", ["note", "total"])
def test_leftover_text_alone_on_the_last_sheet_goes_to_the_last_item(rules, ending):
    # "508 316290" has no letters and "OFFER: ..." looks like a label; both
    # are lines of the description that began on the page before.
    leftover, footer = ["EXAMPLE WORKS", "508 316290", "COLOR: 40PCS/CASE"], NOTES
    if ending == "total":
        leftover, footer = [*leftover, ("gap", 8.0), ("value", "TOTAL", "1,045.60")], ()
    rows = _supplier_rows()
    result = _inspect(_draw([rows, leftover], rules=rules, bottom=None, footer=footer))
    first, last = (table for _number, table in _tables(result, "line_items"))
    assert [" ".join(str(header).split()) for header in last["headers"]] == [label for label, _w, _a in SUPPLIER]
    assert _flat(last["rows"]) == [["", "", "EXAMPLE WORKS 508 316290 COLOR: 40PCS/CASE", "", "", "", ""]]
    assert last["continues_previous_row"] and _flat(first["rows"]) == _flat(rows)
    if ending == "total":
        assert [(item["label"], item["value"]) for item in last["financial_summary_items"]] == [("TOTAL", "1,045.60")]


def test_a_sheet_with_leftover_text_only_keeps_labels_that_stand_close_together():
    # Nothing on that sheet shows where "N.W. KG" ends and "G.W. KG" begins.
    rows = [[str(i), f"{318 + i * 7}-{4021 + i * 13}-B", "\n".join(lines), str(qty), f"{price:.2f}", f"{price * 1.1:.2f}", "JAPAN"]
            for i, (_code, lines, qty, _unit, price) in enumerate(GOODS, 1)]
    narrow = [(label, 40 if "KG" in label else width, align) for label, width, align in PACKING]
    result = _inspect(_draw([rows, ["EXAMPLE WORKS", "COLOR: 40PCS/CASE"]], columns=narrow, rules="none", bottom=None))
    headers = [[" ".join(str(header).split()) for header in table["headers"]] for _number, table in _tables(result, "line_items")]
    assert headers == [[label for label, _w, _a in PACKING]] * 2


# ---- what OCR misses or joins ---------------------------------------------------------


@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
@pytest.mark.parametrize("unread", [("1",), ("4",), ("8",), ("3", "5")], ids=["first", "middle", "last", "two"])
def test_an_item_whose_number_was_not_read_is_still_an_item(rules, unread):
    rows = _supplier_rows()
    table, = _scanned_items(_draw([rows], rules=rules, bottom=None, footer=NOTES), unread=unread)
    assert [row[1:] for row in _flat(table["rows"])] == [row[1:] for row in _flat(rows)]
    # The number itself may be read again from the picture, or stay empty.
    assert all(got[0] in {"", want[0]} for got, want in zip(table["rows"], rows))


@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
@pytest.mark.parametrize("columns", ["supplier", "text left of its label"])
def test_the_only_item_of_an_invoice_without_its_number(rules, columns):
    # A lone "1" is what OCR misses most. It used to cost the whole table.
    rows, table = _supplier_rows([GOODS[3]]), SUPPLIER
    if columns != "supplier":
        rows, table = [[row[0], *row[2:]] for row in rows], [column for column in SUPPLIER if column[0] != "CODE"]
    page = [*rows, ("gap", 10.0), ("value", "TOTAL", rows[0][-1])]
    found, = _scanned_items(_draw([page], columns=table, rules=rules, bottom=None), unread={"1"})
    assert [row[1:] for row in _flat(found["rows"])] == [row[1:] for row in _flat(rows)]


@both
@pytest.mark.parametrize("rules", ["columns", "header line", "none"])
@pytest.mark.parametrize("index", [0, 3])
def test_a_heading_above_the_only_item(scanned, rules, index):
    rows = _supplier_rows([GOODS[index]])
    page = [("gap", 4.0), ("bold", "DECK STORES"), ("gap", 2.0), *rows, ("gap", 10.0), ("value", "TOTAL", rows[0][6])]
    table, = _read(_draw([page], rules=rules, bottom=None), scanned)
    assert _flat(table["rows"]) == _flat(rows)
    assert "DECK STORES" in [item["text"] for item in table["context_rows"]]


@pytest.mark.parametrize("glued", ["all", "last"])
def test_row_numbers_read_together_with_their_text(glued):
    columns = [("NO", 20, "c"), ("DESCRIPTION", 230, "l"), ("QTY", 44, "r"), ("UNIT", 44, "c"), ("PRICE", 62, "r"), ("AMOUNT", 80, "r")]
    rows = [[str(i), "\n".join(lines), str(qty), unit, _money(price), _money(qty * price)]
            for i, (_code, lines, qty, unit, price) in enumerate([*GOODS, *GOODS[:4]], 1)]
    joined = {(row[0], row[1].split()[0]) for row in rows if glued == "all" or int(row[0]) >= 10}
    table, = _scanned_items(_draw([rows], columns=columns, rules="none", bottom=None), joined=joined)
    assert _flat(table["rows"]) == _flat(rows)


@pytest.mark.parametrize("joined", [
    {("No.", "Nama"), ("No. Nama", "Barang")}, {("Satuan", "Harga"), ("Satuan Harga", "Satuan")},
], ids=["No. + Nama Barang", "Satuan + Harga Satuan"])
@pytest.mark.parametrize("rules", ["header line", "none"])
def test_two_column_labels_read_as_one(rules, joined):
    columns = [("No.", 26, "c"), ("Nama Barang", 190, "l"), ("Jumlah", 50, "r"), ("Satuan", 48, "c"), ("Harga Satuan", 74, "r"), ("Total", 88, "r")]
    rows = [[str(i), "\n".join(lines), str(qty), unit, _money(price), _money(qty * price)]
            for i, (_code, lines, qty, unit, price) in enumerate(GOODS, 1)]
    table, = _scanned_items(_draw([rows], columns=columns, rules=rules, bottom=None), joined=joined)
    assert table["headers"] == [label for label, _w, _a in columns]
    assert _flat(table["rows"]) == _flat(rows)


def test_a_wrapped_line_that_looks_like_a_code_stays_under_its_text():
    # "240MM" starts at the left of the page and OCR boxes put it a little
    # closer than ten points to the line above: it was taken for the number of
    # that row and landed in front of its text.
    columns = [("NO", 20, "c"), ("DESCRIPTION", 230, "l"), ("QTY", 44, "r"), ("UNIT", 44, "c"), ("PRICE", 62, "r"), ("AMOUNT", 80, "r")]
    rows = [[str(i), "\n".join(lines), str(qty), unit, _money(price), _money(qty * price)]
            for i, (_code, lines, qty, unit, price) in enumerate(GOODS, 1)]
    table, = _scanned_items(_draw([rows], columns=columns, size=7.5, rules="header line", bottom=None))
    assert _flat(table["rows"]) == _flat(rows)


# ---- crooked scans --------------------------------------------------------------------


@pytest.mark.parametrize("tilt", [0.4, -0.4])
def test_a_large_letterhead_does_not_hide_a_short_list_on_a_leaning_scan(tilt):
    rows = _supplier_rows(GOODS[:3])
    document = _draw([rows], rules="none", bottom=None)
    document[0].insert_text((40.0, 84.0), "EXAMPLE SHIP STORES TRADING", fontsize=26, fontname="hebo")
    table, = _scanned_items(document, tilt)
    assert _flat(table["rows"]) == _flat(rows)


@pytest.mark.parametrize("tilt", [0.0, 0.5, -0.5])
def test_long_lines_of_small_print_do_not_tilt_the_rows(tilt):
    # Two dense lines below the table have more words than all items together.
    rows = _supplier_rows(GOODS[:4])
    document = _draw([rows], rules="none", bottom=None)
    for offset in range(3):
        note = " ".join(["GOODS ONCE DELIVERED CANNOT BE RETURNED WITHOUT NOTICE"] * 2)
        document[0].insert_text((60.0, 300.0 + offset * 9.5), note, fontsize=7, fontname="helv")
    table, = _scanned_items(document, tilt)
    assert _flat(table["rows"]) == _flat(rows)
