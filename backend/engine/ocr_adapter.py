"""RapidOCR adapter exposing OCR word boxes through a PyMuPDF-like page API."""

from __future__ import annotations

import importlib.util
import hashlib
import json
import math
import os
import re
import statistics
import tempfile
import threading
import time
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from typing import Any

import pymupdf

from backend.engine.render_budget import (
    MAX_STAMP_RENDER_PIXELS,
    bounded_dpi,
    bounded_scale,
)

from backend.config.config import settings
from backend.runtime.resource_scheduler import scheduler
from backend.runtime.system_resources import adaptive_cache_budget_bytes

_ENGINE: Any | None = None
_ENGINE_LOCK = threading.Lock()


class _AdaptiveOCRInferenceGate:
    """Compatibility context manager delegating to the current adaptive limiter.

    Older tests/integrations patch ``_OCR_INFERENCE_SEMAPHORE`` directly. Keep
    that seam while resolving ``scheduler.ocr_limiter`` at each entry so runtime
    scheduler replacement/monkeypatching is also observed. A thread-local stack
    pairs nested/concurrent enter/exit calls with the exact limiter entered.
    """

    def __init__(self) -> None:
        self._local = threading.local()

    def __enter__(self) -> Any:
        limiter = scheduler.ocr_limiter
        acquire = getattr(limiter, "acquire", None)
        if callable(acquire):
            # A thread that has already exhausted its admission wait must not
            # spend the same timeout again on every optional crop in one page.
            # Retry only after the live limiter reports that a slot is available.
            if getattr(self._local, "admission_blocked", False):
                status_reader = getattr(limiter, "status", None)
                status = status_reader() if callable(status_reader) else None
                if isinstance(status, dict):
                    target = int(status.get("target_capacity", 0) or 0)
                    active = int(status.get("active", 0) or 0)
                    if target <= active:
                        raise TimeoutError(
                            "OCR admission remains blocked after a prior slot timeout "
                            f"(kapasitas={target}, aktif={active}); percobaan crop dilewati."
                        )
                self._local.admission_blocked = False
            try:
                # 0 = no deadline: a busy server makes a page wait, never fail.
                queue_wait = acquire(
                    timeout_seconds=settings.ocr_slot_wait_timeout_seconds or None
                )
            except TimeoutError:
                self._local.admission_blocked = True
                raise
        else:
            # Keep compatibility with custom/test limiters exposing only a
            # context-manager interface.
            queue_wait = limiter.__enter__()
        stack = getattr(self._local, "limiters", None)
        if stack is None:
            stack = []
            self._local.limiters = stack
        stack.append(limiter)
        return queue_wait

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> Any:
        stack = getattr(self._local, "limiters", None)
        if not stack:
            raise RuntimeError("OCR inference limiter exited without a matching entry.")
        limiter = stack.pop()
        return limiter.__exit__(exc_type, exc, traceback)


# Backward-compatible name retained for tests and integrations that patch the
# old semaphore. This is an adaptive proxy, not a fixed BoundedSemaphore.
_OCR_INFERENCE_SEMAPHORE = _AdaptiveOCRInferenceGate()
# If model loading fails (for example the first-run model download is blocked),
# remember it briefly so every page/upload does not retry the slow download.
_ENGINE_FAILURE: tuple[float, str] | None = None
_FAILURE_RETRY_SECONDS = 120.0
_WARMUP: dict[str, Any] = {"state": "idle", "error": None, "seconds": None}
_WARMUP_LOCK = threading.Lock()
_OCR_CACHE_OVERRIDE = os.getenv("DOCUFLOW_OCR_CACHE_DIR", "").strip()
_OCR_CACHE_DIR = (
    Path(_OCR_CACHE_OVERRIDE).expanduser().resolve()
    if _OCR_CACHE_OVERRIDE
    else settings.data_dir / "ocr-cache"
)
_LEGACY_OCR_CACHE_DIR = Path(__file__).resolve().parents[1] / "storage" / "work" / "ocr-cache"
_OCR_CACHE_VERSION = 9  # 9: v2.47 pen writing no longer erased as a stamp; 8: v2.29 colored stamp ink (ring/box stamps) removed before OCR; 6: v2.22 glued words split at visible gaps; 5: perspective-rectified frame + matrix
_STAMP_DETECTOR_VERSION = 2
# Size backstop only (age limits below do most of the cleaning): the budget
# follows free disk space, never below this floor. DOCUFLOW_OCR_CACHE_MAX_MB
# sets a fixed cap instead.
_OCR_CACHE_MIN_BUDGET_BYTES = 256 * 1024 * 1024
_OCR_CACHE_IDLE_TTL_SECONDS = 24 * 60 * 60
# v2.19: no cached OCR text outlives the 24-hour browser history.
_OCR_CACHE_MAX_AGE_SECONDS = 24 * 60 * 60
_OCR_CACHE_LOCK = threading.RLock()
_OCR_CACHE_CLEANUP_INTERVAL_SECONDS = 60.0
_OCR_CACHE_LAST_CLEANUP_MONOTONIC = 0.0

# Crop OCR is an optional recovery stage. Keep its measurements thread-local so
# concurrent document jobs never mix their per-page diagnostics.
_OCR_CROP_DIAGNOSTICS = threading.local()


def reset_ocr_crop_diagnostics() -> None:
    """Start collecting optional crop-OCR timings for the current page thread."""
    _OCR_CROP_DIAGNOSTICS.metrics = {
        "text_line_calls": 0,
        "text_line_seconds": 0.0,
        "text_line_inference_calls": 0,
        "text_line_inference_seconds": 0.0,
        "header_calls": 0,
        "header_seconds": 0.0,
        "header_inference_calls": 0,
        "header_inference_seconds": 0.0,
        "stamp_numeric_calls": 0,
        "stamp_numeric_seconds": 0.0,
        "stamp_numeric_inference_calls": 0,
        "stamp_numeric_inference_seconds": 0.0,
    }


def take_ocr_crop_diagnostics() -> dict[str, int | float]:
    """Return and clear crop-OCR measurements for the current page thread."""
    metrics = getattr(_OCR_CROP_DIAGNOSTICS, "metrics", None)
    _OCR_CROP_DIAGNOSTICS.metrics = None
    if not isinstance(metrics, dict):
        return {}
    return dict(metrics)


def _record_ocr_crop_diagnostics(
    kind: str,
    *,
    elapsed_seconds: float,
    inference_calls: int,
    inference_seconds: float,
) -> None:
    metrics = getattr(_OCR_CROP_DIAGNOSTICS, "metrics", None)
    if not isinstance(metrics, dict):
        return
    metrics[f"{kind}_calls"] += 1
    metrics[f"{kind}_seconds"] += max(0.0, float(elapsed_seconds))
    metrics[f"{kind}_inference_calls"] += max(0, int(inference_calls))
    metrics[f"{kind}_inference_seconds"] += max(0.0, float(inference_seconds))


def _cleanup_ocr_cache_if_due() -> None:
    """Avoid rescanning every cache JSON file after every page write.

    A full retention pass already runs at startup and on the maintenance loop.
    This throttled fallback keeps the cache bounded during long-running sessions
    without putting a directory-wide JSON scan on every OCR page's critical path.
    """
    global _OCR_CACHE_LAST_CLEANUP_MONOTONIC
    now = time.monotonic()
    with _OCR_CACHE_LOCK:
        if now - _OCR_CACHE_LAST_CLEANUP_MONOTONIC < _OCR_CACHE_CLEANUP_INTERVAL_SECONDS:
            return
        _OCR_CACHE_LAST_CLEANUP_MONOTONIC = now
    cleanup_ocr_cache()


def _ocr_cache_path(document_key: str, page_number: int, dpi: int) -> Path:
    model_identity = settings.ocr_model_identity
    identity = f"{_OCR_CACHE_VERSION}|{document_key}|{page_number}|{dpi}|{model_identity}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return _OCR_CACHE_DIR / f"docuflow-ocr-cache-{digest}.json"


def delete_document_ocr_cache(session_hash: str, document_sha256: str, page_count: int) -> int:
    """Delete the cached OCR words of every page of one PDF for one session.

    Cache files are named from (session, document, page, DPI, model); the DPI
    actually used is not recorded elsewhere, so every possible DPI is checked.
    Without a known page count, pages are probed until 20 in a row have none.
    """
    document_key = hashlib.sha256(f"{session_hash}|{document_sha256}".encode("utf-8")).hexdigest()
    removed = 0
    page = 1
    misses = 0
    limit = page_count if page_count > 0 else 100_000
    with _OCR_CACHE_LOCK:
        while page <= limit:
            found = False
            for dpi in range(72, 601):
                path = _ocr_cache_path(document_key, page, dpi)
                if path.exists():
                    try:
                        path.unlink()
                        removed += 1
                        found = True
                    except OSError:
                        pass
            if page_count <= 0:
                misses = 0 if found else misses + 1
                if misses >= 20:
                    break
            page += 1
    return removed


def _read_ocr_cache(path: Path) -> dict[str, Any] | None:
    """Read only cache records whose schema and OCR geometry are trustworthy."""
    try:
        if not path.is_file() or path.stat().st_size > 20 * 1024 * 1024:
            return None
        with path.open("r", encoding="utf-8") as cache_file:
            payload = json.load(cache_file)
        if not isinstance(payload, dict) or payload.get("version") != _OCR_CACHE_VERSION:
            return None

        entries = payload.get("entries")
        width, height = int(payload["image_width"]), int(payload["image_height"])
        created_at = float(payload["created_at"])
        if (
            not isinstance(entries, list)
            or width <= 0
            or height <= 0
            or not math.isfinite(created_at)
            or created_at <= 0
        ):
            return None
        now = time.time()
        absolute_age = now - created_at
        idle_age = now - path.stat().st_mtime
        if absolute_age < -300:
            return None
        if absolute_age > _OCR_CACHE_MAX_AGE_SECONDS or idle_age > _OCR_CACHE_IDLE_TTL_SECONDS:
            path.unlink(missing_ok=True)
            return None

        for entry in entries:
            if not isinstance(entry, dict) or not str(entry.get("text", "")).strip():
                return None
            points = entry.get("points")
            if not isinstance(points, list) or len(points) < 4:
                return None
            for point in points:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    return None
                x, y = float(point[0]), float(point[1])
                # Allow a small rasterization tolerance, but reject coordinates
                # that clearly belong to a different image/coordinate system.
                if (
                    not math.isfinite(x) or not math.isfinite(y)
                    or x < -2 or y < -2 or x > width + 2 or y > height + 2
                ):
                    return None
            confidence = float(entry.get("confidence", 0.0))
            if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                return None

        stamp_regions = payload.get("stamp_regions")
        if stamp_regions is not None and (
            not isinstance(stamp_regions, list)
            or any(
                not isinstance(box, list)
                or len(box) != 4
                or any(
                    not isinstance(value, (int, float))
                    or not math.isfinite(float(value))
                    or not 0.0 <= float(value) <= 1.0
                    for value in box
                )
                for box in stamp_regions
            )
        ):
            payload.pop("stamp_regions", None)
        # OCR words remain reusable when only the optional stamp detector has
        # changed. Recompute the visual hints from a fresh page raster without
        # forcing another OCR inference pass.
        if payload.get("stamp_detector_version") != _STAMP_DETECTOR_VERSION:
            payload.pop("stamp_regions", None)
        # Sliding idle TTL: a cache entry stays reusable while it is actively
        # being accessed, but the absolute age limit still bounds retention.
        os.utime(path, None)
        return payload
    except (OSError, ValueError, TypeError, KeyError, OverflowError, json.JSONDecodeError):
        return None



def cleanup_legacy_ocr_cache() -> int:
    """Delete entries from the pre-V1.4.4 cache location after its version was retired."""
    if _LEGACY_OCR_CACHE_DIR.resolve() == _OCR_CACHE_DIR.resolve():
        return 0
    removed = 0
    try:
        if not _LEGACY_OCR_CACHE_DIR.is_dir():
            return 0
        for legacy_file in _LEGACY_OCR_CACHE_DIR.glob("docuflow-ocr-cache-*.json"):
            try:
                legacy_file.unlink(missing_ok=True)
                removed += 1
            except OSError:
                continue
        for temporary in _LEGACY_OCR_CACHE_DIR.glob(".*.tmp"):
            try:
                if time.time() - temporary.stat().st_mtime > 3600:
                    temporary.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
    except OSError:
        return removed
    return removed


def cleanup_ocr_cache(*, now: float | None = None) -> dict[str, int]:
    """Prune page OCR entries by idle TTL, absolute age, and LRU byte budget."""
    global _OCR_CACHE_LAST_CLEANUP_MONOTONIC
    current = time.time() if now is None else float(now)
    removed = 0
    total_bytes = 0
    retained: list[tuple[float, Path, int]] = []
    try:
        _OCR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if os.name != "nt":
                os.chmod(_OCR_CACHE_DIR, 0o700)
        except OSError:
            pass
        with _OCR_CACHE_LOCK:
            for temporary in _OCR_CACHE_DIR.glob(".*.tmp"):
                try:
                    if current - temporary.stat().st_mtime > 3600:
                        temporary.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    continue
            for cache_file in _OCR_CACHE_DIR.glob("docuflow-ocr-cache-*.json"):
                try:
                    stat = cache_file.stat()
                    idle_age = current - stat.st_mtime
                    created_at = 0.0
                    if stat.st_size <= 20 * 1024 * 1024:
                        with cache_file.open("r", encoding="utf-8") as handle:
                            header = json.load(handle)
                        if isinstance(header, dict):
                            created_at = float(header.get("created_at", 0.0))
                    absolute_age = current - created_at
                    if (
                        not math.isfinite(created_at)
                        or created_at <= 0
                        or idle_age > _OCR_CACHE_IDLE_TTL_SECONDS
                        or absolute_age > _OCR_CACHE_MAX_AGE_SECONDS
                    ):
                        cache_file.unlink(missing_ok=True)
                        removed += 1
                        continue
                    retained.append((stat.st_mtime, cache_file, stat.st_size))
                    total_bytes += stat.st_size
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    cache_file.unlink(missing_ok=True)
                    removed += 1
            budget = adaptive_cache_budget_bytes(
                _OCR_CACHE_DIR,
                total_bytes,
                cap_bytes=(
                    settings.ocr_cache_max_mb * 1024 * 1024
                    if settings.ocr_cache_max_mb else None
                ),
                floor_bytes=_OCR_CACHE_MIN_BUDGET_BYTES,
                keep_free_bytes=settings.upload_min_free_disk_mb * 1024 * 1024,
            )
            for _last_access, cache_file, size in sorted(retained, key=lambda item: item[0]):
                if total_bytes <= budget:
                    break
                try:
                    cache_file.unlink(missing_ok=True)
                    total_bytes -= size
                    removed += 1
                except OSError:
                    pass
    except OSError:
        return {"removed": removed, "remaining_bytes": max(0, total_bytes)}
    _OCR_CACHE_LAST_CLEANUP_MONOTONIC = time.monotonic()
    return {"removed": removed, "remaining_bytes": max(0, total_bytes)}


def _write_ocr_cache(
    path: Path,
    entries: list[dict[str, Any]],
    width: int,
    height: int,
    stamp_regions: list[list[float]] | None = None,
    perspective_matrix: list[list[float]] | None = None,
    page_rotation: int = 0,
) -> None:
    """Write raw OCR output with bounded local retention."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if os.name != "nt":
                os.chmod(path.parent, 0o700)
        except OSError:
            pass
        payload = {
            "version": _OCR_CACHE_VERSION,
            "stamp_detector_version": _STAMP_DETECTOR_VERSION,
            "created_at": time.time(),
            "image_width": width,
            "image_height": height,
            "entries": entries,
        }
        if stamp_regions is not None:
            payload["stamp_regions"] = stamp_regions
        if perspective_matrix is not None:
            # OCR words are in the straightened frame; the matrix is needed to
            # rebuild that frame and to map results back on a cache hit.
            payload["perspective_matrix"] = perspective_matrix
        if page_rotation:
            # Words are in the upright (rotated) frame of an upside-down scan.
            payload["page_rotation"] = int(page_rotation)
        with _OCR_CACHE_LOCK:
            # Write beside the destination and replace atomically. Keeping the
            # temporary file on the same volume makes os.replace reliable on
            # Windows and prevents readers from observing partial JSON.
            temp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    prefix=f".{path.stem}.",
                    suffix=".tmp",
                    dir=path.parent,
                    delete=False,
                ) as cache_file:
                    temp_path = Path(cache_file.name)
                    json.dump(
                        payload, cache_file, ensure_ascii=False,
                        separators=(",", ":"), allow_nan=False,
                    )
                    cache_file.flush()
                    os.fsync(cache_file.fileno())
                os.replace(temp_path, path)
                temp_path = None
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)

            _cleanup_ocr_cache_if_due()
    except (OSError, ValueError, TypeError):
        # Caching is an optimization; serialization/storage failures must never
        # fail extraction or make the OCR result itself unavailable.
        return


def _deskew_image(image: Any) -> tuple[Any, Any | None, float]:
    """Correct only strongly supported page skew in the 0.5–3 degree range.

    Estimate the angle on a bounded preview, then apply the resulting affine
    transform to the original full-resolution raster. This reduces Canny/Hough
    work on high-resolution scans without reducing the OCR image resolution or
    changing the coordinate transform used to map word boxes back to the page.
    """
    try:
        import cv2
        import numpy as np

        if image is None or len(image.shape) < 2:
            return image, None, 0.0
        height, width = image.shape[:2]
        if width < 240 or height < 240:
            return image, None, 0.0
        analysis_image = image
        longest_side = max(width, height)
        analysis_limit = 1200
        if longest_side > analysis_limit:
            ratio = analysis_limit / float(longest_side)
            analysis_width = max(1, int(round(width * ratio)))
            analysis_height = max(1, int(round(height * ratio)))
            analysis_image = cv2.resize(
                image,
                (analysis_width, analysis_height),
                interpolation=cv2.INTER_AREA,
            )
        analysis_height, analysis_width = analysis_image.shape[:2]
        gray = cv2.cvtColor(analysis_image, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150, apertureSize=3)
        segments = cv2.HoughLinesP(
            edges, 1, np.pi / 1800,
            threshold=max(16, int(analysis_width * 0.025)),
            minLineLength=max(60, int(analysis_width * 0.16)),
            maxLineGap=max(8, int(analysis_width * 0.025)),
        )
        if segments is None:
            return image, None, 0.0
        angles: list[float] = []
        for segment in segments.reshape(-1, 4):
            x0, y0, x1, y1 = (float(value) for value in segment)
            dx, dy = x1 - x0, y1 - y0
            length = math.hypot(dx, dy)
            angle = math.degrees(math.atan2(dy, dx))
            if length >= analysis_width * 0.16 and abs(angle) <= 3.0:
                angles.append(angle)
        if len(angles) < 3:
            return image, None, 0.0
        angle = float(median(angles))
        aligned = [value for value in angles if abs(value - angle) <= 0.35]
        if len(aligned) < 3 or not 0.5 <= abs(angle) <= 3.0:
            return image, None, 0.0

        matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
        rotated = cv2.warpAffine(
            image, matrix, (width, height), flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
        )
        return rotated, matrix, angle
    except Exception:
        # Missing/unsupported preprocessing must leave the existing OCR path intact.
        return image, None, 0.0


def _map_entries_to_original_image(entries: list[dict[str, Any]], matrix: Any) -> None:
    """Map OCR polygons from the deskewed raster back to source-page pixels."""
    try:
        import cv2
        import numpy as np

        inverse = cv2.invertAffineTransform(matrix)
        for entry in entries:
            points = np.asarray(entry["points"], dtype="float64")
            homogeneous = np.column_stack((points, np.ones(len(points))))
            mapped = homogeneous @ inverse.T
            entry["points"] = [[float(x), float(y)] for x, y in mapped]
    except Exception:
        # A failed coordinate transform must not silently leave boxes in a
        # different coordinate system; mark it as unusable so OCR fails clearly.
        entries.clear()


def _detect_page_quad(image: Any) -> Any | None:
    """Four paper corners of a photographed / perspective-scanned page.

    Returns float32 [[tl], [tr], [br], [bl]] in image pixels, or None. Strict
    guards keep ordinary scans untouched: the paper must be a clearly brighter,
    convex quadrilateral covering 40-98.5% of the image, with a visibly darker
    surround, and at least one corner noticeably inset from the image corner.
    """
    try:
        import cv2
        import numpy as np

        if image is None or len(image.shape) < 2:
            return None
        height, width = image.shape[:2]
        if width < 400 or height < 400:
            return None
        ratio = 900.0 / float(max(width, height))
        small = cv2.resize(image, (max(1, int(width * ratio)), max(1, int(height * ratio))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
        blurred = cv2.GaussianBlur(gray, (7, 7), 0)
        _threshold, bright = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25))
        paper = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel)
        contours, _hierarchy = cv2.findContours(paper, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        contour = max(contours, key=cv2.contourArea)
        area_ratio = cv2.contourArea(contour) / float(small.shape[0] * small.shape[1])
        if not 0.40 <= area_ratio <= 0.985:
            return None
        hull = cv2.convexHull(contour)
        quad = None
        perimeter = cv2.arcLength(hull, True)
        for epsilon in (0.01, 0.015, 0.02, 0.03, 0.04):
            approx = cv2.approxPolyDP(hull, epsilon * perimeter, True)
            if len(approx) == 4:
                quad = approx.reshape(4, 2).astype("float32")
                break
        if quad is None or not cv2.isContourConvex(quad.reshape(-1, 1, 2).astype("int32")):
            return None
        mask = np.zeros_like(gray)
        cv2.fillConvexPoly(mask, quad.astype("int32"), 255)
        inside = float(gray[mask > 0].mean()) if (mask > 0).any() else 0.0
        outside = float(gray[mask == 0].mean()) if (mask == 0).any() else 255.0
        if inside - outside < 25.0:
            return None
        sums = quad.sum(axis=1)
        diffs = np.diff(quad, axis=1).reshape(-1)
        ordered = np.array([
            quad[np.argmin(sums)], quad[np.argmin(diffs)], quad[np.argmax(sums)], quad[np.argmax(diffs)],
        ], dtype="float32")
        sh, sw = small.shape[:2]
        corners = np.array([[0, 0], [sw - 1, 0], [sw - 1, sh - 1], [0, sh - 1]], dtype="float32")
        inset = np.linalg.norm(ordered - corners, axis=1) / float(max(sw, sh))
        if float(inset.max()) < 0.02:
            return None
        # Every corner of a fully visible sheet has background around it. A
        # corner on the image border is where the bright region ran into the
        # frame (paper cut off, or a white fill strip left by an earlier
        # rotation joining the paper), not a paper corner; warping to it
        # bends a straight page.
        border_x = max(2.0, sw * 0.01)
        border_y = max(2.0, sh * 0.01)
        for corner_x, corner_y in ordered:
            if (
                corner_x <= border_x or corner_x >= sw - 1 - border_x
                or corner_y <= border_y or corner_y >= sh - 1 - border_y
            ):
                return None
        return ordered / ratio
    except Exception:
        return None


def _perspective_matrix(quad: Any, width: int, height: int) -> Any:
    """Homography mapping the paper quadrilateral onto the whole raster."""
    import cv2
    import numpy as np

    target = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
    return cv2.getPerspectiveTransform(quad.astype("float32"), target)


def _valid_perspective_matrix(value: Any) -> list[list[float]] | None:
    try:
        matrix = [[float(item) for item in row] for row in value]
        if len(matrix) == 3 and all(len(row) == 3 for row in matrix) and all(
            math.isfinite(item) for row in matrix for item in row
        ):
            return matrix
    except (TypeError, ValueError):
        return None
    return None


def _rectified_virtual_page(original_page: Any, matrix: list[list[float]], dpi: int) -> tuple[Any, Any, bytes] | None:
    """A one-page in-memory PDF showing the straightened paper.

    OCR, line detection, crop re-reads and stamps all work on this page, so
    every coordinate shares one straight frame. Results are mapped back to the
    original page with ``map_rectified_geometry`` for source highlights.
    """
    try:
        import cv2
        import numpy as np

        # Straighten at the scan's own resolution (bounded like the ruling
        # analysis render), not at the OCR resolution. Thin, light table rules
        # did not survive a downscale followed by a perspective warp, so the
        # ruled grid of a photographed page lost columns. ``matrix`` is in
        # OCR-resolution pixels; conjugate it to the render resolution. Page
        # coordinates (and therefore OCR word positions) are unchanged.
        render_dpi = resolve_ocr_dpi(original_page, int(dpi), max_dpi=240)
        factor = float(render_dpi) / float(dpi)
        conjugate = np.diag([factor, factor, 1.0])
        render_matrix = conjugate @ np.array(matrix, dtype="float64") @ np.linalg.inv(conjugate)
        scale = float(render_dpi) / 72.0
        pixmap = original_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)[:, :, :3]
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
        warped = cv2.warpPerspective(
            image, render_matrix, (pixmap.width, pixmap.height),
            flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
        )
        ok, encoded = cv2.imencode(".png", warped)
        if not ok:
            return None
        png = encoded.tobytes()
        document = pymupdf.open()
        rect = original_page.rect
        page = document.new_page(width=float(rect.width), height=float(rect.height))
        page.insert_image(page.rect, stream=png)
        # Consumers pairing the table image with OCR pixel boxes expect the
        # OCR resolution; hand them that size, keep the sharp page for rules.
        ocr_png = png
        if factor != 1.0:
            ocr_size = (
                max(1, int(round(float(rect.width) * float(dpi) / 72.0))),
                max(1, int(round(float(rect.height) * float(dpi) / 72.0))),
            )
            ok, small = cv2.imencode(".png", cv2.resize(warped, ocr_size, interpolation=cv2.INTER_AREA))
            if ok:
                ocr_png = small.tobytes()
        return document, page, ocr_png
    except Exception:
        return None


def map_rectified_geometry(value: Any, matrix: list[list[float]], dpi: int) -> Any:
    """Map every ``*bbox*`` box (page points, rectified frame) to the original page."""
    import numpy as np

    scale = float(dpi) / 72.0
    inverse = np.linalg.inv(np.array(matrix, dtype="float64"))

    def map_box(box: list[float]) -> list[float]:
        x0, y0, x1, y1 = (float(item) * scale for item in box)
        points = np.array([[x0, y0, 1], [x1, y0, 1], [x1, y1, 1], [x0, y1, 1]], dtype="float64") @ inverse.T
        points = points[:, :2] / points[:, 2:3] / scale
        return [round(float(points[:, 0].min()), 2), round(float(points[:, 1].min()), 2),
                round(float(points[:, 0].max()), 2), round(float(points[:, 1].max()), 2)]

    def is_box(item: Any) -> bool:
        return (
            isinstance(item, (list, tuple)) and len(item) == 4
            and all(isinstance(part, (int, float)) and math.isfinite(float(part)) for part in item)
        )

    def map_any(item: Any) -> Any:
        if is_box(item):
            return map_box(list(item))
        if isinstance(item, list):
            return [map_any(part) for part in item]
        if isinstance(item, dict):
            return walk(item)
        return item

    def walk(item: Any) -> Any:
        if isinstance(item, dict):
            for key in list(item.keys()):
                if "bbox" in str(key):
                    item[key] = map_any(item[key])
                else:
                    item[key] = walk(item[key])
            return item
        if isinstance(item, list):
            return [walk(part) for part in item]
        return item

    return walk(value)


def ocr_dependencies_available() -> bool:
    """Return whether the runtime dependencies for local CPU OCR are importable."""
    return (
        importlib.util.find_spec("rapidocr") is not None
        and importlib.util.find_spec("onnxruntime") is not None
    )


def ocr_engine_params(tier: str | None = None, model: str | None = None) -> dict[str, Any]:
    """RapidOCR parameters shared by the app and the image build prefetch step.

    ``OCR_MODEL=ppocrv6-small`` (default, v2.23) replaces the recognizer with
    PP-OCRv6 small when its files are installed (``OCR_PPOCRV6_DIR``); the
    detector stays PP-OCRv5 mobile. ``model="ppocrv5"`` forces the earlier
    setup (used by the image build to bake the fallback models too).

    ``mobile``: PP-OCRv5 mobile detector + Latin-script mobile recognizer (fast;
    reads English and Indonesian, keeps word spacing).
    ``server``: PP-OCRv5 server detector + server recognizer (Chinese/English
    character set, larger and more accurate on dense or noisy scans).
    """
    from rapidocr import EngineType, ModelType, OCRVersion

    tier = (tier or settings.ocr_model_tier).strip().lower()
    server = tier == "server"
    params = {
        "Det.engine_type": EngineType.ONNXRUNTIME,
        "Det.lang_type": "multi",
        "Det.model_type": ModelType.SERVER if server else ModelType.MOBILE,
        "Det.ocr_version": OCRVersion.PPOCRV5,
        "Cls.engine_type": EngineType.ONNXRUNTIME,
        "Cls.lang_type": "multi",
        "Cls.model_type": ModelType.MOBILE,
        "Cls.ocr_version": OCRVersion.PPOCRV5,
        "Rec.engine_type": EngineType.ONNXRUNTIME,
        "Rec.lang_type": settings.ocr_effective_rec_lang if tier == settings.ocr_model_tier else ("ch" if server else "latin"),
        "Rec.model_type": ModelType.SERVER if server else ModelType.MOBILE,
        "Rec.ocr_version": OCRVersion.PPOCRV5,
        "Global.return_word_box": True,
        "Global.use_cls": settings.ocr_use_cls,
        "EngineConfig.onnxruntime.intra_op_num_threads": settings.ocr_intra_op_threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    }
    if model == "ppocrv6-small" or (model is None and tier == settings.ocr_model_tier and settings.ocr_uses_ppocrv6):
        files = settings.ocr_ppocrv6_files
        if files is not None:
            # v2.23: PP-OCRv6 small recognizer on the PP-OCRv5 mobile detector.
            params["Rec.model_path"] = str(files[0])
            params["Rec.rec_keys_path"] = str(files[1])
    return params


def _get_engine() -> Any:
    global _ENGINE, _ENGINE_FAILURE
    if _ENGINE is None:
        failure = _ENGINE_FAILURE
        if failure and time.monotonic() - failure[0] < _FAILURE_RETRY_SECONDS:
            raise RuntimeError(failure[1])
        with _ENGINE_LOCK:
            if _ENGINE is None:
                try:
                    from rapidocr import RapidOCR

                    _ENGINE = RapidOCR(params=ocr_engine_params())
                    _ENGINE_FAILURE = None
                except Exception as exc:
                    message = (
                        "Model OCR gagal dimuat: " + str(exc)[:300]
                        + " (model PP-OCRv5 diunduh otomatis saat pertama dipakai; "
                        "pastikan koneksi internet tersedia sekali, atau salin folder "
                        "rapidocr\\models dari environment yang sudah berhasil.)"
                    )
                    _ENGINE_FAILURE = (time.monotonic(), message)
                    raise RuntimeError(message) from exc
    return _ENGINE


def warmup_engine() -> dict[str, Any]:
    """Load all lazy ONNX sessions before reporting OCR as ready. Never raises."""
    with _WARMUP_LOCK:
        if _WARMUP["state"] == "ready":
            return dict(_WARMUP)
        start = time.perf_counter()
        _WARMUP.update(state="loading", error=None)
        try:
            engine = _get_engine()
            # RapidOCR constructs its facade eagerly but defers each ONNX
            # InferenceSession until the first detected text crop. Load the
            # pinned 3.10.0 sessions now so the first user upload does not pay
            # model-session initialization time.
            for loader_name in ("_load_det_model", "_load_cls_model", "_load_rec_model"):
                loader = getattr(engine, loader_name)
                loader()
            _WARMUP.update(
                state="ready", error=None,
                seconds=round(time.perf_counter() - start, 2),
            )
        except Exception as exc:  # noqa: BLE001 - reported through health endpoint
            _WARMUP.update(state="failed", error=str(exc)[:500])
        return dict(_WARMUP)


def get_ocr_runtime_status() -> dict[str, Any]:
    """Small, cheap status summary for the health endpoint."""
    return {
        "dependencies_installed": ocr_dependencies_available(),
        "engine_state": _WARMUP["state"],
        "load_seconds": _WARMUP["seconds"],
        "error": _WARMUP["error"],
    }


def _plain(value: Any) -> Any:
    return value.tolist() if hasattr(value, "tolist") else value


def _entries_from_result(result: Any) -> list[dict[str, Any]]:
    word_results = getattr(result, "word_results", None)
    entries: list[dict[str, Any]] = []
    for line_words in word_results or []:
        for item in line_words or []:
            try:
                text, confidence, box = item
                box = _plain(box)
                raw_text = str(text)
                if not raw_text.strip() or box is None or len(box) < 4:
                    continue
                points = [(float(p[0]), float(p[1])) for p in box]
                entries.append({
                    # Keep the recognizer's exact string alongside the trimmed
                    # version used by the existing geometry/table pipeline.
                    "text": raw_text.strip(),
                    "raw_text": raw_text,
                    "confidence": float(confidence),
                    "points": points,
                })
            except (TypeError, ValueError, IndexError):
                continue
    return entries



_GLUED_WORD = re.compile(r"([^A-Za-z]*)([A-Za-z]{7,})([^A-Za-z]*)")
_SHORT_JOINING_WORDS = frozenset({
    "in", "on", "of", "to", "at", "by", "or", "an", "as", "is", "no", "up",
    "di", "ke", "dan", "dr", "yg",
})


def _is_vocabulary_word(word: str) -> bool:
    try:
        from backend.engine.table_extraction.hunspell_adapter import is_hunspell_word
        from backend.engine.table_extraction.local_dictionary import is_local_dictionary_word
    except Exception:  # pragma: no cover - dictionaries are optional
        return False
    lowered = word.casefold()
    try:
        return bool(is_local_dictionary_word(lowered) or is_hunspell_word(lowered))
    except Exception:  # noqa: BLE001 - a dictionary failure only skips the split
        return False


def _visible_gaps(gray: Any, box: tuple[int, int, int, int]) -> tuple[list[float], int]:
    """Centres (relative to the box's left edge) of blank columns wide enough
    to be a word space, and the box width. Letter gaps at office scan
    resolutions are 1-3 px; a space is about a sixth of the text height."""
    import numpy as np

    x0, y0, x1, y1 = box
    crop = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
    if crop.size == 0 or crop.shape[0] < 8 or crop.shape[1] < 20:
        return [], 0
    height = crop.shape[0]
    # The middle of the letter height; the blank under the bar of a "T" can
    # look like a space here, which the dictionary rules below rule out
    # (a cut never splits a dictionary word, pieces are real words).
    band = crop[int(height * 0.2):int(height * 0.85)]
    threshold = min(160, int(float(np.median(band)) * 0.72))
    blank = (band < threshold).sum(axis=0) == 0
    minimum = max(4, int(round(height * 0.14)))
    gaps: list[float] = []
    start = None
    for column, is_blank in enumerate(blank):
        if is_blank and start is None:
            start = column
        elif not is_blank and start is not None:
            if start > 0 and column - start >= minimum:
                gaps.append((start + column) / 2.0)
            start = None
    return gaps, crop.shape[1]


def _split_glued_words(entries: list[dict[str, Any]], image_path: Path) -> list[dict[str, Any]]:
    """Restore spaces the recognizer dropped inside one word box (v2.22).

    A word box like "HAMBURGERBUN" is split only when both kinds of evidence
    agree: the page image shows a blank gap as wide as a word space inside
    the box, and splitting at that gap (give or take one letter) leaves only
    dictionary words. Brand names and unknown words therefore stay intact.
    """
    candidates = [
        (index, match) for index, entry in enumerate(entries)
        if (match := _GLUED_WORD.fullmatch(str(entry.get("text") or "")))
        and not _is_vocabulary_word(match.group(2))
    ]
    if not candidates:
        return entries
    try:
        import cv2

        gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    except Exception:  # noqa: BLE001 - splitting is an optional refinement
        return entries
    if gray is None:
        return entries
    replacements: dict[int, list[dict[str, Any]]] = {}
    for index, match in candidates:
        entry = entries[index]
        points = entry.get("points") or []
        if len(points) < 4:
            continue
        xs = [float(point[0]) for point in points]
        ys = [float(point[1]) for point in points]
        left, right = min(xs), max(xs)
        box = (int(left), int(min(ys)), int(round(right)), int(round(max(ys))))
        gaps, width = _visible_gaps(gray, box)
        if not gaps or not width:
            continue
        prefix, word, suffix = match.group(1), match.group(2), match.group(3)
        text = str(entry.get("text") or "")
        # Character positions are estimated proportionally inside the box.
        per_char = width / max(1, len(text))
        cuts: list[int] = []
        previous = 0
        ok = True
        for gap in gaps:
            estimate = int(round(gap / per_char)) - len(prefix)
            choice = None
            for cut in sorted(range(estimate - 1, estimate + 2), key=lambda value: abs(value - estimate)):
                if previous + 2 <= cut <= len(word) - 2 and _is_vocabulary_word(word[previous:cut]):
                    choice = cut
                    break
            if choice is None:
                ok = False
                break
            cuts.append(choice)
            previous = choice
        if not ok or not cuts or not _is_vocabulary_word(word[cuts[-1]:]):
            continue
        pieces = [word[start:end] for start, end in zip([0] + cuts, cuts + [len(word)])]
        # Short pieces only when they are everyday joining words; and never cut
        # a word that is itself a dictionary word ("COCK|TAIL" -> "COCKTAIL").
        if any(len(piece) < 3 and piece.casefold() not in _SHORT_JOINING_WORDS for piece in pieces):
            continue
        kept: list[int] = []
        for position, cut in enumerate(cuts):
            start = kept[-1] if kept else 0
            end = cuts[position + 1] if position + 1 < len(cuts) else len(word)
            if _is_vocabulary_word(word[start:end]):
                continue
            kept.append(cut)
        cuts = kept
        if not cuts:
            continue
        pieces = [word[start:end] for start, end in zip([0] + cuts, cuts + [len(word)])]
        pieces[0] = prefix + pieces[0]
        pieces[-1] = pieces[-1] + suffix
        offsets = [0] + [len(prefix) + cut for cut in cuts] + [len(text)]
        top, bottom = min(ys), max(ys)
        parts = []
        for piece, start, end in zip(pieces, offsets[:-1], offsets[1:]):
            x_start = left + start * per_char
            x_end = left + end * per_char
            parts.append({
                **entry,
                "text": piece,
                "raw_text": piece,
                "points": [(x_start, top), (x_end, top), (x_end, bottom), (x_start, bottom)],
                "split_from": text,
            })
        replacements[index] = parts
    if not replacements:
        return entries
    result: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        result.extend(replacements.get(index, [entry]))
    return result


def _dedupe_normalized_stamp_regions(
    regions: list[list[float]] | None,
    *,
    overlap_threshold: float = 0.85,
) -> list[list[float]]:
    """Collapse near-identical stamp-region boxes without merging distinct marks."""
    unique: list[list[float]] = []
    for raw in regions or []:
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            continue
        try:
            box = [float(value) for value in raw]
        except (TypeError, ValueError, OverflowError):
            continue
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        duplicate = False
        for existing in unique:
            overlap_w = max(0.0, min(box[2], existing[2]) - max(box[0], existing[0]))
            overlap_h = max(0.0, min(box[3], existing[3]) - max(box[1], existing[1]))
            intersection = overlap_w * overlap_h
            smaller_area = min(
                (box[2] - box[0]) * (box[3] - box[1]),
                (existing[2] - existing[0]) * (existing[3] - existing[1]),
            )
            if smaller_area > 0.0 and intersection / smaller_area >= overlap_threshold:
                duplicate = True
                break
        if not duplicate:
            unique.append(box)
    return unique

def _detect_colored_stamp_regions(
    image_bytes: bytes | None,
    *,
    decoded_image: Any | None = None,
) -> list[list[float]]:
    """Find conservative colored-ink stamp regions in a page raster.

    Dense round marks and sparse, elongated seal boxes are both retained as
    review hints. The detector never masks pixels or changes OCR text.
    Normalized boxes keep the cache independent from raster dimensions.
    """
    if not image_bytes and decoded_image is None:
        return []
    try:
        import cv2
        import numpy as np

        image = decoded_image
        if image is None:
            image = cv2.imdecode(
                np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
            )
        if image is None or len(image.shape) < 2:
            return []
        height, width = image.shape[:2]
        if width < 80 or height < 80:
            return []
        # Stamp detection is only a review hint, not OCR input. A preview is
        # sufficient for the relatively large colored regions we retain and
        # avoids repeatedly processing multi-megapixel rasters at full size.
        longest_side = max(width, height)
        # Keep enough raster detail to connect sparse rectangular seal borders.
        # At smaller previews these outlines fragment into unrelated OCR strokes.
        preview_limit = 2200
        downscaled = longest_side > preview_limit
        if downscaled:
            ratio = preview_limit / float(longest_side)
            image = cv2.resize(
                image,
                (max(1, int(round(width * ratio))), max(1, int(round(height * ratio)))),
                interpolation=cv2.INTER_AREA,
            )
            height, width = image.shape[:2]
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        # Saturated ink is distinct from typical black table text and gray rules.
        mask = cv2.inRange(
            hsv,
            np.array([0, 35, 45], dtype=np.uint8),
            np.array([179, 255, 255], dtype=np.uint8),
        )
        kernel_size = max(5, int(min(width, height) * 0.007) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        connected = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(connected, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        page_area = float(width * height)
        min_side = max(
            14 if downscaled else 28,
            int(min(width, height) * 0.035),
        )
        max_side = int(min(width, height) * 0.35)
        regions: list[list[float]] = []
        for contour in contours:
            x, y, box_width, box_height = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            ratio = box_width / max(1.0, float(box_height))
            extent = area / max(1.0, float(box_width * box_height))
            dense_round_mark = bool(
                0.68 <= ratio <= 1.48
                and extent >= 0.38
                and area / page_area >= 0.0008
            )
            # Rectangular stamps often consist mostly of an outlined border and
            # sparse internal text. Their contour extent is therefore much
            # lower than a circular stamp. Admit only substantial, moderately
            # wide boxes with a minimum amount of connected colored ink; this
            # remains a review-only hint and does not suppress source content.
            sparse_rectangular_seal = bool(
                1.05 <= ratio <= 2.80
                and box_width >= max(48, int(min(width, height) * 0.055))
                and box_height >= max(28, int(min(width, height) * 0.025))
                and area / page_area >= 0.0010
                and extent >= 0.015
            )
            if (
                min(box_width, box_height) < min_side
                or max(box_width, box_height) > max_side
                or not (dense_round_mark or sparse_rectangular_seal)
            ):
                continue
            regions.append([
                round(x / width, 6),
                round(y / height, 6),
                round((x + box_width) / width, 6),
                round((y + box_height) / height, 6),
            ])
        return regions
    except Exception:
        # Optional visual analysis must never interrupt OCR extraction.
        return []


def _has_stamp_border(region_mask: Any) -> bool:
    """True when colored ink in the region draws a closed outline (ring or box).

    Round and rectangular stamps have a printed border. Colored printed text
    (a blue form template, a red heading) has none, and is never erased.

    v2.47: the outline has to be drawn, not only suggested. Lines of blue pen
    writing close together also touch the edge of their own block all the way
    round, letter by letter, and six written amounts were erased as a "stamp".
    A printed border is one stroke that runs around the whole mark.
    """
    import cv2
    import numpy as np

    height, width = region_mask.shape[:2]
    if height < 20 or width < 20:
        return False
    near = cv2.dilate(region_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    closed = cv2.morphologyEx(region_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return False
    largest = max(contours, key=cv2.contourArea)
    if len(largest) < 20:
        return False

    # Small gaps of a worn border are bridged, the space between text lines is not.
    pieces = cv2.morphologyEx(region_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    _count, labels, stats, _centers = cv2.connectedComponentsWithStats((pieces > 0).astype(np.uint8), connectivity=8)
    around = (stats[:, cv2.CC_STAT_WIDTH] >= 0.6 * width) & (stats[:, cv2.CC_STAT_HEIGHT] >= 0.6 * height)
    around[0] = False
    # A borderless mark of large printed capitals ("RECEIVED" with a tall first
    # letter over the date) has one letter about as high as the whole mark.
    tall_letter = bool((
        (stats[1:, cv2.CC_STAT_HEIGHT] >= 0.7 * height) & (stats[1:, cv2.CC_STAT_WIDTH] <= 0.35 * width)
        & (stats[1:, cv2.CC_STAT_AREA] >= 0.25 * stats[1:, cv2.CC_STAT_HEIGHT] * stats[1:, cv2.CC_STAT_WIDTH])
    ).any())
    drawn = cv2.dilate(around[labels].astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))

    def coverage(points: list[tuple[float, float]]) -> float:
        hits = border = 0
        for x, y in points:
            xi, yi = int(round(x)), int(round(y))
            if 0 <= xi < width and 0 <= yi < height and near[yi, xi]:
                hits += 1
                border += int(drawn[yi, xi] > 0)
        return hits / max(1, len(points)) if tall_letter or border >= 0.6 * hits else 0.0

    (cx, cy), (major, minor), angle = cv2.fitEllipse(largest)
    theta = np.deg2rad(angle)
    ring = []
    for step in range(96):
        t = 2.0 * np.pi * step / 96.0
        ex, ey = (major / 2.0) * np.cos(t), (minor / 2.0) * np.sin(t)
        ring.append((cx + ex * np.cos(theta) - ey * np.sin(theta), cy + ex * np.sin(theta) + ey * np.cos(theta)))
    x, y, box_width, box_height = cv2.boundingRect(largest)
    box = []
    for step in range(24):
        f = step / 23.0
        box += [(x + f * (box_width - 1), y + 1), (x + f * (box_width - 1), y + box_height - 2),
                (x + 1, y + f * (box_height - 1)), (x + box_width - 2, y + f * (box_height - 1))]
    return max(coverage(ring), coverage(box)) >= 0.7


def _remove_colored_stamp_ink(image: Any) -> Any | None:
    """v2.29: white out colored stamp ink before page OCR; None when nothing changed.

    A blue or red stamp over printed text makes the line detector merge or drop
    the text beneath it, so an item can vanish from the table. Inside each
    stamp region found by the colored-stamp detector, saturated ink is turned
    to paper. Pixels dark in every channel stay: where black text and stamp
    ink overlap, the black text wins. A region that is mostly colored (a filled banner or cell
    shading with white text in it) is left alone, so printed content is never
    erased, and neither is colored ink without a stamp's ring or box border
    (a blue form template, a red heading). The image used for crops, previews
    and stamp flags is unchanged.
    """
    try:
        import cv2
        import numpy as np

        if image is None or len(getattr(image, "shape", ())) != 3:
            return None
        height, width = image.shape[:2]
        regions = _detect_colored_stamp_regions(None, decoded_image=image)
        if not regions:
            return None
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        colored = ((hsv[..., 1] >= 30) & (hsv[..., 2] >= 60)).astype(np.uint8)
        pad = max(4, int(min(width, height) * 0.004))
        cleaned = image.copy()
        changed = False
        for box in regions:
            x0 = max(0, int(float(box[0]) * width) - pad)
            y0 = max(0, int(float(box[1]) * height) - pad)
            x1 = min(width, int(float(box[2]) * width) + pad)
            y1 = min(height, int(float(box[3]) * height) + pad)
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            region = colored[y0:y1, x0:x1]
            density = float(region.mean())
            if density < 0.003 or density > 0.40:
                continue
            if not _has_stamp_border(region * 255):
                continue  # colored printed text, not a stamp: keep it
            spread = cv2.dilate(region, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
            # Blue or red ink is bright in its own channel (V >= 95) even where
            # its luminance is low; black text and black-over-stamp pixels are
            # dark in every channel and stay.
            local_hsv = hsv[y0:y1, x0:x1]
            target = (spread > 0) & (local_hsv[..., 2] >= 95) & (
                (local_hsv[..., 1] >= 30) | (gray[y0:y1, x0:x1] >= 150)
            )
            if not target.any():
                continue
            cleaned[y0:y1, x0:x1][target] = 255
            changed = True
        return cleaned if changed else None
    except Exception:
        return None


def get_page_stamp_regions(page: Any, *, dpi: int = 150) -> list[list[float]]:
    """Return conservative colored-ink review regions in source-page points.

    OCRPageProxy exposes a cached detector result directly. Native/digital pages
    use the same raster detector as a visual side channel, without invoking OCR
    and without changing extracted text. Results are cached on the PyMuPDF page
    object so multiple tables on one page do not trigger repeated rendering.
    """
    getter = getattr(page, "get_stamp_regions", None)
    if callable(getter):
        try:
            return [
                [float(value) for value in box]
                for box in (getter() or [])
                if isinstance(box, (list, tuple)) and len(box) == 4
                and float(box[2]) > float(box[0])
                and float(box[3]) > float(box[1])
            ]
        except Exception:
            return []

    source_page = getattr(page, "_page", page)
    cached = getattr(source_page, "_docuflow_stamp_regions_points", None)
    if isinstance(cached, list):
        return [list(box) for box in cached]

    try:
        rect = getattr(page, "rect", None) or getattr(source_page, "rect", None)
        if rect is None:
            return []
        width = float(rect.width)
        height = float(rect.height)
        if width <= 0 or height <= 0:
            return []
        render_page = source_page
        # v2.32: bounded, so an oversized page cannot exhaust memory.
        stamp_dpi = bounded_dpi(rect, max(72, int(dpi)), MAX_STAMP_RENDER_PIXELS)
        pixmap = render_page.get_pixmap(
            matrix=pymupdf.Matrix(stamp_dpi / 72.0, stamp_dpi / 72.0),
            alpha=False,
        )
        normalized = _detect_colored_stamp_regions(pixmap.tobytes("png"))
        normalized = _dedupe_normalized_stamp_regions(normalized)
        x0 = float(getattr(rect, "x0", 0.0))
        y0 = float(getattr(rect, "y0", 0.0))
        regions = [
            [
                max(x0, x0 + float(box[0]) * width),
                max(y0, y0 + float(box[1]) * height),
                min(x0 + width, x0 + float(box[2]) * width),
                min(y0 + height, y0 + float(box[3]) * height),
            ]
            for box in normalized
            if isinstance(box, (list, tuple)) and len(box) == 4
        ]
        regions = [box for box in regions if box[2] > box[0] and box[3] > box[1]]
        try:
            setattr(source_page, "_docuflow_stamp_regions_points", regions)
        except Exception:
            pass
        return [list(box) for box in regions]
    except Exception:
        # Optional visual review must never interrupt extraction. The caller
        # preserves an explicit empty-detection result rather than inventing a box.
        return []


def page_shear_offset(page: Any, x: float) -> float:
    """Vertical offset (pt) from the levelled OCR frame to the page image at x."""
    try:
        return float(getattr(page, "_shear_k", 0.0) or 0.0) * float(x)
    except (TypeError, ValueError):
        return 0.0


def render_source_crop(
    page: Any, bbox: tuple[float, float, float, float] | list[float], scale: float,
) -> Any | None:
    """RGB image of ``bbox`` (levelled OCR frame) cut from the source page.

    On a skewed scan the OCR word boxes are levelled by a shear; the same
    shear is undone here so the crop shows the cell the words came from, not
    a band one or two rows away (v2.24). Digital and level pages render the
    plain clip as before.
    """
    import cv2
    import numpy as np

    source_page = getattr(page, "_page", page)
    if not callable(getattr(source_page, "get_pixmap", None)):
        return None
    x0, y0, x1, y1 = (float(value) for value in bbox)
    # v2.32: a crop of an oversized region stays within the pixel budget.
    scale = bounded_scale(pymupdf.Rect(x0, y0, x1, y1), float(scale))
    shear = float(getattr(page, "_shear_k", 0.0) or 0.0)
    if abs(shear) < 1e-4:
        pixmap = source_page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            clip=pymupdf.Rect(x0, y0, x1, y1),
            alpha=False,
        )
        return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, pixmap.n
        )[:, :, :3].copy()
    tops = (y0 + shear * x0, y0 + shear * x1)
    bottoms = (y1 + shear * x0, y1 + shear * x1)
    page_rect = source_page.rect
    clip = pymupdf.Rect(x0, min(tops), x1, max(bottoms)) & page_rect
    if clip.is_empty:
        return None
    pixmap = source_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
    source = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )[:, :, :3].copy()
    width = max(1, int(round((x1 - x0) * scale)))
    height = max(1, int(round((y1 - y0) * scale)))
    # dst(u, v) = src(u + a, shear * u + v + b): levelled crop pixel -> page pixel.
    a = (x0 - float(clip.x0)) * scale
    b = (y0 + shear * x0 - float(clip.y0)) * scale
    matrix = np.array([[1.0, 0.0, a], [shear, 1.0, b]], dtype=np.float64)
    return cv2.warpAffine(
        source, matrix, (width, height),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
    )


def recognize_stamp_occluded_numeric_crop(
    page: Any, bbox: tuple[float, float, float, float] | list[float],
) -> dict[str, Any] | None:
    """Re-read one small numeric cell after suppressing colored ink and rules.

    This is an opt-in recovery probe for cells already identified as overlapping
    a colored stamp. It renders only the supplied cell crop at high resolution,
    uses the existing RapidOCR recognizer, and never changes the page OCR cache.
    """
    crop_started = time.perf_counter()
    inference_seconds = 0.0
    inference_calls = 0
    source_page = getattr(page, "_page", page)
    try:
        if not callable(getattr(source_page, "get_pixmap", None)):
            return None
        x0, y0, x1, y1 = (float(value) for value in bbox)
        if x1 <= x0 or y1 <= y0 or x1 - x0 > 160.0 or y1 - y0 > 45.0:
            return None
        import cv2
        import numpy as np

        scale = 600.0 / 72.0
        image = render_source_crop(page, (x0, y0, x1, y1), scale)
        if image is None or image.shape[1] < 20 or image.shape[0] < 12:
            return None
        hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
        saturated = (hsv[:, :, 1] >= 35) & (hsv[:, :, 2] >= 65)
        if not np.any(saturated):
            return None
        hue_histogram = np.bincount(hsv[:, :, 0][saturated], minlength=180)
        dominant_hue = int(np.argmax(hue_histogram))
        hue_distance = np.abs(hsv[:, :, 0].astype(np.int16) - dominant_hue)
        hue_distance = np.minimum(hue_distance, 180 - hue_distance)
        colored_ink = saturated & (hue_distance <= 18)
        engine = _get_engine()
        recognizer = getattr(engine, "recognize_txt", None)
        if not callable(recognizer):
            return None

        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        max_channel = np.max(image, axis=2)
        variant_sources = []
        white_stamp = image.copy()
        white_stamp[colored_ink] = 255
        variant_sources.append(white_stamp)
        if np.any(colored_ink):
            max_channel_stamp = image.copy()
            max_channel_stamp[colored_ink] = np.repeat(
                max_channel[colored_ink, None], 3, axis=1
            )
            variant_sources.append(max_channel_stamp)
            luminance_stamp = image.copy()
            luminance_stamp[colored_ink] = np.repeat(
                gray[colored_ink, None], 3, axis=1
            )
            variant_sources.append(luminance_stamp)

        variant_readings: list[dict[str, Any]] = []
        for variant_source in variant_sources:
            variant_gray = cv2.cvtColor(variant_source, cv2.COLOR_RGB2GRAY)
            ink = cv2.threshold(
                variant_gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
            )[1]
            horizontal_kernel = cv2.getStructuringElement(
                cv2.MORPH_RECT, (max(15, int(ink.shape[1] * 0.35)), 1)
            )
            horizontal_rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, horizontal_kernel)
            cleaned = cv2.subtract(ink, horizontal_rules)
            recognition_image = cv2.cvtColor(255 - cleaned, cv2.COLOR_GRAY2RGB)
            inference_started = time.perf_counter()
            try:
                with _OCR_INFERENCE_SEMAPHORE:
                    output = recognizer([recognition_image])
            finally:
                inference_seconds += time.perf_counter() - inference_started
                inference_calls += 1
            texts = list(getattr(output, "txts", None) or [])
            scores = list(getattr(output, "scores", None) or [])
            if len(texts) != 1 or not str(texts[0]).strip() or not scores:
                continue
            variant_readings.append({
                "text": str(texts[0]).strip(),
                "confidence": max(0.0, min(1.0, float(scores[0]))),
            })
            if variant_readings[-1]["confidence"] >= 0.90:
                break

        if not variant_readings:
            return None
        best_reading = max(variant_readings, key=lambda item: item["confidence"])
        return {
            **best_reading,
            "variant_readings": variant_readings,
        }
    except Exception:
        # A failed optional crop probe must leave the normal review fallback intact.
        return None
    finally:
        _record_ocr_crop_diagnostics(
            "stamp_numeric",
            elapsed_seconds=time.perf_counter() - crop_started,
            inference_calls=inference_calls,
            inference_seconds=inference_seconds,
        )


def recognize_ocr_text_line_crop(
    page: Any,
    bbox: tuple[float, float, float, float] | list[float],
    *,
    dpi: int = 450,
    remove_colored_ink: bool = False,
) -> dict[str, Any] | None:
    """Read one geometrically isolated text line omitted by full-page OCR.

    This crop path is intended for rare row-baseline gaps found during table
    validation. It uses the existing RapidOCR recognizer and does not change or
    repopulate the page OCR cache.
    """
    crop_started = time.perf_counter()
    inference_seconds = 0.0
    inference_calls = 0
    source_page = getattr(page, "_page", page)
    try:
        if not callable(getattr(source_page, "get_pixmap", None)):
            return None
        x0, y0, x1, y1 = (float(value) for value in bbox)
        width, height = x1 - x0, y1 - y0
        if (
            width < 20.0 or height < 5.0 or width > 800.0 or height > 36.0
            or dpi < 150 or dpi > 600
        ):
            return None
        import cv2
        import numpy as np

        scale = float(dpi) / 72.0
        image = render_source_crop(page, (x0, y0, x1, y1), scale)
        if image is None or image.shape[1] < 30 or image.shape[0] < 12:
            return None
        if remove_colored_ink:
            # v2.29: a cell under a blue or red stamp is read without the stamp.
            hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
            stamp_ink = (hsv[..., 2] >= 95) & (hsv[..., 1] >= 30)
            if stamp_ink.any():
                image = image.copy()
                image[stamp_ink] = 255
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        ink = cv2.threshold(
            gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )[1]
        horizontal_kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (max(15, int(ink.shape[1] * 0.35)), 1)
        )
        horizontal_rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, horizontal_kernel)
        cleaned = cv2.subtract(ink, horizontal_rules)
        recognition_image = cv2.cvtColor(255 - cleaned, cv2.COLOR_GRAY2RGB)
        engine = _get_engine()
        recognizer = getattr(engine, "recognize_txt", None)
        if not callable(recognizer):
            return None
        inference_started = time.perf_counter()
        try:
            with _OCR_INFERENCE_SEMAPHORE:
                output = recognizer([recognition_image])
        finally:
            inference_seconds += time.perf_counter() - inference_started
            inference_calls += 1
        texts = list(getattr(output, "txts", None) or [])
        scores = list(getattr(output, "scores", None) or [])
        if len(texts) != 1 or not str(texts[0]).strip() or not scores:
            return None
        return {
            "text": str(texts[0]).strip(),
            "confidence": max(0.0, min(1.0, float(scores[0]))),
            "crop_bbox": [x0, y0, x1, y1],
        }
    except Exception:
        # A failed localized read must never interrupt normal table output.
        return None
    finally:
        _record_ocr_crop_diagnostics(
            "text_line",
            elapsed_seconds=time.perf_counter() - crop_started,
            inference_calls=inference_calls,
            inference_seconds=inference_seconds,
        )



def recognize_ocr_header_crop(
    page: Any,
    bbox: tuple[float, float, float, float] | list[float],
    *,
    dpi: int = 450,
    fast_accept: bool = False,
    expected_text: str | None = None,
) -> dict[str, Any] | None:
    """Recognize one short table-header cell with several safe image variants.

    Unlike the body-line crop, a header cell often contains short text bounded
    by table rules. This path renders the same source crop, suppresses only
    detected rules at the crop edges, and tests grayscale/contrast/sharpened/
    threshold variants with the existing PP-OCRv5 recognizer. It never writes to
    the page OCR cache and does not alter normal full-page OCR.
    """
    crop_started = time.perf_counter()
    inference_seconds = 0.0
    inference_calls = 0
    source_page = getattr(page, "_page", page)
    try:
        if not callable(getattr(source_page, "get_pixmap", None)):
            return None
        x0, y0, x1, y1 = (float(value) for value in bbox)
        width, height = x1 - x0, y1 - y0
        if (
            width < 20.0 or height < 5.0 or width > 800.0 or height > 36.0
            or dpi < 150 or dpi > 600
        ):
            return None
        import cv2
        import numpy as np

        scale = float(dpi) / 72.0
        image = render_source_crop(page, (x0, y0, x1, y1), scale)
        if image is None or image.shape[1] < 30 or image.shape[0] < 12:
            return None
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)

        # Remove table rules only when they are geometrically long and touch the
        # outer crop margins. This avoids deleting vertical glyph strokes in the
        # interior of short labels such as "Qty".
        ink = cv2.threshold(
            gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )[1]
        horizontal_kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (max(21, int(ink.shape[1] * 0.42)), 1)
        )
        horizontal_rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, horizontal_kernel)
        cleaned_ink = cv2.subtract(ink, horizontal_rules)

        vertical_kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (1, max(15, int(ink.shape[0] * 0.55)))
        )
        vertical_rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, vertical_kernel)
        edge_width = max(3, int(ink.shape[1] * 0.06))
        edge_mask = np.zeros_like(vertical_rules)
        edge_mask[:, :edge_width] = 255
        edge_mask[:, -edge_width:] = 255
        edge_vertical_rules = cv2.bitwise_and(vertical_rules, edge_mask)
        cleaned_ink = cv2.subtract(cleaned_ink, edge_vertical_rules)
        rule_cleaned_gray = 255 - cleaned_ink

        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        blur = cv2.GaussianBlur(clahe, (0, 0), 1.0)
        sharpened = cv2.addWeighted(clahe, 1.35, blur, -0.35, 0)
        adaptive = cv2.adaptiveThreshold(
            rule_cleaned_gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            31,
            9,
        )

        source_variants = [
            ("grayscale", gray),
            ("clahe_sharpened", sharpened),
            ("rule_removed_otsu", rule_cleaned_gray),
            ("rule_removed_adaptive", adaptive),
        ]
        recognizer_engine = _get_engine()
        recognizer = getattr(recognizer_engine, "recognize_txt", None)
        if not callable(recognizer):
            return None

        variant_readings: list[dict[str, Any]] = []
        expected_normalized = re.sub(
            r"[^a-z0-9]+", "", str(expected_text or "").casefold()
        )
        for variant_name, variant_gray in source_variants:
            # Two-times enlargement supplies a recognition-friendly text height
            # without synthesizing content or changing the source geometry.
            enlarged = cv2.resize(
                variant_gray,
                None,
                fx=2.0,
                fy=2.0,
                interpolation=cv2.INTER_CUBIC,
            )
            pad_y = max(12, int(enlarged.shape[0] * 0.16))
            pad_x = max(14, int(enlarged.shape[1] * 0.035))
            padded = cv2.copyMakeBorder(
                enlarged, pad_y, pad_y, pad_x, pad_x,
                cv2.BORDER_CONSTANT, value=255,
            )
            recognition_image = cv2.cvtColor(padded, cv2.COLOR_GRAY2RGB)
            inference_started = time.perf_counter()
            try:
                with _OCR_INFERENCE_SEMAPHORE:
                    output = recognizer([recognition_image])
            finally:
                inference_seconds += time.perf_counter() - inference_started
                inference_calls += 1
            texts = list(getattr(output, "txts", None) or [])
            scores = list(getattr(output, "scores", None) or [])
            if len(texts) != 1 or not str(texts[0]).strip() or not scores:
                continue
            try:
                confidence = float(scores[0])
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(confidence):
                continue
            recognized_text = str(texts[0]).strip()
            variant_readings.append({
                "variant": variant_name,
                "text": recognized_text,
                "confidence": max(0.0, min(1.0, confidence)),
            })
            recognized_normalized = re.sub(
                r"[^a-z0-9]+", "", recognized_text.casefold()
            )
            # Once the first variant independently confirms the existing source
            # header, further variants cannot change the extracted table value.
            # Mismatches still use the original multi-variant correction path.
            if (
                expected_normalized
                and recognized_normalized == expected_normalized
                and confidence >= 0.90
            ):
                break
            # For a blank header, the downstream selector already accepts one
            # reading at >=0.90. Stop there instead of running up to three more
            # recognizer passes that cannot change the acceptance decision.
            # Existing populated headers retain the stricter multi-variant path.
            threshold = 0.90 if fast_accept else 0.96
            if variant_readings[-1]["confidence"] >= threshold:
                break

        if not variant_readings:
            return {
                "text": "",
                "confidence": 0.0,
                "variant_readings": [],
                "crop_bbox": [x0, y0, x1, y1],
                "status": "no_variant_recognized",
            }
        best_reading = max(variant_readings, key=lambda item: item["confidence"])
        return {
            "text": best_reading["text"],
            "confidence": best_reading["confidence"],
            "variant_readings": variant_readings,
            "best_variant": best_reading["variant"],
            "crop_bbox": [x0, y0, x1, y1],
            "status": "recognized",
        }
    except Exception as exc:
        # A failed optional header probe must never interrupt normal extraction.
        return {
            "text": "",
            "confidence": 0.0,
            "variant_readings": [],
            "status": "crop_probe_failed",
            "error_type": type(exc).__name__,
        }
    finally:
        _record_ocr_crop_diagnostics(
            "header",
            elapsed_seconds=time.perf_counter() - crop_started,
            inference_calls=inference_calls,
            inference_seconds=inference_seconds,
        )


def _estimate_row_slope(entries: list[dict[str, Any]], image_width: int) -> float:
    """Estimate page skew from repeatedly aligned OCR word baselines.

    Returns dy/dx in pixel coordinates. Every pair of words that stand well
    apart votes for the slope between them; the slope that puts the most pairs
    on one level wins. If evidence is weak, no correction is applied instead
    of guessing a slope.

    v2.42: the old rule looked for the one line that could collect the most
    words within a wide band. Two dense lines of small print were enough to
    level a straight page the wrong way (the rows of the table then mixed),
    and a page that really leaned half a degree was left as it was.
    """
    import numpy as np

    boxes = [entry["points"] for entry in entries]
    if len(boxes) < 8:
        return 0.0
    x = np.array([median([point[0] for point in box]) for box in boxes], dtype=float)
    y = np.array([median([point[1] for point in box]) for box in boxes], dtype=float)
    height = median([max(point[1] for point in box) - min(point[1] for point in box) for box in boxes])
    order = np.argsort(x, kind="stable")
    x, y = x[order], y[order]
    first, second = np.triu_indices(len(x), 1)
    dx, dy = x[second] - x[first], y[second] - y[first]
    apart = (dx >= max(120.0, image_width * 0.28)) & (np.abs(dy) <= dx * 0.125)
    dx, dy = dx[apart], dy[apart]
    if not len(dx):
        return 0.0

    tolerance = max(2.0, 0.12 * height)
    slopes = np.arange(-60, 61) * 0.002
    votes = np.array([int((np.abs(dy - slope * dx) <= tolerance).sum()) for slope in slopes])
    # Between equal votes the smaller correction is the safer one.
    best = min(range(len(slopes)), key=lambda index: (-votes[index], abs(slopes[index])))
    level = int(votes[len(slopes) // 2])
    if votes[best] < 12 or votes[best] < level * 1.2:
        return 0.0
    aligned = np.abs(dy - slopes[best] * dx) <= tolerance
    slope = float(np.median(dy[aligned] / dx[aligned]))
    if abs(slope) < _SMALLEST_ROW_SLOPE:
        return 0.0
    return max(-0.12, min(0.12, slope))


# About a quarter of a degree: 2 pt over the width of a table.
_SMALLEST_ROW_SLOPE = 0.004


class OCRPageProxy:
    """Expose OCR text/bboxes using the subset of PyMuPDF page methods we need."""

    def __init__(
        self,
        original_page: Any,
        entries: list[dict[str, Any]],
        image_width: int,
        image_height: int,
        elapsed_seconds: float,
        render_elapsed_seconds: float = 0.0,
        cache_hit: bool = False,
        table_image_bytes: bytes | None = None,
        dpi: int = 150,
        stamp_regions: list[list[float]] | None = None,
        cache_path: Path | None = None,
    ) -> None:
        self._page = original_page
        self.rect = original_page.rect
        self.ocr_inference_elapsed_seconds = float(elapsed_seconds)
        self.ocr_elapsed_seconds = round(float(elapsed_seconds), 3)
        self.render_elapsed_seconds = round(float(render_elapsed_seconds), 6)
        self.ocr_cache_hit = bool(cache_hit)
        self._table_image_bytes = table_image_bytes
        self._stamp_regions_normalized = stamp_regions
        self._cache_path = cache_path
        self._image_width = int(image_width)
        self._image_height = int(image_height)
        self._dpi = int(dpi)
        self._ocr_entries = entries
        self.deskew_angle_degrees = 0.0
        self.perspective_matrix: list[list[float]] | None = None
        self.ocr_word_count = len(entries)
        self.skew_slope = _estimate_row_slope(entries, image_width)
        sx = float(self.rect.width) / max(1, image_width)
        sy = float(self.rect.height) / max(1, image_height)
        # Word boxes are levelled by a shear (y - slope * x). A box given in
        # this levelled frame lies at y + shear_k * x on the source page
        # (v2.24); crops of the page image must follow it on skewed scans.
        self._shear_k = float(self.skew_slope) * (sy / sx) if sx > 0 else 0.0
        self.items: list[dict[str, Any]] = []

        for entry in entries:
            points = entry["points"]
            # If dy/dx is negative, subtracting slope*x corrects a line that
            # visually slopes upwards to the right (as in the tested scan).
            corrected = [(x, y - self.skew_slope * x) for x, y in points]
            x0 = min(point[0] for point in corrected) * sx
            y0 = min(point[1] for point in corrected) * sy
            x1 = max(point[0] for point in corrected) * sx
            y1 = max(point[1] for point in corrected) * sy
            self.items.append({
                "text": entry["text"],
                "raw_text": entry.get("raw_text", entry["text"]),
                "x0": max(float(self.rect.x0), x0),
                "y0": max(float(self.rect.y0), y0),
                "x1": min(float(self.rect.x1), x1),
                "y1": min(float(self.rect.y1), y1),
                "confidence": entry["confidence"],
            })

        self.items = [
            item for item in self.items
            if item["x1"] > item["x0"] and item["y1"] > item["y0"]
        ]
        self.items.sort(key=lambda item: (
            (item["y0"] + item["y1"]) / 2.0, item["x0"]
        ))

    def find_tables(self, *args: Any, **kwargs: Any) -> Any:
        # Do not let PyMuPDF's table text strategy use a potentially bad hidden
        # text layer on scanned pages. OCR geometry is the source of truth here.
        return SimpleNamespace(tables=[])

    def get_table_image_bytes(self) -> bytes | None:
        if self._table_image_bytes is None:
            try:
                scale = float(self._dpi) / 72.0
                pixmap = self._page.get_pixmap(
                    matrix=pymupdf.Matrix(scale, scale), alpha=False
                )
                self._table_image_bytes = pixmap.tobytes("png")
                self._image_width, self._image_height = int(pixmap.width), int(pixmap.height)
            except Exception:
                return None
        return self._table_image_bytes

    def get_stamp_regions(self) -> list[list[float]]:
        """Return possible stamp bboxes in source-page points, computing lazily."""
        detector_cache_miss = self._stamp_regions_normalized is None
        if detector_cache_miss:
            image_bytes = self.get_table_image_bytes()
            self._stamp_regions_normalized = _detect_colored_stamp_regions(image_bytes)
        # Also normalize cache-loaded regions: older caches may contain multiple
        # overlapping components for one physical stamp.
        prior_regions = self._stamp_regions_normalized
        self._stamp_regions_normalized = _dedupe_normalized_stamp_regions(prior_regions)
        if self._cache_path is not None and (
            detector_cache_miss or self._stamp_regions_normalized != prior_regions
        ):
            _write_ocr_cache(
                self._cache_path,
                self._ocr_entries,
                self._image_width,
                self._image_height,
                self._stamp_regions_normalized,
            )
        return [
            [
                max(float(self.rect.x0), box[0] * float(self.rect.width)),
                max(float(self.rect.y0), box[1] * float(self.rect.height)),
                min(float(self.rect.x1), box[2] * float(self.rect.width)),
                min(float(self.rect.y1), box[3] * float(self.rect.height)),
            ]
            for box in self._stamp_regions_normalized
        ]

    def get_text(self, option: str = "text", *args: Any, **kwargs: Any) -> Any:
        if option == "words":
            return [
                (
                    item["x0"], item["y0"], item["x1"], item["y1"],
                    item["text"], 0, index, index,
                )
                for index, item in enumerate(self.items)
            ]

        if option == "dict":
            blocks = []
            for item in self.items:
                bbox = [item["x0"], item["y0"], item["x1"], item["y1"]]
                blocks.append({
                    "type": 0,
                    "bbox": bbox,
                    "lines": [{
                        "spans": [{
                            "text": item["text"],
                            "bbox": bbox,
                            "size": max(1.0, item["y1"] - item["y0"]),
                            "font": "OCR",
                            "flags": 0,
                            "color": 0,
                            "origin": [item["x0"], item["y1"]],
                        }]
                    }],
                })
            return {
                "width": self.rect.width,
                "height": self.rect.height,
                "blocks": blocks,
            }

        if option == "text":
            return "\n".join(item["text"] for item in self.items)

        return self._page.get_text(option, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._page, name)


def run_ocr_for_page(
    page: Any,
    dpi: int = 150,
    *,
    cache_key: str | None = None,
    page_number: int | None = None,
) -> OCRPageProxy:
    """Render one PDF page, OCR it using CPU ONNX Runtime, and return a proxy."""
    prepared = prepare_ocr_page(
        page, dpi=dpi, cache_key=cache_key, page_number=page_number
    )
    try:
        result = infer_prepared_ocr(prepared)
        return build_ocr_page_proxy(page, prepared, result)
    finally:
        discard_prepared_ocr(prepared)


def resolve_ocr_dpi(page: Any, default_dpi: int = 150, *, max_dpi: int = 210) -> int:
    """Use embedded full-page scan resolution when it materially exceeds the default.

    Vector-only pages and pages without a page-sized raster retain the existing
    default. A bounded native-resolution render avoids needlessly downsampling
    a scan while preventing unbounded image sizes on very high-DPI sources.
    """
    try:
        original = getattr(page, "_page", page)
        rect = original.rect
        page_area = max(1.0, float(rect.width) * float(rect.height))
        try:
            image_info = original.get_image_info(xrefs=True) or []
        except Exception:
            image_info = []
        image_dpis: list[float] = []
        for info in image_info:
            bbox = info.get("bbox")
            if not bbox or len(bbox) != 4:
                continue
            try:
                image_rect = pymupdf.Rect(bbox) & rect
                coverage = image_rect.get_area() / page_area
                if coverage < 0.55 or image_rect.width <= 0 or image_rect.height <= 0:
                    continue
                dpi_x = float(info.get("width", 0)) / image_rect.width * 72.0
                dpi_y = float(info.get("height", 0)) / image_rect.height * 72.0
                effective = min(dpi_x, dpi_y)
                if 90.0 <= effective <= 1200.0:
                    image_dpis.append(effective)
            except Exception:
                continue
        if not image_dpis:
            return bounded_dpi(rect, int(default_dpi))
        return bounded_dpi(rect, min(int(max_dpi), max(int(default_dpi), int(round(max(image_dpis))))))
    except Exception:
        return int(default_dpi)


# Re-check cached straightening against the current paper-corner rules. The
# replay tool turns this off to reproduce a recording exactly as captured.
_REVALIDATE_CACHED_PERSPECTIVE = True


def _cached_perspective_still_valid(page: Any, dpi: int) -> bool:
    try:
        import cv2
        import numpy as np

        scale = float(dpi) / 72.0
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)[:, :, :3]
        return _detect_page_quad(cv2.cvtColor(image, cv2.COLOR_RGB2BGR)) is not None
    except Exception:
        return True


def prepare_ocr_page(
    page: Any,
    dpi: int = 150,
    *,
    cache_key: str | None = None,
    page_number: int | None = None,
) -> dict[str, Any]:
    """Read cache or render/preprocess a page on the caller thread.

    PyMuPDF page rendering stays outside inference workers; only independent
    raster files are handed to the bounded ONNX inference pool.
    """
    # v2.32: a page far larger than paper is rendered within a pixel budget.
    dpi = bounded_dpi(getattr(getattr(page, "_page", page), "rect", None), dpi)
    cache_path = (
        _ocr_cache_path(cache_key, int(page_number), dpi)
        if cache_key is not None and page_number is not None else None
    )
    if cache_path is not None:
        cached = _read_ocr_cache(cache_path)
        if (
            cached is not None
            and _REVALIDATE_CACHED_PERSPECTIVE
            and _valid_perspective_matrix(cached.get("perspective_matrix")) is not None
            and not _cached_perspective_still_valid(page, dpi)
        ):
            # Words cached in a straightened frame that the current paper
            # detector rejects would keep a wrong warp alive; read again.
            cached = None
        if cached is not None:
            return {
                "cache_path": cache_path, "cached_entries": cached["entries"],
                "image_width": int(cached["image_width"]),
                "image_height": int(cached["image_height"]), "dpi": dpi,
                "render_elapsed": 0.0, "table_image_bytes": None,
                "stamp_regions": cached.get("stamp_regions"),
                "perspective_matrix": _valid_perspective_matrix(cached.get("perspective_matrix")),
                "page_rotation": 180 if int(cached.get("page_rotation") or 0) == 180 else 0,
                "temp_path": None, "deskew_matrix": None, "deskew_angle": 0.0,
            }

    scale = float(dpi) / 72.0
    render_started = time.perf_counter()
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    image_width, image_height = int(pixmap.width), int(pixmap.height)
    table_image_bytes = pixmap.tobytes("png")
    # Keep raw PDF rasterization/PNG encoding separate from the later OpenCV
    # preprocessing stages in the performance log.
    render_elapsed = time.perf_counter() - render_started

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="docuflow_ocr_", suffix=".png", delete=False) as file:
            temp_path = Path(file.name)
        # The same raster is sent to OCR by file path and retained for the
        # optional table-structure fallback. Write the already encoded PNG
        # bytes instead of asking MuPDF to encode the identical pixmap again.
        temp_path.write_bytes(table_image_bytes)
        deskew_matrix = None
        deskew_angle = 0.0
        decoded_image = None
        perspective_matrix: list[list[float]] | None = None
        deskew_started = time.perf_counter()
        try:
            import cv2
            import numpy as np

            # Decode the already-rendered PNG from memory. The previous path
            # wrote it to disk and immediately read the same bytes back through
            # cv2.imread before the optional skew analysis.
            decoded_image = cv2.imdecode(
                np.frombuffer(table_image_bytes, dtype=np.uint8),
                cv2.IMREAD_COLOR,
            )
            # Photographed / perspective scans: straighten the paper first so
            # OCR, line detection and everything downstream share one frame.
            quad = _detect_page_quad(decoded_image)
            if quad is not None:
                matrix = _perspective_matrix(quad, image_width, image_height)
                warped = cv2.warpPerspective(
                    decoded_image, matrix, (image_width, image_height),
                    flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                    borderValue=(255, 255, 255),
                )
                ok, encoded = cv2.imencode(".png", warped)
                if ok:
                    decoded_image = warped
                    table_image_bytes = encoded.tobytes()
                    temp_path.write_bytes(table_image_bytes)
                    perspective_matrix = matrix.tolist()
            corrected_image, deskew_matrix, deskew_angle = _deskew_image(decoded_image)
            if deskew_matrix is not None:
                if not cv2.imwrite(str(temp_path), corrected_image):
                    deskew_matrix = None
                    deskew_angle = 0.0
            # v2.29: OCR reads the page with colored stamp ink removed.
            ocr_source = corrected_image if deskew_matrix is not None else decoded_image
            stamp_free = _remove_colored_stamp_ink(ocr_source)
            if stamp_free is not None:
                cv2.imwrite(str(temp_path), stamp_free)
        except Exception:
            # cv2 is optional at runtime; the dependency is declared for normal
            # installs, but OCR remains available if it cannot be imported.
            deskew_matrix = None
            deskew_angle = 0.0
        deskew_elapsed = time.perf_counter() - deskew_started
        stamp_started = time.perf_counter()
        stamp_regions = _detect_colored_stamp_regions(
            table_image_bytes, decoded_image=decoded_image
        )
        stamp_elapsed = time.perf_counter() - stamp_started
        return {
            "cache_path": cache_path, "cached_entries": None,
            "image_width": image_width, "image_height": image_height,
            "dpi": dpi, "render_elapsed": render_elapsed,
            "table_image_bytes": table_image_bytes, "temp_path": temp_path,
            "stamp_regions": stamp_regions,
            "deskew_matrix": deskew_matrix, "deskew_angle": deskew_angle,
            "perspective_matrix": perspective_matrix,
            "deskew_elapsed": deskew_elapsed,
            "stamp_detection_elapsed": stamp_elapsed,
        }
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


class OCRNoTextError(RuntimeError):
    """OCR found no text at all on the page (v2.32).

    Either the page is blank (the back of a sheet in a duplex scan) or its
    print is too faint or too dark to read; ``page_image_is_blank`` tells
    the two apart.
    """


def page_image_is_blank(image_bytes: bytes | None) -> bool:
    """True when the rendered page has (almost) no marks at all.

    Ink is anything clearly darker than the paper, so a grey photocopy
    background is not ink while faint print still is. A page with only a few
    specks or a fold line counts as blank; a faded page full of text does not.
    """
    if not image_bytes:
        return False
    try:
        import cv2
        import numpy as np

        gray = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None or gray.size == 0:
            return False
        small = cv2.resize(gray, (max(1, gray.shape[1] // 2), max(1, gray.shape[0] // 2)), interpolation=cv2.INTER_AREA)
        paper = float(np.percentile(small, 90))
        ink = small < max(0.0, paper - 40.0)
        return float(ink.mean()) < 0.0005
    except Exception:
        return False


def page_text_is_turned(entries: list[dict[str, Any]] | None) -> bool:
    """True when most read text runs top-to-bottom: the page lies on its side."""
    tall = wide = 0
    for entry in entries or []:
        points = entry.get("points") or entry.get("box") or []
        try:
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
        except (TypeError, ValueError, IndexError):
            continue
        if len(xs) < 2 or len(str(entry.get("text") or "").strip()) < 3:
            continue
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        if height > 1.5 * width:
            tall += 1
        elif width > 1.5 * height:
            wide += 1
    return tall >= 6 and tall > 3 * max(1, wide)


def infer_prepared_ocr(prepared: dict[str, Any]) -> dict[str, Any]:
    """Infer OCR on a prepared raster; safe to call in a bounded worker pool."""
    cached_entries = prepared.get("cached_entries")
    if cached_entries is not None:
        return {
            "entries": cached_entries,
            "image_width": prepared["image_width"],
            "image_height": prepared["image_height"],
            "elapsed": 0.0, "queue_wait_seconds": 0.0, "cache_hit": True,
            "page_rotation": int(prepared.get("page_rotation") or 0),
        }

    cache_path = prepared.get("cache_path")
    image_width = int(prepared["image_width"])
    image_height = int(prepared["image_height"])

    # A disk-cache hit must not load the ONNX engine or occupy an inference slot.
    cached = _read_ocr_cache(cache_path) if cache_path is not None else None
    if cached is not None:
        entries = cached["entries"]
        if not entries:
            raise RuntimeError("Cache OCR tidak memiliki kotak teks yang valid.")
        return {
            "entries": entries,
            "image_width": int(cached["image_width"]),
            "image_height": int(cached["image_height"]),
            "page_rotation": 180 if int(cached.get("page_rotation") or 0) == 180 else 0,
            "elapsed": 0.0,
            "queue_wait_seconds": 0.0,
            "cache_hit": True,
        }

    # Engine initialization is serialized independently from inference admission.
    # The cache is checked again after admission in case another request generated
    # this same page while the current worker was waiting for a slot.
    engine = _get_engine()
    cache_hit = False
    elapsed = 0.0
    queue_wait_seconds = 0.0
    page_rotation = int(prepared.get("page_rotation") or 0)
    with _OCR_INFERENCE_SEMAPHORE as queue_wait:
        queue_wait_seconds = max(0.0, float(queue_wait or 0.0))
        cached = _read_ocr_cache(cache_path) if cache_path is not None else None
        if cached is not None:
            entries = cached["entries"]
            image_width = int(cached["image_width"])
            image_height = int(cached["image_height"])
            page_rotation = 180 if int(cached.get("page_rotation") or 0) == 180 else 0
            cache_hit = True
        else:
            inference_started = time.perf_counter()
            entries, page_rotation = _recognize_upright_page(
                engine, Path(prepared["temp_path"]), prepared.get("deskew_matrix"),
                image_width, image_height,
            )
            elapsed = time.perf_counter() - inference_started

    if not entries:
        raise OCRNoTextError("Tidak ada teks yang terbaca di halaman ini.")
    if cache_path is not None and not cache_hit:
        _write_ocr_cache(
            cache_path,
            entries,
            image_width,
            image_height,
            prepared.get("stamp_regions"),
            prepared.get("perspective_matrix"),
            page_rotation,
        )
    return {
        "entries": entries, "image_width": image_width,
        "image_height": image_height, "elapsed": elapsed,
        "queue_wait_seconds": queue_wait_seconds,
        "cache_hit": cache_hit,
        "page_rotation": page_rotation,
    }


def _reading_confidence(entries: list[dict[str, Any]]) -> float | None:
    """Median recognition confidence of word-like boxes (None if too few)."""
    scores = [
        float(entry.get("confidence") or 0.0)
        for entry in entries
        if len(re.sub(r"[^0-9A-Za-z]", "", str(entry.get("text", "")))) >= 3
    ]
    if len(scores) < 6:
        return None
    return float(statistics.median(scores))


def _recognize_upright_page(
    engine: Any,
    temp_path: Path,
    deskew_matrix: Any,
    image_width: int,
    image_height: int,
) -> tuple[list[dict[str, Any]], int]:
    """OCR a page in its upright orientation, decided once for the page.

    The text-line orientation classifier used to run per line: on upright
    pages it now and then turned a short bold header word upside down
    ("Hours" -> "SInOH"), which garbled headers and broke table structure.
    Orientation is a property of the page, so recognition runs without the
    per-line flip. The classifier only votes: when the page's lines say
    "upside down" by a clear majority (or, without a usable vote, the
    upright reading is clearly poor), the page turned 180 degrees is read as
    well and kept when it reads at least as well. Returns entries in the frame of the
    chosen orientation (relative to the source render) and the rotation.
    """
    result = engine(str(temp_path), return_word_box=True, use_cls=False)
    entries = _entries_from_result(result)
    entries = _split_glued_words(entries, temp_path)
    if deskew_matrix is not None:
        _map_entries_to_original_image(entries, deskew_matrix)
    if not settings.ocr_use_cls:
        return entries, 0
    upright = _reading_confidence(entries)
    try:
        import cv2

        image = cv2.imread(str(temp_path))
        if image is None:
            return entries, 0
        vote = _page_orientation_vote(engine, image, getattr(result, "boxes", None))
        if vote is False:
            return entries, 0
        if vote is None and (upright is None or upright >= 0.8):
            # No usable line vote: only a clearly poor reading of a page with
            # real text justifies a second, turned reading.
            return entries, 0
        rotated_path = temp_path.with_name(temp_path.stem + "-r180" + temp_path.suffix)
        cv2.imwrite(str(rotated_path), cv2.rotate(image, cv2.ROTATE_180))
        try:
            rotated_result = engine(str(rotated_path), return_word_box=True, use_cls=False)
        finally:
            rotated_path.unlink(missing_ok=True)
        rotated_entries = _entries_from_result(rotated_result)
        turned = _reading_confidence(rotated_entries)
        if turned is None or not rotated_entries:
            return entries, 0
        if vote is True:
            # The page's text lines say "upside down"; keep the turned reading
            # unless it is clearly worse.
            if upright is not None and turned < upright - 0.05:
                return entries, 0
        elif upright is None or turned < upright + 0.08:
            return entries, 0
        temp_height, temp_width = image.shape[:2]
        # rotated deskewed frame -> deskewed frame -> source render frame
        _rotate_entries_180(rotated_entries, temp_width, temp_height)
        if deskew_matrix is not None:
            _map_entries_to_original_image(rotated_entries, deskew_matrix)
        # -> upright frame of the source render
        _rotate_entries_180(rotated_entries, image_width, image_height)
        return rotated_entries, 180
    except Exception:
        return entries, 0


def _page_orientation_vote(engine: Any, image: Any, boxes: Any) -> bool | None:
    """Majority vote of the orientation classifier over the page's lines.

    True: the page is upside down; False: upright; None: no usable vote.
    Single lines may be misjudged (short bold words); a page-wide majority
    (by line width, confident votes only) is not.
    """
    try:
        import numpy as np

        if boxes is None or len(boxes) < 4:
            return None
        loader = getattr(engine, "_load_cls_model", None)
        classifier = loader() if callable(loader) else getattr(engine, "text_cls", None)
        cropper = getattr(engine, "crop_text_regions", None)
        if classifier is None or not callable(cropper):
            return None
        boxes = np.asarray(boxes, dtype="float32")
        widths = np.linalg.norm(boxes[:, 1] - boxes[:, 0], axis=1)
        order = np.argsort(-widths)[:80]
        crops = cropper(image, boxes[order])
        output = classifier(crops)
        votes_turned = votes_upright = 0.0
        for (label, score), weight in zip(output.cls_res or [], widths[order]):
            if float(score) < 0.9:
                continue
            if str(label) == "180":
                votes_turned += float(weight)
            else:
                votes_upright += float(weight)
        total = votes_turned + votes_upright
        if total <= 0:
            return None
        return votes_turned / total >= 0.6
    except Exception:
        return None


def _rotate_entries_180(entries: list[dict[str, Any]], width: int, height: int) -> None:
    for entry in entries:
        entry["points"] = [
            [float(width - 1) - float(x), float(height - 1) - float(y)]
            for x, y in entry["points"]
        ]


def _compose_page_rotation(matrix: list[list[float]] | None, width: int, height: int) -> list[list[float]]:
    """Homography: (perspective, if any) then a 180-degree page turn."""
    import numpy as np

    turn = np.array([[-1.0, 0.0, width - 1.0], [0.0, -1.0, height - 1.0], [0.0, 0.0, 1.0]])
    base = np.array(matrix, dtype="float64") if matrix else np.eye(3)
    return (turn @ base).tolist()


def build_ocr_page_proxy(
    page: Any, prepared: dict[str, Any], result: dict[str, Any]
) -> OCRPageProxy:
    matrix = _valid_perspective_matrix(prepared.get("perspective_matrix"))
    if int(result.get("page_rotation") or prepared.get("page_rotation") or 0) == 180:
        matrix = _compose_page_rotation(matrix, int(result["image_width"]), int(result["image_height"]))
    virtual = _rectified_virtual_page(page, matrix, int(prepared["dpi"])) if matrix else None
    source_page = virtual[1] if virtual else page
    proxy = OCRPageProxy(
        source_page, result["entries"], result["image_width"], result["image_height"],
        result["elapsed"], prepared["render_elapsed"],
        cache_hit=result["cache_hit"],
        table_image_bytes=prepared.get("table_image_bytes"), dpi=prepared["dpi"],
        stamp_regions=prepared.get("stamp_regions"),
        cache_path=prepared.get("cache_path"),
    )
    proxy.deskew_angle_degrees = float(prepared.get("deskew_angle", 0.0))
    proxy.perspective_matrix = matrix if virtual else None
    if virtual:
        proxy._virtual_document = virtual[0]   # keep the in-memory page alive
        proxy.original_page = page
        # Words live in the straightened/rotated frame; the table image must
        # be the same frame (the raw render is the unstraightened page).
        proxy._table_image_bytes = virtual[2]
    return proxy


def discard_prepared_ocr(prepared: dict[str, Any]) -> None:
    path = prepared.get("temp_path")
    if path is not None:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
