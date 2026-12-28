"""Whether the user must not be disturbed now: a game, a full screen or the lock screen."""

from __future__ import annotations

import ctypes

from app.desktop import programs, screens, win32
from app.desktop.win32 import BOOL, HWND, user32

_shell32 = ctypes.WinDLL("shell32")
win32.declare(user32, "IsZoomed", BOOL, HWND)
win32.declare(_shell32, "SHQueryUserNotificationState", ctypes.c_long, ctypes.POINTER(ctypes.c_int))
# What Windows itself knows. Its "busy" is left out: any large window on top can cause it.
_STATES = {1: "the screen is locked", 3: "a game is running", 4: "a presentation is running"}


def occupied() -> str:
    """Why it is a bad moment, or nothing."""
    state = ctypes.c_int()
    if _shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in _STATES:
        return _STATES[state.value]
    window = win32.front_window()
    if window and programs.is_game(window):
        return "a game is running"
    return "a program fills the screen" if _screen_is_filled() else ""


def _screen_is_filled() -> bool:
    """The same rule as is_covered in desktop/src/overlay.rs."""
    front = user32.GetForegroundWindow()
    if not front or user32.IsZoomed(front) or win32.is_desktop(front):
        return False
    win32.use_real_pixels()
    screen = screens.area_of(front)
    return screen is not None and covers(win32.area(front), screen)


def covers(area: screens.Rect, screen: screens.Rect) -> bool:
    left, top, right, bottom = screen
    return area[0] <= left and area[1] <= top and area[2] >= right and area[3] >= bottom
