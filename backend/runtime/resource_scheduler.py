"""Adaptive, FIFO resource scheduling for document and OCR workloads."""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterator

from backend.config.config import settings
from backend.runtime import job_queue
from backend.runtime.system_resources import effective_cpu_count, memory_info_mb, read_cpu_counters

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResourceSnapshot:
    cpu_count: int
    cpu_percent: float | None
    memory_total_mb: int | None
    memory_available_mb: int | None
    cgroup_memory_limit_mb: int | None
    sampled_at: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "effective_logical_cores": self.cpu_count,
            "system_utilization_percent": (
                round(self.cpu_percent, 1) if self.cpu_percent is not None else None
            ),
            "memory_total_mb": self.memory_total_mb,
            "memory_available_mb": self.memory_available_mb,
            "container_memory_limit_mb": self.cgroup_memory_limit_mb,
        }


class ResourceMonitor:
    """Low-overhead system sampler; resource detection is local to the backend host."""

    def __init__(self, interval_seconds: float = 2.0) -> None:
        self.interval_seconds = max(0.5, float(interval_seconds))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._previous_cpu = None
        self._cpu_percent: float | None = None
        self._sampled_at: float | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._previous_cpu = read_cpu_counters()
            self._thread = threading.Thread(
                target=self._run, name="docuflow-resource-monitor", daemon=True
            )
            self._thread.start()
        logger.info("DocuFlow resource monitor started: %s", self.snapshot().as_dict())

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            current = read_cpu_counters()
            now = time.monotonic()
            with self._lock:
                previous = self._previous_cpu
                self._previous_cpu = current
                if previous and current:
                    previous_idle, previous_total = previous
                    current_idle, current_total = current
                    total_delta = current_total - previous_total
                    idle_delta = current_idle - previous_idle
                    if total_delta > 0 and idle_delta >= 0:
                        self._cpu_percent = max(
                            0.0, min(100.0, (1.0 - idle_delta / total_delta) * 100.0)
                        )
                        self._sampled_at = now

    def snapshot(self) -> ResourceSnapshot:
        memory = memory_info_mb()
        with self._lock:
            cpu_percent = self._cpu_percent
            sampled_at = self._sampled_at
        return ResourceSnapshot(
            cpu_count=effective_cpu_count(),
            cpu_percent=cpu_percent,
            memory_total_mb=memory.get("total_mb"),
            memory_available_mb=memory.get("available_mb"),
            cgroup_memory_limit_mb=memory.get("cgroup_limit_mb"),
            sampled_at=sampled_at,
        )


class AdaptiveSlotLimiter:
    """FIFO admission limiter whose concurrency target can change while running.

    There is no deadline by default: a request waits in line until the live
    capacity admits it. When the host is so loaded that capacity is zero and
    none of DocuFlow's own work is running (so nothing of ours will free a
    slot), the head of the queue is admitted alone after a short grace period.
    Work therefore always progresses, one item at a time under pressure,
    instead of failing on a timeout.
    """

    def __init__(
        self,
        name: str,
        capacity_provider: Callable[[], int],
        *,
        starvation_grace_seconds: float = 30.0,
    ) -> None:
        self.name = name
        self.capacity_provider = capacity_provider
        self.starvation_grace_seconds = max(0.0, float(starvation_grace_seconds))
        self._condition = threading.Condition()
        self._queue: deque[object] = deque()
        self._active = 0

    def _admit(self, started: float) -> float:
        self._queue.popleft()
        self._active += 1
        self._condition.notify_all()
        return max(0.0, time.perf_counter() - started)

    def acquire(self, timeout_seconds: float | None = None) -> float:
        """Acquire one FIFO slot; ``timeout_seconds`` (optional) fails instead of waiting."""
        ticket = object()
        started = time.perf_counter()
        timeout = None if not timeout_seconds or timeout_seconds <= 0 else float(timeout_seconds)
        next_wait_log = started + 15.0
        with self._condition:
            self._queue.append(ticket)
            try:
                while True:
                    capacity = max(0, int(self.capacity_provider()))
                    at_head = bool(self._queue) and self._queue[0] is ticket
                    if at_head and self._active < capacity:
                        return self._admit(started)

                    now = time.perf_counter()
                    waited = now - started
                    if at_head and self._active == 0 and waited >= self.starvation_grace_seconds:
                        # Capacity is zero because of other processes; nothing
                        # of ours is running that could free a slot. Run one.
                        logger.warning(
                            "%s slot admitted under resource pressure after %.1fs "
                            "(target_capacity=%d, nothing else of DocuFlow running, waiting=%d)",
                            self.name, waited, capacity, len(self._queue) - 1,
                        )
                        return self._admit(started)
                    if timeout is not None and waited >= timeout:
                        logger.error(
                            "%s slot admission timed out after %.1fs "
                            "target_capacity=%d active=%d waiting=%d",
                            self.name, waited, capacity, self._active, len(self._queue),
                        )
                        raise TimeoutError(
                            f"Waktu tunggu slot {self.name} melewati {timeout:.0f} detik "
                            f"(kapasitas={capacity}, aktif={self._active}, antre={len(self._queue)})."
                        )
                    if now >= next_wait_log:
                        logger.info(
                            "%s slot still waiting waited=%.1fs "
                            "target_capacity=%d active=%d waiting=%d",
                            self.name, waited, capacity, self._active, len(self._queue),
                        )
                        next_wait_log = now + 15.0
                    wait_for = 0.5
                    if timeout is not None:
                        wait_for = min(wait_for, max(0.01, timeout - waited))
                    if at_head and self._active == 0:
                        wait_for = min(
                            wait_for, max(0.01, self.starvation_grace_seconds - waited)
                        )
                    self._condition.wait(timeout=wait_for)
            except BaseException:
                try:
                    self._queue.remove(ticket)
                except ValueError:
                    pass
                self._condition.notify_all()
                raise

    def __enter__(self) -> float:
        return self.acquire()

    def __exit__(self, _exc_type, _exc, _traceback) -> None:
        with self._condition:
            self._active = max(0, self._active - 1)
            self._condition.notify_all()

    def status(self) -> dict[str, int]:
        with self._condition:
            active = self._active
            waiting = len(self._queue)
        return {
            "target_capacity": max(0, int(self.capacity_provider())),
            "active": active,
            "waiting": waiting,
        }


class AdaptiveResourceScheduler:
    def __init__(self) -> None:
        self.monitor = ResourceMonitor()
        self._documents_lock = threading.Lock()
        self._active_documents = 0
        self.inspection_limiter = AdaptiveSlotLimiter("inspection", self.inspection_target_capacity)
        self.ocr_limiter = AdaptiveSlotLimiter("ocr", self.ocr_target_capacity)

    def snapshot(self) -> ResourceSnapshot:
        return self.monitor.snapshot()

    @staticmethod
    def _memory_reserve_mb(total_mb: int | None) -> int:
        if not total_mb:
            return 512
        return max(512, min(2048, int(total_mb * 0.10)))

    def _own_ocr_inferences(self) -> int:
        """In-flight OCR inferences started by this process (lock-free read)."""
        limiter = getattr(self, "ocr_limiter", None)
        return max(0, int(getattr(limiter, "_active", 0) or 0))

    def _cpu_headroom_count(self, snapshot: ResourceSnapshot, own_busy_cores: float = 0.0) -> int:
        """Estimate logical cores usable by DocuFlow without starving the host.

        Host utilization includes DocuFlow's own OCR. Counting that as foreign
        load made the scheduler throttle itself to a single slot exactly when
        it was using the server well, and queued pages then timed out. Only load
        from other processes now reduces headroom; ``own_busy_cores`` is the
        CPU currently attributed to DocuFlow's in-flight inference. A stale or
        unavailable CPU sample is ignored. At least one core remains available.
        """
        cores = max(1, snapshot.cpu_count)
        if snapshot.cpu_percent is None:
            return cores
        if snapshot.sampled_at is not None and time.monotonic() - snapshot.sampled_at > 10.0:
            return cores
        utilization = max(0.0, min(100.0, snapshot.cpu_percent))
        host_busy = cores * utilization / 100.0
        external_busy = max(0.0, host_busy - max(0.0, float(own_busy_cores)))
        headroom = max(1.0, cores - external_busy)
        return max(1, min(cores, int(math.ceil(headroom - 1e-9))))

    def inspection_target_capacity(self) -> int:
        """Current document admission, recalculated from live CPU and RAM."""
        snapshot = self.snapshot()
        own_inferences = self._own_ocr_inferences()
        cpu_slots = self._cpu_headroom_count(
            snapshot, own_busy_cores=own_inferences * max(1, settings.ocr_intra_op_threads)
        )
        available = snapshot.memory_available_mb
        total = snapshot.memory_total_mb
        if available is not None:
            available += own_inferences * settings.ocr_memory_per_inference_mb
        if available is None:
            # If RAM cannot be observed, fail conservatively rather than
            # admitting the full startup pool on an unknown host.
            memory_slots = 1
        elif available <= 512:
            memory_slots = 0
        else:
            usable_memory = max(0, available - self._memory_reserve_mb(total))
            # A single job may proceed when the reserve is the limiting factor;
            # further document jobs wait for additional memory headroom.
            memory_slots = max(1, usable_memory // settings.inspection_memory_per_worker_mb)
        return max(0, min(settings.inspection_workers, cpu_slots, int(memory_slots)))

    def ocr_capacity_ceiling(self) -> int:
        """Hardware-derived upper ceiling for per-document OCR executors.

        This is not a user-count limit. The live OCR limiter below applies the
        stricter capacity based on current host load and available memory.
        """
        snapshot = self.snapshot()
        threads = max(1, settings.ocr_intra_op_threads)
        cpu_slots = max(1, snapshot.cpu_count // threads)
        total_memory = snapshot.memory_total_mb
        if total_memory is None:
            memory_slots = 1
        else:
            memory_budget = max(0, total_memory - self._memory_reserve_mb(total_memory))
            memory_slots = max(1, memory_budget // settings.ocr_memory_per_inference_mb)
        ceiling = min(cpu_slots, memory_slots)
        if settings.ocr_max_inferences is not None:
            ceiling = min(ceiling, settings.ocr_max_inferences)
        return max(1, int(ceiling))

    def ocr_target_capacity(self) -> int:
        """Live OCR admission based on recent CPU pressure and free RAM."""
        snapshot = self.snapshot()
        threads = max(1, settings.ocr_intra_op_threads)
        own_inferences = self._own_ocr_inferences()
        # Capacity is the total number of concurrent inferences. Resources held
        # by DocuFlow's own in-flight inferences count as available to it.
        cpu_slots = max(
            1,
            self._cpu_headroom_count(snapshot, own_busy_cores=own_inferences * threads) // threads,
        )
        available = snapshot.memory_available_mb
        total = snapshot.memory_total_mb
        if available is not None:
            available += own_inferences * settings.ocr_memory_per_inference_mb
        if available is None:
            memory_slots = 1
        elif available < 512:
            memory_slots = 0
        else:
            # Preserve the memory safety reserve. Zero is a valid answer: the
            # limiter then waits for memory, and only runs a single inference
            # under pressure when none of ours is in flight (starvation guard).
            usable_memory = max(0, available - self._memory_reserve_mb(total))
            memory_slots = usable_memory // settings.ocr_memory_per_inference_mb
        capacity = min(cpu_slots, memory_slots, self.ocr_capacity_ceiling())
        if settings.ocr_max_inferences is not None:
            capacity = min(capacity, settings.ocr_max_inferences)
        return max(0, int(capacity))

    @contextmanager
    def document_job(self) -> Iterator[float]:
        # The admission ticket is FIFO. Its target is recalculated from current
        # host CPU load and available RAM on every wait cycle.
        with self.inspection_limiter as queue_wait:
            with self._documents_lock:
                self._active_documents += 1
            try:
                yield queue_wait
            finally:
                with self._documents_lock:
                    self._active_documents = max(0, self._active_documents - 1)

    def active_document_count(self) -> int:
        with self._documents_lock:
            return self._active_documents

    def page_worker_budget(self) -> int:
        """Share currently admitted OCR slots evenly between live documents.

        Zero means the parser should retain at most one waiting worker; the
        shared OCR limiter will keep it from entering inference until capacity
        becomes available. Returning zero here avoids reporting a phantom slot.
        """
        active_documents = max(1, self.active_document_count())
        available_slots = max(0, int(self.ocr_target_capacity()))
        if available_slots == 0:
            return 0
        shared_per_document = max(1, available_slots // active_documents)
        return min(self.ocr_capacity_ceiling(), shared_per_document)

    def status(self) -> dict[str, object]:
        snapshot = self.snapshot()
        ocr_status = self.ocr_limiter.status()
        inspection_status = self.inspection_limiter.status()
        return {
            "mode": "auto",
            "policy": "server-aware / workload-aware / accuracy-preserving",
            "cpu": {
                "effective_logical_cores": snapshot.cpu_count,
                "system_utilization_percent": (
                    round(snapshot.cpu_percent, 1) if snapshot.cpu_percent is not None else None
                ),
            },
            "memory": {
                "total_mb": snapshot.memory_total_mb,
                "available_mb": snapshot.memory_available_mb,
                "container_limit_mb": snapshot.cgroup_memory_limit_mb,
            },
            "inspection": {
                **inspection_status,
                # Preserve the original field name for existing monitoring clients.
                "worker_pool_ceiling": settings.inspection_workers,
                "worker_pool_ceiling_at_startup": settings.inspection_workers,
                "active_documents": self.active_document_count(),
                "page_workers_per_document_now": self.page_worker_budget(),
                "estimated_memory_per_document_mb": settings.inspection_memory_per_worker_mb,
            },
            "ocr": {
                **ocr_status,
                "capacity_ceiling": self.ocr_capacity_ceiling(),
                "intra_op_threads_per_inference": settings.ocr_intra_op_threads,
                "estimated_memory_per_inference_mb": settings.ocr_memory_per_inference_mb,
                "page_worker_share_per_active_document": self.page_worker_budget(),
            },
            "documents_queue": job_queue.snapshot(),
            "sampling_interval_seconds": self.monitor.interval_seconds,
        }


scheduler = AdaptiveResourceScheduler()

def start_resource_monitor() -> None:
    scheduler.monitor.start()


def stop_resource_monitor() -> None:
    scheduler.monitor.stop()


def get_resource_runtime_status() -> dict[str, object]:
    return scheduler.status()
