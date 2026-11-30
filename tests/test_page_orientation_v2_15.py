"""v2.15: text orientation is decided per page, never per text line.

A per-line orientation classifier turned short bold header words upside down
on upright pages ("Hours" -> "SInOH"). Recognition now always runs with the
per-line flip off; an upside-down scan is detected for the whole page.
"""
from types import SimpleNamespace

import cv2
import numpy as np
import pymupdf

from backend.engine import ocr_adapter
from backend.engine.document_parser import inspect_pdf


class _FakeEngine:
    """Returns a scripted reading per call; records the call arguments."""

    def __init__(self, readings):
        self.readings = list(readings)
        self.calls = []

    def __call__(self, path, **kwargs):
        self.calls.append(kwargs)
        words = self.readings.pop(0)
        return SimpleNamespace(word_results=[[
            (text, confidence, [[x, y], [x + 30, y], [x + 30, y + 10], [x, y + 10]])
            for text, confidence, x, y in words
        ]])


def _reading(confidence, y=20):
    return [(f"word{index}", confidence, 10 + index * 40, y) for index in range(8)]


def _image(tmp_path):
    path = tmp_path / "page.png"
    cv2.imwrite(str(path), np.full((200, 300, 3), 255, dtype=np.uint8))
    return path


def test_recognition_never_flips_single_lines(tmp_path):
    engine = _FakeEngine([_reading(0.97)])

    entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 0
    assert len(entries) == 8
    assert all(call.get("use_cls") is False for call in engine.calls)
    assert len(engine.calls) == 1  # a well-read page is read once


def test_poorly_read_page_is_tried_upside_down_and_the_better_reading_wins(tmp_path):
    engine = _FakeEngine([_reading(0.42), _reading(0.95, y=50)])

    entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 180
    assert len(engine.calls) == 2 and all(call.get("use_cls") is False for call in engine.calls)
    # Boxes are in the upright frame of the 300x200 render: read in the
    # turned image at y=50 and mapped through two 180-degree turns.
    assert all(abs(point[1] - 50.0) < 1e-6 or abs(point[1] - 60.0) < 1e-6 for e in entries for point in e["points"])


def test_turned_reading_must_be_clearly_better(tmp_path):
    engine = _FakeEngine([_reading(0.70), _reading(0.74)])

    _entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 0


def test_page_rotation_composes_with_perspective():
    turned = np.array(ocr_adapter._compose_page_rotation(None, 300, 200))
    assert np.allclose(turned @ [0, 0, 1], [299, 199, 1])
    assert np.allclose(turned @ [299, 199, 1], [0, 0, 1])
    shift = [[1.0, 0.0, 5.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    combined = np.array(ocr_adapter._compose_page_rotation(shift, 300, 200))
    assert np.allclose(combined @ [0, 0, 1], [294, 199, 1])


def test_unit_only_sub_labels_stay_in_two_line_headers():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    columns = [(45, ["No"]), (90, ["Sample", "ID"]), (180, ["Moisture", "(%)"]), (260, ["Ash", "(%)"]),
               (330, ["Density", "(g/cm3)"]), (430, ["Status"])]
    for x, parts in columns:
        for k, part in enumerate(parts):
            page.insert_text((x, 110 + k * 10), part, fontsize=8, fontname="hebo")
    page.draw_line((40, 98), (520, 98), width=0.8)
    page.draw_line((40, 126), (520, 126), width=0.8)
    for row in range(6):
        y = 140 + row * 16
        for x, value in zip([45, 90, 180, 260, 330, 430],
                            [str(row + 1), f"S-26-{300 + row}", f"{7 + row * 0.3:.1f}", f"{0.5 + row * 0.1:.2f}", "1.105", "Pass"]):
            page.insert_text((x, y), value, fontsize=8)
        page.draw_line((40, y + 5), (520, y + 5), width=0.3)

    table = inspect_pdf(doc.tobytes(), run_ocr=False)["pages"][0]["tables"][0]

    assert table["headers"] == ["No", "Sample (ID)", "Moisture (%)", "Ash (%)", "Density (g/cm3)", "Status"]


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


def test_letterhead_is_not_a_two_column_table():
    from backend.engine.table_extractor import _extract_geometry_tables, _word_runs_on_visual_baselines

    page = _WordsPage([
        (50.0, [("PT", 80, 92), ("CONTOH", 94, 140), ("SEJAHTERA", 142, 205), ("ABADI", 207, 240),
                ("LETTER", 480, 555)]),
        (62.0, [("Jl.", 80, 90), ("Contoh", 92, 120), ("Raya", 122, 140), ("No.", 142, 155), ("12,", 157, 168),
                ("Jakarta", 170, 198), ("No.", 470, 483), ("045/CSA/XI/2026", 485, 555)]),
    ])

    tables, _bottom = _extract_geometry_tables(page, _word_runs_on_visual_baselines(page), [])

    assert tables == []


def test_page_that_reads_almost_nothing_upright_is_turned_when_its_lines_vote_so(tmp_path):
    engine = _VotingEngine([[("alans", 0.35, 10, 10), ("01", 0.4, 60, 10)], _reading(0.96, y=50)],
                           [("180", 0.97)] * 6)

    entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 180 and len(entries) == 8


def test_blank_page_stays_upright_and_is_read_once(tmp_path):
    engine = _FakeEngine([[("x", 0.3, 10, 10)], [("y", 0.3, 10, 10)]])

    entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 0 and [e["text"] for e in entries] == ["x"] and len(engine.calls) == 1


class _VotingEngine(_FakeEngine):
    """Scripted readings plus a line classifier with scripted votes."""

    def __init__(self, readings, votes):
        super().__init__(readings)
        self.votes = votes

    def __call__(self, path, **kwargs):
        result = super().__call__(path, **kwargs)
        result.boxes = [[[10, 10 + i * 12], [210, 10 + i * 12], [210, 20 + i * 12], [10, 20 + i * 12]] for i in range(len(self.votes))]
        return result

    def crop_text_regions(self, image, boxes):
        return [image[:10, :10] for _ in boxes]

    def _load_cls_model(self):
        votes = self.votes
        return lambda crops: SimpleNamespace(cls_res=votes[:len(crops)])


def test_one_misjudged_header_word_never_turns_an_upright_page(tmp_path):
    votes = [("0", 0.99)] * 9 + [("180", 0.99)]           # one short bold word misjudged
    engine = _VotingEngine([_reading(0.62)], votes)        # mediocre reading, not a turned page

    _entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 0 and len(engine.calls) == 1


def test_majority_of_lines_upside_down_turns_the_page(tmp_path):
    votes = [("180", 0.98)] * 8 + [("0", 0.95)] * 2
    engine = _VotingEngine([_reading(0.91), _reading(0.97, y=50)], votes)   # garbage can read "confidently"

    _entries, rotation = ocr_adapter._recognize_upright_page(engine, _image(tmp_path), None, 300, 200)

    assert rotation == 180
