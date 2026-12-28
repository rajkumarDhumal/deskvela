"""Developer mode: what Luna's window shows beside the code while Claude Code works in VS Code.

Everything comes from the files of Claude Code (app/claude_code.py) and from where the windows are.
Claude Code tells no percentage, so there is one only if it keeps a list of steps."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from app import claude_code
from app.claude_code import Chat, Turn
from app.desktop import uia, win32
from app.desktop.win32 import Window
from app.tools import apps

log = logging.getLogger(__name__)
TOPICS, QUEUED, STEPS = 2, 3, 4  # how many are shown: finished ones, waiting ones, steps
NAME, STEP, ANSWER = 64, 90, 40_000  # letters
LOOK_SECONDS = 3
WIDE, GAP, TOP, BOTTOM = 440, 28, 48, 110  # of the column, at a scale of 100 %; she rests below it
Topic = tuple[str, Literal["done", "now", "queued"]]


def name(prompt: str) -> str:
    """The first sentence of a prompt, as the name of the work."""
    text = " ".join(prompt.split())
    first = re.split(r"(?<=[.!?:])\s", text, maxsplit=1)[0]
    return first if len(first) <= NAME else first[: NAME - 1].rsplit(" ", 1)[0] + "…"


def board(home: Path = claude_code.HOME) -> dict[str, Any] | None:
    """How the chat stands in which the user wrote last."""
    chats = claude_code.open_chats(home)
    if not chats:
        return None
    chat = chats[0]
    reading = claude_code.read(chat, TOPICS + 1, home)
    waiting = claude_code.queue(chat, home)
    at_work = chat.state in ("working", "waiting")
    now: Turn | None = reading.turns[-1] if reading.turns else None
    topics: list[Topic] = [(name(turn.prompt), "done") for turn in reading.turns[:-1]]
    if now:
        topics.append((name(now.prompt), "now" if at_work else "done"))
    topics += [(name(text) or "Another prompt", "queued") for text in waiting[:QUEUED]]
    steps, percent = _steps(chat, reading)
    answer = None
    if now and now.answers and not at_work:
        answer = {"id": f"{chat.id} {now.at}", "text": now.answers[-1][:ANSWER]}
    return {
        "project": chat.project,
        "state": chat.state,
        "topics": [{"name": text, "state": state} for text, state in topics],
        "more": max(0, len(waiting) - QUEUED),
        "percent": percent,
        "steps": steps,
        "call": reading.call if chat.state == "working" else "",
        "asks": reading.asks[:ANSWER],
        "answer": answer,
    }


def _steps(chat: Chat, reading: claude_code.Reading) -> tuple[list[dict[str, str]], int | None]:
    states = {"completed": "done", "in_progress": "now"}
    if reading.todos:
        steps = [(text, states.get(state, "queued")) for text, state in reading.todos]
        done = sum(state == "done" for _, state in steps)
        # The one it works on stays in sight in a long list.
        first = max(0, min(done - 1, len(steps) - STEPS))
        shown = steps[first : first + STEPS]
        percent = round(100 * done / len(steps))
    else:
        did = reading.turns[-1].steps[-(STEPS - 1) :] if reading.turns else []
        shown, percent = [(text, "done") for text in did], None
        if shown and reading.running and chat.state == "working":
            shown[-1] = (shown[-1][0], "now")
    if chat.state == "waiting":
        shown = [*shown[-(STEPS - 1) :], ("Waiting for your answer", "you")]
    return [{"text": text[:STEP], "state": state} for text, state in shown], percent


class Place:
    """The free space between the code and the Claude Code panel."""

    def __init__(self) -> None:
        self._known: tuple[Any, ...] | None = None
        self._left: int | None = None  # of the panel

    async def find(self, project: str) -> dict[str, Any] | None:
        """Where the column goes, or None if VS Code cannot be seen."""
        found = await asyncio.to_thread(self._window, project)
        if found is None:
            return None
        window, (left, top, right, bottom), scale = found
        if self._known != (window.handle, left, top, right, bottom):
            # Asked only when the window changed: looking into it costs VS Code some time.
            self._left = None
            with contextlib.suppress(TimeoutError, uia.Gone):
                area = await asyncio.wait_for(
                    uia.on_worker(uia.find_area, window.handle, "Message input"), LOOK_SECONDS
                )
                self._left = area[0] if area else None
            self._known = (window.handle, left, top, right, bottom)
        wide = round(WIDE * scale)
        fits = self._left is not None and self._left - left > wide + 2 * GAP * scale
        end = self._left - round(GAP * scale) if fits else right - round((right - left) * 0.28)
        begin = max(left + round(GAP * scale), end - wide)
        area = [begin, top + round(TOP * scale), begin + wide, bottom - round(BOTTOM * scale)]
        return {"area": area, "covered": self._covered(window, area)}

    @staticmethod
    def _window(project: str) -> tuple[Window, tuple[int, int, int, int], float] | None:
        win32.use_real_pixels()
        editors = [w for w in win32.windows() if apps.is_editor(w) and not win32.is_minimized(w)]
        wanted = re.sub(r"\W|_", "", project).lower()
        fits = [w for w in editors if wanted in re.sub(r"\W|_", "", w.title).lower()]
        if not (chosen := next(iter(fits or editors), None)):
            return None
        return chosen, win32.area(chosen.handle), win32.scale(chosen.handle)

    @staticmethod
    def _covered(window: Window, area: list[int]) -> bool:
        """Whether another window lies over the middle of the column."""
        x, y = (area[0] + area[2]) // 2, (area[1] + area[3]) // 2
        for other in win32.windows():
            if other.handle == window.handle:
                return False
            left, top, right, bottom = win32.area(other.handle)
            if not win32.is_minimized(other) and left <= x < right and top <= y < bottom:
                return True
        return False


class Developer:
    def __init__(self) -> None:
        self._place = Place()

    async def look(self) -> dict[str, Any]:
        """For the interface. A part that cannot be read is left out, so nothing fails here."""
        work = place = None
        try:
            work = await asyncio.to_thread(board)
        except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
            log.warning("The chat of Claude Code could not be read for Developer mode")
        try:
            place = await self._place.find(work["project"] if work else "")
        except (OSError, uia.Gone):
            log.warning("VS Code could not be found for Developer mode")
        return {"work": work, "place": place}
