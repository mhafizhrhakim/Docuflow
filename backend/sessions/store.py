"""Anonymous browser sessions and session-owned numeric inspection progress.

No login/accounts/roles are created. Only a hash of the opaque cookie and
non-document progress metadata are stored in SQLite.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from backend.config.config import settings


class DuplicateJobError(Exception):
    """The supplied progress ID already exists."""


@dataclass(frozen=True)
class BrowserSession:
    session_hash: str
    csrf_token: str
    expires_at: float


def database_path() -> Path:
    return settings.database_path


def _connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=15000")
    return connection


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    connection = _connect()
    try:
        yield connection
    finally:
        connection.close()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def initialize_database() -> None:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _db() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS browser_sessions (
                session_hash TEXT PRIMARY KEY,
                csrf_token TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_browser_sessions_expiry
                ON browser_sessions(expires_at);
            CREATE TABLE IF NOT EXISTS inspection_jobs (
                job_id TEXT PRIMARY KEY,
                owner_session_hash TEXT NOT NULL REFERENCES browser_sessions(session_hash) ON DELETE CASCADE,
                status TEXT NOT NULL,
                progress_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_inspection_jobs_expiry ON inspection_jobs(expires_at);
            CREATE INDEX IF NOT EXISTS idx_inspection_jobs_owner ON inspection_jobs(owner_session_hash);
            """
        )
        now = time.time()
        connection.execute("DELETE FROM browser_sessions WHERE expires_at<=?", (now,))
        connection.execute("DELETE FROM inspection_jobs WHERE expires_at<=?", (now,))
        unfinished = connection.execute(
            "SELECT job_id,owner_session_hash,progress_json FROM inspection_jobs "
            "WHERE status NOT IN ('completed','partial_failure','failed')"
        ).fetchall()
        for row in unfinished:
            try:
                progress = json.loads(str(row["progress_json"]))
            except (TypeError, ValueError, json.JSONDecodeError):
                progress = {}
            if not isinstance(progress, dict):
                progress = {}
            progress.update(phase="interrupted", status="failed")
            connection.execute(
                "UPDATE inspection_jobs SET status='failed',progress_json=?,updated_at=? "
                "WHERE job_id=? AND owner_session_hash=?",
                (json.dumps(progress, ensure_ascii=False, separators=(",", ":")), now,
                 row["job_id"], row["owner_session_hash"]),
            )
    try:
        if os.name != "nt":
            os.chmod(path.parent, 0o700)
            if path.exists():
                os.chmod(path, 0o600)
    except OSError:
        pass


def get_or_create_browser_session(raw_token: str | None) -> tuple[str, BrowserSession, bool]:
    """Return (raw cookie token, server session, cookie_must_be_set)."""
    now = time.time()
    if raw_token and len(raw_token) <= 256:
        digest = _hash_token(raw_token)
        with _db() as connection:
            row = connection.execute(
                "SELECT session_hash,csrf_token,expires_at FROM browser_sessions "
                "WHERE session_hash=? AND expires_at>?",
                (digest, now),
            ).fetchone()
        if row is not None:
            return raw_token, BrowserSession(
                str(row["session_hash"]), str(row["csrf_token"]), float(row["expires_at"])
            ), False

    token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = now + settings.session_ttl_seconds
    digest = _hash_token(token)
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute("DELETE FROM browser_sessions WHERE expires_at<=?", (now,))
            connection.execute(
                "INSERT INTO browser_sessions(session_hash,csrf_token,created_at,expires_at) VALUES(?,?,?,?)",
                (digest, csrf_token, now, expires_at),
            )
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
    return token, BrowserSession(digest, csrf_token, expires_at), True


def get_browser_session(raw_token: str | None) -> BrowserSession | None:
    if not raw_token or len(raw_token) > 256:
        return None
    now = time.time()
    with _db() as connection:
        row = connection.execute(
            "SELECT session_hash,csrf_token,expires_at FROM browser_sessions "
            "WHERE session_hash=? AND expires_at>?",
            (_hash_token(raw_token), now),
        ).fetchone()
    if row is None:
        return None
    return BrowserSession(str(row["session_hash"]), str(row["csrf_token"]), float(row["expires_at"]))


def create_inspection_job(
    job_id: str,
    owner_session_hash: str,
    *,
    job_ttl_seconds: int,
) -> None:
    """Register a session-owned job; duplicate IDs are always rejected."""
    now = time.time()
    initial = {
        "phase": "starting", "status": "waiting", "completed_pages": 0,
        "total_pages": None, "current_page": None, "failed_pages": 0,
        "cache_hit": False,
    }
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            exists = connection.execute(
                "SELECT 1 FROM browser_sessions WHERE session_hash=? AND expires_at>?",
                (owner_session_hash, now),
            ).fetchone()
            if exists is None:
                connection.execute("ROLLBACK")
                raise RuntimeError("Anonymous browser session expired.")
            if connection.execute("SELECT 1 FROM inspection_jobs WHERE job_id=?", (job_id,)).fetchone():
                raise DuplicateJobError
            connection.execute(
                "INSERT INTO inspection_jobs(job_id,owner_session_hash,status,progress_json,created_at,updated_at,expires_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (job_id, owner_session_hash, "waiting", json.dumps(initial), now, now,
                 now + max(60, int(job_ttl_seconds))),
            )
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise


def ensure_inspection_job(
    job_id: str,
    owner_session_hash: str,
    *,
    job_ttl_seconds: int,
) -> None:
    """Ensure an upload's progress job exists, accepting the same-session pre-registration."""
    now = time.time()
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            session = connection.execute(
                "SELECT 1 FROM browser_sessions WHERE session_hash=? AND expires_at>?",
                (owner_session_hash, now),
            ).fetchone()
            if session is None:
                raise RuntimeError("Anonymous browser session expired.")
            existing = connection.execute(
                "SELECT owner_session_hash FROM inspection_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if existing is not None:
                if str(existing["owner_session_hash"]) != owner_session_hash:
                    raise DuplicateJobError
                connection.execute(
                    "UPDATE inspection_jobs SET expires_at=? WHERE job_id=? AND owner_session_hash=?",
                    (now + max(60, int(job_ttl_seconds)), job_id, owner_session_hash),
                )
                connection.execute("COMMIT")
                return
            initial = {
                "phase": "queued", "status": "waiting", "completed_pages": 0,
                "total_pages": None, "current_page": None, "failed_pages": 0,
                "cache_hit": False,
            }
            connection.execute(
                "INSERT INTO inspection_jobs(job_id,owner_session_hash,status,progress_json,created_at,updated_at,expires_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (job_id, owner_session_hash, "waiting", json.dumps(initial), now, now,
                 now + max(60, int(job_ttl_seconds))),
            )
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise


def update_inspection_job(
    job_id: str,
    owner_session_hash: str,
    state: dict[str, Any],
    *,
    job_ttl_seconds: int,
) -> None:
    now = time.time()
    serialized = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    with _db() as connection:
        connection.execute(
            "UPDATE inspection_jobs SET status=?,progress_json=?,updated_at=?,expires_at=? "
            "WHERE job_id=? AND owner_session_hash=?",
            (str(state.get("status") or "processing"), serialized, now,
             now + max(60, int(job_ttl_seconds)), job_id, owner_session_hash),
        )


def touch_inspection_jobs(entries: list[tuple[str, str, int]]) -> int:
    """Extend the expiry of live jobs: ``(job_id, owner_session_hash, ttl_seconds)``.

    Used for jobs that are still queued or running in this process, so a long
    wait never expires a job that is going to run. Expired rows are not revived.
    """
    if not entries:
        return 0
    now = time.time()
    touched = 0
    with _db() as connection:
        for job_id, owner_session_hash, ttl_seconds in entries:
            cursor = connection.execute(
                "UPDATE inspection_jobs SET expires_at=MAX(expires_at, ?) "
                "WHERE job_id=? AND owner_session_hash=? AND expires_at>?",
                (now + max(60, int(ttl_seconds)), job_id, owner_session_hash, now),
            )
            touched += max(0, int(cursor.rowcount or 0))
    return touched


def get_inspection_progress(job_id: str, owner_session_hash: str) -> dict[str, Any] | None:
    now = time.time()
    with _db() as connection:
        row = connection.execute(
            "SELECT progress_json,expires_at FROM inspection_jobs "
            "WHERE job_id=? AND owner_session_hash=?",
            (job_id, owner_session_hash),
        ).fetchone()
    if row is None or float(row["expires_at"]) <= now:
        return None
    try:
        payload = json.loads(str(row["progress_json"]))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def revoke_browser_session(session_hash: str) -> None:
    with _db() as connection:
        connection.execute("DELETE FROM browser_sessions WHERE session_hash=?", (session_hash,))


def cleanup_expired_session_data(*, now: float | None = None) -> dict[str, int]:
    """Periodically remove expired session and progress metadata from SQLite."""
    current = time.time() if now is None else float(now)
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            expired_jobs = connection.execute(
                "DELETE FROM inspection_jobs WHERE expires_at<=?", (current,)
            ).rowcount
            expired_sessions = connection.execute(
                "DELETE FROM browser_sessions WHERE expires_at<=?", (current,)
            ).rowcount
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
    return {
        "expired_jobs_removed": max(0, int(expired_jobs)),
        "expired_sessions_removed": max(0, int(expired_sessions)),
    }
