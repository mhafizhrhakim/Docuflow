"""In-process registry of inspection jobs that are waiting or running.

Nothing here limits how many jobs may wait. The registry does two things a
long queue needs:

* each waiting job learns its place in line (``queue_position``), so the
  browser can show "antrean ke-N" instead of an unexplained pause;
* every live job's progress row is kept alive, so a job that waits longer
  than its TTL (a busy server, a very long scan ahead of it) is not expired
  while it is still going to run.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger(__name__)

_KEEPALIVE_INTERVAL_SECONDS = 60.0


@dataclass
class _LiveJob:
    owner_session_hash: str
    ttl_seconds: int
    report: Callable[[dict[str, Any]], None]
    running: bool = False
    position: int | None = None


_LOCK = threading.Lock()
_JOBS: "OrderedDict[str, _LiveJob]" = OrderedDict()
_KEEPER_STARTED = False
_KEEPER_WAKE = threading.Event()


def queued_state(position: int) -> dict[str, Any]:
    """Progress payload of a job that has not been admitted yet."""
    return {
        "phase": "queued",
        "status": "waiting",
        "completed_pages": 0,
        "total_pages": None,
        "current_page": None,
        "failed_pages": 0,
        "cache_hit": False,
        "queue_position": max(1, int(position)),
    }


def _publish_positions_locked() -> None:
    """Tell every waiting job whose place changed. Caller holds ``_LOCK``.

    Publishing under the lock orders these writes before a job's own first
    progress report (``mark_running`` needs the same lock), so a job never
    shows "queued" again after it has started.
    """
    position = 0
    for job_id, job in _JOBS.items():
        if job.running:
            continue
        position += 1
        if job.position == position:
            continue
        job.position = position
        try:
            job.report(queued_state(position))
        except Exception:  # noqa: BLE001 - progress is informational
            logger.debug("Could not publish queue position for %s", job_id, exc_info=True)


def enqueue(
    job_id: str,
    owner_session_hash: str,
    *,
    ttl_seconds: int,
    report: Callable[[dict[str, Any]], None],
) -> int:
    """Register a job that is about to wait for a worker; return its position."""
    _ensure_keeper()
    with _LOCK:
        _JOBS[job_id] = _LiveJob(owner_session_hash, int(ttl_seconds), report)
        _publish_positions_locked()
        return _JOBS[job_id].position or 1


def mark_running(job_id: str) -> None:
    """The job received its admission slot; later jobs move up one place."""
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None or job.running:
            return
        job.running = True
        job.position = None
        _publish_positions_locked()


def finish(job_id: str) -> None:
    """Forget a job (finished, failed or never admitted)."""
    with _LOCK:
        job = _JOBS.pop(job_id, None)
        if job is not None and not job.running:
            _publish_positions_locked()


def queue_position(job_id: str) -> int | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        return None if job is None or job.running else job.position


def snapshot() -> dict[str, int]:
    with _LOCK:
        running = sum(1 for job in _JOBS.values() if job.running)
        return {"running": running, "waiting": len(_JOBS) - running}


def keep_alive() -> int:
    """Extend the progress TTL of every live job; return how many were touched."""
    from backend.sessions.store import touch_inspection_jobs

    with _LOCK:
        entries = [
            (job_id, job.owner_session_hash, job.ttl_seconds)
            for job_id, job in _JOBS.items()
        ]
    if not entries:
        return 0
    try:
        return touch_inspection_jobs(entries)
    except Exception:  # noqa: BLE001 - never break processing over bookkeeping
        logger.warning("Could not extend live inspection jobs", exc_info=True)
        return 0


def _keeper_loop() -> None:
    while True:
        _KEEPER_WAKE.wait(_KEEPALIVE_INTERVAL_SECONDS)
        _KEEPER_WAKE.clear()
        keep_alive()


def _ensure_keeper() -> None:
    global _KEEPER_STARTED
    if _KEEPER_STARTED:
        return
    with _LOCK:
        if _KEEPER_STARTED:
            return
        threading.Thread(
            target=_keeper_loop, name="docuflow-job-keepalive", daemon=True
        ).start()
        _KEEPER_STARTED = True
