from typing import Any

from fastapi import APIRouter

from backend.config.config import settings
from backend.engine.document_conversion import docx_conversion_available
from backend.engine.ocr_adapter import get_ocr_runtime_status
from backend.runtime import job_queue
from backend.runtime.resource_scheduler import scheduler
router = APIRouter(tags=["health"])

# Release shown to operators, so IT can see which version is running.
APP_VERSION = "2.39.0"


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "app_name": settings.app_name,
        "environment": settings.app_env,
        # Quick check that the running backend can really do OCR:
        # dependencies_installed must be true and engine_state "ready".
        "ocr": {
            **get_ocr_runtime_status(),
            # v2.23: which recognizer reads scans. "ppocrv6-small-rec..." is the
            # default; "ppocrv5-..." means OCR_MODEL=ppocrv5 or v6 files missing.
            "model": settings.ocr_model_identity,
            "model_requested": settings.ocr_model,
        },
        # Source formats this server opens (v2.20). docx false = LibreOffice missing.
        "formats": {"pdf": True, "png": True, "jpeg": True, "docx": docx_conversion_available()},
        # Live, adaptive capacity (v2.16). Fixed caps lists only operator
        # overrides from the environment/.env; empty means fully adaptive.
        "resources": {
            "mode": "adaptive",
            "cpu_cores": scheduler.snapshot().cpu_count,
            "ocr_threads_per_page": settings.ocr_intra_op_threads,
            "ocr_pages_in_parallel_now": scheduler.ocr_target_capacity(),
            "documents_in_parallel_now": scheduler.inspection_target_capacity(),
            "document_queue": job_queue.snapshot(),
            "fixed_caps": sorted(settings.fixed_resource_caps()),
        },
    }
