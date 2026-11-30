"""DocuFlow's own OCR load must not shrink its own OCR capacity."""
from __future__ import annotations

import time
from types import SimpleNamespace

from backend.runtime.resource_scheduler import AdaptiveResourceScheduler, ResourceSnapshot


def _scheduler(monkeypatch, *, cores, util, available_mb, active):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(module, "settings", SimpleNamespace(
        ocr_intra_op_threads=2, ocr_memory_per_inference_mb=512, ocr_max_inferences=None,
        inspection_workers=4, inspection_memory_per_worker_mb=2048,
    ))
    monkeypatch.setattr(scheduler, "snapshot", lambda: ResourceSnapshot(
        cpu_count=cores, cpu_percent=util, memory_total_mb=65536,
        memory_available_mb=available_mb, cgroup_memory_limit_mb=None,
        sampled_at=time.monotonic(),
    ))
    scheduler.ocr_limiter._active = active
    return scheduler


def test_saturating_the_cpu_with_own_ocr_keeps_full_capacity(monkeypatch):
    # 16 inferences x 2 threads = all 32 cores busy because of DocuFlow itself.
    scheduler = _scheduler(monkeypatch, cores=32, util=100.0, available_mb=40000 - 16 * 512, active=16)
    assert scheduler.ocr_target_capacity() == 16


def test_foreign_cpu_load_still_reduces_capacity(monkeypatch):
    scheduler = _scheduler(monkeypatch, cores=32, util=100.0, available_mb=40000, active=0)
    assert scheduler.ocr_target_capacity() == 1


def test_mixed_load_only_counts_the_foreign_part(monkeypatch):
    # 8 own inferences use 16 cores; the other 16 busy cores belong to other processes.
    scheduler = _scheduler(monkeypatch, cores=32, util=100.0, available_mb=40000, active=8)
    assert scheduler.ocr_target_capacity() == 8
