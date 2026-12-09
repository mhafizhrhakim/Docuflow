from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from backend.runtime.resource_scheduler import (
    AdaptiveResourceScheduler,
    AdaptiveSlotLimiter,
    ResourceSnapshot,
)
from backend.runtime.system_resources import memory_info_mb, parse_cpu_set


def test_cpu_set_parser_handles_ranges_and_single_cpus():
    assert parse_cpu_set("0-3,6,8-9") == 7
    assert parse_cpu_set("2") == 1
    assert parse_cpu_set("") is None
    assert parse_cpu_set("3-1") is None


def test_fifo_limiter_increases_capacity_without_restarting_waiters():
    capacity = {"value": 1}
    limiter = AdaptiveSlotLimiter("test", lambda: capacity["value"])
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()

    def first_job():
        with limiter:
            first_entered.set()
            assert release_first.wait(timeout=5)

    def second_job():
        with limiter:
            second_entered.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(first_job)
        assert first_entered.wait(timeout=2)
        second = executor.submit(second_job)
        deadline = time.monotonic() + 2
        while limiter.status()["waiting"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert limiter.status()["active"] == 1
        assert limiter.status()["waiting"] == 1

        capacity["value"] = 2
        assert second_entered.wait(timeout=2)
        release_first.set()
        first.result(timeout=3)
        second.result(timeout=3)

    assert limiter.status()["active"] == 0
    assert limiter.status()["waiting"] == 0


def test_ocr_capacity_tracks_cpu_memory_and_external_load(monkeypatch):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16384,
            memory_available_mb=8192,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    assert scheduler.ocr_target_capacity() == 4

    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=75.0,
            memory_total_mb=16384,
            memory_available_mb=8192,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    assert scheduler.ocr_target_capacity() == 1


def test_ocr_capacity_respects_low_available_memory(monkeypatch):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16384,
            memory_available_mb=1024,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    assert scheduler.ocr_target_capacity() == 0


def test_page_worker_share_changes_with_number_of_active_documents(monkeypatch):
    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(scheduler, "ocr_target_capacity", lambda: 6)
    monkeypatch.setattr(scheduler, "ocr_capacity_ceiling", lambda: 8)
    monkeypatch.setattr(scheduler, "active_document_count", lambda: 1)
    assert scheduler.page_worker_budget() == 6
    monkeypatch.setattr(scheduler, "active_document_count", lambda: 3)
    assert scheduler.page_worker_budget() == 2


def test_inspection_admission_tracks_current_memory_pressure(monkeypatch):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16384,
            memory_available_mb=8192,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    assert scheduler.inspection_target_capacity() == 3

    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16384,
            memory_available_mb=512,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    assert scheduler.inspection_target_capacity() == 0


def test_memory_detection_converts_cgroup_bytes_and_respects_container_limit(monkeypatch):
    import backend.runtime.system_resources as system_resources

    memory_files = {
        "/sys/fs/cgroup/memory.max": str(4 * 1024 * 1024 * 1024),
        "/sys/fs/cgroup/memory.current": str(3 * 1024 * 1024 * 1024),
        "/sys/fs/cgroup/memory/memory.limit_in_bytes": None,
        "/sys/fs/cgroup/memory/memory.usage_in_bytes": None,
    }

    def fake_read_int(path):
        return memory_files.get(str(path)) and int(memory_files[str(path)])

    monkeypatch.setattr(system_resources, "_host_memory_mb", lambda: (16384, 8192))
    monkeypatch.setattr(system_resources, "_read_int", fake_read_int)
    detected = memory_info_mb()
    assert detected["total_mb"] == 4096
    assert detected["available_mb"] == 1024
    assert detected["cgroup_limit_mb"] == 4096


def test_auto_scheduler_can_use_more_than_three_workers_on_a_large_server(monkeypatch):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=32,
            cpu_percent=0.0,
            memory_total_mb=65536,
            memory_available_mb=32768,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=16,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    assert scheduler.inspection_target_capacity() == 15
    assert scheduler.ocr_target_capacity() > 3


def test_live_memory_pressure_reduces_and_restores_ocr_capacity(monkeypatch):
    import backend.runtime.resource_scheduler as module

    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        module,
        "settings",
        SimpleNamespace(
            ocr_intra_op_threads=2,
            ocr_memory_per_inference_mb=512,
            ocr_max_inferences=None,
            inspection_workers=4,
            inspection_memory_per_worker_mb=2048,
        ),
    )
    current = {"available": 8192}
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=0.0,
            memory_total_mb=16384,
            memory_available_mb=current["available"],
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic(),
        ),
    )
    roomy_capacity = scheduler.ocr_target_capacity()
    current["available"] = 1024
    pressured_capacity = scheduler.ocr_target_capacity()
    current["available"] = 8192
    restored_capacity = scheduler.ocr_target_capacity()
    assert roomy_capacity == 4
    assert pressured_capacity == 0
    assert restored_capacity == roomy_capacity


def test_stale_cpu_samples_do_not_keep_capacity_artificially_low(monkeypatch):
    scheduler = AdaptiveResourceScheduler()
    monkeypatch.setattr(
        scheduler,
        "snapshot",
        lambda: ResourceSnapshot(
            cpu_count=8,
            cpu_percent=99.0,
            memory_total_mb=16384,
            memory_available_mb=8192,
            cgroup_memory_limit_mb=None,
            sampled_at=time.monotonic() - 30,
        ),
    )
    assert scheduler._cpu_headroom_count(scheduler.snapshot()) == 8
