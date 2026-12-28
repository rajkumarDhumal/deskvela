"""The screen guide: points at one control and waits until the user has clicked it themselves."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from pydantic import Field

from app.desktop import uia, win32
from app.tools.apps import in_program
from app.tools.registry import Action, Context, Tool, ToolError, shorten
from app.tools.sight import ShowOnScreen, target

if TYPE_CHECKING:
    from app.tools.registry import Area

LOOK_SECONDS = 0.5
SETTLE_SECONDS = 0.7  # for the menu or window that a click opens
PATIENCE_SECONDS = 180.0
MISSES = 3  # clicks somewhere else, then she looks again instead of waiting
AROUND = 6  # pixels around a control that count as a click on it
_NEXT = (
    "Look at the window again before the next step, because it may have changed. If that was the "
    "last step, check the result and say that it is done."
)


class GuideStep(ShowOnScreen):
    what: str = Field(max_length=120, description="what to click, such as: the File menu")


def _hits(point: tuple[int, int], area: Area) -> bool:
    x, y = point
    left, top, right, bottom = area
    return left - AROUND <= x < right + AROUND and top - AROUND <= y < bottom + AROUND


def _is_luna(point: tuple[int, int]) -> bool:
    from app.watch.watcher import window_at

    window = window_at(*point)
    return window is not None and window.pid in win32.own_processes()


def guide_step(context: Context, given: GuideStep) -> Action:
    from app.watch.watcher import _Clicks  # it needs the tools itself

    session = context.desktop
    aim = target(session, given)
    what = shorten(given.what, 60)
    clicks: asyncio.Queue[tuple[int, int] | None] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    async def run() -> str:
        await in_program(session, aim.show)()
        area = await uia.on_worker(aim.find)
        if area is None:
            raise ToolError("It cannot be seen at the moment. Scroll or open what contains it.")
        context.point(area)
        mouse = _Clicks(lambda x, y: loop.call_soon_threadsafe(clicks.put_nowait, (x, y)))
        try:
            return await wait(area)
        finally:
            mouse.stop()

    async def wait(area: Area) -> str:
        misses, gone, end = 0, 0, time.monotonic() + PATIENCE_SECONDS
        while time.monotonic() < end:
            try:
                point = await asyncio.wait_for(clicks.get(), LOOK_SECONDS)
            except TimeoutError:
                now = await uia.on_worker(aim.find)
                gone = 0 if now else gone + 1
                if gone > 1:
                    return f"“{what}” is gone, so the user did something else. {_NEXT}"
                if now and now != area:
                    area = now
                    context.point(area)
                continue
            if point is None:
                return "Stopped while waiting for the user. Nothing was clicked by you."
            if _hits(point, area):
                await asyncio.sleep(SETTLE_SECONDS)
                return f"The user clicked “{what}”. {_NEXT}"
            if await uia.on_worker(_is_luna, point):
                continue
            misses += 1
            if misses >= MISSES:
                return (
                    f"The user clicked {MISSES} times somewhere else, not on “{what}”. Look at "
                    "the window again and help from there."
                )
        return (
            f"The user has not clicked “{what}” for {PATIENCE_SECONDS / 60:.0f} minutes. Do not "
            "wait any longer. Say in one sentence that they can say “go on” to continue."
        )

    return Action(
        f"Show you where to click: “{what}”",
        run,
        interrupt=lambda: clicks.put_nowait(None),
    )


GUIDE_TOOL = Tool(
    "guide_step",
    "For “how do I do this here?”: points at one control and waits until the user has clicked it. "
    "Clicks nothing itself.",
    GuideStep,
    "app",
    guide_step,
)
