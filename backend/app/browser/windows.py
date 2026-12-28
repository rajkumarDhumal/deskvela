"""Which window on the desktop belongs to a window of the browser. The extension knows its windows
only by numbers of its own, so they are recognised by their title, place and size."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.desktop import laptop, screens, win32
from app.desktop.win32 import Window

NEAR = 24  # pixels by which the place may differ if the title does not fit


@dataclass(frozen=True)
class Seen:
    window: Window
    area: tuple[int, int, int, int]
    scale: float
    minimized: bool


def on_desktop() -> list[Seen]:
    win32.use_real_pixels()
    return [
        Seen(each, win32.area(each.handle), win32.scale(each.handle), win32.is_minimized(each))
        for each in win32.windows()
        if each.exe.endswith("\\brave.exe")
    ]


def _distance(frame: dict[str, Any], seen: Seen) -> float:
    """The browser counts in units that grow with the scaling of the screen."""
    left, top, right, bottom = (edge / seen.scale for edge in seen.area)
    place = abs(left - frame["left"]) + abs(top - frame["top"])
    return place + abs(right - left - frame["width"]) + abs(bottom - top - frame["height"])


def match(tabs: list[dict[str, Any]], there: list[Seen]) -> dict[int, Seen]:
    """Number of the browser's window -> the window. `tabs` are those that show in their window."""
    pairs = []
    for tab in tabs:
        frame, title = tab["window"], " ".join(tab["title"].split())
        for seen in there:
            named = bool(title) and " ".join(seen.window.title.split()).startswith(title)
            away = _distance(frame, seen)
            same_state = seen.minimized == frame["minimized"]
            if named or (same_state and not seen.minimized and away <= NEAR):
                pairs.append(((not named, not same_state, away), frame["id"], seen))
    found: dict[int, Seen] = {}
    for _, number, seen in sorted(pairs, key=lambda pair: pair[0]):
        if number not in found and all(seen is not each for each in found.values()):
            found[number] = seen
    return found


def area_of(tabs: list[dict[str, Any]], number: int | None) -> tuple[int, int, int, int] | None:
    """Where the window with this tab is, for the eye. Nothing for a tab that nobody can see."""
    tab = next((each for each in tabs if each["id"] == number and each["active"]), None)
    if not tab or not tab.get("window"):
        return None
    found = match([tab], on_desktop()).get(tab["window"]["id"])
    return None if found is None or found.minimized else found.area


def screen(window: Window) -> str:
    return screens.screen_of(window, screens.screens()).title


def bring_forward(window: Window) -> None:
    win32.use_real_pixels()
    laptop.bring_forward(window)
