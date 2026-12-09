"""Generate synthetic multi-table PDFs in diverse, common business styles (digital + scan)."""
import json, random, pymupdf

import os, sys
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf")
random.seed(7)
FONT = "helv"

def text(page, x, y, s, size=8.5, bold=False):
    page.insert_text((x, y), s, fontsize=size, fontname="hebo" if bold else FONT)

def table(page, x0, y0, cols, header, rows, *, style="grid", rowh=16, hdrh=18,
          header_rows=None, size=8.0):
    """Draw a table; return expected grid. cols = list of widths.
    style: grid | hlines (booktabs) | zebra (fills, no lines) | none (whitespace) | box (outer only)
    header_rows: optional list of (text, colspan) rows above header for merged headers."""
    x1 = x0 + sum(cols)
    y = y0
    xs = [x0]
    for w in cols: xs.append(xs[-1] + w)
    expected_header_rows = []
    shape = page.new_shape()
    if header_rows:
        for hr in header_rows:
            c = 0
            exp = []
            for label, span in hr:
                cx0, cx1 = xs[c], xs[c + span]
                if style in ("grid", "box"):
                    shape.draw_rect(pymupdf.Rect(cx0, y, cx1, y + hdrh))
                text(page, cx0 + 3, y + hdrh - 5, label, size, bold=True)
                exp.append({"text": label, "colspan": span})
                c += span
            expected_header_rows.append(exp)
            y += hdrh
    # header
    if style == "zebra":
        page.draw_rect(pymupdf.Rect(x0, y, x1, y + hdrh), fill=(0.20, 0.33, 0.55), color=None)
    for i, h in enumerate(header):
        if style == "grid":
            shape.draw_rect(pymupdf.Rect(xs[i], y, xs[i + 1], y + hdrh))
        right = i >= len(header) - 2
        tw = pymupdf.get_text_length(h, fontname="hebo", fontsize=size)
        tx = xs[i + 1] - tw - 3 if right else xs[i] + 3
        page.insert_text((tx, y + hdrh - 5), h, fontsize=size, fontname="hebo",
                         color=(1, 1, 1) if style == "zebra" else (0, 0, 0))
    if style == "hlines":
        shape.draw_line((x0, y), (x1, y)); shape.draw_line((x0, y + hdrh), (x1, y + hdrh))
    y += hdrh
    for r, row in enumerate(rows):
        lines = [str(v).split("\n") for v in row]
        h = rowh + 10 * (max(len(l) for l in lines) - 1)
        if style == "zebra" and r % 2 == 0:
            page.draw_rect(pymupdf.Rect(x0, y, x1, y + h), fill=(0.92, 0.94, 0.97), color=None)
        for i, cell_lines in enumerate(lines):
            if style == "grid":
                shape.draw_rect(pymupdf.Rect(xs[i], y, xs[i + 1], y + h))
            right = i >= len(header) - 2
            for k, ln in enumerate(cell_lines):
                tw = pymupdf.get_text_length(ln, fontname=FONT, fontsize=size)
                tx = xs[i + 1] - tw - 3 if right else xs[i] + 3
                page.insert_text((tx, y + 11 + 10 * k), ln, fontsize=size, fontname=FONT)
        y += h
    if style == "hlines":
        shape.draw_line((x0, y), (x1, y))
    if style == "box":
        shape.draw_rect(pymupdf.Rect(x0, y0, x1, y))
    shape.finish(color=(0, 0, 0), width=0.6)
    shape.commit()
    return {"bbox": [x0, y0, x1, y], "header": header, "rows": [[str(v).replace("\n", " ") for v in r] for r in rows],
            "header_rows": expected_header_rows, "col_widths": cols, "style": style}, y

def money(v): return f"{v:,.0f}".replace(",", ".")

def items(n, start=1):
    names = ["Hydraulic pump", "Seal kit", "Bearing 6204", "Power cable 2.5m", "Filter element", "Gasket set",
             "Pressure gauge", "Valve assy", "O-ring NBR", "Coupling flex"]
    rows = []
    for i in range(n):
        q = random.randint(1, 20); p = random.choice([75000, 125000, 1250000, 85000, 4500000, 32000])
        rows.append([str(start + i), f"PN-{random.randint(1000,9999)}", names[(start + i) % len(names)], str(q), money(p), money(p * q)])
    return rows

def doc_three_stacked_grid():
    """Header info table + line items + totals: all ruled, small gaps."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    text(p, 40, 50, "PURCHASE ORDER", 14, True)
    t, y = table(p, 40, 70, [110, 160, 110, 135], ["PO Number", "Vendor", "Date", "Currency"],
                 [["PO-2026-0018", "PT Sinar Teknik", "16 Nov 2026", "IDR"]]); exp.append(t)
    t, y = table(p, 40, y + 14, [30, 75, 170, 40, 90, 110], ["No", "Part No", "Description", "Qty", "Unit Price", "Amount"],
                 items(6)); exp.append(t)
    t, y = table(p, 345, y + 14, [100, 110], ["Summary", "Value"],
                 [["Subtotal", "48.250.000"], ["PPN 11%", "5.307.500"], ["Total", "53.557.500"]]); exp.append(t)
    return d, exp

def doc_side_by_side():
    """Two tables side by side, then one full width table."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    text(p, 40, 50, "DELIVERY NOTE", 14, True)
    t, ya = table(p, 40, 70, [80, 160], ["Field", "Ship From"], [["Name", "PT Alpha"], ["City", "Jakarta"], ["Phone", "021-555-0101"]]); exp.append(t)
    t, yb = table(p, 310, 70, [80, 165], ["Field", "Ship To"], [["Name", "PT Beta"], ["City", "Batam"], ["Phone", "0778-555-212"]]); exp.append(t)
    t, y = table(p, 40, max(ya, yb) + 20, [30, 75, 190, 40, 80, 100], ["No", "Part No", "Description", "Qty", "Weight kg", "Volume m3"],
                 [[str(i+1), f"PN-{1000+i}", f"Item {i+1}", str(i+2), f"{1.5*(i+1):.2f}", f"{0.12*(i+1):.2f}"] for i in range(5)]); exp.append(t)
    return d, exp

def doc_hlines_three():
    """Booktabs style: only horizontal rules. Three tables with captions."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    y = 60
    for title, cols, hdr, rows in [
        ("A. Material", [30, 200, 60, 100, 115], ["No", "Description", "Qty", "Unit Price", "Amount"],
         [[str(i+1), f"Material line {i+1}", str(i+3), money(10000*(i+1)), money(10000*(i+1)*(i+3))] for i in range(4)]),
        ("B. Services", [30, 260, 100, 115], ["No", "Service", "Hours", "Amount"],
         [[str(i+1), f"Service task {i+1}", str(4+i), money(250000*(i+1))] for i in range(3)]),
        ("C. Payment Schedule", [120, 200, 185], ["Term", "Due Date", "Amount"],
         [["DP 30%", "01 Dec 2026", "15.000.000"], ["Final 70%", "15 Jan 2027", "35.000.000"]]),
    ]:
        text(p, 40, y, title, 10, True)
        t, y = table(p, 40, y + 8, cols, hdr, rows, style="hlines"); exp.append(t); y += 30
    return d, exp

def doc_zebra_two():
    """Modern invoice: shaded header + zebra rows, no lines. Two tables."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    text(p, 40, 50, "INVOICE INV-7781", 14, True)
    t, y = table(p, 40, 70, [30, 230, 50, 90, 115], ["No", "Description", "Qty", "Price", "Amount"],
                 [[str(i+1), f"Consulting package {i+1}", "1", money(2500000*(i+1)), money(2500000*(i+1))] for i in range(5)], style="zebra"); exp.append(t)
    t, y = table(p, 40, y + 24, [130, 130, 255], ["Bank", "Account", "Beneficiary"],
                 [["BCA", "123-456-7890", "PT Gamma Konsultan"], ["Mandiri", "987-000-1122", "PT Gamma Konsultan"]], style="zebra"); exp.append(t)
    return d, exp

def doc_borderless_three():
    """Whitespace-only tables (no lines, no fills)."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    y = 60
    for title, cols, hdr, rows in [
        ("Shipment", [90, 120, 120, 120], ["AWB", "Origin", "Destination", "ETA"],
         [["AWB-1001", "Singapore", "Batam", "18 Nov"], ["AWB-1002", "Shanghai", "Jakarta", "25 Nov"]]),
        ("Packages", [40, 200, 80, 90], ["No", "Contents", "Pieces", "Gross kg"],
         [[str(i+1), f"Crate {i+1} spare parts", str(i+1), f"{12.5*(i+1):.1f}"] for i in range(4)]),
        ("Charges", [200, 120, 130], ["Charge", "Basis", "Amount"],
         [["Freight", "per kg", "1.250.000"], ["Handling", "flat", "350.000"], ["Insurance", "0.2%", "95.000"]]),
    ]:
        text(p, 40, y, title, 10, True)
        t, y = table(p, 40, y + 8, cols, hdr, rows, style="none"); exp.append(t); y += 32
    return d, exp

def doc_merged_header_multiline():
    """Grid with 2-level merged header and multi-line description cells, plus a small totals table."""
    d = pymupdf.open(); p = d.new_page(); exp = []
    t, y = table(p, 40, 60, [30, 170, 45, 80, 45, 80], ["No", "Description", "Qty", "Amount", "Qty", "Amount"],
                 [["1", "Gate valve 2 inch\nClass 150 RF", "4", "8.000.000", "4", "8.000.000"],
                  ["2", "Ball valve 1 inch", "10", "6.500.000", "8", "5.200.000"],
                  ["3", "Check valve 3 inch\nwafer type\nSS316", "2", "9.800.000", "2", "9.800.000"]],
                 header_rows=[[("", 1), ("", 1), ("Ordered", 2), ("Delivered", 2)]]); exp.append(t)
    t, y = table(p, 335, y + 16, [90, 115], ["Item", "Value"], [["Ordered total", "24.300.000"], ["Delivered total", "23.000.000"]]); exp.append(t)
    return d, exp

def to_scan(digital, dpi=200, angle=0.6):
    """Rasterize every page and rebuild as an image-only PDF with slight skew, noise and JPEG."""
    import numpy as np, cv2
    out = pymupdf.open()
    for page in digital:
        pix = page.get_pixmap(dpi=dpi)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3].copy()
        M = cv2.getRotationMatrix2D((pix.w / 2, pix.h / 2), angle, 1.0)
        img = cv2.warpAffine(img, M, (pix.w, pix.h), borderValue=(255, 255, 255))
        noise = np.random.default_rng(1).normal(0, 7, img.shape)
        img = np.clip(img.astype(float) * 0.97 + 4 + noise, 0, 255).astype(np.uint8)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        np_ = out.new_page(width=page.rect.width, height=page.rect.height)
        np_.insert_image(np_.rect, stream=buf.tobytes())
    return out

if __name__ == "__main__":
    import os
    os.makedirs(OUT, exist_ok=True)
    manifest = {}
    for name, fn in [("01_three_stacked_grid", doc_three_stacked_grid), ("02_side_by_side", doc_side_by_side),
                     ("03_hlines_three", doc_hlines_three), ("04_zebra_two", doc_zebra_two),
                     ("05_borderless_three", doc_borderless_three), ("06_merged_header_multiline", doc_merged_header_multiline)]:
        d, exp = fn()
        d.save(f"{OUT}/{name}_digital.pdf")
        to_scan(d).save(f"{OUT}/{name}_scan.pdf")
        manifest[name] = exp
    json.dump(manifest, open(f"{OUT}/expected.json", "w"), indent=1)
    print("generated", list(manifest))
