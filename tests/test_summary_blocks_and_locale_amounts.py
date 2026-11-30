"""Totals blocks and locale-formatted amounts (sample invoice / PO cases)."""
from __future__ import annotations

import pymupdf

from backend.engine.table_extraction.text_utils import _MONEY_TOKEN_RE
from backend.engine.table_extractor import extract_tables_from_page


def test_money_token_accepts_locale_formats_but_not_tight_number_pairs():
    def tokens(text):
        return [m.group(0) for m in _MONEY_TOKEN_RE.finditer(text)]

    assert tokens("1,777.82") == ["1,777.82"]
    assert tokens("Rp 43.050.000") == ["43.050.000"]
    assert tokens("11 507,00") == ["11 507,00"]
    assert tokens("505,00") == ["505,00"]
    assert tokens("0,00") == ["0,00"]
    assert tokens("1 500") == []      # qty and unit price in tight columns
    assert tokens("10 100") == []
    assert tokens("12,5") == []
    assert tokens("PO-0087") == []


def _invoice_with_totals(lines):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    xs = [60, 100, 300, 350, 440, 536]
    ys = [340, 370, 400, 430]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    for r, row in enumerate([["No.", "Description", "Qty", "Unit Price", "Amount"],
                             ["1", "Wireless Router", "2", "1,250,000", "2,500,000"],
                             ["2", "Network Switch", "1", "1,800,000", "1,800,000"]]):
        for c, value in enumerate(row):
            page.insert_text((xs[c] + 4, ys[r] + 19), value, fontsize=9)
    y = 470
    for label, value in lines:
        page.insert_text((360, y), label, fontsize=9)
        page.insert_text((530 - pymupdf.get_text_length(value, fontsize=9), y), value, fontsize=9)
        y += 22
    return document, page


def test_every_line_of_a_totals_block_is_kept_even_with_an_unlisted_label():
    document, page = _invoice_with_totals([
        ("Subtotal", "IDR 4,300,000"), ("PPN (11%)", "IDR 473,000"),
        ("Biaya kirim", "IDR 50,000"), ("Total Due", "IDR 4,823,000"),
    ])
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()
    items, summary = result["tables"]
    assert [row[0] for row in items["rows"]] == ["1", "2"]
    assert summary["table_role"] == "summary"
    assert summary["rows"] == [
        ["Subtotal", "IDR 4,300,000"], ["PPN (11%)", "IDR 473,000"],
        ["Biaya kirim", "IDR 50,000"], ["Total Due", "IDR 4,823,000"],
    ]
