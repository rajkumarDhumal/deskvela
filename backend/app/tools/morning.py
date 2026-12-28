"""What the day holds: reminders and unfinished work. The app puts it together itself, so nothing
is sent anywhere, and tells it once in the morning, when the user is at the laptop."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from app.config import Settings
from app.db import Database
from app.desktop.win32 import user_is_there
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible
from app.tools.reminders import ReminderStore
from app.tools.review import Review

if TYPE_CHECKING:
    from app.night.shift import Shift

FROM_HOUR, TO_HOUR = 5, 12
TASK_DAYS = 14  # an older plan is probably forgotten on purpose
MOST_TASKS = 3
_TOLD = "morning summary told"


@dataclass(frozen=True)
class Day:
    reminders: tuple[str, ...]
    tasks: tuple[str, ...]
    night: tuple[str, ...] = ()  # what came of the night shift
    night_short: str = ""
    week: str = ""  # how the last seven days went, once a week

    @property
    def say(self) -> str:
        """In whole sentences, because it is read aloud."""
        parts = ["Good morning."]
        if self.night_short:
            parts.append(f"{self.night_short}.")
        if self.reminders:
            parts.append(f"Today: {'; '.join(self.reminders)}.")
        if self.tasks:
            parts.append(f"Not finished yet: {'; '.join(self.tasks)}.")
        if self.week:
            parts.append(f"{self.week}. Ask me for the weekly check if you want the list.")
        return " ".join(parts)

    @property
    def lines(self) -> list[str]:
        week = [self.week] if self.week else []
        return [
            *self.night,
            *self.reminders,
            *(f"Not finished: {task}" for task in self.tasks),
            *week,
        ]


def _now() -> datetime:
    return datetime.now().astimezone()


class Morning:
    def __init__(
        self,
        db: Database,
        reminders: ReminderStore,
        settings: Callable[[], Settings],
        review: Review | None = None,
    ) -> None:
        self._db = db
        self._reminders = reminders
        self._settings = settings
        self._review = review
        self.night: Shift | None = None  # set by the app
        self._open: tuple[str, Day] | None = None  # told, and not closed yet
        # Set by the app: the user wants quiet now. It is told as soon as that is over.
        self.hushed: Callable[[datetime], bool] = lambda now: False

    def day(self, now: datetime | None = None) -> Day:
        now = now or _now()
        reminders = [
            f"{r.shows_at:%H:%M} {visible(r.text)}" if r.shows_at.date() == now.date()
            else f"{visible(r.text)}, still open from {r.at:%A}"
            for r in self._reminders.all()
            if r.due or r.shows_at.date() == now.date()
        ]  # fmt: skip
        rows = self._db.query(
            "SELECT goal, steps FROM tasks WHERE state IN ('active', 'paused') "
            "AND changed_at > ? ORDER BY changed_at DESC LIMIT ?",
            ((now - timedelta(days=TASK_DAYS)).astimezone(UTC).isoformat(), MOST_TASKS),
        )
        tasks = []
        for row in rows:
            steps = json.loads(row["steps"])
            closed = sum(step["state"] in ("done", "skipped", "failed") for step in steps)
            tasks.append(f"{visible(row['goal'])}, {closed} of {len(steps)} steps")
        night = tuple(visible(line) for line in self.night.report()) if self.night else ()
        short = visible(self.night.in_short()).rstrip(".") if night else ""
        return Day(tuple(reminders), tuple(tasks), night, short)

    def look(self, now: datetime | None = None) -> dict[str, Any] | None:
        """The summary while it is shown. It appears once a day, and only if there is something."""
        now = now or _now()
        today = now.date().isoformat()
        if self._open and self._open[0] != today:
            self._open = None
        wanted = self._settings().tools.morning and FROM_HOUR <= now.hour < TO_HOUR
        wanted = wanted and not self.hushed(now)
        if wanted and self._told() != today and user_is_there():
            day = self.day(now)
            if self._review and (week := self._review.due(now)):
                day = replace(day, week=week)
                self._review.told(now)
            with self._db.transaction() as conn:
                conn.execute("INSERT OR REPLACE INTO app_state VALUES (?, ?)", (_TOLD, today))
            if day.lines:
                self._open = (today, day)
        if not self._open:
            return None
        key, day = self._open
        return {"key": key, "say": day.say, "lines": day.lines}

    def close(self) -> None:
        self._open = None

    def told_today(self, now: datetime) -> bool:
        return self._told() == now.date().isoformat()

    def _told(self) -> str:
        rows = self._db.query("SELECT value FROM app_state WHERE name = ?", (_TOLD,))
        return rows[0]["value"] if rows else ""


class DayOverview(Arguments):
    pass


def day_overview(context: Context, given: DayOverview) -> Action:
    morning = context.morning
    if morning is None:
        raise ToolError("This is not available now.")

    async def run() -> str:
        return "\n".join(morning.day().lines) or "No reminders for today and no unfinished tasks."

    return Action("Look at what is planned today", run)


DAY_TOOL = Tool(
    "day_overview",
    "What the user has today: reminders, unfinished tasks and the report of the night shift. No "
    "calendar or mail.",
    DayOverview,
    "memory",
    day_overview,
)

morning_router = APIRouter()


@morning_router.post("/morning/seen", status_code=204)
async def seen(request: Request) -> None:
    request.app.state.tools.morning.close()
    changed, request.app.state.changed = (
        request.app.state.changed,
        type(request.app.state.changed)(),
    )
    changed.set()
