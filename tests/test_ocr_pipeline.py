"""Tests for the OCR-pending flow, OCR failure reporting and health status."""
from pathlib import Path
from types import SimpleNamespace
import importlib.util
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pymupdf
import pytest
import httpx

from backend.engine import document_parser, ocr_adapter

RAPIDOCR_RUNTIME_AVAILABLE = bool(
    importlib.util.find_spec("rapidocr") and importlib.util.find_spec("onnxruntime")
)


def test_resolve_ocr_dpi_uses_embedded_scan_resolution_with_a_safe_cap():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1548, 2189))
    pixmap.clear_with(255)
    page.insert_image(page.rect, pixmap=pixmap)

    native_dpi = ocr_adapter.resolve_ocr_dpi(page, default_dpi=150)
    capped_dpi = ocr_adapter.resolve_ocr_dpi(page, default_dpi=150, max_dpi=180)

    assert 185 <= native_dpi <= 189
    assert capped_dpi == 180
    document.close()


def test_resolve_ocr_dpi_keeps_default_for_vector_only_pages():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 100), "Digital page")

    assert ocr_adapter.resolve_ocr_dpi(page, default_dpi=150) == 150
    document.close()


def test_raw_ocr_result_retains_punctuation_decimals_long_text_and_confidence():
    result = SimpleNamespace(word_results=[[
        ("O-ring", 0.96, [[0, 0], [30, 0], [30, 10], [0, 10]]),
        (" / ", 0.82, [[32, 0], [36, 0], [36, 10], [32, 10]]),
        ("type-B", 0.94, [[38, 0], [64, 0], [64, 10], [38, 10]]),
        ("0.75", 0.99, [[66, 0], [84, 0], [84, 10], [66, 10]]),
        ("DIN-912, M8/1.25; stainless-steel replacement assembly", 0.91,
         [[86, 0], [220, 0], [220, 10], [86, 10]]),
    ]])

    entries = ocr_adapter._entries_from_result(result)

    assert [entry["text"] for entry in entries] == [
        "O-ring", "/", "type-B", "0.75",
        "DIN-912, M8/1.25; stainless-steel replacement assembly",
    ]
    assert [entry["confidence"] for entry in entries] == [0.96, 0.82, 0.94, 0.99, 0.91]
    assert entries[1]["points"] == [(32.0, 0.0), (36.0, 0.0), (36.0, 10.0), (32.0, 10.0)]
    assert entries[1]["text"] == "/"
    assert entries[1]["raw_text"] == " / "


def _sample_pdf() -> bytes:
    """Page 1: digital text. Page 2: full-page image without text (a scan)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Digital page with real text")
    scan = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420))
    pix.clear_with(255)
    scan.insert_image(scan.rect, pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def _mixed_pdf_with_raster_text() -> bytes:
    """Create a mixed PDF whose second page has visible text only as pixels."""
    source = pymupdf.open()
    source_page = source.new_page(width=300, height=420)
    source_page.insert_text((30, 70), "SCANNED ITEM 5 EA", fontsize=24)
    raster = source_page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)

    document = pymupdf.open()
    digital = document.new_page(width=300, height=420)
    digital.insert_text((30, 70), "NATIVE DIGITAL PAGE")
    scan = document.new_page(width=300, height=420)
    scan.insert_image(scan.rect, pixmap=raster)
    result = document.tobytes()
    source.close()
    document.close()
    return result


def test_run_ocr_false_returns_pending_without_running_ocr(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("OCR must not run when run_ocr=False")

    monkeypatch.setattr(document_parser, "run_ocr_for_page", boom)
    result = document_parser.inspect_pdf(_sample_pdf(), run_ocr=False)

    scan = result["pages"][1]
    digital = result["pages"][0]
    assert digital["has_extractable_text"] is True
    assert digital["source_candidate"] == "digital_candidate"
    assert scan["source_candidate"] == "scan_candidate"
    assert scan["table_extraction_status"] == "ocr_pending"
    assert scan["ocr_applied"] is False
    assert scan["native_text_trusted"] is False
    assert result["scanned_pages_waiting_for_ocr"] == 1
    assert result["ocr_status"] == "pending"
    assert result["pages"][0]["table_extraction_status"] != "ocr_pending"


def _scan_only_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=300, height=420)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420))
    pix.clear_with(255)
    page.insert_image(page.rect, pixmap=pix)
    data = document.tobytes()
    document.close()
    return data


def test_scan_only_document_skips_pdfjs_operator_list_inspection(monkeypatch):
    calls = []

    def text_only_pdfjs(_pdf_bytes, *, page_numbers, progress_callback):
        calls.append(list(page_numbers))
        assert page_numbers == []  # no image-heavy scan page gets an operator list
        progress_callback(1, 1, 1)
        return ([{
            "page_number": 1, "text_items": [], "rectangles": [],
            "operators_skipped": True,
        }], 0.01)

    monkeypatch.setattr(document_parser, "inspect_with_pdfjs", text_only_pdfjs)
    progress = []
    result = document_parser.inspect_pdf(
        _scan_only_pdf(), run_ocr=False, progress_callback=progress.append,
    )

    assert calls == [[]]
    assert result["page_count"] == 1
    assert result["pages"][0]["source_candidate"] == "scan_candidate"
    assert result["pages"][0]["table_extraction_status"] == "ocr_pending"
    assert any(item["phase"] == "classifying_page" and item.get("progress_percent", 0) > 0 for item in progress)
    native_events = [item for item in progress if item["phase"] == "native_analysis"]
    assert native_events and native_events[-1]["progress_percent"] > 0


def test_mixed_document_runs_pdfjs_only_for_native_pages_and_reports_page_progress(monkeypatch):
    calls = []

    def fake_pdfjs(_pdf_bytes, *, page_numbers, progress_callback):
        calls.append(list(page_numbers))
        assert page_numbers == [1]
        progress_callback(1, 1, 1)
        return ([
            {"page_number": 1, "text_items": [], "rectangles": []},
            {"page_number": 2, "skipped": True},
        ], 0.01)

    monkeypatch.setattr(document_parser, "inspect_with_pdfjs", fake_pdfjs)
    progress = []
    result = document_parser.inspect_pdf(
        _sample_pdf(), run_ocr=False, progress_callback=progress.append,
    )

    assert calls == [[1]]
    native_events = [item for item in progress if item["phase"] == "native_analysis"]
    assert native_events
    assert native_events[-1]["current_page"] == 1
    assert native_events[-1]["progress_percent"] > 0
    assert result["pages"][1]["table_extraction_status"] == "ocr_pending"


def test_inspect_progress_counts_completed_pages_and_does_not_expose_page_text():
    progress = []
    result = document_parser.inspect_pdf(
        _sample_pdf(),
        run_ocr=False,
        progress_callback=progress.append,
    )

    assert result["page_count"] == 2
    assert progress[0]["phase"] == "reading_pdf"
    assert any(
        item["phase"] == "extracting_page"
        and item["completed_pages"] == 1
        and item["total_pages"] == 2
        for item in progress
    )
    assert progress[-2]["phase"] == "validating_tables"
    assert progress[-1]["status"] == "completed"
    assert progress[-1]["completed_pages"] == progress[-1]["total_pages"] == 2
    assert all("native_text" not in item and "tables" not in item for item in progress)


def test_single_pdf_runs_independent_scan_page_inference_concurrently(monkeypatch):
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page()
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420))
        pix.clear_with(255)
        page.insert_image(page.rect, pixmap=pix)
    pdf_bytes = doc.tobytes()
    doc.close()

    active = 0
    max_active = 0
    active_lock = threading.Lock()
    rendezvous = threading.Barrier(2)

    monkeypatch.setattr(document_parser, "ocr_dependencies_available", lambda: True)
    monkeypatch.setattr(
        document_parser, "prepare_ocr_page",
        lambda page, **kwargs: {
            "page_number": page.number + 1, "render_elapsed": 0.01,
            "table_image_bytes": None, "temp_path": None,
            "cache_hit": False, "deskew_angle": 0.0, "dpi": 150,
        },
    )

    def infer(prepared):
        nonlocal active, max_active
        with active_lock:
            active += 1
            max_active = max(max_active, active)
        try:
            rendezvous.wait(timeout=5)
            time.sleep(0.02)
            return {
                "entries": [], "image_width": 1, "image_height": 1,
                "elapsed": 0.02, "cache_hit": False,
            }
        finally:
            with active_lock:
                active -= 1

    monkeypatch.setattr(document_parser, "infer_prepared_ocr", infer)
    monkeypatch.setattr(document_parser, "discard_prepared_ocr", lambda prepared: None)
    monkeypatch.setattr(
        document_parser, "build_ocr_page_proxy",
        lambda page, prepared, result: SimpleNamespace(
            rect=page.rect, render_elapsed_seconds=prepared["render_elapsed"],
            ocr_cache_hit=result["cache_hit"], deskew_angle_degrees=0.0,
            ocr_word_count=0, ocr_elapsed_seconds=result["elapsed"],
            ocr_inference_elapsed_seconds=result["elapsed"],
        ),
    )
    monkeypatch.setattr(
        document_parser, "extract_tables_from_page",
        lambda page, timing_metrics=None: {
            "status": "no_tables", "tables": [], "source_table_count": 0,
            "metadata_items": [], "document_metadata_table": None,
            "summary_items": [], "methods_attempted": [], "methods_failed": [],
        },
    )

    progress = []
    result = document_parser.inspect_pdf(pdf_bytes, run_ocr=True, progress_callback=progress.append)

    assert max_active == 2
    assert result["ocr_pages_completed"] == 2
    assert [page["page_number"] for page in result["pages"]] == [1, 2]
    assert all(page["ocr_applied"] for page in result["pages"])
    ocr_progress = [item for item in progress if item["phase"] == "ocr_inference"]
    assert any(item.get("ocr_pages_processed") == 1 for item in ocr_progress)
    assert all(0 < item["progress_percent"] < 100 for item in ocr_progress if "progress_percent" in item)
    assert progress[-1]["progress_percent"] == 100
    assert progress[-1]["work_units_completed"] == progress[-1]["work_units_total"]


def test_missing_ocr_packages_gives_clear_error(monkeypatch):
    monkeypatch.setattr(document_parser, "ocr_dependencies_available", lambda: False)
    result = document_parser.inspect_pdf(_sample_pdf(), run_ocr=True)

    scan = result["pages"][1]
    assert scan["table_extraction_status"] == "ocr_failed"
    assert "rapidocr" in scan["ocr_error"]
    assert result["ocr_status"] == "partial_failure"


@pytest.mark.skipif(not RAPIDOCR_RUNTIME_AVAILABLE, reason="RapidOCR + ONNX Runtime are not installed")
def test_engine_load_failure_is_cached_not_retried(monkeypatch):
    import rapidocr

    calls = {"n": 0}

    def failing_engine(*_a, **_k):
        calls["n"] += 1
        raise OSError("download blocked")

    monkeypatch.setattr(rapidocr, "RapidOCR", failing_engine)
    monkeypatch.setattr(ocr_adapter, "_ENGINE", None)
    monkeypatch.setattr(ocr_adapter, "_ENGINE_FAILURE", None)

    with pytest.raises(RuntimeError, match="Model OCR gagal dimuat"):
        ocr_adapter._get_engine()
    with pytest.raises(RuntimeError, match="Model OCR gagal dimuat"):
        ocr_adapter._get_engine()
    assert calls["n"] == 1  # second call used the cached failure


@pytest.mark.skipif(not RAPIDOCR_RUNTIME_AVAILABLE, reason="RapidOCR + ONNX Runtime are not installed")
def test_engine_uses_bounded_onnx_cpu_thread_settings(monkeypatch):
    import rapidocr

    from backend.config.config import settings

    captured = {}
    engine = object()

    def fake_engine(*, params):
        captured.update(params)
        return engine

    monkeypatch.setattr(rapidocr, "RapidOCR", fake_engine)
    monkeypatch.setattr(ocr_adapter, "_ENGINE", None)
    monkeypatch.setattr(ocr_adapter, "_ENGINE_FAILURE", None)

    assert ocr_adapter._get_engine() is engine
    assert captured["EngineConfig.onnxruntime.intra_op_num_threads"] == (
        settings.ocr_intra_op_threads
    )
    assert captured["EngineConfig.onnxruntime.inter_op_num_threads"] == 1


def test_warmup_never_raises_and_reports_failure(monkeypatch):
    def broken():
        raise RuntimeError("no models")

    monkeypatch.setattr(ocr_adapter, "_ENGINE", None)
    monkeypatch.setattr(ocr_adapter, "_WARMUP", {"state": "idle", "error": None, "seconds": None})
    monkeypatch.setattr(ocr_adapter, "_get_engine", broken)
    state = ocr_adapter.warmup_engine()
    assert state["state"] == "failed"
    assert "no models" in state["error"]


def test_warmup_initializes_all_lazy_ocr_sessions_once(monkeypatch):
    calls = []
    engine = SimpleNamespace(
        _load_det_model=lambda: calls.append("det"),
        _load_cls_model=lambda: calls.append("cls"),
        _load_rec_model=lambda: calls.append("rec"),
    )
    monkeypatch.setattr(ocr_adapter, "_WARMUP", {"state": "idle", "error": None, "seconds": None})
    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: engine)

    first = ocr_adapter.warmup_engine()
    second = ocr_adapter.warmup_engine()

    assert first["state"] == second["state"] == "ready"
    assert calls == ["det", "cls", "rec"]


@pytest.mark.parametrize("fail_inference", [False, True])
def test_ocr_temporary_image_is_removed_after_success_or_failure(monkeypatch, fail_inference):
    captured = {}

    def engine(image_path, *, return_word_box, **_options):
        captured["path"] = Path(image_path)
        assert captured["path"].is_file()
        assert return_word_box is True
        if fail_inference:
            raise RuntimeError("synthetic inference failure")
        return SimpleNamespace(word_results=[[
            ("word", 0.99, [[10, 10], [50, 10], [50, 30], [10, 30]])
        ]])

    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: engine)
    document = pymupdf.open()
    try:
        page = document.new_page()
        if fail_inference:
            with pytest.raises(RuntimeError, match="synthetic inference failure"):
                ocr_adapter.run_ocr_for_page(page, dpi=72)
        else:
            result = ocr_adapter.run_ocr_for_page(page, dpi=72)
            assert result.get_text("text") == "word"
    finally:
        document.close()

    assert captured["path"].exists() is False


def test_run_ocr_allows_two_calls_and_queues_a_third(monkeypatch):
    active = 0
    maximum = 0
    lock = threading.Lock()
    two_started = threading.Event()
    release = threading.Event()

    def engine(_image_path, *, return_word_box, **_options):
        nonlocal active, maximum
        assert return_word_box is True
        with lock:
            active += 1
            maximum = max(maximum, active)
            if active == 2:
                two_started.set()
        try:
            assert release.wait(timeout=3)
            return SimpleNamespace(word_results=[[
                ("word", 0.99, [[10, 10], [50, 10], [50, 30], [10, 30]])
            ]])
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: engine)
    documents = [pymupdf.open() for _ in range(3)]
    pages = [document.new_page() for document in documents]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(ocr_adapter.run_ocr_for_page, page, 72) for page in pages]
        try:
            assert two_started.wait(timeout=2)
            assert maximum == 2
        finally:
            release.set()
        results = [future.result(timeout=5) for future in futures]
    for document in documents:
        document.close()

    assert maximum == 2
    assert all(result.get_text("text") == "word" for result in results)


def test_ocr_raw_cache_skips_render_and_inference_for_same_pdf_page(monkeypatch, tmp_path):
    calls = {"inference": 0}

    class ObservedLock:
        active = False

        def __enter__(self):
            assert self.active is False
            self.active = True

        def __exit__(self, *_args):
            self.active = False

    inference_semaphore = ObservedLock()

    def engine(image_path, *, return_word_box, **_options):
        calls["inference"] += 1
        assert inference_semaphore.active is True
        assert Path(image_path).is_file()
        assert return_word_box is True
        return SimpleNamespace(word_results=[[
            ("cached word", 0.97, [[10, 10], [60, 10], [60, 30], [10, 30]])
        ]])

    def load_engine():
        assert inference_semaphore.active is False
        return engine

    monkeypatch.setattr(ocr_adapter, "_OCR_CACHE_DIR", tmp_path / "ocr-cache")
    monkeypatch.setattr(ocr_adapter, "_OCR_INFERENCE_SEMAPHORE", inference_semaphore)
    monkeypatch.setattr(ocr_adapter, "_get_engine", load_engine)
    source = pymupdf.open()
    page = source.new_page()
    first = ocr_adapter.run_ocr_for_page(
        page, dpi=72, cache_key="same-document-digest", page_number=1
    )
    second = ocr_adapter.run_ocr_for_page(
        page, dpi=72, cache_key="same-document-digest", page_number=1
    )
    source.close()

    assert calls["inference"] == 1
    assert first.ocr_cache_hit is False
    assert second.ocr_cache_hit is True
    assert second.render_elapsed_seconds == 0
    assert second.get_text("text") == "cached word"
    assert first.items[0]["raw_text"] == second.items[0]["raw_text"] == "cached word"


def test_ocr_cache_key_separates_pages_and_dpi(monkeypatch, tmp_path):
    calls = {"inference": 0}

    def engine(_image_path, *, return_word_box, **_options):
        calls["inference"] += 1
        return SimpleNamespace(word_results=[[
            ("page text", 0.9, [[10, 10], [50, 10], [50, 30], [10, 30]])
        ]])

    monkeypatch.setattr(ocr_adapter, "_OCR_CACHE_DIR", tmp_path / "ocr-cache")
    monkeypatch.setattr(ocr_adapter, "_get_engine", lambda: engine)
    source = pymupdf.open()
    page = source.new_page()
    for number, dpi in [(1, 72), (2, 72), (1, 150)]:
        ocr_adapter.run_ocr_for_page(
            page, dpi=dpi, cache_key="same-document-digest", page_number=number
        )
    source.close()

    assert calls["inference"] == 3


def test_endpoint_ocr_flag_and_health(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/inspect?ocr=false",
        headers=csrf,
        files={"file": ("sample.pdf", _sample_pdf(), "application/pdf")},
        timeout=30,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ocr_requested"] is False
    assert body["pages"][1]["table_extraction_status"] == "ocr_pending"

    health = httpx.get(f"{live_http_server}/api/health", timeout=5).json()
    assert health["status"] == "ok"
    assert "dependencies_installed" in health["ocr"]


@pytest.mark.skipif(not RAPIDOCR_RUNTIME_AVAILABLE, reason="RapidOCR + ONNX Runtime are not installed")
def test_endpoint_ocr_upload_processes_mixed_pdf_without_application_login(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/inspect?ocr=true",
        headers=csrf,
        files={"file": ("mixed-smoke.pdf", _mixed_pdf_with_raster_text(), "application/pdf")},
        timeout=90,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ocr_requested"] is True
    assert body["page_count"] == 2
    assert body["pages"][0]["has_extractable_text"] is True
    assert body["pages"][1]["source_candidate"] == "scan_candidate"
    assert body["pages"][1]["ocr_applied"] is True
    assert body["pages"][1]["ocr_word_count"] > 0


def test_progress_id_is_registered_before_polling_and_unknown_ids_stay_private(
    live_http_server, browser_session_client_factory,
):
    client, csrf = browser_session_client_factory()
    other_client, _other_csrf = browser_session_client_factory()
    progress_id = uuid4()

    unknown = client.get(f"/api/documents/inspect/progress/{progress_id}", timeout=5)
    assert unknown.status_code == 404

    started = client.post(
        f"/api/documents/inspect/progress/{progress_id}/start",
        headers=csrf, timeout=5,
    )
    assert started.status_code == 200, started.text
    assert started.headers["cache-control"] == "no-store"
    assert started.json() == {
        "phase": "starting",
        "status": "waiting",
        "completed_pages": 0,
        "total_pages": None,
        "current_page": None,
        "failed_pages": 0,
        "cache_hit": False,
    }

    own_progress = client.get(f"/api/documents/inspect/progress/{progress_id}", timeout=5)
    assert own_progress.status_code == 200
    hidden = other_client.get(f"/api/documents/inspect/progress/{progress_id}", timeout=5)
    assert hidden.status_code == 404


def test_endpoint_reports_page_progress_without_document_content(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    progress_id = uuid4()
    response = client.post(
        f"/api/documents/inspect?ocr=false&progress_id={progress_id}",
        headers=csrf,
        files={"file": ("progress-sample.pdf", _sample_pdf(), "application/pdf")},
        timeout=30,
    )
    assert response.status_code == 200

    progress_response = client.get(
        f"/api/documents/inspect/progress/{progress_id}", timeout=5
    )
    assert progress_response.status_code == 200
    assert progress_response.headers["cache-control"] == "no-store"
    progress = progress_response.json()
    assert progress["status"] == "completed"
    assert progress["phase"] == "completed"
    assert progress["completed_pages"] == progress["total_pages"] == 2
    assert progress["failed_pages"] == 0
    assert "pages" not in progress
    assert "native_text" not in progress


def test_invalid_pdf_upload_sets_failed_progress(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    progress_id = uuid4()
    response = client.post(
        f"/api/documents/inspect?ocr=false&progress_id={progress_id}",
        headers=csrf,
        files={"file": ("broken.pdf", b"not a pdf", "application/pdf")},
        timeout=30,
    )
    assert response.status_code == 400
    assert "PDF" in response.json()["detail"]

    progress = client.get(
        f"/api/documents/inspect/progress/{progress_id}", timeout=5
    )
    assert progress.status_code == 200
    assert progress.json()["status"] == "failed"
    assert progress.json()["phase"] == "failed"
    assert progress.json()["failed_pages"] == 1
