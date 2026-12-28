"""What every program uses at the moment, from the performance counters of Windows. They need no
administrator rights, while Task Manager itself runs with them, so that no normal program can read
its window."""

from __future__ import annotations

import ctypes
import re
import time
from collections import defaultdict
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import psutil

from app.desktop.win32 import app_name

MEASURE_SECONDS = 1.0  # processor, disk and graphics are only known over a time
_HANDLE = wintypes.HANDLE
_DOUBLE, _NOT_CAPPED, _MORE_DATA = 0x200, 0x8000, 0x800007D2
# English names work on every Windows, whatever its language is.
_COUNTERS = {
    "cpu": r"\Process(*)\% Processor Time",
    "memory": r"\Process(*)\Working Set - Private",
    "disk": r"\Process(*)\IO Data Bytes/sec",
    "gpu": r"\GPU Engine(*)\Utilization Percentage",  # missing on some laptops
}
_NOT_PROGRAMS = {"_total", "idle"}
_NAMES = {"svchost": "Windows services", "system": "Windows", "dwm": "Windows desktop display",
          "memory compression": "Windows compressed memory"}  # fmt: skip


class _Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("number", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("value", _Value)]


@dataclass
class Usage:
    """All processes of one program together."""

    name: str
    cpu: float = 0.0  # percent of the whole processor
    memory: float = 0.0  # bytes that no other program shares
    disk: float = 0.0  # bytes read and written each second, which can include the network
    gpu: float = 0.0  # percent of the busiest part of the graphics card


def usage() -> list[Usage]:
    """Takes a second. Raises OSError if Windows does not tell."""
    stems, exes = {}, {}
    for process in psutil.process_iter(["name", "exe"]):
        stem = _stem(process.info["name"] or "")
        stems[process.pid] = stem
        if process.info["exe"]:
            exes.setdefault(stem, process.info["exe"].lower())
    return summed(_measure(), stems, lambda stem: _name(stem, exes.get(stem, "")))


def summed(
    measured: dict[str, list[tuple[str, float]]], stems: dict[int, str], name: Callable[[str], str]
) -> list[Usage]:
    found: dict[str, Usage] = {}

    def of(stem: str) -> Usage:
        return found.setdefault(stem, Usage(name(stem)))

    for kind in ("cpu", "memory", "disk"):
        share = psutil.cpu_count() or 1 if kind == "cpu" else 1
        for instance, value in measured.get(kind, []):
            stem = _stem(instance)
            if stem not in _NOT_PROGRAMS:
                each = of(stem)
                setattr(each, kind, getattr(each, kind) + value / share)
    engines: dict[tuple[str, str], float] = defaultdict(float)
    for instance, value in measured.get("gpu", []):  # pid_4_luid_0x0_0x1_phys_0_eng_0_engtype_3D
        if match := re.match(r"pid_(\d+)_(.*)", instance):
            engines[stems.get(int(match[1]), ""), match[2]] += value
    for (stem, _), value in engines.items():
        if stem:
            of(stem).gpu = max(of(stem).gpu, value)
    return list(found.values())


def _stem(name: str) -> str:
    return re.sub(r"#\d+$|\.exe$", "", name.lower())


def _name(stem: str, exe: str) -> str:
    return _NAMES.get(stem) or app_name(exe) or Path(stem).name


def _measure() -> dict[str, list[tuple[str, float]]]:
    pdh = ctypes.WinDLL("pdh")
    pdh.PdhAddEnglishCounterW.argtypes = [
        _HANDLE, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(_HANDLE)
    ]  # fmt: skip
    pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = [_HANDLE]
    pdh.PdhGetFormattedCounterArrayW.argtypes = [
        _HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]  # fmt: skip
    query = _HANDLE()
    if pdh.PdhOpenQueryW(None, ctypes.c_size_t(0), ctypes.byref(query)):
        raise OSError("Windows does not tell what programs use.")
    try:
        counters = {}
        for kind, path in _COUNTERS.items():
            counter = _HANDLE()
            if not pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)):
                counters[kind] = counter
        if "cpu" not in counters:
            raise OSError("Windows does not tell what programs use.")
        pdh.PdhCollectQueryData(query)
        time.sleep(MEASURE_SECONDS)
        pdh.PdhCollectQueryData(query)
        return {kind: _read(pdh, counter) for kind, counter in counters.items()}
    finally:
        pdh.PdhCloseQuery(query)


def _read(pdh: ctypes.WinDLL, counter: _HANDLE) -> list[tuple[str, float]]:
    size, count = wintypes.DWORD(0), wintypes.DWORD(0)
    given = (counter, _DOUBLE | _NOT_CAPPED, ctypes.byref(size), ctypes.byref(count))
    if pdh.PdhGetFormattedCounterArrayW(*given, None) & 0xFFFFFFFF != _MORE_DATA:
        return []
    data = ctypes.create_string_buffer(size.value)
    if pdh.PdhGetFormattedCounterArrayW(*given, data):
        return []
    items = ctypes.cast(data, ctypes.POINTER(_Item))
    # A status above 1 means that this process started or ended in between.
    return [(i.name, i.value.number) for i in items[: count.value] if i.value.status <= 1]
