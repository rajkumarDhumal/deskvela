"""The screen that the user and the assistant share: a short note of what is visible, sent along
with a message, a picture of a whole screen, and pointing at something on it.

Never shown: password managers and other protected programs, games, windows that Windows itself
protects, and browser windows whose page is only for the user (sign-in pages, private windows)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import Field

from app.browser import windows
from app.desktop import programs, screens, sight, uia, win32
from app.desktop.sight import Shown, View
from app.desktop.win32 import Window
from app.tools.apps import PICTURE_PIXELS, as_png, find_control, in_program, is_browser, protected
from app.tools.browser import is_usable
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, shorten, visible

if TYPE_CHECKING:
    from app.browser.link import BrowserLink
    from app.desktop.session import DesktopSession
    from app.tools.registry import Area

log = logging.getLogger(__name__)
SMALLEST_PART = 0.15  # of a window that has to be uncovered, or it is not mentioned
MOST_WINDOWS = 6
TABS_SECONDS, LOOK_SECONDS = 0.5, 0.8  # the message must not wait long for this
SCREEN = "screen"


class LookAtScreen(Arguments):
    screen: str = Field("", description="laptop, monitor or empty for the one with the mouse")


class ShowOnScreen(Arguments):
    what: str = Field(max_length=120, description="what you point at, in a few words")
    number: int | None = Field(None, description="a control's number from read_window")
    x: int | None = Field(None, ge=0, description="or a position in the last look_at_screen")
    y: int | None = Field(None, ge=0)


# What is visible ----------------------------------------------------------------------------------


async def open_pages(link: BrowserLink | None) -> list[dict[str, Any]]:
    """The tabs that show in their windows. Nothing if the browser does not answer at once."""
    if link is None or not link.connected:
        return []
    with contextlib.suppress(Exception):  # it only helps
        tabs = await link.at_once("tabs", TABS_SECONDS)
        return [tab for tab in tabs if tab["active"] and tab.get("window")]
    return []


def _pages(tabs: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Handle of a browser window -> the page in it, if that is not only for the user."""
    if not tabs:
        return {}
    by_number = {tab["window"]["id"]: tab for tab in tabs}
    found = windows.match(tabs, windows.on_desktop())
    return {
        seen.window.handle: by_number[number]
        for number, seen in found.items()
        if is_usable(by_number[number])
    }


def _hidden(window: Window, pages: dict[int, dict[str, Any]], full: bool) -> bool:
    if is_browser(window.exe):
        return window.handle not in pages
    return protected(window, full) or programs.is_game(window)


def _name(window: Window, pages: dict[int, dict[str, Any]], full: bool) -> str:
    """At the lower levels only the name of the program, as in list_windows."""
    if not full or _hidden(window, pages, full):
        return visible(window.app)
    if page := pages.get(window.handle):
        return f"{window.app}, “{shorten(visible(page['title']), 100)}” on {page['site']}"
    return f"{visible(window.app)}, “{shorten(visible(window.title), 100)}”"


def described(view: View, pages: dict[int, dict[str, Any]], full: bool) -> str:
    """Runs on the worker for windows."""
    shown = [each for each in view.shown if each.part >= SMALLEST_PART]
    if not shown:
        return "On the user's screen now: the desktop, no window."
    lines = []
    for screen in view.screens:
        here = [each for each in shown if each.screen == screen][:MOST_WINDOWS]
        names = [_name(each.window, pages, full) for each in here]
        if names:
            lines.append(f"- On {screen.title}: {'; '.join(names)}")
    front = shown[0]
    lines.insert(0, f"- In front: {_name(front.window, pages, full)}")
    if full and (extra := _pointed(view, pages)):
        lines += extra
    return "\n".join(["On the user's screen now, front to back:", *lines])


def _pointed(view: View, pages: dict[int, dict[str, Any]]) -> list[str]:
    """The mouse and the selected text say best what “this” is. Browsers are not asked, because
    that makes them slow."""
    lines = []
    if (at := view.at(view.pointer)) and not _hidden(at.window, pages, True):
        control = "" if is_browser(at.window.exe) else sight.under(view.pointer)
        where = f"{control} in {at.window.app}" if control else at.window.app
        lines.append(f"- The mouse is on: {visible(where)}")
    front = win32.front_window()
    if front and not is_browser(front.exe) and not _hidden(front, pages, True):
        pid, text = sight.selected()
        if text and pid == front.pid:
            lines.append(f"- Selected in {front.app}: “{shorten(visible(text), 500)}”")
    return lines


async def glance(link: BrowserLink | None, full: bool) -> str:
    """For the newest message. Empty if it takes too long: the user should not wait for it."""
    tabs = await open_pages(link) if full else []

    def look() -> str:
        return described(sight.view(), _pages(tabs), full)

    try:
        return await asyncio.wait_for(uia.on_worker(look), LOOK_SECONDS)
    except TimeoutError:
        log.info("Looking at the screen took too long, so the message went without it")
    except Exception:
        log.exception("Looking at the screen failed")
    return ""


# The tools ----------------------------------------------------------------------------------------


async def look_at_screen(context: Context, given: LookAtScreen) -> Action:
    session = context.desktop
    tabs = await open_pages(context.web.link)

    def work() -> Output:
        view = sight.view()
        pointed = next(
            (s for s in view.screens if _inside(view.pointer, s.area)), view.screens[0]
        )  # fmt: skip
        screen, problem = (
            screens.choose(given.screen, view.screens, pointed) if given.screen else (pointed, "")
        )
        pages = _pages(tabs)
        hidden = [s for s in view.shown if _hidden(s.window, pages, session.full)]
        image = sight.picture(screen, _uncovered(hidden, view), view.pointer)
        scale = max(1.0, max(image.size) / PICTURE_PIXELS)
        image = image.resize((round(image.width / scale), round(image.height / scale)))
        session.screen = (screen.area[0], screen.area[1], scale, image.size)
        about = f"{problem} " if problem else ""
        about += f"A picture of {screen.title}, {image.width} x {image.height} pixels."
        about += " The mouse is in the red circle." if _inside(view.pointer, screen.area) else ""
        if names := sorted({each.window.app for each in hidden if each.screen == screen}):
            about += f" Hidden from you: {', '.join(names)}."
        text = f"{about}\n{described(view, pages, session.full)}"
        return Output(text, as_png(image))

    return Action(
        "Look at your screen",
        in_program(session, work),
    )


def _inside(point: tuple[int, int], area: tuple[int, int, int, int]) -> bool:
    return area[0] <= point[0] < area[2] and area[1] <= point[1] < area[3]


def _uncovered(hidden: list[Shown], view: View) -> list[tuple[int, int, int, int]]:
    """All of a hidden window is covered in the picture, also where another window lies on it: too
    much is better than too little."""
    return [each.area for each in hidden]


@dataclass(frozen=True)
class Target:
    """Something to point at."""

    where: str  # " in Word", or nothing
    find: Callable[[], Area | None]
    show: Callable[[], str]  # brings it into view, on the worker


def target(session: DesktopSession, given: ShowOnScreen) -> Target:
    if given.number is not None:
        window, node = find_control(session, given.number)

        def show() -> str:
            win32.restore(window)
            uia.bring_into_view(node)
            if uia.area(node) is None:
                raise uia.Gone("It cannot be seen at the moment. Scroll or open what contains it.")
            if not _is_seen(window):
                win32.bring_forward(window)
            return ""

        return Target(f" in {window.app}", lambda: uia.area(node), show)
    if given.x is None or given.y is None:
        raise ToolError("Give the number of a control, or x and y in the last picture.")
    if session.screen is None:
        raise ToolError("Use look_at_screen first, and give a position in that picture.")
    left, top, scale, (width, height) = session.screen
    if given.x >= width or given.y >= height:
        raise ToolError(f"This is outside the picture, which has {width} x {height} pixels.")
    x, y = left + round(given.x * scale), top + round(given.y * scale)
    return Target("", lambda: (x - 40, y - 24, x + 40, y + 24), str)


def show_on_screen(context: Context, given: ShowOnScreen) -> Action:
    session = context.desktop
    aim = target(session, given)

    def work() -> str:
        aim.show()
        return (
            f"You point at “{given.what}”{aim.where} now, with a frame around it, until you have "
            "finished speaking. Nothing was clicked. Say in a few words what it is."
        )

    return Action(
        f"Point at “{shorten(given.what, 60)}”{aim.where}",
        in_program(session, work),
        area_after=aim.find,
    )


def _is_seen(window: Window) -> bool:
    shown = next((s for s in sight.view().shown if s.window.handle == window.handle), None)
    return shown is not None and shown.part > 0.9


SIGHT_TOOLS = [
    Tool(
        "look_at_screen",
        "See a picture of the user's whole screen as they see it, with the mouse marked. For "
        "“look at this”, “what is that” and “do you see it”.",
        LookAtScreen,
        "app",
        look_at_screen,
    ),
    Tool(
        "show_on_screen",
        "Point at something on the screen, to show the user where it is. Clicks nothing.",
        ShowOnScreen,
        "app",
        show_on_screen,
    ),
]
