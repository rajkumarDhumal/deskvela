"""Screens, and where windows are on them. Nothing here sends keys or clicks to a program."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Literal

from app.desktop import win32
from app.desktop.win32 import BOOL, DWORD, HANDLE, HWND, LPVOID, UINT, InputRefused, Window, user32

Rect = tuple[int, int, int, int]  # left, top, right, bottom
Place = Literal[
    "maximized", "left", "right", "top", "bottom", "top_left", "top_right", "bottom_left",
    "bottom_right", "center",
]  # fmt: skip
Mode = Literal["extend", "duplicate", "laptop_only", "monitor_only"]
_MODES = {"laptop_only": 1, "duplicate": 2, "extend": 4, "monitor_only": 8}
_APPLY = 0x80

_MonitorProc = ctypes.WINFUNCTYPE(
    BOOL, HANDLE, HANDLE, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", DWORD), ("area", wintypes.RECT), ("work", wintypes.RECT),
                ("flags", DWORD), ("device", wintypes.WCHAR * 32)]  # fmt: skip


class _Luid(ctypes.Structure):
    _fields_ = [("low", DWORD), ("high", wintypes.LONG)]


class _PathSource(ctypes.Structure):
    _fields_ = [("adapter", _Luid), ("id", UINT), ("mode", UINT), ("status", UINT)]


class _PathTarget(ctypes.Structure):
    _fields_ = [("adapter", _Luid), ("id", UINT), ("mode", UINT), ("technology", UINT),
                ("rotation", UINT), ("scaling", UINT), ("refresh", UINT * 2), ("scan", UINT),
                ("available", BOOL), ("status", UINT)]  # fmt: skip


class _Path(ctypes.Structure):
    _fields_ = [("source", _PathSource), ("target", _PathTarget), ("flags", UINT)]


class _Mode(ctypes.Structure):
    _fields_ = [("data", ctypes.c_byte * 64)]


class _Header(ctypes.Structure):
    _fields_ = [("type", UINT), ("size", UINT), ("adapter", _Luid), ("id", UINT)]


class _SourceName(ctypes.Structure):
    _fields_ = [("header", _Header), ("device", wintypes.WCHAR * 32)]


class _TargetName(ctypes.Structure):
    _fields_ = [("header", _Header), ("flags", UINT), ("technology", UINT),
                ("maker", wintypes.USHORT), ("product", wintypes.USHORT), ("connector", UINT),
                ("name", wintypes.WCHAR * 64), ("path", wintypes.WCHAR * 128)]  # fmt: skip


for _name, _result, *_arguments in [
    ("EnumDisplayMonitors", BOOL, HANDLE, LPVOID, _MonitorProc, wintypes.LPARAM),
    ("GetMonitorInfoW", BOOL, HANDLE, ctypes.POINTER(_MonitorInfo)),
    ("GetDisplayConfigBufferSizes", ctypes.c_long, UINT, ctypes.POINTER(UINT),
     ctypes.POINTER(UINT)),
    ("QueryDisplayConfig", ctypes.c_long, UINT, ctypes.POINTER(UINT), LPVOID,
     ctypes.POINTER(UINT), LPVOID, LPVOID),
    ("DisplayConfigGetDeviceInfo", ctypes.c_long, LPVOID),
    ("SetDisplayConfig", ctypes.c_long, UINT, LPVOID, UINT, LPVOID, UINT),
    ("IsZoomed", BOOL, HWND),
    ("SetWindowPos", BOOL, HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     UINT),
]:  # fmt: skip
    win32.declare(user32, _name, _result, *_arguments)


@dataclass(frozen=True)
class Screen:
    handle: int
    name: str  # as its maker calls it
    built_in: bool
    primary: bool
    area: Rect
    work: Rect  # without the taskbar

    @property
    def title(self) -> str:
        return "the laptop screen" if self.built_in else f"the monitor {self.name}".rstrip()


def _rect(rect: wintypes.RECT) -> Rect:
    return rect.left, rect.top, rect.right, rect.bottom


def _names() -> dict[str, tuple[str, bool]]:
    """Name of the device in Windows -> the name on the box, and whether it is the laptop's own."""
    paths, modes = UINT(), UINT()
    if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes)):
        return {}
    path_list, mode_list = (_Path * paths.value)(), (_Mode * modes.value)()
    if user32.QueryDisplayConfig(
        2, ctypes.byref(paths), path_list, ctypes.byref(modes), mode_list, None
    ):
        return {}
    found = {}
    for path in path_list[: paths.value]:
        source, target = _SourceName(), _TargetName()
        for info, kind, end in ((source, 1, path.source), (target, 2, path.target)):
            info.header = _Header(kind, ctypes.sizeof(info), end.adapter, end.id)
            user32.DisplayConfigGetDeviceInfo(ctypes.byref(info))
        # LVDS, embedded DisplayPort, embedded UDI and "internal"
        built_in = path.target.technology in (6, 11, 13, 0x80000000)
        found.setdefault(source.device, (target.name.strip(), built_in))
    return found


def screens() -> list[Screen]:
    """The laptop's own screen first, then the others from left to right."""
    win32.use_real_pixels()
    names, found = _names(), []

    @_MonitorProc
    def add(handle, _dc, _area, _data):
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            name, built_in = names.get(info.device, ("", False))
            found.append(
                Screen(
                    handle, name, built_in, bool(info.flags & 1), _rect(info.area), _rect(info.work)
                )
            )
        return True

    user32.EnumDisplayMonitors(None, None, add, 0)
    return sorted(found, key=lambda s: (not s.built_in, s.area))


def area_of(handle: int) -> Rect | None:
    """Of the whole screen that a window is on."""
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    monitor = user32.MonitorFromWindow(handle, 2)
    return _rect(info.area) if user32.GetMonitorInfoW(monitor, ctypes.byref(info)) else None


def screen_of(window: Window, there: list[Screen]) -> Screen:
    handle = user32.MonitorFromWindow(window.handle, 2)
    return next((s for s in there if s.handle == handle), there[0])


def choose(wanted: str, there: list[Screen], now: Screen | None) -> tuple[Screen, str]:
    """The screen that is meant, and what to tell the user if it is not there."""
    text = " ".join(wanted.lower().replace("the ", "").split())
    others = [s for s in there if not s.built_in]
    found: Screen | None = None
    if text in ("laptop", "laptop screen", "built-in", "internal"):
        found = next((s for s in there if s.built_in), None)
    elif text in ("monitor", "external", "external monitor", "second", "second screen", "tv"):
        found = others[0] if others else None
    elif text in ("other", "other screen") and now:
        found = next((s for s in there if s.handle != now.handle), None)
    elif text in ("main", "primary"):
        found = next((s for s in there if s.primary), None)
    elif text.isdigit():
        found = there[int(text) - 1] if 0 < int(text) <= len(there) else None
    elif text:
        found = next((s for s in there if text in s.name.lower()), None)
    if found:
        return found, ""
    instead = now or next((s for s in there if s.primary), there[0])
    return instead, f"“{wanted}” is not connected or not in use, so {instead.title} was used."


# Arranging ----------------------------------------------------------------------------------------


def frame(handle: int) -> Rect:
    """What is seen of a window. Windows adds invisible borders to its official size."""
    rect = wintypes.RECT()
    if win32.dwmapi.DwmGetWindowAttribute(handle, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
        return win32.area(handle)
    return _rect(rect)


def _style(handle: int) -> int:
    return user32.GetWindowLongW(handle, -16)


def is_maximized(window: Window) -> bool:
    return bool(user32.IsZoomed(window.handle))


def fills_screen(window: Window, screen: Screen) -> bool:
    """Whether it covers a whole screen without a title bar, as games and videos do."""
    return not is_maximized(window) and win32.area(window.handle) == screen.area


def _show(window: Window, how: int, done) -> None:
    user32.ShowWindowAsync(window.handle, how)
    end = time.monotonic() + 2
    while not done() and time.monotonic() < end:
        time.sleep(0.05)
    if not done():
        raise InputRefused(f"{window.app} did not react. It may run as administrator.")


def _put(window: Window, target: Rect, *, resize: bool = True) -> None:
    left, top, right, bottom = target
    for _ in range(2):  # on a screen with other scaling, a program changes its size once more
        outer, seen = win32.area(window.handle), frame(window.handle)
        flags = 0x0004 | 0x0010 | 0x0200 | (0 if resize else 0x0001)
        if not user32.SetWindowPos(
            window.handle, None,
            left + outer[0] - seen[0],
            top + outer[1] - seen[1],
            right - left + (outer[2] - outer[0]) - (seen[2] - seen[0]),
            bottom - top + (outer[3] - outer[1]) - (seen[3] - seen[1]),
            flags,
        ):  # fmt: skip
            raise InputRefused(
                f"Windows does not let this app move {window.app}. It may run as administrator."
            )
        time.sleep(0.15)


def slot(work: Rect, place: Place) -> Rect:
    left, top, right, bottom = work
    middle, half = (left + right) // 2, (top + bottom) // 2
    return (
        middle if "right" in place else left,
        half if "bottom" in place else top,
        middle if "left" in place else right,
        half if "top" in place else bottom,
    )


def arrange(
    window: Window,
    screen: Screen,
    place: Place | None = None,
    size: tuple[int, int] | None = None,
) -> None:
    """Puts a window on a screen. Without `place` it keeps its size and state. `size` is in percent
    of the screen."""
    win32.require_answer(window)
    there = screens()
    now = screen_of(window, there)
    handle = window.handle
    if win32.is_minimized(window):
        win32.restore(window)
    if fills_screen(window, now) and place in (None, "maximized"):
        if now.handle != screen.handle:
            _put(window, screen.area)
        return
    was_maximized = is_maximized(window)
    if was_maximized:
        if place in (None, "maximized") and not size and now.handle == screen.handle:
            return
        _show(window, 9, lambda: not is_maximized(window))
        time.sleep(0.1)
    can_resize = bool(_style(handle) & 0x00040000)
    seen = frame(handle)
    left, top, right, bottom = screen.work
    if place and place not in ("maximized", "center") and not size:
        target = slot(screen.work, place)
        if can_resize:
            _put(window, target)
            return
        target = target[0], target[1], target[0] + seen[2] - seen[0], target[1] + seen[3] - seen[1]
        _put(window, target, resize=False)
        return
    width, height = seen[2] - seen[0], seen[3] - seen[1]
    if size and can_resize:
        width, height = (right - left) * size[0] // 100, (bottom - top) * size[1] // 100
    width, height = min(width, right - left), min(height, bottom - top)
    if place and place not in ("maximized", "center"):  # a size, in one corner or at one side
        x = right - width if "right" in place else left
        y = bottom - height if "bottom" in place else top
    elif place == "center" or size or now.handle != screen.handle:
        x, y = left + (right - left - width) // 2, top + (bottom - top - height) // 2
    else:
        x, y = seen[0], seen[1]
    if (x, y, x + width, y + height) != seen:
        _put(window, (x, y, x + width, y + height), resize=can_resize)
    if place == "maximized" or (was_maximized and place is None and not size):
        _show(window, 3, lambda: is_maximized(window))


def minimize(window: Window) -> None:
    _show(window, 6, lambda: win32.is_minimized(window))


def leave_maximized(window: Window) -> None:
    if win32.is_minimized(window) or is_maximized(window):
        _show(window, 9, lambda: not (win32.is_minimized(window) or is_maximized(window)))


def ask_to_close(window: Window) -> bool:
    """Like a click on the X, so the program can still ask about unsaved work. True if it closed."""
    if not user32.PostMessageW(window.handle, 0x0010, 0, 0):
        raise InputRefused(
            f"Windows does not let this app close {window.app}. It may run as administrator."
        )
    end = time.monotonic() + 4
    while time.monotonic() < end:
        time.sleep(0.2)
        if win32.current(window) is None and not win32.is_minimized(window):
            return True
        if win32.blocked_by(window):
            return False
    return False


def describe(window: Window) -> str:
    """Where a window really is now."""
    screen = screen_of(window, screens())
    if win32.is_minimized(window):
        return "minimized"
    state = "maximized " if is_maximized(window) else ""
    return f"{state}on {screen.title}"


def switch(mode: Mode) -> None:
    if user32.SetDisplayConfig(0, None, 0, None, _APPLY | _MODES[mode]):
        raise InputRefused("Windows refused. A second screen may not be connected.")
