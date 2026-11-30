"""Tests for the multi-variant header crop recognizer (model is mocked)."""
from __future__ import annotations

from types import SimpleNamespace

import pymupdf

from backend.engine import ocr_adapter


class _FakeRecognizer:
    def __init__(self, readings):
        self.readings = list(readings)
        self.images = []

    def recognize_txt(self, images):
        assert len(images) == 1
        image = images[0]
        self.images.append(image.copy())
        text, score = self.readings.pop(0)
        return SimpleNamespace(
            txts=[text] if text else [],
            scores=[score] if text else [],
        )


def _make_page():
    document = pymupdf.open()
    page = document.new_page(width=220, height=120)
    page.draw_rect(pymupdf.Rect(20, 20, 180, 56), color=(0, 0, 0), width=0.7)
    page.insert_text((29, 43), "Qty", fontsize=10, color=(0, 0, 0))
    return document, page


def test_header_crop_runs_multiple_preprocessing_variants_and_returns_evidence(monkeypatch):
    fake = _FakeRecognizer([
        ("Qty", 0.86),
        ("QTY", 0.83),
        ("Oty", 0.73),
        ("Qty", 0.88),
    ])
    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: fake)
    document, page = _make_page()
    try:
        result = ocr_adapter.recognize_ocr_header_crop(page, [22, 22, 178, 54])
    finally:
        document.close()

    assert result is not None
    assert result["text"] == "Qty"
    assert result["best_variant"] == "rule_removed_adaptive"
    assert len(result["variant_readings"]) == 4
    assert all(image.ndim == 3 and image.shape[2] == 3 for image in fake.images)
    assert all(image.shape[0] > 32 and image.shape[1] > 156 for image in fake.images)


def test_header_crop_stops_after_a_very_high_confidence_read(monkeypatch):
    fake = _FakeRecognizer([("Qty", 0.98)])
    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: fake)
    document, page = _make_page()
    try:
        result = ocr_adapter.recognize_ocr_header_crop(page, [22, 22, 178, 54])
    finally:
        document.close()

    assert result is not None
    assert result["text"] == "Qty"
    assert result["confidence"] == 0.98
    assert len(result["variant_readings"]) == 1
    assert result["best_variant"] == "grayscale"


def test_header_crop_rejects_invalid_geometry_without_running_engine(monkeypatch):
    def fail_engine():
        raise AssertionError("Engine must not be loaded for invalid crop geometry")

    monkeypatch.setattr(ocr_adapter, "_get_engine", fail_engine)
    document, page = _make_page()
    try:
        result = ocr_adapter.recognize_ocr_header_crop(page, [10, 10, 15, 12])
    finally:
        document.close()

    assert result is None
