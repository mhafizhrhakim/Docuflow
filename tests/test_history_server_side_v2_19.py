"""v2.19: what the server keeps for the browser history — and how it is deleted."""
from __future__ import annotations

import hashlib
import time
from uuid import uuid4

import pymupdf

from backend.config.config import settings


def _pdf(marker: str) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 96), f"Riwayat {marker}")
    return document.tobytes()


def _upload_and_fetch(client, csrf, pdf_bytes: bytes):
    job_id = str(uuid4())
    assert client.post(f"/api/documents/inspect/progress/{job_id}/start", headers=csrf).status_code == 200
    response = client.post(
        f"/api/documents/inspect?ocr=false&async_job=true&progress_id={job_id}",
        files={"file": ("riwayat.pdf", pdf_bytes, "application/pdf")},
        headers=csrf,
    )
    assert response.status_code == 202, response.text
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        progress = client.get(f"/api/documents/inspect/progress/{job_id}").json()
        if progress.get("status") in {"completed", "partial_failure", "failed"}:
            break
        time.sleep(0.1)
    result = client.get(f"/api/documents/inspect/jobs/{job_id}/result")
    assert result.status_code == 200, result.text
    return job_id, result.json()


def test_result_names_the_document_and_server_copies_can_be_deleted(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    pdf_bytes = _pdf(str(uuid4()))
    job_id, payload = _upload_and_fetch(client, csrf, pdf_bytes)
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    assert payload["document_sha256"] == digest

    # The browser has the result: the job copy is removed at once.
    deleted = client.delete(f"/api/documents/inspect/jobs/{job_id}/result", headers=csrf)
    assert deleted.status_code == 204
    assert client.get(f"/api/documents/inspect/jobs/{job_id}/result").status_code in {404, 409}

    # A second upload is served from this session's result cache ...
    _job, cached = _upload_and_fetch(client, csrf, pdf_bytes)
    assert cached["cache_hit"] is True and cached["document_sha256"] == digest

    # ... until the history entry is deleted: then the server forgets it too.
    removed = client.delete(f"/api/documents/cache/{digest}?pages=1", headers=csrf)
    assert removed.status_code == 200, removed.text
    assert removed.json()["removed_results"] >= 1
    _job, fresh = _upload_and_fetch(client, csrf, pdf_bytes)
    assert fresh["cache_hit"] is False


def test_cache_delete_needs_a_valid_id_and_the_session_token(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    assert client.delete("/api/documents/cache/not-a-hash", headers=csrf).status_code == 400
    assert client.delete(f"/api/documents/cache/{'a' * 64}").status_code in {401, 403}


def test_ocr_cache_files_of_a_document_are_deleted(tmp_path, monkeypatch):
    from backend.engine import ocr_adapter

    monkeypatch.setattr(ocr_adapter, "_OCR_CACHE_DIR", tmp_path)
    key = hashlib.sha256(f"session|{'c' * 64}".encode()).hexdigest()
    kept_key = hashlib.sha256(f"other-session|{'c' * 64}".encode()).hexdigest()
    for page, dpi in [(1, 150), (2, 210), (3, 240)]:
        ocr_adapter._ocr_cache_path(key, page, dpi).write_text("{}")
    other = ocr_adapter._ocr_cache_path(kept_key, 1, 150)
    other.write_text("{}")

    assert ocr_adapter.delete_document_ocr_cache("session", "c" * 64, 0) == 3
    assert other.exists()  # another session's cache is untouched


def test_server_caches_last_at_most_24_hours_by_default():
    import subprocess
    import sys
    from pathlib import Path

    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("DOCUFLOW_CACHE_")}
    probe = ("from backend.config.config import settings as s; from backend.engine import ocr_adapter as o; "
             "print(s.result_cache_max_age_seconds, s.result_cache_idle_ttl_seconds, o._OCR_CACHE_MAX_AGE_SECONDS)")
    output = subprocess.run([sys.executable, "-c", probe], env=env, check=True, capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parents[1]).stdout.split()[-3:]
    assert [int(value) for value in output] == [86400, 86400, 86400]
