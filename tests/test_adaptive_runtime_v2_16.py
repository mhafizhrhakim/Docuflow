"""v2.16: no fixed limits; everything follows the host (CPU, RAM, disk, network)."""
from __future__ import annotations

import gzip
import json
import threading
import time

import pytest

from backend.runtime import job_queue
from backend.runtime.resource_scheduler import AdaptiveSlotLimiter
from backend.runtime import system_resources


# --- admission without a deadline -------------------------------------------------

def test_limiter_waits_without_deadline_and_admits_when_capacity_returns():
    capacity = {"value": 1}
    limiter = AdaptiveSlotLimiter("test", lambda: capacity["value"], starvation_grace_seconds=60)
    limiter.acquire()
    admitted = threading.Event()

    def second():
        limiter.acquire()  # no timeout: must wait, not fail
        admitted.set()

    worker = threading.Thread(target=second, daemon=True)
    worker.start()
    assert not admitted.wait(0.7)
    limiter.__exit__(None, None, None)  # first slot freed
    assert admitted.wait(2.0)
    limiter.__exit__(None, None, None)
    worker.join(timeout=2)


def test_zero_capacity_still_progresses_when_nothing_of_ours_runs():
    # Another program holds the RAM: capacity is zero, but DocuFlow has nothing
    # in flight that could free a slot. One item runs after the grace period.
    limiter = AdaptiveSlotLimiter("test", lambda: 0, starvation_grace_seconds=0.2)
    started = time.perf_counter()
    waited = limiter.acquire()
    assert waited >= 0.18
    assert time.perf_counter() - started < 2.0
    assert limiter.status()["active"] == 1

    # With one of ours running, a second item keeps waiting for capacity.
    blocked = threading.Event()

    def second():
        try:
            limiter.acquire(timeout_seconds=0.6)
        except TimeoutError:
            blocked.set()

    thread = threading.Thread(target=second, daemon=True)
    thread.start()
    thread.join(timeout=3)
    assert blocked.is_set()
    limiter.__exit__(None, None, None)


def test_explicit_timeout_is_still_honoured():
    limiter = AdaptiveSlotLimiter("test", lambda: 1, starvation_grace_seconds=60)
    limiter.acquire()
    with pytest.raises(TimeoutError):
        limiter.acquire(timeout_seconds=0.05)
    limiter.__exit__(None, None, None)
    # 0 / None mean "no deadline", not "fail immediately".
    assert limiter.acquire(timeout_seconds=0) >= 0
    limiter.__exit__(None, None, None)


# --- queue positions and keep-alive -------------------------------------------------

@pytest.fixture()
def clean_queue(monkeypatch):
    monkeypatch.setattr(job_queue, "_JOBS", job_queue.OrderedDict())
    monkeypatch.setattr(job_queue, "_KEEPER_STARTED", True)  # no background thread in tests
    return job_queue


def test_waiting_jobs_learn_and_update_their_place_in_line(clean_queue):
    reports: dict[str, list[dict]] = {"a": [], "b": [], "c": []}
    for job_id in ("a", "b", "c"):
        clean_queue.enqueue(job_id, "owner", ttl_seconds=600, report=reports[job_id].append)
    assert [clean_queue.queue_position(job) for job in ("a", "b", "c")] == [1, 2, 3]
    assert reports["c"][-1]["phase"] == "queued" and reports["c"][-1]["queue_position"] == 3

    clean_queue.mark_running("a")
    assert clean_queue.queue_position("a") is None
    assert reports["b"][-1]["queue_position"] == 1
    assert reports["c"][-1]["queue_position"] == 2
    calls_for_a = len(reports["a"])

    clean_queue.finish("b")  # e.g. the upload was rejected before running
    assert reports["c"][-1]["queue_position"] == 1
    assert len(reports["a"]) == calls_for_a  # a running job is never sent back to "queued"
    assert clean_queue.snapshot() == {"running": 1, "waiting": 1}
    clean_queue.finish("a")
    clean_queue.finish("c")
    clean_queue.finish("c")  # idempotent
    assert clean_queue.snapshot() == {"running": 0, "waiting": 0}


def test_keep_alive_extends_live_jobs_only(tmp_path, monkeypatch, clean_queue):
    from backend.sessions import store

    monkeypatch.setenv("DOCUFLOW_DATABASE_PATH", str(tmp_path / "jobs.sqlite3"))
    store.initialize_database()
    _token, session, _new = store.get_or_create_browser_session(None)
    store.create_inspection_job("live", session.session_hash, job_ttl_seconds=60)
    store.create_inspection_job("idle", session.session_hash, job_ttl_seconds=60)
    clean_queue.enqueue("live", session.session_hash, ttl_seconds=6 * 3600, report=lambda _state: None)

    assert clean_queue.keep_alive() == 1
    with store._db() as connection:
        rows = {
            row["job_id"]: row["expires_at"] - time.time()
            for row in connection.execute("SELECT job_id, expires_at FROM inspection_jobs")
        }
    assert rows["live"] > 5 * 3600
    assert rows["idle"] < 120
    clean_queue.finish("live")


# --- disk-proportional cache budgets -----------------------------------------------

def test_cache_budget_follows_free_disk(monkeypatch, tmp_path):
    gib = 1024 ** 3
    monkeypatch.setattr(system_resources, "free_disk_bytes", lambda _path: 100 * gib)
    big = system_resources.adaptive_cache_budget_bytes(tmp_path, 0, floor_bytes=512 * 1024 ** 2)
    assert big == 5 * gib  # 5 % of what the cache could use

    monkeypatch.setattr(system_resources, "free_disk_bytes", lambda _path: 2 * gib)
    small = system_resources.adaptive_cache_budget_bytes(tmp_path, 0, floor_bytes=512 * 1024 ** 2)
    assert small == 512 * 1024 ** 2  # floor keeps a working cache

    monkeypatch.setattr(system_resources, "free_disk_bytes", lambda _path: 600 * 1024 ** 2)
    nearly_full = system_resources.adaptive_cache_budget_bytes(
        tmp_path, 0, floor_bytes=512 * 1024 ** 2, keep_free_bytes=512 * 1024 ** 2
    )
    assert nearly_full < 100 * 1024 ** 2  # the floor never eats the free-space reserve

    capped = system_resources.adaptive_cache_budget_bytes(
        tmp_path, 0, cap_bytes=123, floor_bytes=512 * 1024 ** 2
    )
    assert capped == 123


# --- uploads: no fixed size, disk is the guard; responses are compressed ------------

def test_upload_has_no_fixed_size_cap_by_default():
    from backend.api.routes import documents

    assert documents.MAX_PDF_SIZE_BYTES is None
    reservation = documents._reserve_upload_storage(3 * 1024 * 1024)
    try:
        assert reservation == 3 * 1024 * 1024
    finally:
        documents._release_upload_reservation(reservation)
    assert documents._RESERVED_UPLOAD_BYTES == 0


def test_upload_is_refused_only_when_the_disk_cannot_hold_it(monkeypatch):
    from fastapi import HTTPException

    from backend.api.routes import documents

    class Usage:
        free = 700 * 1024 * 1024

    monkeypatch.setattr(documents.shutil, "disk_usage", lambda _path: Usage)
    reservation = documents._reserve_upload_storage(100 * 1024 * 1024)
    documents._release_upload_reservation(reservation)
    with pytest.raises(HTTPException) as refused:
        documents._reserve_upload_storage(400 * 1024 * 1024)
    assert refused.value.status_code == 507


def test_json_responses_are_gzip_compressed_for_slow_links():
    from fastapi.testclient import TestClient

    from backend.main import app

    payload = {"rows": [["Item description", "1.000,00", "PCS"]] * 400}

    @app.get("/api/__v216_gzip_probe")
    def probe():  # pragma: no cover - exercised through the client
        return payload

    try:
        with TestClient(app) as client:
            response = client.get("/api/__v216_gzip_probe", headers={"Accept-Encoding": "gzip"})
            assert response.status_code == 200
            assert response.headers.get("content-encoding") == "gzip"
            assert response.json() == payload
            raw = json.dumps(payload).encode()
            assert len(gzip.compress(raw)) < len(raw) // 5
            plain = client.get("/api/__v216_gzip_probe", headers={"Accept-Encoding": "identity"})
            assert "content-encoding" not in plain.headers
    finally:
        app.router.routes[:] = [
            route for route in app.router.routes
            if getattr(route, "path", "") != "/api/__v216_gzip_probe"
        ]
