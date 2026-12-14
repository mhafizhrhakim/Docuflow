"""PDF inspection API endpoint for DocuFlow."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, model_validator

from backend.cache.document_result_cache import (
    delete_cached_document_result,
    get_cached_document_result,
    save_document_result,
)
from backend.cache.job_results import delete_job_result, load_job_result, save_job_result
from backend.runtime import job_queue, staged_files
from backend.config.config import settings
from backend.engine.document_parser import inspect_pdf
from backend.engine.document_conversion import (
    ConversionError,
    ConverterUnavailable,
    convert_to_pdf,
    docx_conversion_available,
    source_kind_for,
)
from backend.engine.ocr_adapter import delete_document_ocr_cache
from backend.engine.comparison_service import compare_extracted_documents
from backend.engine.table_extraction.ocr_correction import suggest_table_cell_corrections
from backend.engine.table_extraction.hunspell_adapter import get_hunspell_dictionary_status
from backend.sessions.dependencies import get_current_browser_session, require_browser_session_write
from backend.runtime.resource_scheduler import scheduler
from backend.sessions.store import (
    BrowserSession,
    DuplicateJobError,
    create_inspection_job,
    ensure_inspection_job,
    get_inspection_progress,
    update_inspection_job,
)

router = APIRouter(tags=["documents"])
# None = no fixed size limit (default); free disk space is the guard.
MAX_PDF_SIZE_BYTES: int | None = (
    settings.max_upload_mb * 1024 * 1024 if settings.max_upload_mb > 0 else None
)
# Without a known size, free disk is re-checked every this many bytes.
_UPLOAD_DISK_CHECK_BYTES = 32 * 1024 * 1024
_PROGRESS_TTL_SECONDS = max(1, settings.upload_ttl_minutes) * 60
# Background jobs may queue for a long time on a busy server; keep their
# (numeric-only) progress row alive well beyond the upload TTL.
_ASYNC_JOB_TTL_SECONDS = max(_PROGRESS_TTL_SECONDS, settings.job_result_ttl_seconds, 6 * 3600)
_TERMINAL_STATUSES = {"completed", "partial_failure", "failed"}
_UPLOAD_STAGING_DIR = settings.upload_staging_dir
_UPLOAD_STORAGE_LOCK = threading.Lock()
_RESERVED_UPLOAD_BYTES = 0
_INSPECTION_EXECUTOR = ThreadPoolExecutor(
    max_workers=settings.inspection_workers,
    thread_name_prefix="docuflow-inspect",
)
_logger = logging.getLogger(__name__)


class ComparisonRequest(BaseModel):
    documents: list[dict[str, Any]] = Field(min_length=2, max_length=20)


class AcceptedCorrectionRule(BaseModel):
    """One previously approved token pair supplied by the current browser."""

    original: str = Field(min_length=2, max_length=64)
    suggestion: str = Field(min_length=2, max_length=64)
    column_context: str = Field(default="", max_length=80)
    language: str = Field(default="auto", pattern="^(auto|id|en)$")
    domains: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def validate_approved_pair(self):
        if not self.original.isalpha() or not self.suggestion.isalpha():
            raise ValueError("Aturan koreksi hanya boleh berisi token alfabetik.")
        if self.original.casefold() == self.suggestion.casefold():
            raise ValueError("Token asli dan koreksi tidak boleh sama.")
        if any(domain not in {"invoice", "procurement", "shipping"} for domain in self.domains):
            raise ValueError("Domain aturan koreksi tidak dikenal.")
        return self


class OCRCorrectionSuggestionRequest(BaseModel):
    """Bounded, stateless request containing OCR evidence and local accepted rules."""

    headers: list[str] = Field(default_factory=list, max_length=100)
    cell_word_evidence: list[list[dict[str, Any]]] = Field(default_factory=list, max_length=2000)
    # Backward-compatible alias for clients predating unified native/OCR evidence.
    cell_ocr_data: list[list[dict[str, Any]]] = Field(default_factory=list, max_length=2000)
    dictionary_language: str = Field(default="auto", pattern="^(auto|id|en)$")
    dictionary_domains: list[str] = Field(
        default_factory=lambda: ["invoice", "procurement", "shipping"],
        max_length=3,
    )
    accepted_corrections: list[AcceptedCorrectionRule] = Field(default_factory=list, max_length=500)
    document_term_frequency: dict[str, int] = Field(default_factory=dict)
    max_suggestions_per_cell: int = Field(default=3, ge=1, le=3)

    @model_validator(mode="after")
    def validate_evidence_bounds(self):
        allowed_domains = {"invoice", "procurement", "shipping"}
        if any(domain not in allowed_domains for domain in self.dictionary_domains):
            raise ValueError("Domain kamus tidak dikenal.")
        evidence_rows = self.cell_word_evidence or self.cell_ocr_data
        cell_count = sum(len(row) for row in evidence_rows)
        if len(self.document_term_frequency) > 2000:
            raise ValueError("Frekuensi kata dokumen melebihi batas 2000 token.")
        for token, count in self.document_term_frequency.items():
            if not isinstance(token, str) or not (4 <= len(token) <= 64) or not token.isalpha():
                raise ValueError("Token frekuensi dokumen harus berupa kata alfabetik 4-64 karakter.")
            if isinstance(count, bool) or not isinstance(count, int) or not (0 <= count <= 10000):
                raise ValueError("Nilai frekuensi dokumen harus berupa bilangan bulat 0-10000.")
        if cell_count > 12000:
            raise ValueError("Tabel terlalu besar untuk pemeriksaan koreksi OCR.")
        total_text_characters = 0
        total_word_items = 0
        for row in evidence_rows:
            for evidence in row:
                raw_text = evidence.get("raw_text", "")
                if raw_text is not None and (not isinstance(raw_text, str) or len(raw_text) > 5000):
                    raise ValueError("Teks sumber per sel tidak boleh melebihi 5000 karakter.")
                total_text_characters += len(raw_text or "")
                words = evidence.get("words", [])
                if not isinstance(words, list):
                    raise ValueError("Bukti kata harus berupa daftar.")
                if len(words) > 200:
                    raise ValueError("Jumlah bukti kata per sel terlalu besar.")
                total_word_items += len(words)
                for word in words:
                    if not isinstance(word, dict):
                        raise ValueError("Setiap bukti kata harus berupa objek.")
                    word_text = word.get("text", "")
                    if not isinstance(word_text, str) or len(word_text) > 256:
                        raise ValueError("Teks setiap bukti kata dibatasi 256 karakter.")
                    source_method = word.get("source_method")
                    if source_method is not None and source_method not in {"rapidocr", "native_pdf"}:
                        raise ValueError("Metode sumber kata tidak dikenal.")
                    confidence = word.get("confidence")
                    if confidence is not None:
                        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                            raise ValueError("Confidence kata harus berupa angka 0-1 atau null.")
                    bbox = word.get("source_bbox")
                    if bbox is not None:
                        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                            raise ValueError("Bounding box kata harus berisi empat koordinat.")
                        try:
                            coordinates = [float(value) for value in bbox]
                        except (TypeError, ValueError, OverflowError):
                            raise ValueError("Koordinat bounding box kata tidak valid.") from None
                        if not all(math.isfinite(value) for value in coordinates) or coordinates[2] <= coordinates[0] or coordinates[3] <= coordinates[1]:
                            raise ValueError("Ukuran bounding box kata tidak valid.")
                    page_number = word.get("page_number")
                    if page_number is not None and (isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1):
                        raise ValueError("Nomor halaman bukti kata harus bilangan bulat positif.")
        if total_text_characters > 2_000_000 or total_word_items > 50_000:
            raise ValueError("Total payload evidence melebihi batas pemeriksaan koreksi.")
        return self


def _upload_too_large() -> HTTPException:
    limit_mb = settings.max_upload_mb
    return HTTPException(
        status_code=413,
        detail=f"Ukuran PDF melebihi batas {limit_mb} MB yang diatur server (MAX_UPLOAD_MB).",
    )


def _disk_full() -> HTTPException:
    return HTTPException(
        status_code=507,
        detail="Ruang penyimpanan sementara hampir penuh. Coba lagi setelah pekerjaan selesai atau ruang dibersihkan.",
    )


def _required_free_bytes() -> int:
    return settings.upload_min_free_disk_mb * 1024 * 1024


def _reserve_upload_storage(expected_bytes: int | None = None) -> int:
    """Reserve disk space for one upload while it is staged; return the reservation.

    There is no fixed upload size by default. The reservation is the upload's
    real size when the server already knows it (multipart parsing spools the
    body first), otherwise the operator cap if one is set. Free disk minus a
    safety reserve decides whether it fits; nothing else limits it.
    """
    global _RESERVED_UPLOAD_BYTES
    try:
        _UPLOAD_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=507, detail="Penyimpanan sementara DocuFlow tidak tersedia.") from exc
    try:
        if os.name != "nt":
            os.chmod(_UPLOAD_STAGING_DIR, 0o700)
    except OSError:
        pass
    if expected_bytes is not None and expected_bytes > 0:
        reservation = int(expected_bytes)
    else:
        reservation = int(MAX_PDF_SIZE_BYTES or 0)
    with _UPLOAD_STORAGE_LOCK:
        try:
            free_bytes = shutil.disk_usage(_UPLOAD_STAGING_DIR).free
        except OSError as exc:
            raise HTTPException(status_code=507, detail="Penyimpanan sementara DocuFlow tidak tersedia.") from exc
        if free_bytes - _RESERVED_UPLOAD_BYTES - reservation < _required_free_bytes():
            raise _disk_full()
        _RESERVED_UPLOAD_BYTES += reservation
    return reservation


def _release_upload_reservation(reservation: int) -> None:
    global _RESERVED_UPLOAD_BYTES
    with _UPLOAD_STORAGE_LOCK:
        _RESERVED_UPLOAD_BYTES = max(0, _RESERVED_UPLOAD_BYTES - max(0, int(reservation)))


def _disk_still_has_room(own_reservation: int) -> bool:
    try:
        free_bytes = shutil.disk_usage(_UPLOAD_STAGING_DIR).free
    except OSError:
        return False
    with _UPLOAD_STORAGE_LOCK:
        others = max(0, _RESERVED_UPLOAD_BYTES - own_reservation)
    return free_bytes - others >= _required_free_bytes()


async def _stage_pdf_upload(file: UploadFile, *, suffix: str = ".pdf") -> tuple[Path, int, str]:
    """Stream an upload to a random temporary path; never keep queued PDFs in RAM."""
    known_size = getattr(file, "size", None)
    known_size = int(known_size) if isinstance(known_size, int) and known_size > 0 else None
    if MAX_PDF_SIZE_BYTES is not None and known_size is not None and known_size > MAX_PDF_SIZE_BYTES:
        await file.close()
        raise _upload_too_large()
    try:
        reservation = _reserve_upload_storage(known_size)
    except HTTPException:
        await file.close()
        raise
    path = _UPLOAD_STAGING_DIR / f"docuflow-upload-{uuid4().hex}{suffix}.part"
    total = 0
    unreserved_since_check = 0
    digest = hashlib.sha256()
    try:
        with path.open("xb") as target:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if MAX_PDF_SIZE_BYTES is not None and total > MAX_PDF_SIZE_BYTES:
                    raise _upload_too_large()
                if total > reservation:
                    # Size was not known up front: keep checking the disk.
                    unreserved_since_check += len(chunk)
                    if unreserved_since_check >= _UPLOAD_DISK_CHECK_BYTES:
                        unreserved_since_check = 0
                        if not _disk_still_has_room(reservation):
                            raise _disk_full()
                target.write(chunk)
                digest.update(chunk)
            target.flush()
        if total <= 0:
            raise HTTPException(status_code=400, detail="File kosong." if suffix != ".pdf" else "File PDF kosong.")
        return path, total, digest.hexdigest()
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=507, detail="Gagal menyimpan upload sementara karena ruang atau akses disk.") from exc
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
        _release_upload_reservation(reservation)


def _remove_staged_pdf(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _logger.warning("Could not remove temporary upload %s", path.name)


def _store_progress(job_id: str, owner_session_hash: str, state: dict[str, Any]) -> None:
    update_inspection_job(
        job_id,
        owner_session_hash,
        state,
        job_ttl_seconds=_PROGRESS_TTL_SECONDS,
    )


def _current_progress(job_id: str, owner_session_hash: str) -> dict[str, Any]:
    return get_inspection_progress(job_id, owner_session_hash) or {}


def _run_staged_inspection(
    path: Path,
    *,
    run_ocr: bool,
    session_hash: str,
    report_progress,
    job_id: str | None = None,
    partial_callback=None,
) -> dict[str, Any]:
    # Do not load queued uploads into RAM before they receive an inspection slot.
    # The admission lock also tracks the active-document count used by the OCR
    # page-worker budget.
    try:
        with scheduler.document_job() as queue_wait_seconds:
            if job_id is not None:
                job_queue.mark_running(job_id)
            pdf_bytes = path.read_bytes()
            result = inspect_pdf(
                pdf_bytes,
                run_ocr=run_ocr,
                progress_callback=report_progress,
                cache_namespace=session_hash,
                partial_callback=partial_callback,
            )
            metrics = result.setdefault("performance_metrics", {})
            if isinstance(metrics, dict):
                metrics["resource_admission_wait_seconds"] = round(queue_wait_seconds, 6)
            return result
    finally:
        if job_id is not None:
            job_queue.finish(job_id)


def _submit_background_job(
    staged_path: Path,
    *,
    job_id: str,
    owner_session_hash: str,
    filename: str,
    file_size: int,
    document_sha256: str,
    run_ocr: bool,
    job_ttl_seconds: int,
) -> None:
    """Queue one inspection on the shared executor; the worker owns the staged file."""
    staged_files.register(staged_path)
    held_terminal: dict[str, Any] = {}
    sticky: dict[str, Any] = {}

    def store(state: dict[str, Any]) -> None:
        update_inspection_job(job_id, owner_session_hash, {**state, **sticky}, job_ttl_seconds=job_ttl_seconds)

    def report(state: dict[str, Any]) -> None:
        # The pipeline may report a terminal status before the result file is
        # written. Hold it back so "completed" always means "result fetchable".
        if str(state.get("status")) in _TERMINAL_STATUSES:
            held_terminal.clear()
            held_terminal.update(state)
            state = {**state, "status": "processing", "phase": "finalizing"}
        store(state)

    def publish_partial(payload: dict[str, Any]) -> None:
        # v2.23: digital pages finished before the scans; the browser fetches
        # them from /partial while OCR continues.
        if save_job_result(owner_session_hash, _partial_job_key(job_id), payload):
            sticky["partial_ready"] = True
            store(_current_progress(job_id, owner_session_hash))

    def fail(detail: str, status_code: int) -> None:
        save_job_result(owner_session_hash, job_id, {"error": detail, "status_code": status_code})
        failed = _current_progress(job_id, owner_session_hash)
        failed.update(phase="failed", status="failed",
                      failed_pages=max(1, int(failed.get("failed_pages") or 0)))
        store(failed)

    def run() -> None:
        try:
            result = _run_staged_inspection(
                staged_path, run_ocr=run_ocr, session_hash=owner_session_hash,
                report_progress=report, job_id=job_id, partial_callback=publish_partial,
            )
            if isinstance(result, dict) and result.get("pages"):
                save_document_result(owner_session_hash, document_sha256, result, run_ocr=run_ocr)
            payload = {
                "filename": filename,
                "size_bytes": file_size,
                "ocr_requested": run_ocr,
                "progress_id": job_id,
                "cache_hit": False,
                **result,
                "document_sha256": document_sha256,
            }
            if not save_job_result(owner_session_hash, job_id, payload):
                fail("Hasil ekstraksi gagal disimpan sementara di server.", 500)
                return
            final = dict(held_terminal) or _current_progress(job_id, owner_session_hash)
            if str(final.get("status")) not in _TERMINAL_STATUSES:
                final.update(phase="completed", status="completed")
            store(final)
        except ValueError as exc:
            fail(str(exc), 400)
        except Exception:  # noqa: BLE001 - reported to the browser as a failed job
            _logger.exception("Unexpected background PDF inspection failure")
            fail("PDF gagal diperiksa karena kesalahan internal.", 500)
        finally:
            delete_job_result(owner_session_hash, _partial_job_key(job_id))
            staged_files.release(staged_path)
            _remove_staged_pdf(staged_path)

    try:
        _INSPECTION_EXECUTOR.submit(run)
    except BaseException:
        job_queue.finish(job_id)
        staged_files.release(staged_path)
        raise


@router.get("/documents/inspect/jobs/{job_id}/result")
def inspect_job_result(
    job_id: UUID,
    response: Response,
    current_session: BrowserSession = Depends(get_current_browser_session),
) -> dict[str, Any]:
    """Return a finished background job's result to the session that owns it."""
    response.headers["Cache-Control"] = "no-store"
    owner = current_session.session_hash
    payload = load_job_result(owner, str(job_id))
    if payload is None:
        progress = get_inspection_progress(str(job_id), owner)
        if progress is None:
            raise HTTPException(status_code=404, detail="Job tidak ditemukan atau sudah kedaluwarsa.")
        if progress.get("status") == "failed" and progress.get("phase") == "interrupted":
            # v2.32: the server restarted while this job ran (see initialize_database).
            raise HTTPException(
                status_code=410,
                detail="Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya.",
            )
        raise HTTPException(status_code=409, detail="Hasil ekstraksi belum siap.")
    if "error" in payload and "pages" not in payload:
        raise HTTPException(status_code=int(payload.get("status_code") or 500), detail=str(payload["error"]))
    return payload


def _partial_job_key(job_id: str) -> str:
    return f"{job_id}:partial"


@router.get("/documents/inspect/jobs/{job_id}/partial")
def inspect_job_partial(
    job_id: UUID,
    response: Response,
    current_session: BrowserSession = Depends(get_current_browser_session),
) -> dict[str, Any]:
    """Digital pages of a running job, published before its scan pages finish (v2.23)."""
    response.headers["Cache-Control"] = "no-store"
    payload = load_job_result(current_session.session_hash, _partial_job_key(str(job_id)))
    if payload is None or not isinstance(payload.get("pages"), list):
        raise HTTPException(status_code=404, detail="Belum ada hasil sementara untuk job ini.")
    return payload


@router.delete("/documents/inspect/jobs/{job_id}/result", status_code=204)
def delete_inspect_job_result(
    job_id: UUID,
    current_session: BrowserSession = Depends(require_browser_session_write),
) -> Response:
    """The browser has the result: remove the server copy now instead of after the TTL."""
    delete_job_result(current_session.session_hash, str(job_id))
    return Response(status_code=204)


@router.delete("/documents/cache/{document_sha256}")
def delete_document_cache(
    document_sha256: str,
    pages: int = Query(0, ge=0, le=100_000),
    current_session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Forget everything this session's server-side caches hold for one PDF.

    Used when a document is deleted from the browser history: its extraction
    result and the OCR words of its pages are removed now, not when they age out.
    Only this session's entries can be addressed (keys include the session).
    """
    if not re.fullmatch(r"[0-9a-f]{64}", document_sha256 or ""):
        raise HTTPException(status_code=400, detail="Identitas dokumen tidak valid.")
    removed_results = delete_cached_document_result(current_session.session_hash, document_sha256)
    removed_ocr = delete_document_ocr_cache(current_session.session_hash, document_sha256, pages)
    return {"removed_results": removed_results, "removed_ocr_pages": removed_ocr}


@router.get("/documents/formats")
def supported_formats() -> dict[str, Any]:
    """Which source formats this server can open (Word needs LibreOffice)."""
    return {
        "pdf": True,
        "png": True,
        "jpeg": True,
        "docx": docx_conversion_available(),
    }


@router.post("/documents/convert")
async def convert_document(
    file: UploadFile = File(...),
    current_session: BrowserSession = Depends(require_browser_session_write),
) -> Response:
    """Turn a Word (.docx) or image (PNG/JPG) upload into PDF (v2.20).

    The browser then previews and extracts that PDF exactly like an uploaded
    PDF. The same source bytes always produce the same PDF, so the result cache
    and Riwayat recognise a file that is uploaded again.
    """
    filename = (file.filename or "").strip()
    kind = source_kind_for(filename)
    if kind is None or kind == "pdf":
        await file.close()
        raise HTTPException(
            status_code=400,
            detail="Format file belum didukung. Gunakan PDF, Word (.docx), PNG, atau JPG.",
        )
    if kind == "docx" and not docx_conversion_available():
        await file.close()
        raise HTTPException(
            status_code=503,
            detail=(
                "Konversi Word belum tersedia di server ini karena LibreOffice belum terpasang. "
                "Simpan dokumen sebagai PDF dari Word, lalu unggah PDF-nya."
            ),
        )
    staged_path, _size, _sha = await _stage_pdf_upload(file, suffix=Path(filename).suffix.lower())
    try:
        source = await asyncio.to_thread(staged_path.read_bytes)
        converted = await asyncio.to_thread(convert_to_pdf, source, filename)
    except ConverterUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        _logger.exception("Unexpected document conversion failure")
        raise HTTPException(status_code=500, detail="File gagal diubah ke PDF karena kesalahan internal.") from exc
    finally:
        _remove_staged_pdf(staged_path)
    return Response(
        content=converted.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-DocuFlow-Source-Kind": converted.source_kind,
            "X-DocuFlow-Page-Count": str(converted.page_count),
        },
    )


@router.post("/documents/inspect")
async def inspect_document(
    response: Response,
    file: UploadFile = File(...),
    ocr: bool = Query(
        True,
        description="false = hanya ekstraksi halaman digital; halaman scan dikembalikan sebagai ocr_pending.",
    ),
    progress_id: UUID | None = Query(
        None,
        description="Optional opaque ID used by the local UI to poll page progress; owned by this browser session.",
    ),
    async_job: bool = Query(
        False,
        description=(
            "true = return 202 immediately and process in the background; poll progress, then GET "
            "/documents/inspect/jobs/{progress_id}/result. Keeps requests short behind reverse proxies."
        ),
    ),
    current_session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Inspect a PDF, reusing same-session results where the pipeline matches."""
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".pdf"):
        await file.close()
        raise HTTPException(status_code=400, detail="File harus berformat PDF.")

    staged_path, file_size, document_sha256 = await _stage_pdf_upload(file)
    job_id = str(progress_id or uuid4())
    owner_session_hash = current_session.session_hash
    job_ttl_seconds = _ASYNC_JOB_TTL_SECONDS if async_job else _PROGRESS_TTL_SECONDS
    try:
        ensure_inspection_job(
            job_id,
            owner_session_hash,
            job_ttl_seconds=job_ttl_seconds,
        )
    except DuplicateJobError as exc:
        _remove_staged_pdf(staged_path)
        raise HTTPException(status_code=409, detail="ID progress sudah digunakan. Coba unggah kembali.") from exc
    except RuntimeError as exc:
        _remove_staged_pdf(staged_path)
        raise HTTPException(status_code=401, detail="Sesi browser kedaluwarsa. Muat ulang aplikasi.") from exc

    capacity_transferred_to_worker = False
    try:
        if response is not None:
            response.headers["Cache-Control"] = "no-store"

        cached_result = get_cached_document_result(
            owner_session_hash,
            document_sha256,
            run_ocr=ocr,
        )
        if cached_result is not None:
            _remove_staged_pdf(staged_path)
            page_count = len(cached_result.get("pages") or [])
            cached_payload = {
                "filename": filename,
                "size_bytes": file_size,
                "ocr_requested": ocr,
                "progress_id": job_id,
                "cache_hit": True,
                **cached_result,
                "document_sha256": document_sha256,
            }
            if async_job:
                save_job_result(owner_session_hash, job_id, cached_payload)
            update_inspection_job(job_id, owner_session_hash, {
                "phase": "cache_reused",
                "status": "completed",
                "completed_pages": page_count,
                "total_pages": page_count,
                "current_page": page_count or None,
                "failed_pages": int(cached_result.get("ocr_pages_failed") or 0),
                "cache_hit": True,
            }, job_ttl_seconds=job_ttl_seconds)
            if async_job:
                response.status_code = 202
                return {"progress_id": job_id, "job_id": job_id, "async": True,
                        "status": "completed", "cache_hit": True}
            return cached_payload

        def report_progress(state: dict[str, Any]) -> None:
            update_inspection_job(job_id, owner_session_hash, state, job_ttl_seconds=job_ttl_seconds)

        # Joins the line with no cap on its length; the registry publishes the
        # job's place (queue_position) and keeps it alive while it waits.
        job_queue.enqueue(
            job_id, owner_session_hash, ttl_seconds=job_ttl_seconds, report=report_progress,
        )

        if async_job:
            _submit_background_job(
                staged_path,
                job_id=job_id,
                owner_session_hash=owner_session_hash,
                filename=filename,
                file_size=file_size,
                document_sha256=document_sha256,
                run_ocr=ocr,
                job_ttl_seconds=job_ttl_seconds,
            )
            capacity_transferred_to_worker = True
            response.status_code = 202
            return {"progress_id": job_id, "job_id": job_id, "async": True,
                    "status": "queued", "cache_hit": False}

        loop = asyncio.get_running_loop()
        inspection_future = loop.run_in_executor(
            _INSPECTION_EXECUTOR,
            partial(
                _run_staged_inspection,
                staged_path,
                run_ocr=ocr,
                session_hash=owner_session_hash,
                report_progress=report_progress,
                job_id=job_id,
            ),
        )
        try:
            result = await asyncio.shield(inspection_future)
        except asyncio.CancelledError:
            # The worker cannot be safely terminated. Its done callback owns
            # cleanup of the staged PDF after the actual processing finishes.
            capacity_transferred_to_worker = True
            inspection_future.add_done_callback(lambda _future: _remove_staged_pdf(staged_path))
            cancelled = _current_progress(job_id, owner_session_hash)
            cancelled.update(phase="client_disconnected", status="processing")
            report_progress(cancelled)
            raise

        if isinstance(result, dict) and result.get("pages"):
            await asyncio.to_thread(
                save_document_result,
                owner_session_hash,
                document_sha256,
                result,
                run_ocr=ocr,
            )

        final_progress = _current_progress(job_id, owner_session_hash)
        if final_progress.get("status") not in {"completed", "partial_failure", "failed"}:
            final_progress.update(phase="completed", status="completed")
            report_progress(final_progress)
        return {
            "filename": filename,
            "size_bytes": file_size,
            "ocr_requested": ocr,
            "progress_id": job_id,
            "cache_hit": False,
            **result,
            "document_sha256": document_sha256,
        }
    except ValueError as exc:
        failed = _current_progress(job_id, owner_session_hash)
        failed.update(phase="failed", status="failed", failed_pages=max(1, int(failed.get("failed_pages") or 0)))
        _store_progress(job_id, owner_session_hash, failed)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        failed = _current_progress(job_id, owner_session_hash)
        failed.update(phase="failed", status="failed")
        _store_progress(job_id, owner_session_hash, failed)
        raise
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        failed = _current_progress(job_id, owner_session_hash)
        failed.update(phase="failed", status="failed", failed_pages=max(1, int(failed.get("failed_pages") or 0)))
        _store_progress(job_id, owner_session_hash, failed)
        _logger.exception("Unexpected PDF inspection failure")
        raise HTTPException(status_code=500, detail="PDF gagal diperiksa karena kesalahan internal.") from exc
    finally:
        if not capacity_transferred_to_worker:
            job_queue.finish(job_id)  # idempotent; the worker already did it if it ran
            _remove_staged_pdf(staged_path)


@router.post("/documents/inspect/progress/{progress_id}/start")
def start_inspect_progress(
    progress_id: UUID,
    response: Response,
    current_session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Pre-register a progress ID before the browser begins polling or uploading."""
    response.headers["Cache-Control"] = "no-store"
    try:
        create_inspection_job(
            str(progress_id),
            current_session.session_hash,
            job_ttl_seconds=_PROGRESS_TTL_SECONDS,
        )
    except DuplicateJobError as exc:
        raise HTTPException(status_code=409, detail="ID progress sudah digunakan. Coba unggah kembali.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=401, detail="Sesi browser kedaluwarsa. Muat ulang aplikasi.") from exc
    return _current_progress(str(progress_id), current_session.session_hash)


@router.get("/documents/inspect/progress/{progress_id}")
def inspect_progress(
    progress_id: UUID,
    response: Response,
    current_session: BrowserSession = Depends(get_current_browser_session),
) -> dict[str, Any]:
    """Return numeric progress only to the anonymous browser session that owns the job."""
    response.headers["Cache-Control"] = "no-store"
    progress = get_inspection_progress(str(progress_id), current_session.session_hash)
    if progress is None:
        # Unknown IDs deliberately remain 404. The frontend registers its ID
        # under the owning session before polling, so this also preserves the
        # cross-session anti-probing guarantee.
        raise HTTPException(status_code=404, detail="Progress tidak ditemukan.")
    return progress


@router.post("/documents/compare")
def compare_documents(
    payload: ComparisonRequest,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Compare already-extracted document results without re-running OCR."""
    return compare_extracted_documents(payload.documents)


@router.post("/documents/corrections/suggest")
def suggest_document_table_corrections(
    payload: OCRCorrectionSuggestionRequest,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Return non-destructive suggestions; correction decisions stay in the browser."""
    evidence_rows = payload.cell_word_evidence or payload.cell_ocr_data
    suggestions = suggest_table_cell_corrections(
        {"headers": payload.headers, "cell_word_evidence": evidence_rows, "source_page": None},
        dictionary_language=payload.dictionary_language,
        dictionary_domains=payload.dictionary_domains,
        accepted_corrections=[rule.model_dump() for rule in payload.accepted_corrections],
        document_term_frequency=payload.document_term_frequency,
        max_suggestions_per_cell=payload.max_suggestions_per_cell,
    )
    suggestion_count = sum(len(cell.get("suggestions", [])) for cell in suggestions)
    return {
        "suggestions": suggestions,
        "suggestion_count": suggestion_count,
        "cells_reviewed": sum(len(row) for row in evidence_rows),
        "engine_version": "phase6-word-evidence-symspell-hunspell-2",
        "dictionary_engine": get_hunspell_dictionary_status(),
        "requires_approval": True,
        "stored": False,
        "accepted_corrections_used": len(payload.accepted_corrections),
    }
