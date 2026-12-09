import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


def _cpu_count() -> int:
    """CPUs this process may use (affinity, cpuset and container quota aware)."""
    try:
        from backend.runtime.system_resources import effective_cpu_count

        return max(1, int(effective_cpu_count()))
    except Exception:  # pragma: no cover - detection must never block start-up
        return max(1, os.cpu_count() or 1)


def _resolve_inspection_workers() -> int:
    configured = os.getenv("INSPECTION_WORKERS", "auto").strip().lower()
    if configured not in {"", "auto", "automatic"}:
        try:
            return max(1, int(configured))
        except ValueError as exc:
            raise RuntimeError("INSPECTION_WORKERS harus berupa angka positif atau 'auto'.") from exc

    # Thread-pool ceiling for concurrent documents, derived from the CPU only.
    # Free RAM is NOT sampled here: a start-up snapshot (for example a laptop
    # that booted with a browser open) would freeze a low ceiling for the
    # whole run. The live scheduler re-checks RAM before every admission, so
    # documents start as soon as memory is actually free.
    return max(1, (_cpu_count() + 1) // 2)


def _resolve_ocr_intra_op_threads() -> int:
    """ONNX threads per OCR inference; ``auto`` follows the host's CPU count.

    All inferences share one engine, so this is chosen once per process. Few
    cores: one thread each, so pages run side by side. Typical laptops/VMs
    (4-11 logical cores): two, the measured default. Larger servers: up to
    four, which shortens a single page without starving parallel pages.
    """
    configured = os.getenv("OCR_INTRA_OP_THREADS", "auto").strip().lower()
    cores = _cpu_count()
    if configured not in {"", "auto", "automatic"}:
        try:
            return max(1, min(cores, int(configured)))
        except ValueError as exc:
            raise RuntimeError("OCR_INTRA_OP_THREADS harus berupa angka positif atau 'auto'.") from exc
    if cores < 4:
        return 1
    return max(2, min(4, cores // 4))


def _resolve_optional_megabytes(name: str, default: str = "auto") -> int | None:
    """``auto``/``0``/empty mean adaptive (None); a positive number is an operator cap."""
    configured = os.getenv(name, default).strip().lower()
    if configured in {"", "auto", "automatic", "0", "none", "unlimited"}:
        return None
    try:
        value = int(configured)
    except ValueError as exc:
        raise RuntimeError(f"{name} harus berupa angka MB positif atau 'auto'.") from exc
    return max(16, value) if value > 0 else None


def _resolve_ocr_max_inferences() -> int | None:
    """Return an optional operator ceiling; default to hardware-aware auto mode.

    The scheduler independently limits simultaneous inference by live CPU
    headroom, available memory, ONNX intra-op threads, and the hardware ceiling.
    Operators can still set an explicit positive ceiling (for example ``2``)
    when a constrained deployment needs a stricter cap.
    """
    configured = os.getenv("OCR_MAX_INFERENCES", "auto").strip().lower()
    if configured in {"", "auto", "automatic", "none", "unlimited"}:
        return None
    try:
        value = int(configured)
    except ValueError as exc:
        raise RuntimeError("OCR_MAX_INFERENCES harus berupa angka positif atau 'auto'.") from exc
    if value < 1:
        raise RuntimeError("OCR_MAX_INFERENCES harus minimal 1.")
    return value


def _resolve_cookie_secure() -> bool:
    """``auto`` follows APP_ENV; ``false`` exists only for internal HTTP trials."""
    configured = os.getenv("DOCUFLOW_SESSION_COOKIE_SECURE", "auto").strip().lower()
    if configured in {"1", "true", "yes", "on"}:
        return True
    if configured in {"0", "false", "no", "off"}:
        return False
    if configured not in {"", "auto"}:
        raise RuntimeError("DOCUFLOW_SESSION_COOKIE_SECURE harus auto, true, atau false.")
    return (
        os.getenv("APP_ENV", "development").strip().lower() == "production"
        or os.getenv("RENDER", "").lower() == "true"
    )


def _resolve_ocr_model_tier() -> str:
    tier = os.getenv("OCR_MODEL_TIER", "mobile").strip().lower() or "mobile"
    if tier not in {"mobile", "server"}:
        raise RuntimeError("OCR_MODEL_TIER harus 'mobile' atau 'server'.")
    return tier


def _resolve_ocr_model() -> str:
    """Recognition model family (v2.23).

    "ppocrv6-small" (default): PP-OCRv6 small text recognizer (one model for
    Latin and CJK scripts) with the PP-OCRv5 mobile detector. Measured on the
    audit team's scanned delivery notes against their digital twins: item text
    exactly right 97% vs 72% with PP-OCRv5. "ppocrv5" restores the earlier
    setup (OCR_MODEL_TIER / OCR_REC_LANG apply); both are baked into the image,
    so switching needs no rebuild.
    """
    value = os.getenv("OCR_MODEL", "ppocrv6-small").strip().lower() or "ppocrv6-small"
    if value not in {"ppocrv6-small", "ppocrv5"}:
        raise RuntimeError("OCR_MODEL harus 'ppocrv6-small' atau 'ppocrv5'.")
    return value


def _default_ppocrv6_dir() -> Path:
    configured = os.getenv("OCR_PPOCRV6_DIR", "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "models" / "ppocrv6"


def _resolve_ocr_rec_lang() -> str:
    """Recognition model language. Empty means the tier default (mobile=en, server=ch)."""
    value = os.getenv("OCR_REC_LANG", "").strip().lower()
    if value == "multi":
        value = "ch"  # PP-OCRv5 "ch" recognizer reads Latin, digits and CJK
    if value not in {"", "en", "ch", "latin"}:
        raise RuntimeError("OCR_REC_LANG harus 'en', 'latin', 'ch' atau 'multi'.")
    return value


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "DocuFlow")
    app_env: str = os.getenv("APP_ENV", "development")
    frontend_origin: str = os.getenv("FRONTEND_ORIGIN", "http://127.0.0.1:5173")
    # 0 (default) = no fixed upload size; free disk space is the only guard.
    # A positive value is an optional operator cap in MB.
    max_upload_mb: int = max(0, int(os.getenv("MAX_UPLOAD_MB", "0") or 0))
    # Adaptive worker count. Jobs may queue on disk; there is no configured
    # maximum number of browser sessions or queued users.
    inspection_workers: int = _resolve_inspection_workers()
    inspection_memory_per_worker_mb: int = max(512, int(os.getenv("INSPECTION_MEMORY_PER_WORKER_MB", "2048")))
    upload_min_free_disk_mb: int = max(64, int(os.getenv("UPLOAD_MIN_FREE_DISK_MB", "512")))
    ocr_intra_op_threads: int = _resolve_ocr_intra_op_threads()
    # Conservative working-set estimate used by the live OCR admission limiter.
    ocr_memory_per_inference_mb: int = max(
        128, int(os.getenv("OCR_MEMORY_PER_INFERENCE_MB", "512"))
    )
    # Wait for an OCR slot. 0 (default) = wait as long as the queue needs;
    # a page is never failed just because the server was busy. The limiter
    # always lets one inference run when DocuFlow has none in flight, so a
    # wait cannot last forever. A positive value restores a hard timeout.
    ocr_slot_wait_timeout_seconds: int = max(
        0, int(os.getenv("OCR_SLOT_WAIT_TIMEOUT_SECONDS", "0") or 0)
    )
    # PP-OCRv5 model tier. "mobile" suits laptops/small VMs; "server" uses the
    # larger detection/recognition models for higher accuracy on strong hosts.
    ocr_model_tier: str = _resolve_ocr_model_tier()
    # Recognition language override and text-line orientation classifier.
    # Kept configurable so models can be compared on real scans (see
    # tools/diagnostics/ocr_dump.py --variants) before a default is changed.
    ocr_rec_lang: str = _resolve_ocr_rec_lang()
    ocr_use_cls: bool = os.getenv("OCR_USE_CLS", "1").strip().lower() not in {"0", "false", "no", "off"}
    ocr_model: str = _resolve_ocr_model()
    ocr_ppocrv6_dir: Path = _default_ppocrv6_dir()

    @property
    def ocr_ppocrv6_files(self) -> tuple[Path, Path] | None:
        """(rec.onnx, dict.txt) of PP-OCRv6 small when installed, else None."""
        rec = self.ocr_ppocrv6_dir / "rec.onnx"
        keys = self.ocr_ppocrv6_dir / "dict.txt"
        return (rec, keys) if rec.is_file() and keys.is_file() else None

    @property
    def ocr_uses_ppocrv6(self) -> bool:
        return self.ocr_model == "ppocrv6-small" and self.ocr_ppocrv6_files is not None

    # Render resolution for scan pages. The effective DPI follows the embedded
    # image resolution between these bounds.
    @property
    def ocr_effective_rec_lang(self) -> str:
        # mobile default "latin": measured best on real scans with a digital
        # twin (vendor scan, 2026-11-27): headers 19/20 vs 15/20 for "en", and word
        # spacing kept (the "ch" model glues words). See docs/DECISIONS.md.
        return self.ocr_rec_lang or ("ch" if self.ocr_model_tier == "server" else "latin")

    @property
    def ocr_model_identity(self) -> str:
        """Cache identity of the OCR model setup (historical strings kept)."""
        lang = self.ocr_effective_rec_lang
        if self.ocr_uses_ppocrv6:
            base = "ppocrv6-small-rec+ppocrv5-mobile-det"
        elif self.ocr_model_tier == "mobile":
            base = f"ppocrv5-mobile-{lang}"
        else:
            base = f"ppocrv5-{self.ocr_model_tier}" + ("" if lang == "ch" else f"-rec-{lang}")
        if not self.ocr_use_cls:
            base += "-nocls"
        else:
            # v2.15: orientation decided per page, never per text line.
            base += "-pageorient"
        return base

    ocr_dpi_default: int = max(100, min(400, int(os.getenv("OCR_DPI_DEFAULT", "150"))))
    ocr_dpi_max: int = max(100, min(600, int(os.getenv("OCR_DPI_MAX", "210"))))
    # Optional cap on pages per uploaded PDF. 0 (default) = no limit; pages
    # are processed within the live CPU/RAM budget however many there are.
    max_pdf_pages: int = max(0, int(os.getenv("MAX_PDF_PAGES", "0") or 0))
    # Background inspection jobs keep their finished result this long so the
    # browser can fetch it after polling progress.
    job_result_ttl_seconds: int = max(300, int(os.getenv("DOCUFLOW_JOB_RESULT_TTL_SECONDS", "3600")))
    # Hardware-aware auto mode by default. The adaptive scheduler derives the
    # effective concurrency from live CPU/RAM; an optional environment ceiling
    # remains available for deployments that require stricter admission.
    ocr_max_inferences: int | None = _resolve_ocr_max_inferences()
    upload_ttl_minutes: int = max(1, int(os.getenv("UPLOAD_TTL_MINUTES", "30")))
    session_ttl_seconds: int = max(900, int(os.getenv("DOCUFLOW_SESSION_TTL_SECONDS", "86400")))
    session_cookie_name: str = os.getenv("DOCUFLOW_SESSION_COOKIE_NAME", "docuflow_session")
    session_cookie_samesite: str = os.getenv("DOCUFLOW_SESSION_COOKIE_SAMESITE", "lax").strip().lower()
    session_cookie_secure: bool = _resolve_cookie_secure()
    result_cache_revision: str = os.getenv("DOCUFLOW_RESULT_CACHE_REVISION", "docuflow-v1.4.4-r4-phase6-word-evidence-correction").strip()
    result_cache_idle_ttl_seconds: int = max(60, int(os.getenv("DOCUFLOW_CACHE_IDLE_TTL_SECONDS", "86400")))
    # v2.19: 24 hours, the same promise as the browser history ("hilang
    # setelah 24 jam"). Idle and absolute age are both bounded by it.
    result_cache_max_age_seconds: int = max(60, int(os.getenv("DOCUFLOW_CACHE_MAX_AGE_SECONDS", "86400")))
    result_cache_cleanup_interval_seconds: int = max(60, int(os.getenv("DOCUFLOW_CACHE_CLEANUP_INTERVAL_SECONDS", "1800")))
    # None (default "auto") = the cache budget follows free disk space; see
    # backend.runtime.system_resources.adaptive_cache_budget_bytes.
    result_cache_max_mb: int | None = _resolve_optional_megabytes("DOCUFLOW_CACHE_MAX_MB")
    ocr_cache_max_mb: int | None = _resolve_optional_megabytes("DOCUFLOW_OCR_CACHE_MAX_MB")

    def fixed_resource_caps(self) -> dict[str, object]:
        """Operator caps that override adaptive behaviour (empty = fully adaptive)."""
        caps: dict[str, object] = {}
        if self.max_upload_mb:
            caps["MAX_UPLOAD_MB"] = self.max_upload_mb
        if self.max_pdf_pages:
            caps["MAX_PDF_PAGES"] = self.max_pdf_pages
        if self.ocr_slot_wait_timeout_seconds:
            caps["OCR_SLOT_WAIT_TIMEOUT_SECONDS"] = self.ocr_slot_wait_timeout_seconds
        if self.ocr_max_inferences is not None:
            caps["OCR_MAX_INFERENCES"] = self.ocr_max_inferences
        for name in ("INSPECTION_WORKERS", "OCR_INTRA_OP_THREADS"):
            value = os.getenv(name, "auto").strip().lower()
            if value not in {"", "auto", "automatic"}:
                caps[name] = value
        if self.result_cache_max_mb is not None:
            caps["DOCUFLOW_CACHE_MAX_MB"] = self.result_cache_max_mb
        if self.ocr_cache_max_mb is not None:
            caps["DOCUFLOW_OCR_CACHE_MAX_MB"] = self.ocr_cache_max_mb
        return caps

    @property
    def result_cache_max_bytes(self) -> int | None:
        """Operator cap in bytes, or None when the budget is adaptive."""
        return None if self.result_cache_max_mb is None else self.result_cache_max_mb * 1024 * 1024

    @property
    def data_dir(self) -> Path:
        configured = os.getenv("DOCUFLOW_DATA_DIR", "").strip()
        if configured:
            return Path(configured).expanduser().resolve()
        return Path(__file__).resolve().parents[1] / "storage" / "data"

    @property
    def database_path(self) -> Path:
        configured = os.getenv("DOCUFLOW_DATABASE_PATH", "").strip()
        return Path(configured).expanduser().resolve() if configured else self.data_dir / "docuflow.sqlite3"

    @property
    def result_cache_dir(self) -> Path:
        configured = os.getenv("DOCUFLOW_RESULT_CACHE_DIR", "").strip()
        return Path(configured).expanduser().resolve() if configured else self.data_dir / "result-cache"

    @property
    def upload_staging_dir(self) -> Path:
        configured = os.getenv("DOCUFLOW_UPLOAD_STAGING_DIR", "").strip()
        return Path(configured).expanduser().resolve() if configured else self.data_dir / "uploads"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.frontend_origin.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production" or os.getenv("RENDER", "").lower() == "true"


settings = Settings()


def validate_production_frontend_origins(configured_value: str, origins: list[str]) -> None:
    """Keep production CORS explicit; allow plain HTTP only for local loopback."""
    if not configured_value.strip() or not origins:
        raise RuntimeError("FRONTEND_ORIGIN must be set to the deployed frontend origin in production.")

    for origin in origins:
        try:
            parsed_origin = urlsplit(origin)
            hostname = (parsed_origin.hostname or "").lower()
        except ValueError as exc:
            raise RuntimeError("FRONTEND_ORIGIN must contain valid origins without paths in production.") from exc

        local_http = parsed_origin.scheme == "http" and hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not parsed_origin.netloc
            or (parsed_origin.scheme != "https" and not local_http)
            or parsed_origin.path
            or parsed_origin.query
            or parsed_origin.fragment
            or parsed_origin.username
            or parsed_origin.password
        ):
            raise RuntimeError(
                "FRONTEND_ORIGIN must contain explicit HTTPS origins without paths in production "
                "(HTTP is allowed only for localhost loopback testing)."
            )

    if settings.session_cookie_samesite not in {"lax", "strict", "none"}:
        raise RuntimeError("DOCUFLOW_SESSION_COOKIE_SAMESITE must be lax, strict, or none.")
    if settings.session_cookie_samesite == "none" and not settings.session_cookie_secure:
        raise RuntimeError("SameSite=None requires a secure production cookie.")


if settings.is_production:
    validate_production_frontend_origins(
        os.getenv("FRONTEND_ORIGIN", ""),
        settings.cors_origins,
    )
