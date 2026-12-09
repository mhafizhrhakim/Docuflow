"""Background inspection jobs: 202 upload, progress polling, result fetch."""
from __future__ import annotations

import time
from uuid import uuid4

import pymupdf

from backend.config.config import settings


def _pdf(pages: int = 1, marker: str = "Invoice") -> bytes:
    document = pymupdf.open()
    for index in range(pages):
        page = document.new_page()
        page.insert_text((72, 96), f"{marker} page {index + 1}")
    try:
        return document.tobytes()
    finally:
        document.close()


def _wait_for_terminal(client, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        progress = client.get(f"/api/documents/inspect/progress/{job_id}")
        assert progress.status_code == 200, progress.text
        payload = progress.json()
        if payload.get("status") in {"completed", "partial_failure", "failed"}:
            return payload
        time.sleep(0.1)
    raise AssertionError("background job did not finish")


def _upload(client, csrf, pdf_bytes: bytes, job_id: str, name: str = "doc.pdf"):
    start = client.post(f"/api/documents/inspect/progress/{job_id}/start", headers=csrf)
    assert start.status_code == 200, start.text
    return client.post(
        f"/api/documents/inspect?ocr=false&async_job=true&progress_id={job_id}",
        files={"file": (name, pdf_bytes, "application/pdf")},
        headers=csrf,
    )


def test_async_upload_returns_immediately_and_result_is_fetchable(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    job_id = str(uuid4())
    response = _upload(client, csrf, _pdf(2, marker=f"async-{job_id[:8]}"), job_id)
    assert response.status_code == 202, response.text
    assert response.json()["job_id"] == job_id

    progress = _wait_for_terminal(client, job_id)
    assert progress["status"] == "completed"
    # "completed" must mean the result is already fetchable.
    result = client.get(f"/api/documents/inspect/jobs/{job_id}/result")
    assert result.status_code == 200, result.text
    payload = result.json()
    assert payload["filename"] == "doc.pdf"
    assert len(payload["pages"]) == 2


def test_async_failure_is_reported_with_its_reason(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    job_id = str(uuid4())
    response = _upload(client, csrf, b"%PDF-1.4 not really a pdf", job_id, name="broken.pdf")
    assert response.status_code == 202, response.text
    assert _wait_for_terminal(client, job_id)["status"] == "failed"
    result = client.get(f"/api/documents/inspect/jobs/{job_id}/result")
    assert result.status_code == 400
    assert "PDF" in result.json()["detail"]


def test_page_limit_is_enforced():
    import pytest

    from backend.engine.document_parser import inspect_pdf

    original = settings.max_pdf_pages
    object.__setattr__(settings, "max_pdf_pages", 2)
    try:
        with pytest.raises(ValueError, match="MAX_PDF_PAGES"):
            inspect_pdf(_pdf(3), run_ocr=False)
        assert len(inspect_pdf(_pdf(2), run_ocr=False)["pages"]) == 2
    finally:
        object.__setattr__(settings, "max_pdf_pages", original)


def test_other_sessions_cannot_read_a_job_result(browser_session_client_factory):
    owner, csrf = browser_session_client_factory()
    job_id = str(uuid4())
    assert _upload(owner, csrf, _pdf(1, marker="private"), job_id).status_code == 202
    _wait_for_terminal(owner, job_id)
    other, _ = browser_session_client_factory()
    assert other.get(f"/api/documents/inspect/jobs/{job_id}/result").status_code == 404


def test_waiting_uploads_show_their_place_in_line(monkeypatch):
    """v2.16: no cap on waiting jobs; each one reports queue_position until it runs."""
    import threading

    from fastapi.testclient import TestClient

    from backend.api.routes import documents
    from backend.main import app
    from backend.runtime import job_queue

    gate = threading.Event()
    real_inspect = documents.inspect_pdf
    started = threading.Event()

    def held_inspect(*args, **kwargs):
        started.set()
        assert gate.wait(timeout=20)
        return real_inspect(*args, **kwargs)

    # In-process server; one document at a time so the others visibly wait.
    monkeypatch.setattr(documents, "inspect_pdf", held_inspect)
    monkeypatch.setattr(documents.scheduler.inspection_limiter, "capacity_provider", lambda: 1)
    jobs = [str(uuid4()) for _ in range(3)]
    with TestClient(app) as client:
        session = client.get("/api/session")
        assert session.status_code == 200, session.text
        csrf = {"X-DocuFlow-CSRF": session.json()["csrf_token"]}
        try:
            for index, job_id in enumerate(jobs):
                response = _upload(client, csrf, _pdf(1, marker=f"queue-{index}-{job_id[:8]}"), job_id)
                assert response.status_code == 202, response.text
                if index == 0:
                    assert started.wait(timeout=10)
            deadline = time.monotonic() + 10
            positions = []
            while time.monotonic() < deadline:
                positions = [
                    client.get(f"/api/documents/inspect/progress/{job_id}").json().get("queue_position")
                    for job_id in jobs[1:]
                ]
                if positions == [1, 2]:
                    break
                time.sleep(0.05)
            assert positions == [1, 2]
            assert job_queue.queue_position(jobs[1]) == 1
        finally:
            gate.set()
        for job_id in jobs:
            assert _wait_for_terminal(client, job_id)["status"] == "completed"
            assert client.get(f"/api/documents/inspect/jobs/{job_id}/result").status_code == 200
    assert job_queue.snapshot() == {"running": 0, "waiting": 0}


def test_digital_pages_are_fetchable_before_the_job_finishes(monkeypatch, tmp_path):
    """v2.23: the job publishes digital pages (partial) while OCR still runs."""
    import threading

    from backend.api.routes import documents
    from backend.cache.job_results import load_job_result
    from backend.sessions.store import (
        create_inspection_job,
        get_inspection_progress,
        get_or_create_browser_session,
        initialize_database,
    )

    initialize_database()
    _token, session, _created = get_or_create_browser_session(None)
    owner = session.session_hash
    job_id = str(uuid4())
    create_inspection_job(job_id, owner, job_ttl_seconds=600)
    release = threading.Event()

    def fake_inspect(pdf_bytes, *, run_ocr, progress_callback=None, cache_namespace=None, partial_callback=None):
        partial_callback({"partial": True, "page_count": 2, "pending_scan_pages": [2], "pages": [
            {"page_number": 1, "table_extraction_status": "table_found", "tables": []},
            {"page_number": 2, "table_extraction_status": "ocr_processing", "tables": []},
        ]})
        assert release.wait(20), "test did not see the partial result"
        return {"page_count": 2, "pages": [
            {"page_number": 1, "table_extraction_status": "table_found", "tables": []},
            {"page_number": 2, "table_extraction_status": "table_found", "tables": []},
        ]}

    monkeypatch.setattr(documents, "inspect_pdf", fake_inspect)
    staged = tmp_path / "staged.pdf"
    staged.write_bytes(_pdf(2, marker=f"partial-{job_id[:8]}"))
    documents._submit_background_job(
        staged, job_id=job_id, owner_session_hash=owner, filename="doc.pdf", file_size=staged.stat().st_size,
        document_sha256="0" * 64, run_ocr=True, job_ttl_seconds=600,
    )
    deadline = time.monotonic() + 20
    progress = {}
    while time.monotonic() < deadline:
        progress = get_inspection_progress(job_id, owner) or {}
        if progress.get("partial_ready"):
            break
        time.sleep(0.05)
    assert progress.get("partial_ready") is True and progress.get("status") != "completed"
    partial = load_job_result(owner, documents._partial_job_key(job_id))
    assert [page["table_extraction_status"] for page in partial["pages"]] == ["table_found", "ocr_processing"]
    release.set()

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and (get_inspection_progress(job_id, owner) or {}).get("status") != "completed":
        time.sleep(0.05)
    final = load_job_result(owner, job_id)
    assert [page["table_extraction_status"] for page in final["pages"]] == ["table_found", "table_found"]
    # The early copy is removed once the full result exists.
    assert load_job_result(owner, documents._partial_job_key(job_id)) is None


def test_partial_result_is_private_to_its_session(browser_session_client_factory):
    client, _csrf = browser_session_client_factory()
    assert client.get(f"/api/documents/inspect/jobs/{uuid4()}/partial").status_code == 404
