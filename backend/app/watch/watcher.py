"""Looks once a second which window is in front, and notices clicks. It never asks for the keys that
are pressed, takes no pictures, and does not look at what is in a window."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal

from app.browser import windows
from app.config import RecallSettings, WatchSettings
from app.db import Database
from app.desktop import programs, uia, win32
from app.desktop.win32 import Window
from app.tools.apps import is_browser, protected
from app.watch import private
from app.watch.recall import Recall
from app.watch.store import ActivityStore, iso

if TYPE_CHECKING:
    from app.browser.link import BrowserLink

log = logging.getLogger(__name__)
State = Literal["off", "on", "paused"]
LOOK_SECONDS, CLICK_SECONDS, TAB_SECONDS = 1.0, 0.04, 0.5
CLEAN_SECONDS = 1800
RECENT_MINUTES, MOST_RECENT = 10, 12
_PAUSED = "watching paused until"
_LEFT_BUTTON = 0x01
win32.declare(win32.user32, "WindowFromPoint", wintypes.HWND, wintypes.POINT)
win32.declare(win32.user32, "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)


def window_at(x: int, y: int) -> Window | None:
    handle = win32.user32.WindowFromPoint(wintypes.POINT(x, y))
    top = win32.user32.GetAncestor(handle, 2) if handle else None
    return win32.describe(top) if top else None


class _Clicks:
    """Only the left mouse button is looked at, on a thread of its own."""

    def __init__(self, clicked: Callable[[int, int], None]) -> None:
        self._clicked = clicked
        self._stop = threading.Event()
        self.quiet = threading.Event()  # nothing is looked at during a game
        threading.Thread(target=self._run, name="clicks", daemon=True).start()

    def _run(self) -> None:
        was_down, point = True, wintypes.POINT()
        while not self._stop.wait(1.0 if self.quiet.is_set() else CLICK_SECONDS):
            if self.quiet.is_set():
                continue
            state = win32.user32.GetAsyncKeyState(_LEFT_BUTTON)
            down = bool(state & 0x8000)
            if (down or state & 1) and not was_down:
                win32.user32.GetCursorPos(ctypes.byref(point))
                self._clicked(point.x, point.y)
            was_down = down

    def stop(self) -> None:
        self._stop.set()


class Watcher:
    """One look for both: watch mode, and perfect memory (recall.py). Each has its own switch."""

    def __init__(
        self,
        db: Database,
        settings: Callable[[], WatchSettings],
        link: BrowserLink | None = None,
        recall: Recall | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._link = link
        self.store = ActivityStore(db)
        self.recall = recall or Recall(db, RecallSettings)
        self._running = (False, False)
        self._forgotten = datetime.min.replace(tzinfo=UTC)
        self._clicks: _Clicks | None = None
        self._front: tuple[int, str] | None = None  # the window seen last
        self._kept: tuple[str, ...] | None = None  # what was written down last
        self._new: tuple[datetime, Window] | None = None  # in front, but not for long enough yet
        self._cleaned = 0.0

    # On, off and paused -------------------------------------------------------------------------

    @property
    def paused_until(self) -> datetime | None:
        rows = self._db.query("SELECT value FROM app_state WHERE name = ?", (_PAUSED,))
        until = datetime.fromisoformat(rows[0]["value"]) if rows else None
        return until if until and until > datetime.now(UTC) else None

    @property
    def state(self) -> State:
        if not self._settings().enabled:
            return "off"
        return "paused" if self.paused_until else "on"

    @property
    def remembers(self) -> bool:
        """Whether perfect memory records now."""
        return self.recall.enabled and not self.paused_until

    @property
    def sign(self) -> dict[str, Any] | None:
        """For the sign on the screen, the whole time one of the two is on."""
        watching = self._settings().enabled
        if not watching and not self.recall.enabled:
            return None
        until = self.paused_until
        sign = {
            "state": "paused" if until else "on",
            "until": f"{until.astimezone():%H:%M}" if until else None,
        }
        return sign if watching else sign | {"only_memory": True}

    def pause(self, minutes: int) -> None:
        until = datetime.now(UTC) + timedelta(minutes=minutes)
        with self._db.transaction() as conn:
            conn.execute("INSERT OR REPLACE INTO app_state VALUES (?, ?)", (_PAUSED, iso(until)))
        self._rest()

    def resume(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM app_state WHERE name = ?", (_PAUSED,))

    def forget(self, hours: float | None) -> int:
        """What both have seen. None: everything."""
        self._kept, self._forgotten = None, datetime.now(UTC)
        since = self._forgotten - timedelta(hours=hours) if hours is not None else None
        return self.store.forget_since(since) + self.recall.forget_since(since)

    # Watching -----------------------------------------------------------------------------------

    async def run(self) -> None:
        """Until it is cancelled. Does nothing while both are off."""
        loop = asyncio.get_running_loop()
        tasks: set[asyncio.Task[None]] = set()

        def clicked(x: int, y: int) -> None:
            def begin() -> None:
                if len(tasks) < 5:  # a program that hangs must not pile them up
                    task = loop.create_task(self.click(x, y))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)

            with contextlib.suppress(RuntimeError):  # the app closes
                loop.call_soon_threadsafe(begin)

        try:
            while True:
                try:
                    self.clean()
                    now = (self.state == "on", self.remembers)
                    if now != self._running:  # what is in front counts as new for the other one
                        self._rest()
                        self._running = now
                    if now[0]:
                        self._clicks = self._clicks or _Clicks(clicked)
                    if any(now):
                        await self.look()
                except Exception:
                    log.exception("Watching failed for a moment")
                await asyncio.sleep(LOOK_SECONDS)
        finally:
            self._rest()

    def _rest(self) -> None:
        if self._clicks:
            self._clicks.stop()
        self._clicks = self._front = self._new = self._kept = None
        self.recall.rest()

    def clean(self) -> None:
        if time.monotonic() - self._cleaned > CLEAN_SECONDS or not self._cleaned:
            self._cleaned = time.monotonic()
            keep = timedelta(days=self._settings().keep_days)
            self.store.forget_before(datetime.now(UTC) - keep)
            self.recall.clean()

    async def look(self) -> None:
        window, game = await uia.on_worker(_in_front)
        if self._clicks:
            (self._clicks.quiet.set if game else self._clicks.quiet.clear)()
        now = (window.handle, window.title) if window else None
        if now != self._front:
            self._front = now
            self._new = (datetime.now(UTC), window) if window else None
            self.recall.rest()
            return
        if self._new is None:
            self.recall.stays()
            return
        at, window = self._new  # it stayed in front for a second, so it is meant
        self._new = None
        found, address = await self._told(window, game)
        if found is None or at <= self._forgotten:
            return
        if found != self._kept and self.state == "on":
            self._kept = found
            self.store.add(at, *found)
        if self.remembers and (found[0] == "window" or address):
            self.recall.see(at, *found, *(address or ()))

    async def _told(self, window: Window, game: bool) -> tuple[Any, tuple[str, bool] | None]:
        """Kind, program, title and site of what may be kept, or None. For pages also the address,
        which only perfect memory keeps."""
        settings = self._settings()
        if private.excluded_app(window, settings.excluded_apps) or protected(window, full=True):
            return None, None
        if not is_browser(window.exe):
            title = private.of_window(window, game)
            return None if title is None else ("window", window.app, title, ""), None
        # Without the extension nobody knows whether it is a private window or a sign-in page.
        page = await self._page(window)
        kept = private.of_page(page, settings.excluded_sites) if page else None
        if not page or not kept:
            return None, None
        return ("page", window.app, kept[1], kept[0]), private.address_of(page)

    async def _page(self, window: Window) -> dict[str, Any] | None:
        if self._link is None or not self._link.connected:
            return None
        try:
            tabs = await self._link.at_once("tabs", TAB_SECONDS)
        except Exception:  # it only helps
            return None
        shown = [tab for tab in tabs if tab["active"] and tab.get("window")]
        there = await uia.on_worker(windows.on_desktop)
        for number, seen in windows.match(shown, there).items():
            if seen.window.handle == window.handle:
                return next(tab for tab in shown if tab["window"]["id"] == number)
        return None

    async def click(self, x: int, y: int) -> None:
        at = datetime.now(UTC)
        settings = self._settings()

        def work() -> tuple[str, str] | None:
            window = window_at(x, y)
            if window is None or window.pid in win32.own_processes():
                return None
            # Browsers become slow when they are asked, and what is clicked there can be private.
            # Below a name-only program it could be a message of somebody.
            game = programs.is_game(window)
            if (
                is_browser(window.exe)
                or private.excluded_app(window, settings.excluded_apps)
                or protected(window, full=True)
                or not private.of_window(window, game)
            ):
                return None
            what = self._what_at(x, y)
            return (window.app, what) if what else None

        with contextlib.suppress(TimeoutError, uia.Gone):
            found = await asyncio.wait_for(uia.on_worker(work), 1.0)
            if found and self.state == "on":
                self.store.add(at, "click", found[0], what=private.bare(found[1], 90))

    def _what_at(self, x: int, y: int) -> str:
        return uia.button_at(x, y)

    # What she knows from it ---------------------------------------------------------------------

    def recent(self, minutes: int = RECENT_MINUTES, most: int = MOST_RECENT) -> list[str]:
        found = self.store.since(datetime.now(UTC) - timedelta(minutes=minutes), most)
        return [f"{seen.time:%H:%M:%S} {seen.text}" for seen in found]

    def told(self) -> str:
        """For the note below the newest message."""
        if self.state != "on" or not (lines := self.recent()):
            return ""
        return "\n".join(
            ["What the user did just now, the newest last (watch mode is on):"]
            + [f"- {line}" for line in lines]
        )


@lru_cache(maxsize=1)
def _is_own(pid: int, minute: int) -> bool:
    """Asking Windows for the parents of this program was nearly the whole cost of a look."""
    return pid in win32.own_processes()


def _in_front() -> tuple[Window | None, bool]:
    window = win32.front_window()
    if window is None or _is_own(window.pid, int(time.monotonic() // 60)):
        return None, False
    return window, programs.is_game(window)
