from __future__ import annotations

import pytest

import backend.config.config as config


def test_auto_workers_follow_cpu_not_startup_free_ram(monkeypatch):
    # v2.16: free RAM is checked live by the scheduler before each admission;
    # a start-up snapshot must not freeze a low ceiling for the whole run.
    monkeypatch.delenv("INSPECTION_WORKERS", raising=False)
    monkeypatch.setattr(config, "_cpu_count", lambda: 12)
    assert config._resolve_inspection_workers() == 6


def test_auto_workers_never_assume_more_than_cpu_budget(monkeypatch):
    monkeypatch.delenv("INSPECTION_WORKERS", raising=False)
    monkeypatch.setattr(config, "_cpu_count", lambda: 4)
    assert config._resolve_inspection_workers() == 2
    monkeypatch.setattr(config, "_cpu_count", lambda: 1)
    assert config._resolve_inspection_workers() == 1


def test_explicit_worker_override_is_not_capped_to_three(monkeypatch):
    monkeypatch.setenv("INSPECTION_WORKERS", "7")
    monkeypatch.setattr(config, "_cpu_count", lambda: 2)
    assert config._resolve_inspection_workers() == 7


def test_invalid_worker_override_has_clear_error(monkeypatch):
    monkeypatch.setenv("INSPECTION_WORKERS", "many")
    with pytest.raises(RuntimeError, match="angka positif"):
        config._resolve_inspection_workers()


@pytest.mark.parametrize(
    ("cores", "threads"),
    [(1, 1), (2, 1), (3, 1), (4, 2), (8, 2), (11, 2), (12, 3), (16, 4), (64, 4)],
)
def test_auto_ocr_threads_follow_core_count(monkeypatch, cores, threads):
    monkeypatch.delenv("OCR_INTRA_OP_THREADS", raising=False)
    monkeypatch.setattr(config, "_cpu_count", lambda: cores)
    assert config._resolve_ocr_intra_op_threads() == threads


def test_explicit_ocr_threads_are_kept_within_the_machine(monkeypatch):
    monkeypatch.setattr(config, "_cpu_count", lambda: 8)
    monkeypatch.setenv("OCR_INTRA_OP_THREADS", "3")
    assert config._resolve_ocr_intra_op_threads() == 3
    monkeypatch.setenv("OCR_INTRA_OP_THREADS", "32")
    assert config._resolve_ocr_intra_op_threads() == 8
    monkeypatch.setenv("OCR_INTRA_OP_THREADS", "lots")
    with pytest.raises(RuntimeError, match="angka positif"):
        config._resolve_ocr_intra_op_threads()


def test_defaults_have_no_fixed_size_page_or_wait_limits():
    # Settings defaults are evaluated at import, so check them in a fresh
    # interpreter whose environment does not set any of these variables.
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    names = (
        "MAX_UPLOAD_MB", "MAX_PDF_PAGES", "OCR_SLOT_WAIT_TIMEOUT_SECONDS",
        "OCR_INTRA_OP_THREADS", "DOCUFLOW_CACHE_MAX_MB", "DOCUFLOW_OCR_CACHE_MAX_MB",
    )
    env = {key: value for key, value in os.environ.items() if key not in names}
    probe = (
        "import json; from backend.config.config import settings as s; "
        "print(json.dumps([s.max_upload_mb, s.max_pdf_pages, s.ocr_slot_wait_timeout_seconds, "
        "s.result_cache_max_bytes, s.ocr_cache_max_mb, s.ocr_intra_op_threads]))"
    )
    output = subprocess.run(
        [sys.executable, "-c", probe], env=env, check=True, capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1],
    ).stdout.strip().splitlines()[-1]
    upload, pages, wait, result_cache, ocr_cache, threads = json.loads(output)
    assert (upload, pages, wait, result_cache, ocr_cache) == (0, 0, 0, None, None)
    assert threads >= 1


def test_cache_size_setting_is_adaptive_unless_capped(monkeypatch):
    monkeypatch.delenv("DOCUFLOW_CACHE_MAX_MB", raising=False)
    assert config._resolve_optional_megabytes("DOCUFLOW_CACHE_MAX_MB") is None
    monkeypatch.setenv("DOCUFLOW_CACHE_MAX_MB", "auto")
    assert config._resolve_optional_megabytes("DOCUFLOW_CACHE_MAX_MB") is None
    monkeypatch.setenv("DOCUFLOW_CACHE_MAX_MB", "0")
    assert config._resolve_optional_megabytes("DOCUFLOW_CACHE_MAX_MB") is None
    monkeypatch.setenv("DOCUFLOW_CACHE_MAX_MB", "2048")
    assert config._resolve_optional_megabytes("DOCUFLOW_CACHE_MAX_MB") == 2048
