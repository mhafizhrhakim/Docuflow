import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pymupdf

from backend.api.routes.documents import _INSPECTION_EXECUTOR
from backend.config.config import settings


def test_backend_inspection_pool_is_bounded_and_one_job_failure_isolated():
    worker_count = _INSPECTION_EXECUTOR._max_workers
    assert worker_count == settings.inspection_workers
    assert worker_count >= 1

    active = 0
    max_active = 0
    state_lock = threading.Lock()
    capacity_reached = threading.Event()
    release_workers = threading.Event()

    def work(value):
        nonlocal active, max_active
        with state_lock:
            active += 1
            max_active = max(max_active, active)
            if active == worker_count:
                capacity_reached.set()
        assert release_workers.wait(timeout=5)
        with state_lock:
            active -= 1
        if value == "bad":
            raise ValueError("one inspection failed")
        return value

    values = [f"job-{index}" for index in range(worker_count)] + ["bad"]
    futures = [_INSPECTION_EXECUTOR.submit(work, value) for value in values]
    try:
        assert capacity_reached.wait(timeout=5)
        assert max_active == worker_count
    finally:
        release_workers.set()

    results = []
    failures = []
    for future in futures:
        try:
            results.append(future.result(timeout=5))
        except ValueError as exc:
            failures.append(str(exc))

    assert max_active == worker_count
    assert len(results) == worker_count
    assert failures == ["one inspection failed"]


def _digital_pdf_with_marker(marker: str) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 96), marker)
    try:
        return document.tobytes()
    finally:
        document.close()


def test_multiple_anonymous_sessions_keep_documents_and_progress_isolated(browser_session_client_factory):
    """Exercise concurrent independent sessions, without a fixed user-count cap."""
    uploads = [
        (
            f"concurrent-{index}.pdf",
            f"DOCUFLOW-REQUEST-{index}",
            _digital_pdf_with_marker(f"DOCUFLOW-REQUEST-{index}"),
            uuid4(),
            browser_session_client_factory(),
        )
        for index in range(1, 6)
    ]

    def inspect(upload):
        filename, marker, pdf_bytes, progress_id, (client, csrf) = upload
        started = client.post(
            f"/api/documents/inspect/progress/{progress_id}/start",
            headers=csrf, timeout=5,
        )
        assert started.status_code == 200, started.text
        response = client.post(
            "/api/documents/inspect",
            params={"ocr": "false", "progress_id": str(progress_id)},
            files={"file": (filename, pdf_bytes, "application/pdf")},
            headers=csrf,
            timeout=60,
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["filename"] == filename
        assert marker in payload["pages"][0]["native_text"]

        progress_response = client.get(
            f"/api/documents/inspect/progress/{progress_id}", timeout=5
        )
        assert progress_response.status_code == 200
        progress = progress_response.json()
        assert progress["status"] == "completed"
        assert progress["completed_pages"] == progress["total_pages"] == 1
        return filename, marker, client, progress_id

    with ThreadPoolExecutor(max_workers=len(uploads)) as pool:
        results = list(pool.map(inspect, uploads))

    assert [(item[0], item[1]) for item in results] == [
        (upload[0], upload[1]) for upload in uploads
    ]

    # A different anonymous browser profile cannot read another session's job.
    other_client, _other_csrf = browser_session_client_factory()
    hidden = other_client.get(
        f"/api/documents/inspect/progress/{results[0][3]}", timeout=5
    )
    assert hidden.status_code == 404
