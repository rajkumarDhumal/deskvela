"""What she tells by herself, and when. Fixed rules decide, no model is asked and nothing is sent.

Nothing waits in a list: each time it is looked up anew what is true and was not told yet. So what
was held back comes later, and what is over by then never comes. Reminders and timers are not part
of this, because the user chose their time: neither the quiet hours nor the limit stop them."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

import psutil
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.config import Settings
from app.db import Database
from app.desktop.attention import occupied
from app.desktop.win32 import user_is_there
from app.tools.registry import visible

if TYPE_CHECKING:
    from app.claude_code import Watch
    from app.tools.morning import Morning

Kind = Literal["claude_code", "battery", "plans", "prompts"]
BATTERY_LEVELS = (10, 20)  # percent
CHARGED = 3  # percent above a level, until it is told again. A loose plug is no news
# How long something lies before it is told. Once for each step, so it never becomes nagging.
PLAN_AGES = (timedelta(hours=4), timedelta(days=2), timedelta(days=7))
PLAN_FORGOTTEN = timedelta(days=14)
PROMPT_AGES = (timedelta(hours=1), timedelta(days=3), timedelta(days=10))
PROMPT_FORGOTTEN = timedelta(days=30)
WORK_FORGOTTEN = timedelta(hours=12)
LATE = timedelta(minutes=5)  # from then on it is said since when
CALM = timedelta(seconds=10)  # so long nothing may be in the way, or a short look at the desktop
GAP = timedelta(seconds=20)  # between two notices
HOUR = timedelta(hours=1)
MOST_KEYS, MOST_SAID, MOST_CHARS = 200, 40, 90
_STATE = "speaks up"


@dataclass(frozen=True)
class Notice:
    key: str
    kind: Kind
    say: str
    state: Literal["waiting", "done"] = "done"  # waiting: the user has to do something
    urgent: bool = False  # the limit per hour does not count
    aside: bool = False  # waits until the user is at the laptop
    also: tuple[str, ...] = ()  # others that say the same, and are told with it


def _now() -> datetime:
    return datetime.now().astimezone()


def in_hours(begins: str, ends: str, now: datetime) -> bool:
    """Also across midnight. The same time twice means never."""
    at = f"{now:%H:%M}"
    return begins <= at < ends if begins <= ends else at >= begins or at < ends


def _short(text: str) -> str:
    text = " ".join(visible(text).split()).rstrip(".")
    return text if len(text) <= MOST_CHARS else f"{text[: MOST_CHARS - 1].rstrip()}…"


def _step(at: str, ages: tuple[timedelta, ...], now: datetime) -> int | None:
    """How many of these ages it has reached."""
    age = now - datetime.fromisoformat(at)
    return sum(age >= each for each in ages) or None


class SpeaksUp:
    def __init__(
        self,
        db: Database,
        settings: Callable[[], Settings],
        claude_code: Watch,
        morning: Morning,
    ) -> None:
        self._db = db
        self._settings = settings
        self._claude_code = claude_code
        self._morning = morning
        self.busy: Callable[[], bool] = lambda: False  # a reply is running. Set by the app
        self._lock = threading.RLock()  # the interface and a tool can ask at the same time
        self._calm: datetime | None = None  # since when nothing is in the way
        self._offered: Notice | None = None
        rows = db.query("SELECT value FROM app_state WHERE name = ?", (_STATE,))
        kept: dict[str, Any] = json.loads(rows[0]["value"]) if rows else {}
        self._keys: list[str] = kept.get("keys", [])  # told already
        self._said: list[dict[str, Any]] = kept.get("said", [])  # the newest last
        self._days: dict[str, str] = kept.get("days", {})  # kind -> the day it was told last
        self._battery_told: int | None = kept.get("battery")
        self._until: str | None = kept.get("until")

    def _save(self) -> None:
        self._keys, self._said = self._keys[-MOST_KEYS:], self._said[-MOST_SAID:]
        value = {
            "keys": self._keys, "said": self._said, "days": self._days,
            "battery": self._battery_told, "until": self._until,
        }  # fmt: skip
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO app_state VALUES (?, ?)",
                (_STATE, json.dumps(value, ensure_ascii=False)),
            )

    # Quiet --------------------------------------------------------------------------------------

    def quiet_for(self, minutes: float, now: datetime | None = None) -> datetime | None:
        """0: she may speak up again."""
        until = (now or _now()) + timedelta(minutes=minutes) if minutes else None
        with self._lock:
            self._until = until.isoformat() if until else None
            self._save()
        return until

    def quiet_until(self, now: datetime) -> datetime | None:
        until = datetime.fromisoformat(self._until) if self._until else None
        return until.astimezone() if until and until > now else None

    def hushed(self, now: datetime) -> bool:
        """The user wants quiet, whatever happens on the screen."""
        wanted = self._settings().speaks_up
        at_night = wanted.quiet_hours and in_hours(wanted.quiet_from, wanted.quiet_to, now)
        return bool(self.quiet_until(now)) or (wanted.enabled and at_night)

    # What is true now and was not told ----------------------------------------------------------

    def _due(self, now: datetime) -> list[Notice]:
        """The most important first."""
        settings = self._settings()
        found = []
        if settings.speaks_up.battery and (battery := self._battery()):
            found.append(battery)
        if settings.tools.claude_code_news:
            found += self._work(now)
        if settings.speaks_up.plans and (plan := self._plan(now)):
            found.append(plan)
        if settings.speaks_up.prompts and (prompt := self._prompt(now)):
            found.append(prompt)
        return found

    def _battery(self) -> Notice | None:
        battery = psutil.sensors_battery()
        if battery is None or not 0 <= battery.percent <= 100:
            return None
        percent, told = round(battery.percent), self._battery_told
        if told is not None and percent > told + CHARGED:
            self._battery_told = told = None
            self._save()
        level = next((level for level in BATTERY_LEVELS if percent <= level), None)
        if battery.power_plugged or level is None or (told is not None and told <= level):
            return None
        more = ", so please plug in the laptop" if level == BATTERY_LEVELS[0] else ""
        say = f"The battery is at {percent} percent{more}."
        return Notice(f"battery {level}", "battery", say, "waiting", urgent=True)

    def _work(self, now: datetime) -> list[Notice]:
        self._claude_code.look()
        same: dict[str, list[tuple[int, str]]] = {}
        for chat, news in self._claude_code.open.items():
            key = f"claude {chat} {news['id']}"
            at = datetime.fromtimestamp(news["id"] / 1000).astimezone()
            if key not in self._keys and now - at < WORK_FORGOTTEN:
                same.setdefault(f"{news['state']} {news['say']}", []).append((news["id"], key))
        found = []
        for what, all_of_it in same.items():
            state, say = what.split(" ", 1)
            number, key = max(all_of_it)
            at = datetime.fromtimestamp(number / 1000).astimezone()
            if now - at > LATE:
                yesterday = "yesterday at " if at.date() != now.date() else ""
                say = f"{say.removesuffix('.')}, since {yesterday}{at:%H:%M}."
            others = tuple(other for _, other in all_of_it if other != key)
            waits = state == "waiting"
            notice = Notice(key, "claude_code", say, "waiting" if waits else "done", also=others)
            found.append(notice)
        return sorted(found, key=lambda notice: notice.state != "waiting")

    def _today(self, kind: Kind, now: datetime) -> bool:
        return self._days.get(kind) == now.date().isoformat()

    def _plan(self, now: datetime) -> Notice | None:
        # The summary in the morning names them too.
        if self._today("plans", now) or self._morning.told_today(now):
            return None
        rows = self._db.query(
            "SELECT id, goal, steps, changed_at FROM tasks WHERE state = 'paused' "
            "AND changed_at > ? ORDER BY changed_at DESC",
            (_utc(now - PLAN_FORGOTTEN),),
        )
        for row in rows:
            step = _step(row["changed_at"], PLAN_AGES, now)
            key = f"plan {row['id']} {row['changed_at']} {step}"
            if step and key not in self._keys:
                steps = json.loads(row["steps"])
                closed = sum(each["state"] in ("done", "skipped", "failed") for each in steps)
                say = (
                    f"“{_short(row['goal'])}” is not finished yet: "
                    f"{closed} of {len(steps)} steps are done."
                )
                return Notice(key, "plans", say, aside=True)
        return None

    def _prompt(self, now: datetime) -> Notice | None:
        if self._today("prompts", now):
            return None
        rows = self._db.query(
            "SELECT id, text, created_at FROM learned WHERE kind = 'missing' "
            "AND state = 'waiting' AND created_at > ? ORDER BY id DESC",
            (_utc(now - PROMPT_FORGOTTEN),),
        )
        for row in rows:
            step = _step(row["created_at"], PROMPT_AGES, now)
            key = f"prompt {row['id']} {step}"
            if step and key not in self._keys:
                say = f"A prompt for Claude Code waits for your yes: {_short(row['text'])}."
                return Notice(key, "prompts", say, aside=True)
        return None

    # Telling ------------------------------------------------------------------------------------

    def look(self, now: datetime | None = None) -> dict[str, Any] | None:
        """What the interface has to tell now. It stays the same until `told`, unless the moment
        becomes a bad one or it is not true any more."""
        now, wanted = now or _now(), self._settings().speaks_up
        if not wanted.enabled:
            return None
        with self._lock:
            due = self._due(now)
            if self.hushed(now) or self.busy() or occupied():
                self._calm = None
                return None
            self._calm = self._calm or now
            told = [datetime.fromisoformat(each["at"]) for each in self._said if each["counts"]]
            if not due or now - self._calm < CALM or (told and now - told[-1] < GAP):
                return None
            full = sum(now - at < HOUR for at in told) >= wanted.most_per_hour
            there = None
            for notice in due:
                if full and not notice.urgent:
                    continue
                if notice.aside:
                    there = user_is_there() if there is None else there
                    if not there:
                        continue
                self._offered = notice
                return {"key": notice.key, "say": notice.say, "state": notice.state}
            return None

    def told(self, key: str, now: datetime | None = None) -> None:
        """The interface has told it."""
        with self._lock:
            if self._offered and self._offered.key == key:
                self._note(self._offered, now or _now())
                self._offered = None
                self._save()

    def _note(self, notice: Notice, now: datetime, counts: bool = True) -> None:
        self._keys += [notice.key, *notice.also]
        self._said.append({"at": now.isoformat(), "say": notice.say, "counts": counts})
        self._days[notice.kind] = now.date().isoformat()
        if notice.kind == "battery":
            self._battery_told = int(notice.key.split()[1])

    def held(self, now: datetime | None = None) -> list[str]:
        with self._lock:
            return [notice.say for notice in self._due(now or _now())]

    def ask(self, now: datetime | None = None) -> list[str]:
        """The user wants to hear what was held back, so it counts as told."""
        now = now or _now()
        with self._lock:
            due = self._due(now)
            for notice in due:
                self._note(notice, now, counts=False)
            if due:
                self._save()
        return [notice.say for notice in due]

    def said(self, hours: float = 24, now: datetime | None = None) -> list[dict[str, str]]:
        """The newest first."""
        since = (now or _now()) - timedelta(hours=hours)
        with self._lock:
            return [
                {"at": each["at"], "say": each["say"]}
                for each in reversed(self._said)
                if datetime.fromisoformat(each["at"]) > since
            ]


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds")


speaks_up_router = APIRouter(prefix="/speaks-up")


def _of(request: Request) -> SpeaksUp:
    return request.app.state.tools.speaks_up


@speaks_up_router.get("")
def show(request: Request) -> dict[str, Any]:
    settings, speaks_up = request.app.state.settings.current, _of(request)
    until = speaks_up.quiet_until(_now())
    return settings.speaks_up.model_dump() | {
        "claude_code": settings.tools.claude_code_news,
        "until": f"{until:%H:%M}" if until else None,
        "held": speaks_up.held(),
        "said": speaks_up.said(),
    }


class Quiet(BaseModel):
    minutes: int = Field(60, ge=0, le=1440)  # 0: she may speak up again


@speaks_up_router.post("/quiet", status_code=204)
def quiet(request: Request, body: Quiet) -> Response:
    _of(request).quiet_for(body.minutes)
    return Response(status_code=204)


class Told(BaseModel):
    key: str = Field(max_length=200)


@speaks_up_router.post("/told", status_code=204)
def told(request: Request, body: Told) -> Response:
    _of(request).told(body.key)
    return Response(status_code=204)
