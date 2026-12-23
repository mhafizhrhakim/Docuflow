"""Header audit layouts (v2.37): 16 fictional tables aimed at header failures.

    python tools/header_audit/make_layouts.py [OUT_DIR]     (default: tools/header_audit/out)

Writes one digital PDF per layout, five scanned versions of each (200 DPI,
100 DPI, tilted 3 degrees, heavy JPEG, faded toner) and truth.json with the
headers and rows every table should come out with. Everything is invented:
company names are CONTOH / EXAMPLE / SAMPLE, codes are made up. The output
folder is git-ignored; never commit generated PDFs.
"""
import io, json, random, sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

OUT = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parent / "out")
Path(OUT).mkdir(parents=True, exist_ok=True)
R = random.Random(2026)
ITEMS = ["Rope polypropylene 16 mm x 220 m", "Shackle galvanised 3/4 inch", "Wire brush steel 4 row", "Paint roller 9 inch complete",
         "Gloves cotton knitted", "Safety goggles clear lens", "Hose clamp stainless 32-50 mm", "Fuel filter element spin-on",
         "Bearing ball 6305 2RS", "V-belt section B 52", "Grease lithium EP2 400 g", "Sealant silicone clear 300 ml",
         "Tape PTFE 12 mm", "Cable tie black 300 mm", "Light bulb LED 15 W E27", "Fuse glass 5 A", "Battery alkaline AA",
         "Padlock brass 40 mm", "Scraper hand 2 inch", "Rag cotton white", "Thinner synthetic 5 L", "Primer zinc rich 4 L",
         "Spanner set 8-32 mm", "Hammer ball pein 1 kg", "Drill bit HSS 10 mm", "Sandpaper grit 120", "Masking tape 48 mm",
         "Detergent liquid 20 L", "Hand soap 500 ml", "Mop head cotton", "Bucket plastic 12 L", "Broom soft nylon",
         "Gasket sheet non-asbestos", "O-ring kit metric", "Valve gate bronze 1 inch", "Pipe elbow 90 deg 2 inch",
         "Thermometer bimetal 0-120 C", "Pressure gauge 0-16 bar", "Flashlight explosion proof", "Life jacket adult SOLAS"]
UNITS = ["PCS", "SET", "ROL", "KG", "LTR", "BOX", "PR", "MTR", "TIN", "EA"]

def money(v, sep="en"):
    s = f"{v:,.2f}"
    return s.replace(",", "#").replace(".", ",").replace("#", ".") if sep == "id" else s

def wrap(text, width, size, font="helv"):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if pymupdf.get_text_length(t, fontname=font, fontsize=size) <= width or not cur: cur = t
        else: lines.append(cur); cur = w
    if cur: lines.append(cur)
    return lines

def put(page, x0, x1, y, text, size, align="l", font="helv", color=(0, 0, 0)):
    w = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    x = x0 + 3 if align == "l" else (x1 - 3 - w if align == "r" else (x0 + x1 - w) / 2)
    page.insert_text((x, y), text, fontsize=size, fontname=font, color=color)

def table(doc, page, x0, y, cols, rows, *, size=8.5, hsize=8.5, style="grid", header_fill=None, header_text=(0, 0, 0),
          zebra=None, group=None, hfont="hebo", font="helv", bottom=800, repeat_header=True, row_pad=4, top_margin=60,
          shade_rows=()):
    """cols: [(header_lines, width, align)], rows: list of cell lists (strings). Returns (page, y)."""
    xs = [x0]
    for _, w, _ in cols: xs.append(xs[-1] + w)
    line_h = size + 2
    def draw_header(page, y):
        top = y
        if group:
            gh = hsize + 6
            for label, a, b in group:
                if header_fill: page.draw_rect(pymupdf.Rect(xs[a], y, xs[b + 1], y + gh), color=None, fill=header_fill)
                put(page, xs[a], xs[b + 1], y + gh - 4, label, hsize, "c", hfont, header_text)
                if style == "grid": page.draw_line((xs[a], y + gh), (xs[b + 1], y + gh), width=0.5)
            y += gh
        nlines = max(len(h) for h, _, _ in cols)
        hh = nlines * (hsize + 2) + 6
        if header_fill: page.draw_rect(pymupdf.Rect(xs[0], top, xs[-1], y + hh), color=None, fill=header_fill)
        grouped = {c for _, a, b in (group or []) for c in range(a, b + 1)}
        for i, (lines, w, align) in enumerate(cols):
            yy = (top if (group and i not in grouped) else y)
            span = (y + hh - yy)
            used = len(lines) * (hsize + 2)
            start = yy + (span - used) / 2 + hsize
            for k, ln in enumerate(lines):
                put(page, xs[i], xs[i + 1], start + k * (hsize + 2), ln, hsize, "c" if align != "l" else "l", hfont, header_text)
        if style in ("grid", "hlines", "underline"):
            page.draw_line((xs[0], y + hh), (xs[-1], y + hh), width=0.9)
        if style == "grid":
            page.draw_rect(pymupdf.Rect(xs[0], top, xs[-1], y + hh), width=0.6)
            for i in range(1, len(xs) - 1):
                gtop = top if not group or i not in {a for _, a, _ in group} and i - 1 not in grouped or i in {a for _, a, _ in group} else y
                page.draw_line((xs[i], gtop if (not group or not (i in grouped and i - 1 in grouped)) else y), (xs[i], y + hh), width=0.6)
        return y + hh, top
    y, table_top = draw_header(page, y)
    seg_top = table_top
    for r, row in enumerate(rows):
        wrapped = [wrap(v, w - 6, size, font) if v else [""] for v, (_, w, _) in zip(row, cols)]
        h = max(len(x) for x in wrapped) * line_h + row_pad
        if y + h > bottom:
            if style == "grid":
                for x in xs: page.draw_line((x, seg_top), (x, y), width=0.6)
            page = doc.new_page(width=595, height=842); y = top_margin; seg_top = y
            if repeat_header: y, seg_top = draw_header(page, y)
        if zebra and r % 2 == 1: page.draw_rect(pymupdf.Rect(xs[0], y, xs[-1], y + h), color=None, fill=zebra)
        if r in shade_rows: page.draw_rect(pymupdf.Rect(xs[0], y, xs[-1], y + h), color=None, fill=(0.82, 0.82, 0.82))
        for i, lines in enumerate(wrapped):
            for k, ln in enumerate(lines):
                put(page, xs[i], xs[i + 1], y + size + 1 + k * line_h, ln, size, cols[i][2], font)
        y += h
        if style in ("grid", "hlines"): page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
    if style == "grid":
        # Lines between columns of one group start under the group label.
        inner = {i for _, a, b in (group or []) for i in range(a + 1, b + 1)}
        for i, x in enumerate(xs):
            start = seg_top + (hsize + 6 if i in inner and seg_top == table_top else 0)
            page.draw_line((x, start), (x, y), width=0.6)
    return page, y

def head(page, company, title, number, lang="en"):
    page.insert_text((40, 50), company, fontsize=13, fontname="hebo")
    page.insert_text((40, 63), "Example Street 12, Sample Port Area" if lang == "en" else "Jl. Contoh Dermaga No. 7, Kota Contoh", fontsize=8)
    page.insert_text((380, 50), title, fontsize=13, fontname="hebo")
    page.insert_text((380, 64), number, fontsize=8)

def items(n, seed):
    r = random.Random(seed); pool = ITEMS[:]; r.shuffle(pool)
    return [(pool[i % len(pool)], r.choice([1, 2, 3, 4, 5, 6, 8, 10, 12, 20, 24, 50]), r.choice(UNITS),
             r.choice([2.5, 4.75, 7.9, 12.0, 18.5, 26.4, 33.0, 48.25, 95.0, 132.4, 410.0])) for i in range(n)]

TRUTH = {}
def save(name, doc, tables):
    doc.save(f"{OUT}/{name}.pdf"); TRUTH[name] = tables

# P01 two-line headers, full grid
def p01():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "EXAMPLE SHIP STORES", "INVOICE", "INV-EX-26-0101")
    cols = [(["No"], 24, "c"), (["Item", "Code"], 52, "l"), (["Description"], 170, "l"), (["Qty", "Ordered"], 46, "r"),
            (["Qty", "Supplied"], 46, "r"), (["Unit"], 34, "c"), (["Unit Price", "(USD)"], 70, "r"), (["Amount", "(USD)"], 73, "r")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(14, 1), 1):
        s = q if i % 5 else q - 1
        rows.append([str(i), f"99{1000 + i * 37}", d, str(q), str(s), u, money(p), money(s * p)])
    table(doc, page, 40, 100, cols, rows)
    save("P01_twoline_grid", doc, [{"headers": [["No"], ["Item Code"], ["Description"], ["Qty Ordered"], ["Qty Supplied"], ["Unit"], ["Unit Price (USD)"], ["Amount (USD)"]], "rows": rows}])

# P02 grouped header (Quantity over Order / Deliv.)
def p02():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "SAMPLE MARINE SUPPLY", "DELIVERY NOTE", "DN-SM-26-0202")
    cols = [(["No"], 26, "c"), (["Description"], 210, "l"), (["Order"], 48, "r"), (["Deliv."], 48, "r"), (["Unit"], 40, "c"), (["Remarks"], 143, "l")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(12, 2), 1):
        dv = q if i % 4 else q - 2
        rows.append([str(i), d, str(q), str(dv), u, "" if dv == q else "Short delivery, balance to follow"])
    table(doc, page, 40, 100, cols, rows, group=[("Quantity", 2, 3)])
    save("P02_grouped_header", doc, [{"headers": [["No"], ["Description"], ["Quantity Order", "Quantity / Order", "Order"], ["Quantity Deliv.", "Quantity / Deliv.", "Deliv."], ["Unit"], ["Remarks"]], "rows": rows}])

# P03 inverse (dark) header, zebra rows, no vertical lines
def p03():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "CONTOH TECHNICAL SUPPLY", "QUOTATION", "QT-CT-26-0303")
    cols = [(["#"], 22, "c"), (["Part No."], 64, "l"), (["Description"], 196, "l"), (["Qty"], 36, "r"), (["UOM"], 36, "c"), (["Price"], 62, "r"), (["Total"], 79, "r")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(16, 3), 1):
        rows.append([str(i), f"PN-{R.randint(1000, 9999)}", d, str(q), u, money(p), money(q * p)])
    table(doc, page, 40, 100, cols, rows, style="none", header_fill=(0.12, 0.2, 0.36), header_text=(1, 1, 1), zebra=(0.92, 0.94, 0.97))
    save("P03_inverse_zebra", doc, [{"headers": [["#"], ["Part No."], ["Description"], ["Qty"], ["UOM"], ["Price"], ["Total"]], "rows": rows}])

# P04 Indonesian DO, borderless, line under header only
def p04():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "PT CONTOH LOGISTIK", "SURAT JALAN", "SJ/CL/2026/0404", "id")
    cols = [(["No."], 26, "l"), (["Nama Barang"], 220, "l"), (["Banyaknya"], 56, "r"), (["Satuan"], 46, "l"), (["Keterangan"], 167, "l")]
    names = ["Tali tambang nylon 12 mm", "Kawat las 2,6 mm", "Sarung tangan kulit", "Cat dasar epoxy 4 liter", "Mur baut M16 x 60",
             "Selang air 3/4 inch", "Majun putih", "Lampu sorot LED 50 watt", "Kunci pas set", "Gemuk serbaguna", "Terpal 4 x 6 meter"]
    rows = [[f"{i}.", n, str(R.choice([2, 4, 5, 10, 12, 25])), R.choice(["Rol", "Kg", "Psg", "Klg", "Set", "Pcs"]), R.choice(["", "", "Barang baru", "Titipan gudang"])] for i, n in enumerate(names, 1)]
    table(doc, page, 40, 100, cols, rows, style="underline", size=9, hsize=9)
    save("P04_id_borderless", doc, [{"headers": [["No."], ["Nama Barang"], ["Banyaknya"], ["Satuan"], ["Keterangan"]], "rows": rows}])

# P05 tight numeric columns
def p05():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "EXAMPLE PROVISIONS", "INVOICE", "INV-EP-26-0505")
    cols = [(["No"], 20, "c"), (["Description"], 190, "l"), (["Qty"], 30, "r"), (["UoM"], 30, "l"), (["Rate"], 48, "r"), (["Disc %"], 36, "r"), (["Tax %"], 34, "r"), (["Net"], 54, "r"), (["Amount"], 73, "r")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(15, 5), 1):
        disc = R.choice([0, 0, 5, 10]); tax = R.choice([0, 11]); net = p * (1 - disc / 100)
        rows.append([str(i), d, str(q), u, money(p), str(disc), str(tax), money(net), money(q * net * (1 + tax / 100))])
    table(doc, page, 40, 100, cols, rows, style="hlines", size=8, hsize=8)
    save("P05_tight_numeric", doc, [{"headers": [["No"], ["Description"], ["Qty"], ["UoM"], ["Rate"], ["Disc %"], ["Tax %"], ["Net"], ["Amount"]], "rows": rows}])

# P06 continuation onto page 2 WITHOUT repeated header
def p06():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "SAMPLE BUNKER SERVICES", "PACKING LIST", "PL-SB-26-0606")
    cols = [(["Line"], 30, "c"), (["Description"], 230, "l"), (["Qty"], 44, "r"), (["Unit"], 40, "c"), (["Weight (kg)"], 70, "r"), (["Box No."], 101, "l")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(44, 6), 1):
        rows.append([str(i), d, str(q), u, f"{q * p / 10:.1f}", f"BX-{(i - 1) // 6 + 1:02d}"])
    table(doc, page, 40, 100, cols, rows, repeat_header=False, bottom=790)
    save("P06_continued_no_header", doc, [{"headers": [["Line"], ["Description"], ["Qty"], ["Unit"], ["Weight (kg)"], ["Box No."]], "rows": rows}])

# P07 two tables on one page (items + tax summary)
def p07():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "PT CONTOH NIAGA", "FAKTUR", "FK/CN/26/0707", "id")
    cols = [(["No"], 24, "c"), (["Uraian"], 220, "l"), (["Jumlah"], 50, "r"), (["Satuan"], 46, "c"), (["Harga Satuan"], 80, "r"), (["Total"], 95, "r")]
    rows = []
    tot = 0
    for i, (d, q, u, p) in enumerate(items(9, 7), 1):
        p = round(p * 1000); tot += q * p
        rows.append([str(i), d, str(q), u, money(p, "id"), money(q * p, "id")])
    page, y = table(doc, page, 40, 100, cols, rows)
    page.insert_text((40, y + 40), "Rincian Pajak", fontsize=10, fontname="hebo")
    cols2 = [(["Jenis Pajak"], 140, "l"), (["DPP"], 110, "r"), (["Tarif"], 50, "r"), (["Nilai Pajak"], 110, "r")]
    rows2 = [["PPN", money(tot, "id"), "11%", money(round(tot * 0.11), "id")], ["PPh 23", money(tot, "id"), "2%", money(round(tot * 0.02), "id")]]
    table(doc, page, 40, y + 50, cols2, rows2)
    save("P07_two_tables", doc, [{"headers": [["No"], ["Uraian"], ["Jumlah"], ["Satuan"], ["Harga Satuan"], ["Total"]], "rows": rows},
                                 {"headers": [["Jenis Pajak"], ["DPP"], ["Tarif"], ["Nilai Pajak"]], "rows": rows2}])

# P08 header labels that look like data (#, months)
def p08():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "EXAMPLE FLEET STORES", "CONSUMPTION REPORT", "CR-EF-26-0808")
    cols = [(["#"], 22, "c"), (["Item"], 200, "l"), (["Jan"], 50, "r"), (["Feb"], 50, "r"), (["Mar"], 50, "r"), (["Q1 Total"], 60, "r"), (["Unit"], 83, "c")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(12, 8), 1):
        m = [R.randint(0, 40) for _ in range(3)]
        rows.append([str(i), d, *map(str, m), str(sum(m)), u])
    table(doc, page, 40, 100, cols, rows, style="hlines", header_fill=(0.88, 0.88, 0.88))
    save("P08_datalike_headers", doc, [{"headers": [["#"], ["Item"], ["Jan"], ["Feb"], ["Mar"], ["Q1 Total"], ["Unit"]], "rows": rows}])

# P09 long header labels wrapping to 3 lines in narrow columns
def p09():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "SAMPLE SHIPYARD", "RECEIVING REPORT", "RR-SS-26-0909")
    cols = [(["No"], 24, "c"), (["Description of", "Goods"], 190, "l"), (["Quantity", "per Delivery", "Order"], 62, "r"),
            (["Quantity", "Received in", "Good Order"], 62, "r"), (["Quantity", "Rejected /", "Damaged"], 62, "r"), (["Inspector", "Remarks"], 115, "l")]
    rows = []
    for i, (d, q, u, p) in enumerate(items(11, 9), 1):
        rej = 0 if i % 3 else 1
        rows.append([str(i), d, str(q), str(q - rej), str(rej), "" if not rej else "Packaging torn"])
    table(doc, page, 40, 100, cols, rows, hsize=7.5)
    save("P09_long_wrapped_headers", doc, [{"headers": [["No"], ["Description of Goods"], ["Quantity per Delivery Order"], ["Quantity Received in Good Order"], ["Quantity Rejected / Damaged"], ["Inspector Remarks"]], "rows": rows}])

# P10 centered headers over right-aligned numbers, grey header, horizontal lines only, serif font
def p10():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "CONTOH ENGINEERING", "STATEMENT", "ST-CE-26-1010")
    cols = [(["Date"], 60, "l"), (["Reference"], 90, "l"), (["Particulars"], 180, "l"), (["Debit"], 60, "r"), (["Credit"], 60, "r"), (["Balance"], 65, "r")]
    rows = []; bal = 5000.0
    for i in range(14):
        debit = R.choice([0, 0, 120.5, 480.0, 75.25]); credit = 0 if debit else R.choice([250.0, 1000.0, 60.0])
        bal += debit - credit
        rows.append([f"{1 + i * 2:02d}/11/2026", f"DOC-{2600 + i * 3}", R.choice(["Spare parts", "Service charge", "Payment received", "Freight"]),
                     money(debit) if debit else "", money(credit) if credit else "", money(bal)])
    table(doc, page, 40, 100, cols, rows, style="hlines", header_fill=(0.9, 0.9, 0.9), font="tiro", hfont="tibo")
    save("P10_serif_statement", doc, [{"headers": [["Date"], ["Reference"], ["Particulars"], ["Debit"], ["Credit"], ["Balance"]], "rows": rows}])

# P11 timesheet with shaded weekend rows and times
def p11():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "PT CONTOH DERMAGA", "DAFTAR HADIR", "Periode 11/2026", "id")
    cols = [(["Tgl"], 28, "c"), (["Hari"], 52, "l"), (["Masuk"], 50, "c"), (["Pulang"], 50, "c"), (["Lembur", "(jam)"], 50, "c"), (["Keterangan"], 140, "l"), (["Paraf"], 60, "c")]
    days = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
    rows = []; shade = []
    for d in range(1, 22):
        day = days[(d - 1) % 7]
        if day in ("Sabtu", "Minggu"):
            rows.append([str(d), day, "", "", "", "", ""]); shade.append(d - 1)
        else:
            out = f"{R.choice([17, 18, 19])}{R.choice([':', '.'])}{R.randint(0, 59):02d}"
            rows.append([str(d), day, f"07{R.choice([':', '.'])}{R.randint(40, 59):02d}", out, str(max(0, int(out[:2]) - 17)), R.choice(["", "", "Dinas luar"]), ""])
    table(doc, page, 40, 100, cols, rows, shade_rows=shade, size=8.5)
    save("P11_timesheet_shaded", doc, [{"headers": [["Tgl"], ["Hari"], ["Masuk"], ["Pulang"], ["Lembur (jam)"], ["Keterangan"], ["Paraf"]], "rows": rows}])

# P12 a column that is empty in every row (must stay a column)
def p12():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "EXAMPLE CHANDLERY", "PURCHASE ORDER", "PO-EC-26-1212")
    cols = [(["No"], 24, "c"), (["Code"], 56, "l"), (["Description"], 190, "l"), (["Qty"], 40, "r"), (["Unit"], 38, "c"), (["Vendor Ref"], 70, "l"), (["Price"], 97, "r")]
    rows = [[str(i), f"99{2000 + i * 41}", d, str(q), u, "", money(p)] for i, (d, q, u, p) in enumerate(items(10, 12), 1)]
    table(doc, page, 40, 100, cols, rows)
    save("P12_empty_column", doc, [{"headers": [["No"], ["Code"], ["Description"], ["Qty"], ["Unit"], ["Vendor Ref"], ["Price"]], "rows": rows}])

# P13 small font, dense 34 rows
def p13():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "SAMPLE PROVISION CO", "INVOICE", "INV-SP-26-1313")
    cols = [(["No"], 22, "c"), (["Item"], 210, "l"), (["Qty"], 40, "r"), (["Unit"], 36, "c"), (["Price"], 80, "r"), (["Amount"], 127, "r")]
    rows = [[str(i), d, str(q), u, money(p), money(q * p)] for i, (d, q, u, p) in enumerate(items(34, 13), 1)]
    table(doc, page, 40, 96, cols, rows, size=6.5, hsize=7, row_pad=3)
    save("P13_small_dense", doc, [{"headers": [["No"], ["Item"], ["Qty"], ["Unit"], ["Price"], ["Amount"]], "rows": rows}])

# P14 bold first data row right under a header without bottom rule (header confusion)
def p14():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "CONTOH SUPPLY CHAIN", "QUOTATION", "QT-CS-26-1414")
    cols = [(["S/N"], 28, "c"), (["Description"], 230, "l"), (["Qty"], 44, "r"), (["Unit"], 40, "c"), (["Unit Rate"], 70, "r"), (["Amount"], 103, "r")]
    rows = [[str(i), d, str(q), u, money(p), money(q * p)] for i, (d, q, u, p) in enumerate(items(12, 14), 1)]
    table(doc, page, 40, 100, cols, rows, style="none", zebra=(0.95, 0.95, 0.95))
    save("P14_no_rules", doc, [{"headers": [["S/N"], ["Description"], ["Qty"], ["Unit"], ["Unit Rate"], ["Amount"]], "rows": rows}])

# P15 long table over 2 pages WITH repeated header + 3rd page short
def p15():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "EXAMPLE PORT AGENCY", "DISBURSEMENT", "DA-EP-26-1515")
    cols = [(["No"], 26, "c"), (["Service"], 250, "l"), (["Qty"], 40, "r"), (["Rate"], 80, "r"), (["Amount"], 119, "r")]
    rows = [[str(i), d, str(q), money(p), money(q * p)] for i, (d, q, u, p) in enumerate(items(70, 15), 1)]
    table(doc, page, 40, 100, cols, rows, bottom=780)
    save("P15_three_pages_repeated_header", doc, [{"headers": [["No"], ["Service"], ["Qty"], ["Rate"], ["Amount"]], "rows": rows}])

# P16 header with units in brackets and a currency column
def p16():
    doc = pymupdf.open(); page = doc.new_page(width=595, height=842); head(page, "SAMPLE LUBRICANTS", "DELIVERY RECEIPT", "DR-SL-26-1616")
    cols = [(["No"], 24, "c"), (["Grade"], 120, "l"), (["Drums"], 40, "r"), (["Volume", "(L)"], 56, "r"), (["Density", "(kg/m3)"], 60, "r"), (["Cur"], 32, "c"), (["Price/L"], 60, "r"), (["Amount"], 103, "r")]
    grades = ["Cylinder oil 70 BN", "System oil 5 BN", "Trunk piston oil 30 BN", "Hydraulic oil ISO 68", "Gear oil ISO 220", "Compressor oil ISO 100", "Turbine oil ISO 46"]
    rows = []
    for i, g in enumerate(grades, 1):
        dr = R.choice([1, 2, 4, 6]); vol = dr * 208; pr = R.choice([1.85, 2.1, 2.45, 3.05])
        rows.append([str(i), g, str(dr), f"{vol:,}", R.choice(["885.4", "890.1", "872.9"]), "USD", f"{pr:.2f}", money(vol * pr)])
    table(doc, page, 40, 100, cols, rows)
    save("P16_units_in_headers", doc, [{"headers": [["No"], ["Grade"], ["Drums"], ["Volume (L)"], ["Density (kg/m3)"], ["Cur"], ["Price/L"], ["Amount"]], "rows": rows}])

# name: dpi, angle, blur, noise, jpeg quality, tone
SCANS = {
    "s200": (200, 0.0, 0.5, 8, 70, None),
    "s100_low": (100, 0.0, 0.5, 8, 70, None),
    "rot-3": (200, -3.0, 0.5, 8, 70, None),
    "jpeg30": (150, 0.8, 0.5, 8, 30, None),
    "faded": (200, -0.5, 0.6, 8, 70, "faded"),
}


def scan(src, dst, dpi, angle, blur, noise, quality, tone):
    """Render each page to a grey image, tilt, blur, add noise, save as JPEG inside a PDF."""
    doc = pymupdf.open(src); out = pymupdf.open(); rng = np.random.default_rng(7)
    for page in doc:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255, expand=False).filter(ImageFilter.GaussianBlur(blur))
        arr = np.asarray(img).astype(np.float32)
        if tone == "faded":
            arr = 255 - (255 - arr) * 0.55
        arr = arr + rng.normal(0, noise, arr.shape)
        buf = io.BytesIO(); Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(buf, format="JPEG", quality=quality)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=buf.getvalue())
    out.save(dst)


if __name__ == "__main__":
    for f in [p01, p02, p03, p04, p05, p06, p07, p08, p09, p10, p11, p12, p13, p14, p15, p16]:
        f()
    json.dump(TRUTH, open(f"{OUT}/truth.json", "w"), indent=1)
    for name in TRUTH:
        for variant, spec in SCANS.items():
            scan(f"{OUT}/{name}.pdf", f"{OUT}/{name}__{variant}.pdf", *spec)
    print(f"{len(TRUTH)} layouts, {len(TRUTH) * (1 + len(SCANS))} PDFs in {OUT}")
