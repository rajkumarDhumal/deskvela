"""Windows tells when a window appears, closes, comes to the front or changes, so that nobody has to
look again and again. It listens only while something is waited for, on a thread of its own, and
changes nothing in other programs."""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from types import TracebackType

from app.desktop import win32

log = logging.getLogger(__name__)
FRONT, MENU, SHOWN, CHANGED = (0x0003, 0x0003), (0x0004, 0x0007), (0x8000, 0x8003), (0x8004, 0x800E)
_FROM_OUTSIDE = 0x0002  # out of context, and not about this app itself
_QUIT = 0x0012

_Callback = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG,
    wintypes.DWORD, wintypes.DWORD,
)  # fmt: skip
win32.declare(
    win32.user32, "SetWinEventHook", wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
    wintypes.HMODULE, _Callback, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
)  # fmt: skip
win32.declare(win32.user32, "UnhookWinEvent", win32.BOOL, wintypes.HANDLE)
win32.declare(
    win32.user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(wintypes.MSG), wintypes.HWND,
    wintypes.UINT, wintypes.UINT,
)  # fmt: skip
win32.declare(
    win32.user32, "PostThreadMessageW", win32.BOOL, wintypes.DWORD, wintypes.UINT, wintypes.WPARAM,
    wintypes.LPARAM,
)  # fmt: skip


class Changes:
    """What changes on the desktop while this is open: only windows, or with `pid` also the
    contents of one program."""

    def __init__(self, pid: int = 0) -> None:
        self._pid = pid
        self._news = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self.listens = False

    def __enter__(self) -> Changes:
        self._thread = threading.Thread(target=self._listen, name="changes", daemon=True)
        self._thread.start()
        self._ready.wait(1)
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, at: TracebackType | None
    ) -> None:
        if self._thread_id:
            win32.user32.PostThreadMessageW(self._thread_id, _QUIT, 0, 0)
        if self._thread:
            self._thread.join(1)

    def _listen(self) -> None:
        def told(_hook, _event, window, thing, _child, _thread, _time) -> None:
            if window and (self._pid or thing == 0):  # 0: the window itself, not a part of it
                self._news.set()

        callback = _Callback(told)  # kept until the end of this function
        kinds = [FRONT, MENU, SHOWN, CHANGED] if self._pid else [FRONT, SHOWN]
        user32 = win32.user32
        hooks = [
            user32.SetWinEventHook(*kind, None, callback, self._pid, 0, _FROM_OUTSIDE)
            for kind in kinds
        ]
        self.listens = all(hooks)
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        message = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # makes the queue for _QUIT
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                pass
        finally:
            for hook in filter(None, hooks):
                user32.UnhookWinEvent(hook)

    def wait(self, seconds: float, quiet: float = 0.0) -> bool:
        """Until something changes, but not longer than this. Then until it has been quiet for a
        moment, because changes come in groups. Whether something changed."""
        end = time.monotonic() + seconds
        if not self._news.wait(max(seconds, 0)):
            return False
        self._news.clear()
        while quiet and (left := min(quiet, end - time.monotonic())) > 0:
            if not self._news.wait(left):
                break
            self._news.clear()
        return True
