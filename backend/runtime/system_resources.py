"""Cross-platform host/container resource detection used by DocuFlow auto mode."""
from __future__ import annotations

import ctypes
import math
import os
import shutil
from pathlib import Path
from typing import Any


def parse_cpu_set(value: str) -> int | None:
    """Count CPUs in Linux cpuset notation (for example ``0-3,6``)."""
    text = (value or "").strip()
    if not text:
        return None
    total = 0
    try:
        for part in text.split(","):
            item = part.strip()
            if not item:
                continue
            if "-" in item:
                start_text, end_text = item.split("-", 1)
                start, end = int(start_text), int(end_text)
                if start < 0 or end < start:
                    return None
                total += end - start + 1
            else:
                if int(item) < 0:
                    return None
                total += 1
        return total or None
    except (TypeError, ValueError):
        return None


def _read_int(path: str | Path) -> int | None:
    """Read a positive integer from a resource-control file.

    Accepting the original POSIX path string is intentional: it keeps cgroup
    path identities stable in cross-platform tests and avoids pathlib changing
    ``/sys/...`` to a Windows-style string before an injected reader sees it.
    The real filesystem read is still performed through pathlib.
    """
    try:
        value = Path(path).read_text(encoding="ascii").strip()
        if value in {"", "max"}:
            return None
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (OSError, ValueError):
        return None


def _cgroup_cpu_limit() -> int | None:
    # cgroup v2
    try:
        parts = Path("/sys/fs/cgroup/cpu.max").read_text(encoding="ascii").split()
        if len(parts) >= 2 and parts[0] != "max":
            quota, period = int(parts[0]), int(parts[1])
            if quota > 0 and period > 0:
                return max(1, math.ceil(quota / period))
    except (OSError, ValueError):
        pass

    # cgroup v1
    quota = _read_int("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = _read_int("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    if quota and period:
        return max(1, math.ceil(quota / period))
    return None


def _windows_process_affinity_count() -> int | None:
    """Count CPUs allowed by the current Windows process affinity mask."""
    if os.name != "nt":
        return None
    try:
        process_mask = ctypes.c_size_t()
        system_mask = ctypes.c_size_t()
        kernel32 = ctypes.windll.kernel32
        ok = kernel32.GetProcessAffinityMask(
            kernel32.GetCurrentProcess(),
            ctypes.byref(process_mask),
            ctypes.byref(system_mask),
        )
        if ok and process_mask.value:
            return int(process_mask.value).bit_count()
    except Exception:
        return None
    return None


def effective_cpu_count() -> int:
    """Return CPUs visible to this process, respecting OS affinity and quotas."""
    candidates = [max(1, int(os.cpu_count() or 1))]
    process_count = getattr(os, "process_cpu_count", None)
    if callable(process_count):
        try:
            process_count_value = process_count()
            if process_count_value:
                candidates.append(max(1, int(process_count_value)))
        except (OSError, TypeError, ValueError):
            pass
    windows_affinity_count = _windows_process_affinity_count()
    if windows_affinity_count:
        candidates.append(windows_affinity_count)
    affinity_reader = getattr(os, "sched_getaffinity", None)
    if callable(affinity_reader):
        try:
            affinity_count = len(affinity_reader(0))
            if affinity_count > 0:
                candidates.append(affinity_count)
        except (OSError, TypeError):
            pass

    cpuset_paths = (
        Path("/sys/fs/cgroup/cpuset.cpus.effective"),
        Path("/sys/fs/cgroup/cpuset/cpuset.cpus"),
    )
    for path in cpuset_paths:
        try:
            count = parse_cpu_set(path.read_text(encoding="ascii"))
        except OSError:
            count = None
        if count:
            candidates.append(count)
            break

    quota_count = _cgroup_cpu_limit()
    if quota_count:
        candidates.append(quota_count)
    return max(1, min(candidates))


def _host_memory_mb() -> tuple[int | None, int | None]:
    if os.name == "nt":
        try:
            from ctypes import wintypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wintypes.DWORD),
                    ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return (
                    max(1, int(status.ullTotalPhys // (1024 * 1024))),
                    max(1, int(status.ullAvailPhys // (1024 * 1024))),
                )
        except Exception:
            return None, None

    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        values: dict[str, int] = {}
        try:
            for line in meminfo.read_text(encoding="ascii", errors="ignore").splitlines():
                key, separator, raw = line.partition(":")
                if separator and key in {"MemTotal", "MemAvailable"}:
                    values[key] = int(raw.strip().split()[0]) // 1024
            return values.get("MemTotal"), values.get("MemAvailable")
        except (OSError, ValueError, IndexError):
            pass

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        available_pages = os.sysconf("SC_AVPHYS_PAGES")
        return (
            max(1, int(page_size * total_pages // (1024 * 1024))),
            max(1, int(page_size * available_pages // (1024 * 1024))),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return None, None


def memory_info_mb() -> dict[str, int | None]:
    """Return RAM total/available, respecting cgroup memory limits when present."""
    host_total, host_available = _host_memory_mb()
    limit_bytes = _read_int("/sys/fs/cgroup/memory.max")
    usage_bytes = _read_int("/sys/fs/cgroup/memory.current")

    # cgroup v1 fallback
    if limit_bytes is None:
        limit_bytes = _read_int("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        usage_bytes = _read_int("/sys/fs/cgroup/memory/memory.usage_in_bytes") or usage_bytes

    # Ignore the huge sentinel values used by some unlimited cgroup v1 setups.
    if limit_bytes is not None and limit_bytes > (1 << 60):
        limit_bytes = None

    mib = 1024 * 1024
    limit = max(1, limit_bytes // mib) if limit_bytes is not None else None
    usage = max(0, usage_bytes // mib) if usage_bytes is not None else None

    effective_total = min(host_total, limit) if host_total and limit else (host_total or limit)
    cgroup_available = max(1, limit - usage) if limit is not None and usage is not None else None
    if host_available is not None and cgroup_available is not None:
        effective_available = min(host_available, cgroup_available)
    else:
        effective_available = host_available or cgroup_available
    if effective_total is not None and effective_available is not None:
        effective_available = min(effective_total, effective_available)
    return {
        "total_mb": effective_total,
        "available_mb": effective_available,
        "cgroup_limit_mb": limit,
    }


def read_cpu_counters() -> tuple[int, int] | None:
    """Return (idle_ticks, total_ticks) for CPU utilization sampling."""
    if os.name == "nt":
        try:
            from ctypes import wintypes

            class FILETIME(ctypes.Structure):
                _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

            idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
            if not ok:
                return None

            def number(value: FILETIME) -> int:
                return (int(value.high) << 32) | int(value.low)

            idle_value = number(idle)
            total_value = number(kernel) + number(user)
            return idle_value, total_value
        except Exception:
            return None

    try:
        line = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0]
        values = [int(value) for value in line.split()[1:]]
        if len(values) < 4:
            return None
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        return idle, sum(values)
    except (OSError, ValueError, IndexError):
        return None


def free_disk_bytes(path: str | Path) -> int | None:
    """Free bytes on the filesystem holding ``path`` (or its nearest parent)."""
    candidate = Path(path)
    for current in (candidate, *candidate.parents):
        try:
            return int(shutil.disk_usage(current).free)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return None
    return None


def adaptive_cache_budget_bytes(
    directory: str | Path,
    current_bytes: int,
    *,
    cap_bytes: int | None = None,
    floor_bytes: int,
    share: float = 0.05,
    keep_free_bytes: int = 512 * 1024 * 1024,
) -> int:
    """Size a derived-data cache from the disk it lives on.

    The cache may use ``share`` of the space available to it (its current size
    plus free space), so a large disk keeps more reusable results and a small
    one keeps fewer. ``floor_bytes`` keeps a working cache on small disks, but
    never at the cost of ``keep_free_bytes``. An operator ``cap_bytes`` wins.
    Age limits still apply separately; this is only the size backstop.
    """
    if cap_bytes is not None and cap_bytes > 0:
        return int(cap_bytes)
    free = free_disk_bytes(directory)
    if free is None:
        return int(floor_bytes)
    usable = max(0, int(free)) + max(0, int(current_bytes))
    floor = min(int(floor_bytes), max(0, usable - int(keep_free_bytes)))
    return max(floor, int(usable * max(0.0, float(share))))
