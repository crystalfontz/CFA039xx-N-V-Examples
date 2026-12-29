"""
stats.py

Cross-platform system stats collection (CPU, RAM, Disk), built on
`psutil`. GPU is intentionally left as a documented stub for now (see
`get_gpu_stats`) - wire in NVIDIA/AMD/Intel support later without
touching any other file.

All functions are defensive: a stat source that fails on a particular
machine (a network drive that's timed out, a sensor that isn't exposed)
is skipped rather than crashing the whole app.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import psutil


# --------------------------------------------------------------------------
# CPU
# --------------------------------------------------------------------------

def prime_cpu_percent() -> None:
    """Call once at startup. `psutil.cpu_percent(interval=None)` reports
    usage *since the last call*, so the very first call has nothing to
    compare against and always returns 0.0. Call this once before the
    update loop starts so the first real reading is meaningful."""
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)


def get_cpu_percent() -> float:
    """Overall CPU utilization percent since the last call. Non-blocking."""
    return psutil.cpu_percent(interval=None)


def get_cpu_per_core() -> List[float]:
    """Per-logical-core utilization percent since the last call."""
    return psutil.cpu_percent(interval=None, percpu=True)


# --------------------------------------------------------------------------
# RAM
# --------------------------------------------------------------------------

@dataclass
class RamStats:
    total_gb: float
    used_gb: float
    percent: float


def get_ram_stats() -> RamStats:
    vm = psutil.virtual_memory()
    return RamStats(
        total_gb=vm.total / (1024 ** 3),
        used_gb=vm.used / (1024 ** 3),
        percent=vm.percent,
    )


# --------------------------------------------------------------------------
# Disk
# --------------------------------------------------------------------------

@dataclass
class DiskStats:
    device: str
    mountpoint: str
    fstype: str
    total_gb: float
    used_gb: float
    percent: float


def get_disk_stats() -> List[DiskStats]:
    """Usage for every real, currently-accessible fixed volume. Removable
    drives with no media, disconnected network shares, and 0-byte
    pseudo-filesystems are skipped rather than raising."""
    results: List[DiskStats] = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        if usage.total <= 0:
            continue
        results.append(
            DiskStats(
                device=part.device,
                mountpoint=part.mountpoint,
                fstype=part.fstype,
                total_gb=usage.total / (1024 ** 3),
                used_gb=usage.used / (1024 ** 3),
                percent=usage.percent,
            )
        )
    return results


# --------------------------------------------------------------------------
# GPU (stub - intentionally not implemented per user's request to skip it
# for now; see README.md "Adding GPU support" for how to fill this in)
# --------------------------------------------------------------------------

@dataclass
class GpuStats:
    name: str
    load_percent: Optional[float] = None
    memory_used_mb: Optional[float] = None
    memory_total_mb: Optional[float] = None
    temperature_c: Optional[float] = None


def get_gpu_stats() -> List[GpuStats]:
    """Returns an empty list for now. To add real GPU stats:

    - NVIDIA: `pip install nvidia-ml-py`, then use `pynvml` to enumerate
      devices and read `nvmlDeviceGetUtilizationRates` /
      `nvmlDeviceGetMemoryInfo` / `nvmlDeviceGetTemperature`.
    - AMD / Intel / any vendor on Windows: read the "GPU Engine" and
      "GPU Adapter Memory" performance counters (the same ones Task
      Manager's GPU tab uses) via the `wmi` package or `typeperf`.

    Whichever you add, keep this function's signature and return an empty
    list on failure so the rest of the app degrades gracefully instead of
    crashing on a machine where that path isn't available.
    """
    return []


# --------------------------------------------------------------------------
# Snapshot bundle
# --------------------------------------------------------------------------

@dataclass
class Snapshot:
    cpu_percent: float
    cpu_per_core: List[float]
    ram: RamStats
    disks: List[DiskStats]
    gpus: List[GpuStats] = field(default_factory=list)


def get_snapshot() -> Snapshot:
    return Snapshot(
        cpu_percent=get_cpu_percent(),
        cpu_per_core=get_cpu_per_core(),
        ram=get_ram_stats(),
        disks=get_disk_stats(),
        gpus=get_gpu_stats(),
    )
