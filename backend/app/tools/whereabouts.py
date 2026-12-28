"""Lets Luna move to any place on a screen, and hide herself or the window of this app, when the
user says so. The interface does both: it sees these steps in the reply. Only it knows where she is
and how large, so `to` tells it what is meant. See `sent` in frontend/src/overlay/Overlay.tsx."""

from __future__ import annotations

from ctypes import wintypes
from typing import Any, Literal

from pydantic import Field

from app.desktop import screens, sight, win32
from app.desktop.screens import Screen
from app.tools.registry import Action, Area, Arguments, Context, Tool, ToolError
from app.tools.sight import ShowOnScreen, target

win32.declare(win32.user32, "FindWindowW", win32.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
_WINDOW = "Luna"  # the title of her own window, see desktop/src/overlay.rs
_POINTER = 14  # pixels around the mouse that she leaves free
_STAY = "You rest there until the user sends you elsewhere."


class MoveYourself(Arguments):
    screen: str = Field("", description="other, laptop, monitor or its name. Empty: the same one")
    place: (
        Literal[
            "top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom",
            "bottom_right", "mouse", "anywhere",
        ]
        | None
    ) = Field(None, description="mouse: beside it. anywhere: float freely")  # fmt: skip
    step: Literal["up", "down", "left", "right"] | None = Field(None, description="from here")
    far: bool = Field(False, description="a large step, not a bit")
    number: int | None = Field(None, description="beside this control from read_window")
    x: int | None = Field(None, ge=0, description="or beside this point of look_at_screen")
    y: int | None = Field(None, ge=0)


def _is_on(there: list[Screen]) -> Screen:
    """The screen she is on now. She rests on the laptop if nobody sends her somewhere."""
    handle = win32.user32.FindWindowW(None, _WINDOW)
    monitor = win32.user32.MonitorFromWindow(handle, 0) if handle else None
    return next((s for s in there if s.handle == monitor), there[0])


def _to_screen(given: MoveYourself) -> Screen:
    there = screens.screens()
    wanted = given.screen or ("" if given.place else "other")
    if not wanted:
        return _is_on(there)
    if len(there) < 2:
        if given.place:
            return there[0]
        raise ToolError("Only one screen is in use, so there is no other one to go to.")
    found, missing = screens.choose(wanted, there, _is_on(there))
    if missing:
        names = " and ".join(s.title for s in there)
        raise ToolError(f"“{given.screen}” is not connected or not in use. There are {names}.")
    return found


def _around_mouse() -> Area:
    x, y = sight.pointer()
    return x - _POINTER, y - _POINTER, x + _POINTER, y + _POINTER


def move_yourself(context: Context, given: MoveYourself) -> Action:
    area = None
    to: dict[str, Any] = {}
    if given.number is not None or given.x is not None:
        # Not brought into view: it is about something that the user sees.
        aim = target(
            context.desktop, ShowOnScreen(what="", number=given.number, x=given.x, y=given.y)
        )
        summary, says, to, area = "Go beside it", "You go beside it.", {"near": True}, aim.find
    elif given.place == "mouse":
        summary, says, to = "Go to the mouse", "You go beside the mouse.", {"near": True}
        area = _around_mouse
    elif given.step:
        summary, says = f"Move {given.step}", f"You move {given.step}."
        to = {"step": given.step, "far": given.far}
    elif given.place == "anywhere" and not given.screen:
        summary, says, to = "Float around", "You float around again.", {"free": True}
    else:
        screen = _to_screen(given)
        area = lambda: screen.area  # noqa: E731
        summary, says = f"Go to {screen.title}", f"You go to {screen.title}."
        if given.place and given.place != "anywhere":
            where = given.place.replace("_", " ")
            summary = f"Go to the {where} of {screen.title}"
            says, to = f"You go to the {where} of {screen.title}.", {"place": given.place}
    free = not to or "free" in to
    code = ""
    if context.settings and context.settings().tools.developer_mode and not given.step:
        code = " Developer mode is on, and there you rest on the screen with the code. Say so."

    async def run() -> str:
        return f"{says}{'' if free else f' {_STAY}'}{code} Say only a few words."

    return Action(summary, run, area_after=area, to=to)


class ShowYourself(Arguments):
    figure: Literal["show", "hide"] | None = Field(None, description="you on the screen")
    window: Literal["show", "hide"] | None = Field(None, description="the chat window of this app")


def show_yourself(context: Context, given: ShowYourself) -> Action:
    if not given.figure and not given.window:
        raise ToolError("Say what to show or hide: figure, window or both.")
    parts = []
    for how in ("hide", "show"):
        what = [n for n, wish in (("yourself", given.figure), ("the chat window", given.window))
                if wish == how]  # fmt: skip
        if what:
            parts.append(f"{how} {' and '.join(what)}")
    text = " and ".join(parts)
    back = ""
    if given.figure == "hide":
        back = (
            " You go as soon as this answer was read, and can still hear and answer if the "
            "microphone is on. Your name with “come back”, or a click on the icon near the "
            "clock, brings you back."
        )

    async def run() -> str:
        return f"Done: {text}.{back} Say only a few words."

    to = {"figure": given.figure, "window": given.window}
    return Action(text[0].upper() + text[1:], run, to=to)


SELF_TOOLS = [
    Tool(
        "move_yourself",
        "Moves you yourself, the figure on the screen. Not for windows.",
        MoveYourself,
        "none",
        move_yourself,
    ),
    Tool(
        "show_yourself",
        "Hides or shows you yourself, the figure on the screen, and the chat window of this app.",
        ShowYourself,
        "none",
        show_yourself,
    ),
]
