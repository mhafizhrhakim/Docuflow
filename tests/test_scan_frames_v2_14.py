"""v2.14: paper edges, frames and desk clutter never become tables.

Synthetic rasters only (no document content).
"""
from types import SimpleNamespace

import cv2
import numpy as np

from backend.engine.ocr_adapter import _detect_page_quad
from backend.engine.table_extraction.ocr_raster_detector import (
    _detect_raster_grid_regions,
    _region_grid_edges,
)

W, H = 1275, 1650  # US letter at 150 DPI


def _page(background=246):
    return np.full((H, W, 3), background, dtype=np.uint8)


def _grid(image, x0, y0, x1, y1, columns, rows, color=(110, 110, 110), thickness=2):
    for x in columns:
        cv2.line(image, (x, y0), (x, y1), color, thickness)
    for y in rows:
        cv2.line(image, (x0, y), (x1, y), color, thickness)


def _table(image, color=(110, 110, 110)):
    columns = [120, 190, 640, 740, 840, 1040, 1180]
    rows = [450, 520, 600, 680, 760, 840]
    _grid(image, 120, 450, 1180, 840, columns, rows, color)
    return (120, 450, 1180, 840), len(columns) - 1


def _regions(image):
    regions, horizontal, vertical = _detect_raster_grid_regions(image)
    return regions, horizontal, vertical


def _close(box, region, tolerance=6):
    x, y, w, h = region
    return all(abs(a - b) <= tolerance for a, b in zip(box, (x, y, x + w, y + h)))


def test_paper_edge_around_the_page_is_a_frame_and_the_table_inside_is_found():
    image = _page(236)
    cv2.rectangle(image, (40, 14), (1250, 1630), (246, 246, 246), -1)       # paper on bed
    cv2.rectangle(image, (40, 14), (1250, 1630), (170, 170, 170), 2)        # shadow edge
    cv2.line(image, (120, 330), (1180, 330), (150, 150, 150), 2)            # rule under the title
    box, column_count = _table(image)

    regions, horizontal, vertical = _regions(image)

    assert len(regions) == 1 and _close(box, regions[0])
    _rows, columns = _region_grid_edges(horizontal, vertical, regions[0])
    assert len(columns) - 1 == column_count


def test_printed_page_border_around_a_table_is_not_the_table():
    image = _page(255)
    cv2.rectangle(image, (60, 60), (1215, 1590), (0, 0, 0), 3)
    box, _ = _table(image, (0, 0, 0))

    regions, _h, _v = _regions(image)

    assert len(regions) == 1 and _close(box, regions[0])


def test_table_border_detached_from_its_inner_rules_stays_one_table():
    image = _page(255)
    cv2.rectangle(image, (120, 450), (1180, 840), (0, 0, 0), 2)
    # Inner rules stop 3 px short of the border (a faint scan).
    for x in (190, 640, 740, 840, 1040):
        cv2.line(image, (x, 453), (x, 837), (0, 0, 0), 2)
    for y in (520, 600, 680, 760):
        cv2.line(image, (123, y), (1177, y), (0, 0, 0), 2)

    regions, horizontal, vertical = _regions(image)

    assert len(regions) == 1 and _close((120, 450, 1180, 840), regions[0])
    _rows, columns = _region_grid_edges(horizontal, vertical, regions[0])
    assert len(columns) - 1 == 6


def test_desk_edge_clutter_that_cuts_through_a_table_is_not_a_second_table():
    image = _page(246)
    box, _ = _table(image)
    # Dark desk band along the bottom-right edge, its outline crossing into
    # the table's bounding box.
    cv2.rectangle(image, (700, 1560), (1275, 1650), (60, 60, 60), -1)
    cv2.rectangle(image, (1230, 600), (1275, 1650), (60, 60, 60), -1)

    regions, _h, _v = _regions(image)

    assert len(regions) == 1 and _close(box, regions[0])


def test_paper_corner_on_the_image_border_is_not_straightened():
    photo = np.full((1100, 1500, 3), 70, dtype=np.uint8)
    # Paper reaching the top and right border (cut off / white fill strip).
    cv2.fillConvexPoly(photo, np.int32([[0, 0], [1499, 0], [1499, 1099], [60, 1020]]), (245, 245, 245))
    assert _detect_page_quad(photo) is None

    # A fully visible photographed sheet is still found.
    photo = np.full((1100, 1500, 3), 70, dtype=np.uint8)
    cv2.fillConvexPoly(photo, np.int32([[180, 110], [1320, 77], [1410, 1012], [75, 1045]]), (245, 245, 245))
    assert _detect_page_quad(photo) is not None


class _WordsPage:
    rect = SimpleNamespace(width=595.0, height=842.0, x0=0.0, y0=0.0, x1=595.0, y1=842.0)
    number = 0
    ocr_elapsed_seconds = 0.01

    def __init__(self, lines):
        self.words = []
        for line_index, (y, words) in enumerate(lines):
            for text, x0, x1 in words:
                self.words.append((float(x0), y - 4.8, float(x1), y + 4.8, text, 0, line_index, len(self.words)))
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


def test_item_row_whose_number_was_not_read_stays_a_separate_flagged_row():
    from backend.engine.table_extractor import _extract_geometry_tables, _word_runs_on_visual_baselines

    header = (170.0, [("No", 55, 67), ("Code", 90, 110), ("Item", 170, 187), ("description", 189, 232),
                      ("Qty", 383, 398), ("UoM", 410, 428), ("Amount", 505, 540)])
    rows = [("", "MT-0101", "Hex bolt", "200", "PCS", "1.200.000"),   # "1" not read
            ("2", "MT-0102", "Flat washer", "200", "PCS", "180.000"),
            ("3", "EL-0230", "Cable gland", "35", "PCS", "262.500"),
            ("4", "EL-0231", "Cable tie", "6", "PAK", "150.000")]
    lines = [header]
    for index, (number, code, item, qty, unit, amount) in enumerate(rows):
        y = 190.0 + index * 18.0
        words = [("" if not number else number, 55, 60), (code, 90, 125), (item, 170, 215),
                 (qty, 385, 398), (unit, 410, 428), (amount, 505, 540)]
        lines.append((y, [w for w in words if w[0]]))
    page = _WordsPage(lines)

    tables, _bottom = _extract_geometry_tables(page, _word_runs_on_visual_baselines(page), [])
    table = next(t for t in tables if t["headers"][0] == "No")

    assert [row[1] for row in table["rows"]] == ["MT-0101", "MT-0102", "EL-0230", "EL-0231"]
    assert table["rows"][0][0] == ""
    assert "identifier_not_read" in table["row_review_reasons"][0]
