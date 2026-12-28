"""What the user sees at this moment: which windows are visible on which screen, where the mouse
points, and what is selected. Only looks, and runs on the worker for windows."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageGrab

from app.desktop import screens, uia, win32
from app.desktop.screens import Screen
from app.desktop.win32 import Window

Rect = tuple[int, int, int, int]
ACROSS, DOWN = 12, 8  # points of a window that are looked at
MOST_SELECTED = 600
win32.declare(win32.user32, "GetCursorPos", win32.BOOL, ctypes.POINTER(wintypes.POINT))


@dataclass(frozen=True)
class Shown:
    window: Window
    area: Rect
    screen: Screen
    part: float  # how much of it is not covered, 0 to 1


@dataclass(frozen=True)
class View:
    screens: list[Screen]
    shown: list[Shown]  # front to back
    pointer: tuple[int, int]

    def at(self, point: tuple[int, int]) -> Shown | None:
        return next((each for each in self.shown if _within(point, each.area)), None)


def _within(point: tuple[int, int], area: Rect) -> bool:
    return area[0] <= point[0] < area[2] and area[1] <= point[1] < area[3]


def uncovered(area: Rect, before: list[Rect], there: list[Rect]) -> float:
    """The part of an area that lies on a screen, with no window in front of it."""
    left, top, right, bottom = area
    points = [
        (left + (right - left) * (2 * i + 1) // (2 * ACROSS),
         top + (bottom - top) * (2 * j + 1) // (2 * DOWN))
        for i in range(ACROSS)
        for j in range(DOWN)
    ]  # fmt: skip
    seen = [
        point
        for point in points
        if any(_within(point, screen) for screen in there)
        and not any(_within(point, other) for other in before)
    ]
    return len(seen) / len(points)


def view() -> View:
    there = screens.screens()
    shown: list[Shown] = []
    before: list[Rect] = []
    for window in win32.windows():
        if win32.is_minimized(window):
            continue
        area = screens.frame(window.handle)
        part = uncovered(area, before, [screen.area for screen in there])
        before.append(area)
        if part:
            shown.append(Shown(window, area, screens.screen_of(window, there), part))
    point = wintypes.POINT()
    win32.user32.GetCursorPos(ctypes.byref(point))
    return View(there, shown, (point.x, point.y))


def pointer() -> tuple[int, int]:
    point = wintypes.POINT()
    win32.user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def under(point: tuple[int, int]) -> str:
    """What kind of control is there, and its name. Never what is in it."""
    return uia.name_at(*point)


def selected() -> tuple[int, str]:
    """The process and the text that is marked where the user types."""
    pid, text = uia.selected_text(MOST_SELECTED)
    return pid, text


def picture(screen: Screen, hidden: list[Rect], pointer: tuple[int, int]) -> Image.Image:
    """A screen as the user sees it, with the mouse marked and what is not to be seen covered."""
    left, top, right, bottom = screen.area
    image = ImageGrab.grab(bbox=screen.area, all_screens=True).convert("RGB")
    draw = ImageDraw.Draw(image)
    for area in hidden:
        box = (max(area[0], left) - left, max(area[1], top) - top,
               min(area[2], right) - left - 1, min(area[3], bottom) - top - 1)  # fmt: skip
        if box[2] > box[0] and box[3] > box[1]:
            draw.rectangle(box, fill="black")
            draw.text((box[0] + 12, box[1] + 12), "hidden from the assistant", fill="white")
    if _within(pointer, screen.area):
        x, y = pointer[0] - left, pointer[1] - top
        draw.ellipse((x - 16, y - 16, x + 16, y + 16), outline="red", width=4)
    return image
