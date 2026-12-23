import asyncio
import logging
import os
import threading
from pathlib import Path
from contextlib import asynccontextmanager

# Configure application logging.
# Uvicorn configures its own loggers, but backend.* INFO logs
# otherwise inherit Python's default root level (WARNING).
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from backend.api.routes.health import router as health_router
from backend.api.routes.documents import router as documents_router
from backend.api.routes.area_table import router as area_table_router
from backend.api.routes.export import router as export_router
from backend.api.routes.session import router as session_router
from backend.cache.maintenance import cleanup_all_temporary_data
from backend.config.config import _cpu_count, settings
from backend.engine.ocr_adapter import ocr_dependencies_available, warmup_engine
from backend.sessions.store import initialize_database
from backend.runtime.resource_scheduler import start_resource_monitor, stop_resource_monitor

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configured_data_dir = os.getenv("DOCUFLOW_DATA_DIR", "").strip()
    if settings.is_production:
        if not configured_data_dir or not Path(configured_data_dir).expanduser().is_absolute():
            raise RuntimeError(
                "Set DOCUFLOW_DATA_DIR ke path absolut pada persistent storage server sebelum production startup."
            )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_staging_dir.mkdir(parents=True, exist_ok=True)
    settings.result_cache_dir.mkdir(parents=True, exist_ok=True)
    initialize_database()
    cleanup_all_temporary_data()

    stop_cleanup = threading.Event()

    def cleanup_loop() -> None:
        while not stop_cleanup.wait(settings.result_cache_cleanup_interval_seconds):
            cleanup_all_temporary_data()

    cleanup_thread = threading.Thread(
        target=cleanup_loop,
        name="docuflow-cache-cleanup",
        daemon=True,
    )
    cleanup_thread.start()
    start_resource_monitor()
    caps = settings.fixed_resource_caps()
    logger.info(
        "DocuFlow resources: adaptive (cpu_cores=%d, document_workers=%d, "
        "ocr_threads_per_page=%d)%s",
        _cpu_count(), settings.inspection_workers, settings.ocr_intra_op_threads,
        "; fixed caps from environment/.env: "
        + ", ".join(f"{name}={value}" for name, value in caps.items())
        if caps else "; no fixed caps",
    )
    if settings.ocr_model == "ppocrv6-small" and not settings.ocr_uses_ppocrv6:
        logger.warning(
            "OCR_MODEL=ppocrv6-small but %s has no rec.onnx/dict.txt; scans are read with "
            "PP-OCRv5 instead. Run `python tools/fetch_ocr_models.py` (local) or rebuild the image.",
            settings.ocr_ppocrv6_dir,
        )
    logger.info("OCR model: %s", settings.ocr_model_identity)
    try:
        # Spell-check dictionaries load in seconds; do it before serving so the
        # first OCR-correction request is not the one that pays for it.
        try:
            from backend.engine.table_extraction.hunspell_adapter import warm_hunspell_dictionaries

            await asyncio.to_thread(warm_hunspell_dictionaries)
        except Exception:  # never block start-up; dictionaries load lazily then
            logger.exception("Spell-check dictionary warm-up failed")
        if ocr_dependencies_available():
            threading.Thread(target=warmup_engine, name="ocr-warmup", daemon=True).start()
        yield
    finally:
        stop_cleanup.set()
        cleanup_thread.join(timeout=2)
        stop_resource_monitor()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    description=(
        "Local-first API for inspecting PDF pages "
        "in the DocuFlow document extraction workspace."
    ),
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Workspace remains password-free. Cookie sessions only isolate browser jobs;
# they are not user accounts or application authentication.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-DocuFlow-CSRF"],
)

# Compress JSON responses (extraction results can be several MB of mostly
# repetitive text). This is what makes a slow office or VPN link fast: the
# browser downloads a fraction of the bytes. Already-compressed files (Excel
# exports are ZIP containers) are skipped. Large bodies are compressed off the
# event loop by Starlette.
_GZIP_SKIP_TYPES = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",)
try:
    from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

    app.add_middleware(
        GZipMiddleware,
        minimum_size=1024,
        compresslevel=5,
        exclude_content_types=tuple(DEFAULT_EXCLUDED_CONTENT_TYPES) + _GZIP_SKIP_TYPES,
    )
except (ImportError, TypeError):  # older Starlette without content-type exclusion
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)

app.include_router(health_router, prefix="/api")
app.include_router(session_router, prefix="/api")
app.include_router(documents_router, prefix="/api")
app.include_router(export_router, prefix="/api")
app.include_router(area_table_router, prefix="/api")


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    return {
        "app_name": settings.app_name,
        "status": "ok",
        "message": "DocuFlow API is running.",
    }
