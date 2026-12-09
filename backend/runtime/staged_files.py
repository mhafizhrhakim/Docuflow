"""Registry of staged uploads that belong to a queued or running job.

Periodic cleanup removes abandoned staged PDFs by age. A background job can
legitimately wait in the queue longer than that age on a busy server, so its
file is registered here and skipped by cleanup until the job releases it.
"""
from __future__ import annotations

import threading
from pathlib import Path

_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


def _key(path: Path) -> str:
    return str(Path(path).resolve())


def register(path: Path) -> None:
    with _LOCK:
        _ACTIVE.add(_key(path))


def release(path: Path) -> None:
    with _LOCK:
        _ACTIVE.discard(_key(path))


def is_active(path: Path) -> bool:
    with _LOCK:
        return _key(path) in _ACTIVE
