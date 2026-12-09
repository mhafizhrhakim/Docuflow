from __future__ import annotations

import time
from types import SimpleNamespace

import pymupdf
import pytest

from backend.engine import document_parser, ocr_adapter
from backend.runtime.resource_scheduler import (
    AdaptiveSlotLimiter,
    ResourceSnapshot,
    scheduler,
)


def _snapshot(*, available_mb: int, cpu_percent: float = 100.0) -> ResourceSnapshot:
    return ResourceSnapshot(
        cpu_count=12,
        cpu_percent=cpu_percent,
        memory_total_mb=16_384,
        memory_available_mb=available_mb,
        cgroup_memory_limit_mb=None,
        sampled_at=time.monotonic(),
    )


def test_ocr_scheduler_preserves_memory_reserve_at_1536mb(monkeypatch):
    # On a 16 GB host the scheduler reserves about 1.6 GB for the OS and
    # competing workloads. 1.5 GB available must not be forced into OCR.
    monkeypatch.setattr(
        scheduler.monitor,
        "snapshot",
        lambda: _snapshot(available_mb=1_536, cpu_percent=100.0),
    )

    assert scheduler.ocr_target_capacity() == 0


def test_ocr_scheduler_still_blocks_when_free_memory_is_below_safety_floor(monkeypatch):
    monkeypatch.setattr(
        scheduler.monitor,
        "snapshot",
        lambda: _snapshot(available_mb=900, cpu_percent=20.0),
    )

    assert scheduler.ocr_target_capacity() == 0



def test_ocr_capacity_respects_legacy_low_available_memory_case(monkeypatch):
    # Regression: the existing project test expects zero at 1 GB free when
    # the 10% system reserve is larger than available memory.
    monkeypatch.setattr(
        scheduler.monitor,
        "snapshot",
        lambda: _snapshot(available_mb=1_024, cpu_percent=0.0),
    )
    assert scheduler.ocr_target_capacity() == 0


def test_live_memory_pressure_reduces_and_restores_ocr_capacity(monkeypatch):
    current = {"available": 8_192}
    monkeypatch.setattr(
        scheduler.monitor,
        "snapshot",
        lambda: _snapshot(available_mb=current["available"], cpu_percent=0.0),
    )
    roomy = scheduler.ocr_target_capacity()
    current["available"] = 1_024
    pressured = scheduler.ocr_target_capacity()
    current["available"] = 8_192
    restored = scheduler.ocr_target_capacity()
    assert roomy == 6
    assert pressured == 0
    assert restored == roomy



def test_ocr_capacity_respects_low_available_memory(monkeypatch):
    # Mirrors the existing project regression test that failed after v3.2.
    from backend.runtime import resource_scheduler as module
    local_scheduler = module.AdaptiveResourceScheduler()
    monkeypatch.setattr(
        local_scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16_384,
            memory_available_mb=1_024,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    assert local_scheduler.ocr_target_capacity() == 0


def test_live_memory_pressure_reduces_and_restores_ocr_capacity(monkeypatch):
    # Mirrors the existing project regression test with the same 8-core and
    # 16 GB resource snapshot: 4 slots -> 0 under pressure -> 4 on recovery.
    from backend.runtime import resource_scheduler as module
    local_scheduler = module.AdaptiveResourceScheduler()
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    current = {"available": 8_192}
    monkeypatch.setattr(
        local_scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16_384,
            memory_available_mb=current["available"],
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    roomy_capacity = local_scheduler.ocr_target_capacity()
    current["available"] = 1_024
    pressured_capacity = local_scheduler.ocr_target_capacity()
    current["available"] = 8_192
    restored_capacity = local_scheduler.ocr_target_capacity()
    assert roomy_capacity == 4
    assert pressured_capacity == 0
    assert restored_capacity == 4


def test_slot_limiter_times_out_and_removes_its_fifo_ticket():
    limiter = AdaptiveSlotLimiter("ocr-test", lambda: 0)

    with pytest.raises(TimeoutError):
        limiter.acquire(timeout_seconds=0.03)

    assert limiter.status()["waiting"] == 0
    assert limiter.status()["active"] == 0


def test_ocr_gate_does_not_repeat_full_wait_after_slot_timeout(monkeypatch):
    capacity = {"value": 0}
    limiter = AdaptiveSlotLimiter("ocr-gate-test", lambda: capacity["value"])
    gate = ocr_adapter._AdaptiveOCRInferenceGate()
    monkeypatch.setattr(scheduler, "ocr_limiter", limiter)
    monkeypatch.setattr(
        ocr_adapter, "settings",
        SimpleNamespace(ocr_slot_wait_timeout_seconds=0.03),
    )

    with pytest.raises(TimeoutError):
        with gate:
            pass

    started = time.perf_counter()
    with pytest.raises(TimeoutError):
        with gate:
            pass
    assert time.perf_counter() - started < 0.02

    capacity["value"] = 1
    with gate:
        assert limiter.status()["active"] == 1
    assert limiter.status()["active"] == 0


class _FakeLimiter:
    def __enter__(self):
        return 0.0

    def __exit__(self, *_args):
        return None


class _FakeRecognizerEngine:
    def __init__(self, text: str, confidence: float):
        self.text = text
        self.confidence = confidence
        self.calls = 0

    def recognize_txt(self, _images):
        self.calls += 1
        return SimpleNamespace(
            txts=[self.text],
            scores=[self.confidence],
        )


def _run_header_crop(monkeypatch, text: str, expected_text: str) -> _FakeRecognizerEngine:
    engine = _FakeRecognizerEngine(text, 0.92)
    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: engine)
    monkeypatch.setattr(scheduler, "ocr_limiter", _FakeLimiter())

    document = pymupdf.open()
    try:
        page = document.new_page(width=595, height=842)
        result = ocr_adapter.recognize_ocr_header_crop(
            page,
            [40, 50, 240, 70],
            expected_text=expected_text,
        )
        assert result is not None
        return engine
    finally:
        document.close()


def test_header_crop_stops_after_first_variant_when_existing_header_matches(monkeypatch):
    engine = _run_header_crop(monkeypatch, "DESCRIPTION", "Description")

    assert engine.calls == 1


def test_header_crop_keeps_multi_variant_path_when_existing_header_differs(monkeypatch):
    engine = _run_header_crop(monkeypatch, "DESCRIPTION", "ITEM")

    assert engine.calls == 4


def test_document_stops_requeueing_pages_after_ocr_slot_timeout(monkeypatch):
    document = pymupdf.open()
    try:
        for _ in range(3):
            page = document.new_page(width=300, height=420)
            pixmap = pymupdf.Pixmap(
                pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420)
            )
            pixmap.clear_with(255)
            page.insert_image(page.rect, pixmap=pixmap)
        pdf_bytes = document.tobytes()
    finally:
        document.close()

    calls = {"inference": 0, "prepare": 0}
    monkeypatch.setattr(document_parser, "ocr_dependencies_available", lambda: True)
    monkeypatch.setattr(document_parser, "inspect_with_pdfjs", lambda *_a, **_k: None)
    monkeypatch.setattr(document_parser, "resolve_ocr_dpi", lambda *_a, **_k: 150)

    def prepare(_page, **_kwargs):
        calls["prepare"] += 1
        return {
            "page_number": calls["prepare"], "render_elapsed": 0.01,
            "table_image_bytes": None, "temp_path": None,
            "cache_hit": False, "deskew_angle": 0.0, "dpi": 150,
            "image_width": 300, "image_height": 420,
        }

    def infer(_prepared):
        calls["inference"] += 1
        raise TimeoutError("Waktu tunggu slot ocr melewati 45 detik")

    monkeypatch.setattr(document_parser, "prepare_ocr_page", prepare)
    monkeypatch.setattr(document_parser, "infer_prepared_ocr", infer)
    monkeypatch.setattr(document_parser, "discard_prepared_ocr", lambda _prepared: None)
    monkeypatch.setattr(document_parser.scheduler, "active_document_count", lambda: 1)
    monkeypatch.setattr(document_parser.scheduler, "page_worker_budget", lambda: 0)
    monkeypatch.setattr(document_parser.scheduler, "ocr_capacity_ceiling", lambda: 1)
    monkeypatch.setattr(
        document_parser.scheduler, "snapshot",
        lambda: _snapshot(available_mb=900, cpu_percent=25.0),
    )
    monkeypatch.setattr(
        document_parser, "extract_tables_from_page",
        lambda _page, timing_metrics=None: {
            "status": "no_tables", "tables": [], "source_table_count": 0,
            "metadata_items": [], "document_metadata_table": None,
            "summary_items": [], "methods_attempted": [], "methods_failed": [],
        },
    )

    result = document_parser.inspect_pdf(pdf_bytes, run_ocr=True)

    assert calls["prepare"] == 1
    assert calls["inference"] == 1
    assert result["scanned_pages_ocr_failed"] == 3
