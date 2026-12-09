from __future__ import annotations

import gzip
import json
import time

import pymupdf

from backend.cache import document_result_cache as result_cache
from backend.cache.document_result_cache import (
    cleanup_document_result_cache,
    get_cached_document_result,
    save_document_result,
)
from backend.config.config import settings


def test_result_cache_is_session_scoped_compressed_and_does_not_store_pdf(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_RESULT_CACHE_DIR", str(tmp_path / "result-cache"))
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 96), "PRIVATE-TEST-DOCUMENT-CONTENT")
    pdf_bytes = document.tobytes()
    document.close()

    import hashlib
    document_hash = hashlib.sha256(pdf_bytes).hexdigest()
    extraction = {
        "pages": [{"page_number": 1, "native_text": "PRIVATE-TEST-DOCUMENT-CONTENT"}],
        "ocr_pages_failed": 0,
    }

    assert save_document_result("session-a-hash", document_hash, extraction, run_ocr=False)
    cached = get_cached_document_result("session-a-hash", document_hash, run_ocr=False)
    assert cached == extraction
    assert get_cached_document_result("session-b-hash", document_hash, run_ocr=False) is None

    root = settings.result_cache_dir
    data_files = list(root.glob("docuflow-result-*.json.gz"))
    meta_files = list(root.glob("docuflow-result-*.meta.json"))
    assert len(data_files) == len(meta_files) == 1
    with gzip.open(data_files[0], "rb") as handle:
        stored = handle.read()
    assert pdf_bytes not in stored
    assert b"%PDF-" not in stored
    assert json.loads(stored.decode("utf-8"))["result"] == extraction


def test_new_extraction_generation_does_not_reuse_previous_document_result(
    monkeypatch, tmp_path
):
    """A structural extraction revision must bypass results produced by older code."""
    import hashlib

    monkeypatch.setenv("DOCUFLOW_RESULT_CACHE_DIR", str(tmp_path / "result-cache"))
    document_hash = hashlib.sha256(b"same vendor document across extraction revisions").hexdigest()
    previous_result = {
        "pages": [{"page_number": 14, "tables": [{"rows": [["STALE-ROW-ORDER"]]}]}],
        "ocr_pages_failed": 0,
    }

    current_version = result_cache._CACHE_VERSION
    assert current_version >= 9
    monkeypatch.setattr(result_cache, "_CACHE_VERSION", current_version - 1)
    assert save_document_result("same-session", document_hash, previous_result, run_ocr=False)

    # The new extraction generation must calculate a different cache identity.
    monkeypatch.setattr(result_cache, "_CACHE_VERSION", current_version)
    assert get_cached_document_result("same-session", document_hash, run_ocr=False) is None

    # Maintenance removes the obsolete generation rather than retaining it indefinitely.
    summary = cleanup_document_result_cache()
    assert summary["removed"] == 1
    assert not list(settings.result_cache_dir.glob("docuflow-result-*.json.gz"))



def test_result_cache_cleanup_removes_idle_expired_entries(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_RESULT_CACHE_DIR", str(tmp_path / "result-cache"))
    import hashlib
    document_hash = hashlib.sha256(b"same input hash test").hexdigest()
    result = {"pages": [{"page_number": 1, "native_text": "CACHE-MARKER"}], "ocr_pages_failed": 0}
    assert save_document_result("session-expire", document_hash, result, run_ocr=False)

    root = settings.result_cache_dir
    meta_path = next(root.glob("docuflow-result-*.meta.json"))
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    metadata["last_accessed_at"] = time.time() - settings.result_cache_idle_ttl_seconds - 10
    meta_path.write_text(json.dumps(metadata), encoding="utf-8")

    summary = cleanup_document_result_cache()
    assert summary["removed"] == 1
    assert not list(root.glob("docuflow-result-*.json.gz"))
    assert not list(root.glob("docuflow-result-*.meta.json"))


def test_result_cache_refuses_failed_ocr_results(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUFLOW_RESULT_CACHE_DIR", str(tmp_path / "result-cache"))
    import hashlib
    document_hash = hashlib.sha256(b"failed OCR test").hexdigest()
    result = {"pages": [{"page_number": 1}], "ocr_pages_failed": 1}
    assert not save_document_result("session-fail", document_hash, result, run_ocr=True)
    assert not list(settings.result_cache_dir.glob("docuflow-result-*.json.gz"))


def test_same_browser_reupload_hits_full_result_cache_and_other_browser_does_not(browser_session_client_factory):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 96), "DOCUFLOW-REUSABLE-CACHE-MARKER")
    pdf_bytes = document.tobytes()
    document.close()

    client_a, csrf_a = browser_session_client_factory()
    first = client_a.post(
        "/api/documents/inspect?ocr=false",
        headers=csrf_a,
        files={"file": ("file-a.pdf", pdf_bytes, "application/pdf")},
        timeout=30,
    )
    assert first.status_code == 200, first.text
    assert first.json()["cache_hit"] is False
    assert "DOCUFLOW-REUSABLE-CACHE-MARKER" in first.json()["pages"][0]["native_text"]

    second = client_a.post(
        "/api/documents/inspect?ocr=false",
        headers=csrf_a,
        files={"file": ("renamed-file-a.pdf", pdf_bytes, "application/pdf")},
        timeout=30,
    )
    assert second.status_code == 200, second.text
    assert second.json()["cache_hit"] is True
    assert second.json()["filename"] == "renamed-file-a.pdf"

    client_b, csrf_b = browser_session_client_factory()
    other_session = client_b.post(
        "/api/documents/inspect?ocr=false",
        headers=csrf_b,
        files={"file": ("file-a.pdf", pdf_bytes, "application/pdf")},
        timeout=30,
    )
    assert other_session.status_code == 200, other_session.text
    assert other_session.json()["cache_hit"] is False


def test_old_page_ocr_cache_files_are_removed_but_other_files_are_untouched(monkeypatch, tmp_path):
    from backend.engine import ocr_adapter

    legacy = tmp_path / "legacy"
    current = tmp_path / "current"
    legacy.mkdir()
    old_cache = legacy / "docuflow-ocr-cache-obsolete.json"
    unrelated = legacy / "keep-me.txt"
    old_cache.write_text("{}", encoding="utf-8")
    unrelated.write_text("not a cache", encoding="utf-8")
    monkeypatch.setattr(ocr_adapter, "_LEGACY_OCR_CACHE_DIR", legacy)
    monkeypatch.setattr(ocr_adapter, "_OCR_CACHE_DIR", current)

    assert ocr_adapter.cleanup_legacy_ocr_cache() == 1
    assert not old_cache.exists()
    assert unrelated.read_text(encoding="utf-8") == "not a cache"
