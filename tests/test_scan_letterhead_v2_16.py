"""v2.16: a one-row line that fills at most two lanes is a letterhead, not a table."""
from __future__ import annotations

from types import SimpleNamespace

from backend.engine.table_extractor import _extract_geometry_tables, _word_runs_on_visual_baselines


class _WordsPage:
    rect = SimpleNamespace(width=595.0, height=842.0, x0=0.0, y0=0.0, x1=595.0, y1=842.0)
    number = 0
    ocr_elapsed_seconds = 0.01

    def __init__(self, lines):
        self.words = []
        for line_index, line in enumerate(lines):
            y, words = line[0], line[1]
            half = line[2] if len(line) > 2 else 4.8
            for text, x0, x1 in words:
                self.words.append((float(x0), y - half, float(x1), y + half, text, 0, line_index, len(self.words)))
        self.ocr_word_count = len(self.words)

    def get_text(self, option="text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "dict":
            return {"width": 595, "height": 842, "blocks": [
                {"type": 0, "bbox": list(w[:4]), "lines": [{"spans": [{"text": w[4], "bbox": list(w[:4])}]}]}
                for w in self.words]}
        return ""

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])

    def get_drawings(self):
        return []


def _tables(lines):
    page = _WordsPage(lines)
    tables, _bottom = _extract_geometry_tables(page, _word_runs_on_visual_baselines(page), [])
    return tables


def test_letterhead_whose_title_ocr_split_into_words_is_not_a_table():
    # Word boxes as OCR read a 150 DPI scan of a packing list (fictional
    # company): the big title "PACKING LIST" came back as two boxes, so the
    # letterhead looked like three lanes over one line (address | ref no).
    tables = _tables([
        (46.0, [("PT", 76, 91), ("CONTOH", 93, 139), ("SEJAHTERA", 144, 211), ("ABADI", 213, 249),
                ("PACKING", 439, 509), ("LIST", 516, 551)], 7.5),
        (60.0, [("J.", 75, 83), ("Contoh", 86, 109), ("Raya", 112, 129), ("No.", 133, 143), ("12,", 147, 157),
                ("Jakarta", 158, 183), ("10110", 184, 204), ("-", 207, 211), ("Tel", 212, 223),
                ("(021)", 224, 244), ("555-0101", 244, 276), ("PL-2026-0901", 495, 551)], 7.2),
        (94.0, [("Consignee", 37, 82), ("PT", 107, 117), ("Pelanggan", 120, 159), ("Maju", 162, 180)], 8.0),
        (107.0, [("Shipment", 35, 77), ("SHP-2026-77", 105, 158)], 8.0),
        (137.0, [("No", 41, 50), ("Code", 70, 89), ("Description", 130, 172), ("Qty", 349, 361), ("Unit", 369, 386),
                 ("Gross", 443, 464), ("kg", 468, 475), ("Net", 524, 537), ("kg", 538, 548)], 7.0),
        (154.0, [("1", 45, 57), ("MT-1001", 70, 101), ("Flat", 130, 143), ("washer", 146, 170), ("M12", 173, 186),
                 ("3", 353, 365), ("Box", 369, 385), ("23.58", 445, 470), ("21.10", 524, 548)], 7.0),
        (170.0, [("2", 45, 57), ("MT-1002", 70, 101), ("Cable", 130, 152), ("gland", 155, 177),
                 ("15", 353, 365), ("Set", 369, 385), ("14.60", 445, 470), ("5.33", 528, 548)], 7.0),
        (186.0, [("3", 45, 57), ("MT-1003", 70, 101), ("Cable", 130, 152), ("tie", 155, 167),
                 ("2", 353, 365), ("Set", 369, 385), ("23.78", 445, 470), ("9.58", 528, 548)], 7.0),
    ])

    assert not any("PACKING" in " ".join(map(str, table.get("headers") or [])) for table in tables)
    items = [table for table in tables if (table.get("rows") or [[None]])[0][:2] == ["1", "MT-1001"]]
    assert len(items) == 1 and len(items[0]["rows"]) == 3


def test_one_row_summary_that_fills_its_lanes_is_still_a_table():
    tables = _tables([
        (300.0, [("Packages", 60, 110), ("Gross", 200, 228), ("kg", 230, 240), ("Net", 330, 348), ("kg", 350, 360),
                 ("Volume", 450, 490)]),
        (314.0, [("12", 60, 72), ("1,250.00", 200, 240), ("1,180.50", 330, 370), ("4.2", 450, 465)]),
    ])

    assert len(tables) == 1
    assert tables[0]["rows"] == [["12", "1,250.00", "1,180.50", "4.2"]]
