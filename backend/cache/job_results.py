"""Finished background-job payloads, kept until the browser fetches them.

Each payload is the full inspection response (or an error description) for one
session-owned job. Files are gzip-compressed, named by a hash of the owner
session and job id, and removed after ``DOCUFLOW_JOB_RESULT_TTL_SECONDS``.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.config.config import settings

_PREFIX = "docuflow-job-"


def _root() -> Path:
    return settings.data_dir / "job-results"


def _path(owner_session_hash: str, job_id: str) -> Path:
    digest = hashlib.sha256(f"{owner_session_hash}|{job_id}".encode("utf-8")).hexdigest()
    return _root() / f"{_PREFIX}{digest}.json.gz"


def save_job_result(owner_session_hash: str, job_id: str, payload: dict[str, Any]) -> bool:
    path = _path(owner_session_hash, job_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(path.parent, 0o700)
            except OSError:
                pass
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                with gzip.GzipFile(fileobj=handle, mode="wb", compresslevel=5, mtime=0) as compressed:
                    compressed.write(raw)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
        return True
    except (OSError, ValueError, TypeError):
        return False


def load_job_result(owner_session_hash: str, job_id: str) -> dict[str, Any] | None:
    path = _path(owner_session_hash, job_id)
    try:
        if not path.is_file():
            return None
        if time.time() - path.stat().st_mtime > settings.job_result_ttl_seconds:
            path.unlink(missing_ok=True)
            return None
        with gzip.open(path, "rb") as handle:
            payload = json.loads(handle.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, EOFError):
        return None


def delete_job_result(owner_session_hash: str, job_id: str) -> bool:
    """Remove one finished payload as soon as the browser holds it."""
    try:
        _path(owner_session_hash, job_id).unlink(missing_ok=True)
        return True
    except OSError:
        return False


def cleanup_job_results(*, now: float | None = None) -> int:
    current = time.time() if now is None else float(now)
    removed = 0
    root = _root()
    if not root.is_dir():
        return 0
    for path in root.glob(f"{_PREFIX}*.json.gz"):
        try:
            if current - path.stat().st_mtime > settings.job_result_ttl_seconds:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    for temporary in root.glob(".*.tmp"):
        try:
            if current - temporary.stat().st_mtime > 3600:
                temporary.unlink(missing_ok=True)
        except OSError:
            continue
    return removed
