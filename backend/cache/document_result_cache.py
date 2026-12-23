"""Session-scoped, compressed cache for completed PDF extraction results.

Only derived JSON results are cached. Original PDFs and rendered page images are
never written here. Cache failures are deliberately non-fatal to extraction.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import tempfile
import threading
import time
import zlib
from pathlib import Path
from typing import Any

from backend.config.config import settings
from backend.runtime.system_resources import adaptive_cache_budget_bytes

_CACHE_VERSION = 43  # v2.37: audit fixes (symbol labels, borderless header, grouped sub-labels, tilted Paraf); 42 v2.34: signature columns show ✓ / empty; 41 v2.33: numbered rows never merged or dropped (timesheets); 40 v2.32: blank/rotated page statuses, damaged-PDF flag, phantom parent fix (v2.31.2); 39: v2.31 OCR stress fixes
_CACHE_PREFIX = "docuflow-result-"
_MAX_COMPRESSED_ENTRY_BYTES = 64 * 1024 * 1024
_MAX_UNCOMPRESSED_ENTRY_BYTES = 256 * 1024 * 1024
_LOCK = threading.RLock()


def _cache_dir() -> Path:
    # Path resolution itself performs no filesystem operation. Cache storage
    # failures must never stop a valid PDF inspection.
    return settings.result_cache_dir


def _ensure_private_cache_dir(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    try:
        if os.name != "nt":
            os.chmod(root, 0o700)
    except OSError:
        pass


def _cache_key(session_hash: str, document_sha256: str, run_ocr: bool) -> str:
    identity = "|".join((
        str(_CACHE_VERSION),
        settings.result_cache_revision,
        session_hash,
        document_sha256,
        "ocr=1" if run_ocr else "ocr=0",
        # Keep the historical identity for the default mobile/150 DPI setup so
        # existing caches stay valid; other OCR settings get their own entries.
        f"rapidocr-{settings.ocr_model_identity}",
        (
            "raster-dpi=150"
            if (settings.ocr_dpi_default, settings.ocr_dpi_max) == (150, 210)
            else f"raster-dpi={settings.ocr_dpi_default}-{settings.ocr_dpi_max}"
        ),
    ))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _paths(key: str) -> tuple[Path, Path]:
    root = _cache_dir()
    return (
        root / f"{_CACHE_PREFIX}{key}.json.gz",
        root / f"{_CACHE_PREFIX}{key}.meta.json",
    )


def get_cached_document_result(
    session_hash: str,
    document_sha256: str,
    *,
    run_ocr: bool,
) -> dict[str, Any] | None:
    """Return a valid same-session result, refreshing its idle TTL on access."""
    key = _cache_key(session_hash, document_sha256, run_ocr)
    data_path, meta_path = _paths(key)
    try:
        with _LOCK:
            if not data_path.is_file() or not meta_path.is_file():
                return None
            if data_path.stat().st_size > _MAX_COMPRESSED_ENTRY_BYTES:
                _delete_entry(data_path, meta_path)
                return None
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict) or int(meta.get("version", -1)) != _CACHE_VERSION:
                _delete_entry(data_path, meta_path)
                return None
            now = time.time()
            created_at = float(meta["created_at"])
            last_accessed_at = float(meta.get("last_accessed_at", created_at))
            if (
                not math.isfinite(created_at)
                or not math.isfinite(last_accessed_at)
                or now - last_accessed_at > settings.result_cache_idle_ttl_seconds
                or now - created_at > settings.result_cache_max_age_seconds
                or created_at <= 0
                or last_accessed_at <= 0
            ):
                _delete_entry(data_path, meta_path)
                return None

            with gzip.open(data_path, "rb") as compressed:
                raw = compressed.read(_MAX_UNCOMPRESSED_ENTRY_BYTES + 1)
            if len(raw) > _MAX_UNCOMPRESSED_ENTRY_BYTES:
                _delete_entry(data_path, meta_path)
                return None
            payload = json.loads(raw.decode("utf-8"))
            if (
                not isinstance(payload, dict)
                or payload.get("version") != _CACHE_VERSION
                or not isinstance(payload.get("result"), dict)
            ):
                _delete_entry(data_path, meta_path)
                return None

            meta["last_accessed_at"] = now
            _atomic_write_json(meta_path, meta)
            return payload["result"]
    except (OSError, ValueError, TypeError, KeyError, EOFError, UnicodeDecodeError, gzip.BadGzipFile, zlib.error, json.JSONDecodeError):
        with _LOCK:
            _delete_entry(data_path, meta_path)
        return None


def save_document_result(
    session_hash: str,
    document_sha256: str,
    result: dict[str, Any],
    *,
    run_ocr: bool,
) -> bool:
    """Persist a successful derived result atomically; never fail extraction."""
    if not isinstance(result, dict) or not isinstance(result.get("pages"), list):
        return False
    try:
        failed_ocr_pages = int(result.get("ocr_pages_failed") or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    if run_ocr and failed_ocr_pages > 0:
        return False

    key = _cache_key(session_hash, document_sha256, run_ocr)
    data_path, meta_path = _paths(key)
    now = time.time()
    payload = {"version": _CACHE_VERSION, "result": result}
    try:
        raw = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        if len(raw) > _MAX_UNCOMPRESSED_ENTRY_BYTES:
            return False
        _ensure_private_cache_dir(data_path.parent)
        with _LOCK:
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{data_path.stem}.", suffix=".tmp", dir=data_path.parent
            )
            temp_path = Path(temp_name)
            try:
                with os.fdopen(fd, "wb") as raw_file:
                    with gzip.GzipFile(fileobj=raw_file, mode="wb", compresslevel=5, mtime=0) as compressed:
                        compressed.write(raw)
                    raw_file.flush()
                    os.fsync(raw_file.fileno())
                if temp_path.stat().st_size > _MAX_COMPRESSED_ENTRY_BYTES:
                    temp_path.unlink(missing_ok=True)
                    return False
                os.replace(temp_path, data_path)
            finally:
                temp_path.unlink(missing_ok=True)
            _atomic_write_json(meta_path, {
                "version": _CACHE_VERSION,
                "created_at": now,
                "last_accessed_at": now,
            })
        cleanup_document_result_cache()
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, separators=(",", ":"), allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _delete_entry(data_path: Path, meta_path: Path) -> None:
    for path in (data_path, meta_path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # Cache cleanup is best-effort and must never fail an extraction.
            pass


def delete_cached_document_result(session_hash: str, document_sha256: str) -> int:
    """Remove this session's cached results for one PDF (with and without OCR)."""
    removed = 0
    with _LOCK:
        for run_ocr in (True, False):
            data_path, meta_path = _paths(_cache_key(session_hash, document_sha256, run_ocr))
            if data_path.exists() or meta_path.exists():
                _delete_entry(data_path, meta_path)
                removed += 1
    return removed


def cleanup_document_result_cache(*, now: float | None = None) -> dict[str, int]:
    """Remove idle/old entries and evict least-recently-used entries over budget."""
    current = time.time() if now is None else float(now)
    root = _cache_dir()
    removed = 0
    kept: list[tuple[float, Path, Path, int]] = []
    total_bytes = 0
    try:
        _ensure_private_cache_dir(root)
        with _LOCK:
            # Recover abandoned atomic-write files after a hard process stop.
            for temporary in root.glob(f".{_CACHE_PREFIX}*.tmp"):
                try:
                    if current - temporary.stat().st_mtime > 3600:
                        temporary.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    continue
            for data_path in root.glob(f"{_CACHE_PREFIX}*.json.gz"):
                meta_path = data_path.with_name(data_path.name.removesuffix(".json.gz") + ".meta.json")
                try:
                    if not meta_path.is_file():
                        _delete_entry(data_path, meta_path)
                        removed += 1
                        continue
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    if not isinstance(meta, dict) or int(meta.get("version", -1)) != _CACHE_VERSION:
                        _delete_entry(data_path, meta_path)
                        removed += 1
                        continue
                    created_at = float(meta.get("created_at", 0))
                    last_accessed_at = float(meta.get("last_accessed_at", created_at))
                    size = data_path.stat().st_size
                    if (
                        not math.isfinite(created_at)
                        or not math.isfinite(last_accessed_at)
                        or created_at <= 0
                        or last_accessed_at <= 0
                        or current - last_accessed_at > settings.result_cache_idle_ttl_seconds
                        or current - created_at > settings.result_cache_max_age_seconds
                    ):
                        _delete_entry(data_path, meta_path)
                        removed += 1
                        continue
                    kept.append((last_accessed_at, data_path, meta_path, size))
                    total_bytes += size
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    _delete_entry(data_path, meta_path)
                    removed += 1

            budget = adaptive_cache_budget_bytes(
                settings.result_cache_dir,
                total_bytes,
                cap_bytes=settings.result_cache_max_bytes,
                floor_bytes=512 * 1024 * 1024,
                keep_free_bytes=settings.upload_min_free_disk_mb * 1024 * 1024,
            )
            evicted = 0
            for _last_access, data_path, meta_path, size in sorted(kept, key=lambda item: item[0]):
                if total_bytes <= budget:
                    break
                _delete_entry(data_path, meta_path)
                total_bytes -= size
                removed += 1
                evicted += 1
        return {"removed": removed, "remaining_bytes": max(0, total_bytes)}
    except OSError:
        return {"removed": removed, "remaining_bytes": max(0, total_bytes)}
