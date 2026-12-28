"""Plain Windows calls: finding windows, bringing them forward, keyboard, mouse and pictures."""

from __future__ import annotations

import ctypes
import os
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import psutil
from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shcore = ctypes.WinDLL("shcore")
version = ctypes.WinDLL("version", use_last_error=True)

# The program with which Windows asks for permission to change the system, on every Windows since
# Vista and in every language. Only the user can answer it: Windows keeps all programs away from it.
_PERMISSION_EXE = "consent.exe"
PERMISSION = "Windows asking for permission"  # the name of its window here

HWND, UINT, DWORD, BOOL, LPVOID, HANDLE = (
    wintypes.HWND, wintypes.UINT, wintypes.DWORD, wintypes.BOOL, wintypes.LPVOID, wintypes.HANDLE,
)  # fmt: skip
_EnumProc = ctypes.WINFUNCTYPE(BOOL, HWND, wintypes.LPARAM)


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", DWORD), ("flags", DWORD),
                ("time", DWORD), ("extra", ctypes.c_size_t)]  # fmt: skip


class _KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", DWORD), ("time", DWORD),
                ("extra", ctypes.c_size_t)]  # fmt: skip


class _Process(ctypes.Structure):
    _fields_ = [("size", DWORD), ("usage", DWORD), ("pid", DWORD), ("heap", ctypes.c_size_t),
                ("module", DWORD), ("threads", DWORD), ("parent", DWORD),
                ("priority", wintypes.LONG), ("flags", DWORD),
                ("exe", wintypes.WCHAR * 260)]  # fmt: skip


class _InputUnion(ctypes.Union):
    _fields_ = [("mouse", _MouseInput), ("key", _KeyInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", DWORD), ("value", _InputUnion)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", DWORD),
                ("image_size", DWORD), ("x", wintypes.LONG), ("y", wintypes.LONG),
                ("used", DWORD), ("important", DWORD), ("colors", DWORD * 3)]  # fmt: skip


def declare(library: ctypes.WinDLL, name: str, result, *arguments) -> None:
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments


# Handles are 64 bits wide. Without these declarations ctypes would cut them to 32.
for _name, _result, *_arguments in [
    ("EnumWindows", BOOL, _EnumProc, wintypes.LPARAM),
    ("EnumChildWindows", BOOL, HWND, _EnumProc, wintypes.LPARAM),
    ("IsWindow", BOOL, HWND), ("IsWindowVisible", BOOL, HWND), ("IsIconic", BOOL, HWND),
    ("IsWindowEnabled", BOOL, HWND), ("GetWindow", HWND, HWND, UINT),
    ("GetWindowTextW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int),
    ("GetClassNameW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int),
    ("SendMessageTimeoutW", wintypes.LPARAM, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM, UINT,
     UINT, ctypes.POINTER(ctypes.c_size_t)),
    ("PostMessageW", BOOL, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM),
    ("GetWindowThreadProcessId", DWORD, HWND, ctypes.POINTER(DWORD)),
    ("GetWindowLongW", wintypes.LONG, HWND, ctypes.c_int),
    ("GetForegroundWindow", HWND), ("SetForegroundWindow", BOOL, HWND),
    ("BringWindowToTop", BOOL, HWND), ("ShowWindowAsync", BOOL, HWND, ctypes.c_int),
    ("AttachThreadInput", BOOL, DWORD, DWORD, BOOL), ("GetAncestor", HWND, HWND, UINT),
    ("WindowFromPoint", HWND, wintypes.POINT), ("SetCursorPos", BOOL, ctypes.c_int, ctypes.c_int),
    ("GetWindowRect", BOOL, HWND, ctypes.POINTER(wintypes.RECT)),
    ("GetWindowDC", HANDLE, HWND), ("ReleaseDC", ctypes.c_int, HWND, HANDLE),
    ("PrintWindow", BOOL, HWND, HANDLE, UINT), ("GetAsyncKeyState", wintypes.SHORT, ctypes.c_int),
    ("SendInput", UINT, UINT, ctypes.POINTER(_Input), ctypes.c_int),
    ("SetThreadDpiAwarenessContext", LPVOID, LPVOID), ("GetDpiForWindow", UINT, HWND),
    ("MonitorFromWindow", HANDLE, HWND, DWORD),
]:  # fmt: skip
    declare(user32, _name, _result, *_arguments)
declare(gdi32, "CreateCompatibleDC", HANDLE, HANDLE)
declare(gdi32, "CreateCompatibleBitmap", HANDLE, HANDLE, ctypes.c_int, ctypes.c_int)
declare(gdi32, "SelectObject", HANDLE, HANDLE, HANDLE)
declare(gdi32, "DeleteObject", BOOL, HANDLE)
declare(gdi32, "DeleteDC", BOOL, HANDLE)
declare(gdi32, "GetDIBits", ctypes.c_int, HANDLE, HANDLE, UINT, UINT, LPVOID,
         ctypes.POINTER(_BitmapInfo), UINT)  # fmt: skip
declare(kernel32, "CreateToolhelp32Snapshot", HANDLE, DWORD, DWORD)
declare(kernel32, "Process32FirstW", BOOL, HANDLE, ctypes.POINTER(_Process))
declare(kernel32, "Process32NextW", BOOL, HANDLE, ctypes.POINTER(_Process))
declare(kernel32, "ProcessIdToSessionId", BOOL, DWORD, ctypes.POINTER(DWORD))
declare(kernel32, "CloseHandle", BOOL, HANDLE)
declare(kernel32, "SetThreadExecutionState", DWORD, DWORD)
declare(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, HWND, DWORD, LPVOID, DWORD)
declare(shcore, "GetDpiForMonitor", ctypes.c_long, HANDLE, ctypes.c_int, ctypes.POINTER(UINT),
         ctypes.POINTER(UINT))  # fmt: skip
declare(version, "GetFileVersionInfoSizeW", DWORD, wintypes.LPCWSTR, LPVOID)
declare(version, "GetFileVersionInfoW", BOOL, wintypes.LPCWSTR, DWORD, DWORD, LPVOID)
declare(version, "VerQueryValueW", BOOL, LPVOID, wintypes.LPCWSTR, ctypes.POINTER(LPVOID),
         ctypes.POINTER(UINT))  # fmt: skip

SHELL_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
                 "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"}  # fmt: skip
MENU_WINDOWS = {"Microsoft.UI.Content.PopupWindowSiteBridge"}  # menus that do have a title


class InputRefused(Exception):
    """Input could not be sent to the intended window. Says what was done until then."""


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    pid: int
    exe: str  # lower-case path, or empty if Windows does not allow reading it
    app: str  # the program's name, for people


def use_real_pixels() -> None:
    """Makes this thread see true coordinates on screens with different scaling."""
    user32.SetThreadDpiAwarenessContext(LPVOID(-4 & (2**64 - 1)))


def windows() -> list[Window]:
    """The normal windows of all programs except this app, front to back."""
    own = own_processes()
    found = []
    for handle in _enumerate():
        window = describe(handle)
        if window and window.pid not in own:
            found.append(window)
    return found


def describe(handle: int) -> Window | None:
    if not user32.IsWindowVisible(handle) or _cloaked(handle):
        return None
    if _class(handle) in SHELL_WINDOWS | MENU_WINDOWS:
        return None
    if user32.GetWindowLongW(handle, -20) & 0x80:  # a floating tool window
        return None
    title = _text(handle)
    if not title:
        return None
    pid = _pid(handle)
    exe = _exe(pid)
    if exe.endswith("applicationframehost.exe"):
        # Store apps live inside a frame that belongs to Windows. Look for the program itself.
        pid = next((p for p in map(_pid, _enumerate(handle)) if p != pid), 0)
        exe = _exe(pid) if pid else ""
    if not exe and pid in _processes(_PERMISSION_EXE):
        return Window(handle, title, pid, exe, PERMISSION)
    return Window(handle, title, pid, exe, app_name(exe) or "Unknown program")


def _processes(exe: str) -> set[int]:
    """The programs with this file name in the user's session. Also finds those that belong to
    Windows, whose path is a secret, and takes only a few milliseconds."""
    snapshot = kernel32.CreateToolhelp32Snapshot(2, 0)
    if snapshot == LPVOID(-1).value:
        return set()
    found, entry = set(), _Process(ctypes.sizeof(_Process))
    try:
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.exe.lower() == exe and _session(entry.pid) == _session(os.getpid()):
                found.add(entry.pid)
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return found


def _session(pid: int) -> int:
    """Which signed-in user a program belongs to."""
    session = DWORD()
    return session.value if kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)) else -1


def asks_for_permission() -> bool:
    """Whether Windows shows its question about changing the system now (User Account Control)."""
    return bool(_processes(_PERMISSION_EXE))


def current(window: Window) -> Window | None:
    """The window as it is now. Its title changes with the folder or document it shows."""
    now = describe(window.handle) if user32.IsWindow(window.handle) else None
    return now if now and (now.pid, now.exe) == (window.pid, window.exe) else None


def blocked_by(window: Window) -> Window | None:
    """The dialog that has to be answered before this window can be used again."""
    if user32.IsWindowEnabled(window.handle):
        return None
    top = user32.GetWindow(window.handle, 6)  # the front-most enabled window that belongs to it
    if top and top != window.handle:
        return describe(top)
    # A dialog of a dialog belongs to the first one, so look at the whole program.
    others = (w for w in windows() if w.pid == window.pid and w.handle != window.handle)
    return next((w for w in others if user32.IsWindowEnabled(w.handle)), None)


def popups(window: Window) -> list[int]:
    """Open menus and lists of a window. Windows shows them as separate windows without a title.
    They belong to the same thread, unlike the taskbar, which shares its program with folders."""
    in_frame = _pid(window.handle) != window.pid  # a Store app
    return [
        handle
        for handle in _enumerate()
        if handle != window.handle
        and _pid(handle) == window.pid
        and (in_frame or _thread(handle) == _thread(window.handle))
        and _class(handle) not in SHELL_WINDOWS
        and user32.IsWindowVisible(handle)
        and not _cloaked(handle)
        and (not _text(handle) or _class(handle) in MENU_WINDOWS)
        and _has_size(handle)
    ]


def window_class(window: Window) -> str:
    return _class(window.handle)


def is_desktop(handle: int) -> bool:
    """The desktop itself, which fills the screen as well."""
    return _class(handle) in ("Progman", "WorkerW")


def has_child(window: Window, name: str) -> bool:
    return any(_class(handle) == name for handle in _enumerate(window.handle))


def is_minimized(window: Window) -> bool:
    return bool(user32.IsIconic(window.handle))


def is_dialog(window: Window) -> bool:
    return _class(window.handle) == "#32770" or bool(user32.GetWindow(window.handle, 4))


def area(handle: int) -> tuple[int, int, int, int]:
    """Left, top, right and bottom on the screen."""
    rect = wintypes.RECT()
    user32.GetWindowRect(handle, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def scale(handle: int) -> float:
    return (user32.GetDpiForWindow(handle) or 96) / 96


def _has_size(handle: int) -> bool:
    left, top, right, bottom = area(handle)
    return right - left > 4 and bottom - top > 4


def own_processes() -> set[int]:
    """This program and those that started it. A model must never operate the window that asks for
    approval, nor the program this app was started from."""
    own = {os.getpid()}
    try:
        for parent in psutil.Process().parents():
            if parent.name().lower() in ("explorer.exe", "svchost.exe", "services.exe"):
                break  # the normal way to start a program, not a part of this app
            own.add(parent.pid)
    except psutil.Error:
        pass
    return own


def _enumerate(parent: int | None = None) -> list[int]:
    found: list[int] = []

    @_EnumProc
    def add(handle, _):
        found.append(handle)
        return True

    if parent is None:
        user32.EnumWindows(add, 0)
    else:
        user32.EnumChildWindows(parent, add, 0)
    return found


def _text(handle: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(handle, buffer, 512)
    return buffer.value


def _class(handle: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(handle, buffer, 256)
    return buffer.value


def _pid(handle: int) -> int:
    pid = DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return pid.value


def _thread(handle: int) -> int:
    return user32.GetWindowThreadProcessId(handle, None)


def _cloaked(handle: int) -> bool:
    value = DWORD()
    dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(value), 4)
    return bool(value.value)


def _exe(pid: int) -> str:
    try:
        return psutil.Process(pid).exe().lower()
    except (psutil.Error, OSError):
        return ""


@lru_cache(maxsize=256)
def app_name(exe: str) -> str:
    """The name a program gives itself, such as Paint for mspaint.exe."""
    if not exe:
        return ""
    size = version.GetFileVersionInfoSizeW(exe, None)
    data = ctypes.create_string_buffer(size)
    value, length = LPVOID(), UINT()
    if size and version.GetFileVersionInfoW(exe, 0, size, data):
        translation = r"\VarFileInfo\Translation"
        if version.VerQueryValueW(data, translation, ctypes.byref(value), ctypes.byref(length)):
            language, codepage = ctypes.cast(value, ctypes.POINTER(wintypes.WORD * 2)).contents
            key = rf"\StringFileInfo\{language:04x}{codepage:04x}\FileDescription"
            if version.VerQueryValueW(data, key, ctypes.byref(value), ctypes.byref(length)):
                name = ctypes.wstring_at(value.value).strip()
                if name:
                    return name
    return Path(exe).stem


# Foreground, keyboard and mouse. Input goes to whatever window is in front, so that is checked
# before every small portion. -------------------------------------------------------------------


def _answers(handle: int) -> bool:
    reply = ctypes.c_size_t()
    return bool(user32.SendMessageTimeoutW(handle, 0, 0, 0, 2, 1000, ctypes.byref(reply)))


def require_answer(window: Window) -> None:
    """Several Windows calls wait for the other program, without a limit if it hangs."""
    if not _answers(window.handle):
        raise InputRefused(f"{window.app} does not answer at the moment. Nothing was done.")


def restore(window: Window, how: int = 4) -> None:
    """Shows a minimized window again, by default without taking the focus."""
    if not user32.IsIconic(window.handle):
        return
    require_answer(window)
    user32.ShowWindowAsync(window.handle, how)
    end = time.monotonic() + 2
    while user32.IsIconic(window.handle) and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.4)  # it draws and describes its controls again


class _LastInput(ctypes.Structure):
    _fields_ = (("size", wintypes.UINT), ("time", wintypes.DWORD))


def quiet_seconds() -> float:
    """Since the last key or movement of the mouse. 0 if that is not known."""
    last = _LastInput(ctypes.sizeof(_LastInput))
    if not user32.GetLastInputInfo(ctypes.byref(last)):
        return 0
    return ((kernel32.GetTickCount() - last.time) & 0xFFFFFFFF) / 1000


def is_plugged_in() -> bool:
    battery = psutil.sensors_battery()
    return battery is None or bool(battery.power_plugged)


def keep_awake(on: bool) -> None:
    """The laptop does not go to sleep by itself. The screens may still go dark. It ends with the
    thread that asked for it, so always use the same one."""
    kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def user_is_there() -> bool:
    """Whether somebody uses the laptop now: a key or the mouse lately, and no lock screen."""
    last = _LastInput(ctypes.sizeof(_LastInput))
    if not user32.GetLastInputInfo(ctypes.byref(last)):
        return False
    quiet = (kernel32.GetTickCount() - last.time) & 0xFFFFFFFF  # the counter starts again at 0
    front = user32.GetForegroundWindow()
    exe = _exe(_pid(front)).lower() if front else ""
    return quiet < 60_000 and bool(exe) and not exe.endswith(("lockapp.exe", "logonui.exe"))


def front_window() -> Window | None:
    return describe(user32.GetForegroundWindow())


def bring_forward(window: Window, *, join: bool = True) -> None:
    """`join` allows the last means, which touches the input of the window in front."""
    handle = window.handle
    if _in_front(handle):
        return
    restore(window, 9)
    require_answer(window)
    for attempt in range(3):
        if _in_front(handle):
            return
        front = user32.GetForegroundWindow()
        ours, theirs = kernel32.GetCurrentThreadId(), _thread(front)
        # Windows only lets the program in front give the front away, so join its input queue.
        joined = join and attempt and theirs and _answers(front)
        joined = joined and user32.AttachThreadInput(ours, theirs, True)
        user32.BringWindowToTop(handle)
        user32.SetForegroundWindow(handle)
        if joined:
            user32.AttachThreadInput(ours, theirs, False)
        time.sleep(0.15)
    if not _in_front(handle):
        raise InputRefused(f"{window.app} could not be brought to the front. Nothing was sent.")


def _in_front(handle: int) -> bool:
    return user32.GetForegroundWindow() == handle


def is_in_front(window: Window) -> bool:
    return _in_front(window.handle)


KEYS = {
    "enter": 0x0D, "tab": 0x09, "escape": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "insert": 0x2D, "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    "+": 0xBB, "-": 0xBD, ",": 0xBC, ".": 0xBE,
}  # fmt: skip
_EXTENDED = {0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x2D}


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> _Input:
    return _Input(1, _InputUnion(key=_KeyInput(vk, scan, flags | (vk in _EXTENDED), 0, 0)))


def _send(inputs: list[_Input]) -> None:
    array = (_Input * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), array, ctypes.sizeof(_Input)) != len(inputs):
        raise InputRefused("Windows refused the input. The program may run as administrator.")


def _wait_for_free_keys(done: str = "Nothing was sent.") -> None:
    """A key the user holds down, such as Ctrl, would turn typed text into shortcuts."""
    end = time.monotonic() + 2
    while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        if time.monotonic() > end:
            raise InputRefused(f"A key such as Ctrl or Shift is held down. {done}")
        time.sleep(0.05)


def type_text(window: Window, text: str, stopped: Callable[[], bool]) -> None:
    """Types in tiny portions. If another window comes to the front, at most one of them goes there,
    and never an Enter together with text."""
    units = memoryview(text.encode("utf-16-le")).cast("H")
    start = 0
    while start < len(units):
        _wait_for_free_keys(f"{start} of {len(units)} characters were typed.")
        if stopped():
            raise InputRefused(f"Stopped after {start} of {len(units)} characters were typed.")
        if not _in_front(window.handle):
            raise InputRefused(
                f"Another window came to the front after {start} of {len(units)} characters were "
                "typed. The last few may have gone there."
            )
        portion = list(units[start : start + 4])
        if any(unit in (9, 10) for unit in portion):
            portion = portion[:1]
        inputs = []
        for unit in portion:
            pair = (0x0D, 0, 0) if unit == 10 else (0x09, 0, 0) if unit == 9 else (0, unit, 4)
            inputs += [_key(*pair), _key(pair[0], pair[1], pair[2] | 2)]
        _send(inputs)
        start += len(portion)
        time.sleep(0.005)


def press(window: Window, keys: list[str]) -> None:
    _wait_for_free_keys()
    if not _in_front(window.handle):
        raise InputRefused("Another window came to the front. Nothing was pressed.")
    codes = [KEYS[key] for key in keys]
    _send([*(_key(vk) for vk in codes), *(_key(vk, flags=2) for vk in reversed(codes))])


def click_point(window: Window, x: int, y: int, double: bool = False) -> None:
    """Clicks a point on the screen, but only if the intended window is really there."""
    there = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2)
    if there != window.handle and there not in popups(window):
        raise InputRefused("Something else covers this place. Nothing was clicked.")
    before = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(before))
    user32.SetCursorPos(x, y)
    button = [_Input(0, _InputUnion(mouse=_MouseInput(0, 0, 0, flag, 0, 0))) for flag in (2, 4)]
    _send(button * (2 if double else 1))
    time.sleep(0.05)
    user32.SetCursorPos(before.x, before.y)


def is_windows_forms(handle: int) -> bool:
    return _class(handle).startswith("WindowsForms")


def press_classic_button(handle: int) -> bool:
    """Clicks a classic Windows button without waiting for it. UI Automation would keep the program
    busy until a dialog opened by the click is closed, and that dialog could not be read."""
    kind = ctypes.c_size_t()
    if "button" not in _class(handle).lower() or not user32.SendMessageTimeoutW(
        handle, 0x0087, 0, 0, 2, 1000, ctypes.byref(kind)
    ):
        return False
    is_button = kind.value & 0x2000  # the control's own answer to "what are you?"
    return bool(is_button and user32.PostMessageW(handle, 0x00F5, 0, 0))


def _drawn_size(handle: int) -> float:
    """Windows enlarges old programs on a scaled screen, but pictures show them in the size in which
    they drew themselves."""
    across, down = UINT(), UINT()
    shcore.GetDpiForMonitor(
        user32.MonitorFromWindow(handle, 2), 0, ctypes.byref(across), ctypes.byref(down)
    )
    return user32.GetDpiForWindow(handle) / across.value if across.value else 1


def picture(window: Window) -> tuple[Image.Image, tuple[int, int]]:
    """The window's content, also if other windows cover it, and its corner on the screen."""
    if user32.IsIconic(window.handle):
        raise InputRefused(f"{window.app} is minimized, so there is no picture of it.")
    require_answer(window)
    rect = wintypes.RECT()
    user32.GetWindowRect(window.handle, ctypes.byref(rect))
    shown = rect.right - rect.left, rect.bottom - rect.top
    drawn_size = _drawn_size(window.handle)
    width, height = (round(side * drawn_size) for side in shown)
    if width <= 0 or height <= 0:
        raise InputRefused("The window has no size.")
    source = user32.GetWindowDC(window.handle)
    memory = gdi32.CreateCompatibleDC(source)
    bitmap = gdi32.CreateCompatibleBitmap(source, width, height)
    previous = gdi32.SelectObject(memory, bitmap)
    try:
        drawn = user32.PrintWindow(window.handle, memory, 2)
        gdi32.SelectObject(memory, previous)
        info = _BitmapInfo(40, width, -height, 1, 32, 0)
        data = ctypes.create_string_buffer(width * height * 4)
        lines = gdi32.GetDIBits(memory, bitmap, 0, height, data, ctypes.byref(info), 0)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(window.handle, source)
    if not drawn or lines != height:
        raise InputRefused("Windows could not take a picture of this window.")
    image = Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", 0, 1)
    return image if image.size == shown else image.resize(shown), (rect.left, rect.top)
