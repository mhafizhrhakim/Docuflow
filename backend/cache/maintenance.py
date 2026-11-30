"""Periodic cleanup for temporary upload staging and reusable derived caches."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from backend.config.config import settings
from backend.engine.ocr_adapter import cleanup_legacy_ocr_cache, cleanup_ocr_cache
from backend.cache.document_result_cache import cleanup_document_result_cache
from backend.cache.job_results import cleanup_job_results
from backend.runtime import staged_files
from backend.sessions.store import cleanup_expired_session_data

logger = logging.getLogger(__name__)


def cleanup_staged_uploads(*, stale_seconds: int = 3600, now: float | None = None) -> int:
    """Remove abandoned staged PDFs left by a process crash or host restart."""
    current = time.time() if now is None else float(now)
    root = settings.upload_staging_dir
    removed = 0
    try:
        root.mkdir(parents=True, exist_ok=True)
        for path in root.glob("docuflow-upload-*.part"):
            try:
                if staged_files.is_active(path):
                    continue  # queued/running background job still owns it
                if current - path.stat().st_mtime > max(60, int(stale_seconds)):
                    path.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
    except OSError:
        logger.exception("Unable to inspect DocuFlow temporary upload directory")
    return removed


def cleanup_all_temporary_data() -> dict[str, object]:
    """One cleanup pass; failures stay non-fatal to document processing."""
    try:
        return {
            "staged_uploads_removed": cleanup_staged_uploads(),
            "ocr_cache": cleanup_ocr_cache(),
            "legacy_ocr_cache_removed": cleanup_legacy_ocr_cache(),
            "document_cache": cleanup_document_result_cache(),
            "job_results_removed": cleanup_job_results(),
            "session_data": cleanup_expired_session_data(),
        }
    except Exception:
        logger.exception("DocuFlow temporary data cleanup failed")
        return {"error": "cleanup_failed"}
