"""Putting windows where they are wanted, also those that take minutes to appear. Launchers and
games open several windows one after another, so the app goes on watching after the reply."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.desktop import programs, screens, sound, uia, win32
from app.desktop.events import Changes
from app.desktop.programs import Program
from app.desktop.screens import Place
from app.desktop.win32 import InputRefused, Window

log = logging.getLogger(__name__)
WINDOW_SECONDS = 12  # how long a reply waits for a window
PERMISSION_SECONDS = 30  # and how much longer while Windows asks the user for permission
WATCH_SECONDS, WATCH_GAME_SECONDS = 90, 900
LOOK_SECONDS = 1  # at the latest, if Windows tells of no change
STEADY_SECONDS = 1.5  # many programs move their window once more after showing it


@dataclass(frozen=True)
class Wish:
    """Where a window should be, and how loud its program."""

    screen: str = ""
    place: Place | None = None
    size: tuple[int, int] | None = None  # percent of the screen
    volume: int | None = None

    @property
    def moves(self) -> bool:
        return bool(self.screen or self.place or self.size)

    def __bool__(self) -> bool:
        return self.moves or self.volume is not None


def bring_forward(window: Window) -> None:
    """Without joining the input of a game, which its protection could take for cheating."""
    front = win32.front_window()
    calm = programs.is_game(window) or bool(front and programs.is_game(front))
    win32.bring_forward(window, join=not calm)


def fulfil(window: Window, wish: Wish) -> str:
    """Arranges a window. Returns where it is now, and what could not be done."""
    there = screens.screens()
    now = screens.screen_of(window, there)
    screen, missing = screens.choose(wish.screen, there, now) if wish.screen else (now, "")
    screens.arrange(window, screen, wish.place, wish.size)
    time.sleep(0.3)
    window = win32.current(window) or window
    where = f"It is {screens.describe(window)}."
    if screens.screen_of(window, screens.screens()).handle != screen.handle:
        where += (
            f" It did not go to {screen.title}. Some games choose their screen themselves; then it "
            "has to be set in the game."
        )
    return f"{missing} {where}".strip()


class Laptop:
    """Keeps an eye on programs that were started, until the app closes."""

    def __init__(self) -> None:
        self._watching: dict[str, asyncio.Task[None]] = {}
        # How much of each AI plan is used. Set by the app, which knows the services.
        self.plans: Callable[[], dict[str, dict[str, Any] | None]] = dict
        self._acted = -math.inf

    def acted(self) -> None:
        """The assistant did something that can make Windows ask for permission."""
        self._acted = time.monotonic()

    def waits_for_permission(self) -> bool:
        """Whether such a question of Windows is open, probably because of the assistant. What the
        user starts alone needs no words."""
        return time.monotonic() - self._acted < WATCH_GAME_SECONDS and win32.asks_for_permission()

    async def close(self) -> None:
        tasks = list(self._watching.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def arrival(
        self, belongs: Callable[[Window], bool], known: set[int], seconds: float | None = None
    ) -> Window | None:
        """The first new window that belongs to a program. The time in which Windows asks the user
        for permission does not count, up to a limit."""
        seconds = WINDOW_SECONDS if seconds is None else seconds
        end = time.monotonic() + seconds
        last = end + PERMISSION_SECONDS
        with Changes() as changes:
            while (left := end - time.monotonic()) > 0:
                await asyncio.to_thread(changes.wait, min(LOOK_SECONDS, left), 0.1)
                if await asyncio.to_thread(win32.asks_for_permission):
                    end = min(time.monotonic() + seconds, last)
                for window in await asyncio.to_thread(win32.windows):
                    if window.handle not in known and window.exe and belongs(window):
                        return window
        return None

    async def settle(self, window: Window, wish: Wish) -> str:
        """Arranges a window that just appeared, and once more if it moved itself after that."""
        if not wish.moves:
            return ""
        await asyncio.sleep(0.5)
        told = await asyncio.to_thread(fulfil, window, wish)
        before = await asyncio.to_thread(win32.area, window.handle)
        await asyncio.sleep(STEADY_SECONDS)
        if await asyncio.to_thread(win32.area, window.handle) != before:
            told = await asyncio.to_thread(fulfil, window, wish)
        return told

    def watch(self, program: Program, wish: Wish, known: set[int]) -> None:
        """Does the same with every further window of a program, each only once, so that the user
        can still move it."""
        if not wish:
            return
        key = programs.plain(program.name)
        if old := self._watching.pop(key, None):
            old.cancel()
        task = asyncio.create_task(self._watch(program, wish, set(known)))
        self._watching[key] = task
        task.add_done_callback(
            lambda done: self._watching.pop(key, None) if self._watching.get(key) is done else None
        )

    async def _watch(self, program: Program, wish: Wish, known: set[int]) -> None:
        end = time.monotonic() + (WATCH_GAME_SECONDS if program.game else WATCH_SECONDS)
        volume = wish.volume
        while time.monotonic() < end and (wish.moves or volume is not None):
            await asyncio.sleep(1)
            try:
                if volume is not None and await self.set_volume(program, volume) is not None:
                    volume = None
                if not wish.moves:
                    continue
                for window in await asyncio.to_thread(win32.windows):
                    if window.handle in known or not programs.owns(program, window):
                        continue
                    known.add(window.handle)
                    if not win32.is_dialog(window):
                        await self.settle(window, wish)
            except (uia.Gone, InputRefused) as exc:
                log.info("A window of %s could not be arranged: %s", program.name, exc)

    @staticmethod
    async def set_volume(program: Program, level: int | None, muted: bool | None = None):
        def belongs(exe: str) -> bool:
            window = Window(0, "", 0, exe, win32.app_name(exe))
            return programs.owns(program, window)

        return await uia.on_worker(sound.set_program_volume, belongs, level, muted)
