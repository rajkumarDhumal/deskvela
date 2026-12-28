"""CPU, RAM, GPU and VRAM readings for the status bar."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import psutil
import pynvml

log = logging.getLogger(__name__)


class MetricsSampler:
    def __init__(self) -> None:
        psutil.cpu_percent()  # the first call only sets the baseline
        self._net = (time.monotonic(), 0, 0)
        self._gpu = None
        try:
            pynvml.nvmlInit()
            self._gpu = pynvml.nvmlDeviceGetHandleByIndex(0)
        except pynvml.NVMLError as exc:
            log.warning("GPU metrics are unavailable: %s", exc)

    def sample(self) -> dict[str, Any]:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(os.environ.get("SYSTEMDRIVE", "C:") + "\\")
        return {
            "cpu_percent": psutil.cpu_percent(),
            "ram_used_mb": (memory.total - memory.available) // 2**20,
            "ram_total_mb": memory.total // 2**20,
            "gpu": self._sample_gpu(),
            "disk_percent": disk.percent,
            "disk_free_gb": round(disk.free / 2**30),
            "net": self._sample_net(),
        }

    def _sample_net(self) -> dict[str, float]:
        """Megabits per second since the last reading."""
        before, received, sent = self._net
        now, counters = time.monotonic(), psutil.net_io_counters()
        self._net = (now, counters.bytes_recv, counters.bytes_sent)
        if not received or now <= before:
            return {"down_mbit": 0.0, "up_mbit": 0.0}
        rate = 8 / 1e6 / (now - before)
        return {
            "down_mbit": round(max(counters.bytes_recv - received, 0) * rate, 1),
            "up_mbit": round(max(counters.bytes_sent - sent, 0) * rate, 1),
        }

    def free_vram_mb(self) -> int:
        gpu = self._sample_gpu()
        return gpu["vram_total_mb"] - gpu["vram_used_mb"] if gpu else 0

    def _sample_gpu(self) -> dict[str, Any] | None:
        if self._gpu is None:
            return None
        try:
            memory = pynvml.nvmlDeviceGetMemoryInfo(self._gpu)
            return {
                "percent": pynvml.nvmlDeviceGetUtilizationRates(self._gpu).gpu,
                "vram_used_mb": memory.used // 2**20,
                "vram_total_mb": memory.total // 2**20,
            }
        except pynvml.NVMLError:
            return None
