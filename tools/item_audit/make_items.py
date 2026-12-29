"""Item audit layouts (v2.42): fictional item tables, most without a line between the items.

    python tools/item_audit/make_items.py [OUT_DIR] [--seed N]     (default: tools/item_audit/out, 2042)

Three groups, 47 layouts:

    A  only the columns are ruled, down to the bottom of the sheet
    B  no rules between items at all (borderless, a line under the header, a frame)
    C  a rule under every item; these must come out exactly as before

They differ in columns, language, font size, item length, headings between
items, text carried over to the next page, footers, totals and so on. Every
layout is written as a digital PDF and as two scans (clean and faded), with
truth.json next to them. Another ``--seed`` gives the same layouts with other
items, for a check on documents nobody has looked at yet. Everything is
invented: EXAMPLE / CONTOH names and random codes. The output folder is
git-ignored; never commit generated PDFs.
"""
from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

WORDS = (
    "SEALANT ROLLER BRUSH CLAMP HOSE GREASE VALVE FILTER GASKET PUMP COPPER STEEL NYLON RUBBER PAINT MARINE SOLVENT TAPE "
    "CLOTH GLOVES HELMET LAMP BATTERY CABLE FUSE BEARING SHACKLE ROPE WIRE CHAIN BOLT NUT WASHER SPRING HANDLE KNOB COVER "
    "PLATE SOCKET ADAPTER COUPLING ELBOW FLANGE NOZZLE GAUGE SENSOR SWITCH RELAY"
).split()
WORDS_ID = (
    "Tali Kawat Sarung Tangan Cat Dasar Mur Baut Selang Air Majun Putih Lampu Sorot Kunci Pas Gemuk Terpal Pompa Katup "
    "Saringan Oli Paking Karet Besi Pipa Kuningan Sambungan Tutup Pelat Saklar Kabel Sekring Bantalan Rantai Pegas"
).split()
SIZES = ["40MM", "3/4\"", "16KG", "(10 PCS)", "L-120", "NO.2", "5/8\"", "200MTR"]
UNITS = ["PCS", "SET", "TUB", "RLS", "PRS", "KGS", "PKT", "CAN", "TIN", "BTL", "DRM"]
HEADINGS = ["ENGINE STORES", "DECK STORES", "CABIN STORES", "SAFETY EQUIPMENT"]

# label, width, alignment, what the column holds
COLUMNS = {
    "supplier": [("NO.", 30, "c", "number"), ("CODE", 48, "l", "code"), ("DESCRIPTION", 190, "l", "text"), ("QUANTITY", 58, "r", "decimal"),
                 ("UNIT", 40, "c", "unit"), ("UNIT PRICE", 70, "r", "price"), ("AMOUNT", 80, "r", "amount")],
    "indonesia": [("No", 26, "c", "number"), ("Uraian Barang", 230, "l", "text"), ("Jumlah", 50, "r", "qty"), ("Satuan", 48, "c", "unit"),
                  ("Harga Satuan", 74, "r", "price"), ("Total", 88, "r", "amount")],
    "no number": [("PART NO", 70, "l", "part"), ("DESCRIPTION", 210, "l", "text"), ("QTY", 44, "r", "qty"), ("UOM", 44, "c", "unit"),
                  ("PRICE", 68, "r", "price"), ("AMOUNT", 80, "r", "amount")],
    "delivery": [("ITEM", 36, "c", "number"), ("CODE", 52, "l", "code"), ("DESCRIPTION", 250, "l", "text"), ("QTY.", 48, "r", "qty"),
                 ("UNIT", 44, "c", "unit"), ("REMARKS", 86, "l", "empty")],
    "text first": [("DESCRIPTION OF GOODS", 240, "l", "text"), ("QTY", 50, "r", "qty"), ("UNIT", 50, "c", "unit"), ("RATE", 70, "r", "price"),
                   ("AMOUNT", 90, "r", "amount")],
    "packing": [("CTN NO", 44, "c", "number"), ("PART NUMBER", 84, "l", "long part"), ("DESCRIPTION", 176, "l", "text"), ("QTY", 46, "r", "qty"),
                ("N.W. KG", 60, "r", "weight"), ("G.W. KG", 60, "r", "gross"), ("ORIGIN", 56, "c", "country")],
    "remarks": [("NO", 26, "c", "number"), ("DESCRIPTION", 180, "l", "text"), ("QTY", 40, "r", "qty"), ("UOM", 40, "c", "unit"),
                ("PRICE", 58, "r", "price"), ("AMOUNT", 70, "r", "amount"), ("REMARKS", 106, "l", "remark")],
}

# name: rules ("columns" | "none" | "header" | "frame" | "grid" | "rows") and whatever differs from the defaults of draw().
LAYOUTS = {
    "A01_basic": dict(rules="columns"),
    "A02_address_box_carried": dict(rules="columns", font="cour", size=7.5, label_above=True, info=True, carry=True, totals="own page", long_every=6, items=20, header_gap=0),
    "A03_long_items": dict(rules="columns", long_every=3, items=12, totals="own page"),
    "A04_delivery_footer_inside": dict(rules="columns", columns="delivery", carry=True, footer_inside=True, font="cour", size=7.5),
    "A05_indonesia": dict(rules="columns", columns="indonesia", totals="same page"),
    "A06_no_item_number": dict(rules="columns", columns="no number"),
    "A07_spaced": dict(rules="columns", gap=6, header_gap=6),
    "A08_one_line_items": dict(rules="columns", lines=(1, 1), items=25),
    "A09_text_first": dict(rules="columns", columns="text first", totals="same page"),
    "A10_packing": dict(rules="columns", columns="packing"),
    "A11_remarks": dict(rules="columns", columns="remarks"),
    "A12_headings": dict(rules="columns", heading_every=6),
    "A13_one_or_two_lines": dict(rules="columns", lines=(1, 2), items=30),
    "A14_large_print": dict(rules="columns", size=10, items=12),
    "A15_small_print": dict(rules="columns", columns="no number", size=7),
    "A16_address_box_9pt": dict(rules="columns", font="cour", size=8, label_above=True, info=True, carry=True, totals="own page", long_every=5, items=22, header_gap=0),
    "A17_long_items_9pt": dict(rules="columns", long_every=3, items=11, totals="own page", size=9),
    "A18_delivery_serif": dict(rules="columns", columns="delivery", carry=True, footer_inside=True, font="tiro", size=9),
    "A19_indonesia_9pt": dict(rules="columns", columns="indonesia", totals="same page", size=9),
    "B01_borderless": dict(rules="none", header_gap=4),
    "B02_borderless_long": dict(rules="none", long_every=4, items=12),
    "B03_header_line": dict(rules="header", label_above=True, long_every=5, items=14, totals="same page"),
    "B04_header_line_indonesia": dict(rules="header", columns="indonesia", totals="same page", gap=4),
    "B05_frame": dict(rules="frame", long_every=6, carry=True),
    "B06_borderless_no_number": dict(rules="none", columns="no number", gap=5, header_gap=5),
    "B07_borderless_long_9pt": dict(rules="none", long_every=4, items=12, size=9),
    "B08_text_first": dict(rules="header", columns="text first", gap=5, header_gap=5),
    "B09_packing": dict(rules="header", columns="packing"),
    "B10_remarks": dict(rules="header", columns="remarks", gap=3),
    "B11_headings": dict(rules="header", heading_every=5, gap=3),
    "B12_one_line_items": dict(rules="none", lines=(1, 1), items=25, header_gap=4),
    "B13_large_print": dict(rules="header", size=10, items=12, gap=3),
    "B14_frame_delivery": dict(rules="frame", columns="delivery", carry=True, gap=2),
    "C01_grid": dict(rules="grid", gap=3),
    "C02_grid_long": dict(rules="grid", gap=3, long_every=4, items=12, totals="own page"),
    "C03_row_lines": dict(rules="rows", gap=3),
    "C04_grid_middle": dict(rules="grid", gap=3, values_in="middle"),
    "C05_row_lines_middle": dict(rules="rows", gap=3, values_in="middle"),
    "C06_grid_text_first": dict(rules="grid", gap=3, columns="text first"),
    "C07_row_lines_remarks": dict(rules="rows", gap=3, columns="remarks"),
    "C08_grid_delivery": dict(rules="grid", gap=3, columns="delivery", carry=True),
    "C09_grid_indonesia": dict(rules="grid", gap=3, columns="indonesia", totals="same page", size=9),
    "C10_grid_one_line": dict(rules="grid", gap=3, lines=(1, 1), items=25),
    "C11_row_lines_packing": dict(rules="rows", gap=3, columns="packing"),
    "C12_grid_large_print": dict(rules="grid", gap=4, size=10, items=12),
    "C13_row_lines_long": dict(rules="rows", gap=3, long_every=4, items=12),
    "C14_grid_no_number": dict(rules="grid", gap=3, columns="no number"),
}

# dpi, tilt in degrees (None: a little, different per layout), blur, noise, JPEG quality, faded
SCANS = {"scan": (200, None, 0.5, 8, 70, False), "faded": (150, 0.3, 0.6, 8, 60, True)}


def money(value: float, indonesian: bool = False) -> str:
    text = f"{value:,.2f}"
    return text.replace(",", "#").replace(".", ",").replace("#", ".") if indonesian else text


def put(page, x0, x1, y, text, size, align="l", font="helv"):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    x = x0 + 3 if align == "l" else x1 - 3 - width if align == "r" else (x0 + x1 - width) / 2
    page.insert_text((x, y), text, fontsize=size, fontname=font)


def description(rng, count, indonesian):
    lines = []
    for _ in range(count):
        words = [rng.choice(WORDS_ID if indonesian else WORDS) for _ in range(rng.randint(2, 4))]
        if rng.random() < 0.3:
            words.append(rng.choice(SIZES))
        lines.append(" ".join(words)[:30].strip())
    # Many suppliers print what they offer under what was asked for.
    if count >= 2 and rng.random() < 0.7:
        lines[-1] = ("MERK: " if indonesian else "OFFER: ") + lines[-1][:20].strip()
    return lines


def make_items(rng, columns, count, lines, long_every, indonesian):
    items, total = [], 0.0
    for number in range(1, count + 1):
        length = rng.randint(13, 19) if long_every and number % long_every == 0 else rng.randint(*lines)
        quantity = rng.choice([1, 2, 3, 4, 5, 6, 10, 12, 20, 50, 100, 300])
        price = rng.choice([0.27, 0.65, 4.35, 7.4, 2.6, 12.5, 36, 240, 58.5, 7.75]) * (1000 if indonesian else 1)
        total += quantity * price
        values = {
            "number": str(number), "text": None, "qty": str(quantity), "decimal": f"{quantity:.1f}", "empty": "",
            "code": str(rng.randint(100000, 999999)) if rng.random() < 0.8 else str(rng.randint(10, 99)),
            "part": f"PN-{rng.randint(1000, 9999)}", "long part": f"{rng.randint(100, 999)}-{rng.randint(1000, 9999)}-{rng.choice('ABCDEF')}",
            "unit": rng.choice(UNITS), "price": money(price, indonesian), "amount": money(quantity * price, indonesian),
            "weight": f"{price:.2f}", "gross": f"{price * 1.1:.2f}", "country": rng.choice(["JAPAN", "CHINA", "KOREA", "ITALY"]),
            "remark": rng.choice(["READY STOCK", "EX JAPAN", "2 WEEKS", "", "FOR ME NO.1", ""]),
        }
        items.append(([values[kind] for *_rest, kind in columns], description(rng, length, indonesian)))
    return items, total


def draw(name, seed, *, rules, columns="supplier", font="helv", size=8.0, lines=(1, 6), long_every=0, gap=0, header_gap=2, items=18,
         label_above=False, info=False, carry=False, footer_inside=False, totals=None, bottom=700, values_in="first line", heading_every=0):
    rng = random.Random(seed)
    indonesian = columns == "indonesia"
    spec = COLUMNS[columns]
    text_column = next(index for index, column in enumerate(spec) if column[3] == "text")
    xs = [40]
    for _label, width, *_rest in spec:
        xs.append(xs[-1] + width)
    pitch = size + 2.2
    data, total = make_items(rng, spec, items, lines, long_every, indonesian)
    document = pymupdf.open()
    boxed = rules in ("columns", "frame", "grid")

    def open_page(first):
        page = document.new_page(width=595, height=842)
        page.insert_text((40, 50), "PT CONTOH NIAGA" if indonesian else "EXAMPLE SHIP STORES", fontsize=13, fontname="hebo")
        page.insert_text((380, 50), "FAKTUR" if indonesian else "INVOICE", fontsize=13, fontname="hebo")
        y = 80
        if info and first:
            top = y
            for label, value in (("INVOICE NO.", "INV-EX-0101"), ("DATE", "03 FEB. 2024"), ("PAYMENT TERM", "30 DAYS"), ("CURRENCY", "AUSTRALIAN DOLL.")):
                page.draw_rect(pymupdf.Rect(340, y, 430, y + 18), width=0.6)
                page.draw_rect(pymupdf.Rect(430, y, 555, y + 18), width=0.6)
                page.insert_text((344, y + 12), label, fontsize=8, fontname="hebo")
                page.insert_text((434, y + 12), value, fontsize=8, fontname=font)
                y += 18
            page.draw_rect(pymupdf.Rect(40, top, 340, y), width=0.6)
            for index, text in enumerate(["TO", "MV SAMPLE STAR", "PT CONTOH PELAYARAN", "JL. CONTOH NO. 1"]):
                page.insert_text((46, top + 12 + index * 14), text, fontsize=8, fontname=font)
            y += 12
        if label_above:
            page.insert_text((48, y + 9), "DEPARTMENT :   (24)OFFICE MATERIALS", fontsize=size, fontname=font)
            y += 11
        height = size + 5
        for index, (label, *_rest) in enumerate(spec):
            put(page, xs[index], xs[index + 1], y + size + 1.5, label, size, "c", "hebo")
        if boxed:
            page.draw_rect(pymupdf.Rect(xs[0], y, xs[-1], y + height), width=0.7)
        if rules in ("header", "rows"):
            page.draw_line((xs[0], y + height), (xs[-1], y + height), width=0.8)
        return page, y, y + height + header_gap

    def close_page(page, top, y, note):
        if note:
            page.insert_text((xs[text_column] + 3, y + pitch + size), "- C A R R I E D    F O R W A R D -", fontsize=size, fontname=font)
            y += 2 * pitch
        end = max(y + 4, bottom) if rules in ("columns", "frame") else y + 2
        for x in xs if rules in ("columns", "grid") else (xs[0], xs[-1]) if rules == "frame" else ():
            page.draw_line((x, top), (x, end), width=0.6)
        if boxed:
            page.draw_line((xs[0], end), (xs[-1], end), width=0.6)
        y = end - 34 if footer_inside else end + 12
        page.insert_text((xs[1], y), "\"ALL MATERIALS SUPPLIED TO THE SITE CAN BE RETURNED WITHIN SEVEN WORK DAYS.\"", fontsize=size, fontname=font)
        page.insert_text((xs[1] + 60, y + 11), "GOODS LISTED ABOVE CHECKED UPON ARRIVAL.", fontsize=size, fontname=font)
        page.insert_text((400, end + 46), "______________________", fontsize=8)
        page.insert_text((400, end + 58), "RECEIVED BY", fontsize=8)

    page, top, y = open_page(True)
    limit = bottom - (60 if carry or footer_inside else 12)
    for number, (row, text) in enumerate(data):
        if heading_every and number % heading_every == 0:
            if y + 3 * pitch > limit:
                close_page(page, top, y, carry)
                page, top, y = open_page(False)
            page.insert_text((xs[text_column] + 3, y + pitch + size - 4), rng.choice(HEADINGS), fontsize=size, fontname="hebo")
            y += 2 * pitch
        value_line = 0 if values_in == "first line" else (len(text) - 1) // 2
        for index, line in enumerate(text):
            if y + pitch > limit:
                close_page(page, top, y, carry)
                page, top, y = open_page(False)
            if index == value_line:
                for column, value in enumerate(row):
                    if value:
                        put(page, xs[column], xs[column + 1], y + size, value, size, spec[column][2], font)
            put(page, xs[text_column], xs[text_column + 1], y + size, line, size, "l", font)
            y += pitch
        y += gap
        if rules in ("grid", "rows"):
            page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
            y += 1
    if totals:
        if totals == "own page":
            close_page(page, top, y, carry)
            page, top, y = open_page(False)
        y += pitch
        lines_out = ([("Subtotal", total), ("PPN 11%", total * 0.11), ("Total", total * 1.11)] if indonesian
                     else [("TOTAL", total), ("ADD 0.0% VAT", None), ("NET TOTAL", total)])
        for label, value in lines_out:
            page.insert_text((xs[-3] + 3, y + size), label, fontsize=size, fontname=font)
            if value is not None:
                put(page, xs[-2], xs[-1], y + size, money(value, indonesian), size, "r", font)
            y += pitch * 2
    close_page(page, top, y, False)
    truth = {
        "headers": [column[0] for column in spec], "kinds": [column[3] for column in spec],
        "rows": [[" ".join(text) if value is None else value for value in row] for row, text in data],
        "pages": len(document), "total": money(total, indonesian) if totals else None,
    }
    return document, truth


def scan(document, seed, dpi, tilt, blur, noise, quality, faded):
    """Every page as a grey JPEG: tilted, blurred, noisy, and faded when asked."""
    rng = np.random.default_rng(seed)
    angle = [0.0, 0.4, -0.5][seed % 3] if tilt is None else tilt
    out = pymupdf.open()
    for page in document:
        pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
        image = image.rotate(angle, resample=Image.BICUBIC, fillcolor=255).filter(ImageFilter.GaussianBlur(blur))
        pixels = np.asarray(image).astype(np.float32)
        if faded:
            pixels = 255 - (255 - pixels) * 0.55
        pixels += rng.normal(0, noise, pixels.shape)
        buffer = io.BytesIO()
        Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).save(buffer, format="JPEG", quality=quality)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=buffer.getvalue())
    return out


def main() -> None:
    args = sys.argv[1:]
    first_seed = 2042
    if "--seed" in args:
        position = args.index("--seed")
        first_seed = int(args[position + 1])
        del args[position:position + 2]
    out = Path(args[0]) if args else Path(__file__).resolve().parent / "out"
    out.mkdir(parents=True, exist_ok=True)
    truth = {}
    for seed, (name, options) in enumerate(LAYOUTS.items(), first_seed):
        document, truth[name] = draw(name, seed, **options)
        document.save(out / f"{name}.pdf")
        for variant, spec in SCANS.items():
            scan(document, seed, *spec).save(out / f"{name}__{variant}.pdf")
    (out / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    pages = sum(entry["pages"] for entry in truth.values())
    print(f"{len(truth)} layouts, {len(truth) * (1 + len(SCANS))} PDFs, {pages * (1 + len(SCANS))} pages in {out}")


if __name__ == "__main__":
    main()
