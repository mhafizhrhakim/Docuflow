"""v2.37: header layouts found by the release audit. All data invented.

Each layout broke silently on a clean digital PDF before v2.37:

* a column titled only "#" lost its label, and its numbers were glued to the
  next column ("1 PN-2951"); in a zebra table with a dark header the rows
  after the tenth were lost too;
* a centred "Tax %" over right-aligned numbers was cut into "Tax" and "%",
  shifting every column to its right;
* a borderless delivery note with only a line under its header took its
  first item row as a second header line ("Nama Barang (Tali tambang ...)")
  and merged "Banyaknya" with "Satuan" ("10 Rol");
* a grouped label ("Quantity" over "Order | Deliv.") in a borderless table
  left its two sub-columns without labels.
"""
from __future__ import annotations

import pymupdf

from backend.engine import document_parser as dp


def _put(page, x0, x1, y, text, size=8.5, align="l", font="helv", color=(0, 0, 0)):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    x = x0 + 3 if align == "l" else (x1 - 3 - width if align == "r" else (x0 + x1 - width) / 2)
    page.insert_text((x, y), text, fontsize=size, fontname=font, color=color)


def _data_tables(result):
    return [
        table for page in result["pages"] for table in page.get("tables") or []
        if table.get("is_data_table") is not False and table.get("rows")
    ]


def _inspect(document):
    try:
        return dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()


ITEMS = [
    ("Safety goggles clear lens", 50, "PR", 33.0), ("Light bulb LED 15 W E27", 50, "EA", 48.25),
    ("Scraper hand 2 inch", 3, "BOX", 4.75), ("Paint roller 9 inch complete", 1, "ROL", 48.25),
    ("Masking tape 48 mm", 4, "LTR", 410.0), ("Broom soft nylon", 8, "LTR", 33.0),
    ("Detergent liquid 20 L", 12, "PR", 132.4), ("Pipe elbow 90 deg 2 inch", 6, "TIN", 132.4),
    ("Cable tie black 300 mm", 8, "EA", 12.0), ("V-belt section B 52", 6, "PCS", 18.5),
    ("Wire brush steel 4 row", 20, "ROL", 26.4), ("Shackle galvanised 3/4 inch", 12, "EA", 132.4),
    ("Grease lithium EP2 400 g", 2, "KG", 410.0), ("Gasket sheet non-asbestos", 20, "LTR", 18.5),
    ("Sealant silicone clear 300 ml", 2, "SET", 48.25), ("Hand soap 500 ml", 4, "PCS", 7.9),
]


def _zebra_quotation():
    """'#' column, dark header with white labels, shaded every other row, no rules."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [40, 62, 126, 322, 358, 394, 456, 535]
    labels = ["#", "Part No.", "Description", "Qty", "UOM", "Price", "Total"]
    align = ["c", "l", "l", "r", "c", "r", "r"]
    page.draw_rect(pymupdf.Rect(xs[0], 100, xs[-1], 116), color=None, fill=(0.12, 0.2, 0.36))
    for i, label in enumerate(labels):
        _put(page, xs[i], xs[i + 1], 111, label, align="c" if align[i] != "l" else "l", font="hebo", color=(1, 1, 1))
    rows = []
    y = 116.0
    for n, (desc, qty, unit, price) in enumerate(ITEMS, 1):
        if n % 2 == 0:
            page.draw_rect(pymupdf.Rect(xs[0], y, xs[-1], y + 14.5), color=None, fill=(0.92, 0.94, 0.97))
        values = [str(n), f"PN-{1000 + 37 * n}", desc, str(qty), unit, f"{price:,.2f}", f"{qty * price:,.2f}"]
        for i, value in enumerate(values):
            _put(page, xs[i], xs[i + 1], y + 10.5, value, align=align[i])
        rows.append(values)
        y += 14.5
    return doc, labels, rows


def test_hash_column_keeps_its_label_and_every_zebra_row_stays():
    doc, labels, rows = _zebra_quotation()
    tables = _data_tables(_inspect(doc))
    assert len(tables) == 1
    assert tables[0]["headers"] == labels
    assert tables[0]["rows"] == rows


def test_centred_percent_label_over_right_aligned_numbers_stays_whole():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [40, 60, 250, 280, 310, 358, 394, 428, 482, 555]
    labels = ["No", "Description", "Qty", "UoM", "Rate", "Disc %", "Tax %", "Net", "Amount"]
    align = ["c", "l", "r", "l", "r", "r", "r", "r", "r"]
    for i, label in enumerate(labels):
        _put(page, xs[i], xs[i + 1], 112, label, size=8, align="c" if align[i] != "l" else "l", font="hebo")
    page.draw_line((xs[0], 116), (xs[-1], 116), width=0.9)
    rows = []
    y = 116.0
    for n, (desc, qty, unit, price) in enumerate(ITEMS[:12], 1):
        disc, tax = (5 if n % 3 == 0 else 0), (11 if n % 2 else 0)
        net = price * (1 - disc / 100)
        values = [str(n), desc, str(qty), unit, f"{price:,.2f}", str(disc), str(tax), f"{net:,.2f}",
                  f"{qty * net * (1 + tax / 100):,.2f}"]
        for i, value in enumerate(values):
            _put(page, xs[i], xs[i + 1], y + 9.5, value, size=8, align=align[i])
        y += 13
        page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
        rows.append(values)
    tables = _data_tables(_inspect(doc))
    assert len(tables) == 1
    assert tables[0]["headers"] == labels
    assert tables[0]["rows"] == rows


def test_first_item_row_is_not_a_second_header_line_and_quantity_and_unit_stay_apart():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [40, 66, 286, 342, 388, 555]
    labels = ["No.", "Nama Barang", "Banyaknya", "Satuan", "Keterangan"]
    align = ["l", "l", "r", "l", "l"]
    for i, label in enumerate(labels):
        _put(page, xs[i], xs[i + 1], 112, label, size=9, align="c" if align[i] != "l" else "l", font="hebo")
    page.draw_line((xs[0], 118), (xs[-1], 118), width=0.9)
    names = ["Tali tambang nylon 12 mm", "Kawat las 2,6 mm", "Sarung tangan kulit", "Cat dasar epoxy 4 liter",
             "Mur baut M16 x 60", "Selang air 3/4 inch", "Majun putih", "Lampu sorot LED 50 watt"]
    rows = []
    y = 118.0
    for n, name in enumerate(names, 1):
        values = [f"{n}.", name, str([10, 25, 10, 5, 50, 3, 25, 4][n - 1]),
                  ["Rol", "Kg", "Psg", "Klg", "Set", "Rol", "Kg", "Pcs"][n - 1],
                  "Titipan gudang" if n in (1, 5) else ""]
        for i, value in enumerate(values):
            if value:
                _put(page, xs[i], xs[i + 1], y + 10, value, size=9, align=align[i])
        rows.append(values)
        y += 15
    tables = _data_tables(_inspect(doc))
    assert len(tables) == 1
    assert tables[0]["headers"] == labels
    assert tables[0]["rows"] == rows


def test_grouped_sub_labels_in_a_borderless_table_become_labelled_columns():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [40, 66, 276, 324, 372, 412, 555]
    for i, label in [(0, "No"), (1, "Description"), (4, "Unit"), (5, "Remarks")]:
        _put(page, xs[i], xs[i + 1], 116, label, font="hebo", align="c" if i in (0, 4) else "l")
    _put(page, xs[2], xs[4], 107, "Quantity", font="hebo", align="c")
    _put(page, xs[2], xs[3], 125, "Order", font="hebo", align="c")
    _put(page, xs[3], xs[4], 125, "Deliv.", font="hebo", align="c")
    page.draw_line((xs[0], 129), (xs[-1], 129), width=0.9)
    rows = []
    y = 129.0
    for n, (desc, qty, unit, _price) in enumerate(ITEMS[:10], 1):
        delivered = qty if n % 4 else qty - 1
        values = [str(n), desc, str(qty), str(delivered), unit, "" if delivered == qty else "Balance to follow"]
        for i, value in enumerate(values):
            if value:
                _put(page, xs[i], xs[i + 1], y + 10.5, value, align="r" if i in (2, 3) else ("c" if i in (0, 4) else "l"))
        rows.append(values)
        y += 14.5
    tables = _data_tables(_inspect(doc))
    assert len(tables) == 1
    assert tables[0]["headers"] == ["No", "Description", "Quantity Order", "Quantity Deliv.", "Unit", "Remarks"]
    assert tables[0]["rows"] == rows
