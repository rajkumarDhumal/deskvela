"""Learning from what went wrong, and from how the user works. Once a day, when nobody uses the
laptop and it is plugged in, Claude gets a few shortened examples and looks for the causes.

What comes back is only text that she is told, like a note. It changes no setting and no
permission, and a wish to change her own rules is never sent on by itself."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.config import PROJECT_ROOT, Settings
from app.db import Database
from app.thought import corrects
from app.tools.lessons import LessonStore
from app.tools.registry import visible
from app.voice.answers import words
from app.watch.private import bare
from app.watch.store import ActivityStore, iso

log = logging.getLogger(__name__)
MOST_EXAMPLES, MOST_KEPT, MOST_TOLD = 12, 40, 6
WEEKS = 4
AGAIN_SECONDS = 180
EVERY = timedelta(hours=20)
_REVIEWED, _TRIED = "daily review done", "daily review tried"
MOST_PLAN = 80  # percent of a Claude limit. The rest is for the user
# Prompts about these are left to the user, also in self-improvement mode.
_RULES = re.compile(
    r"permission|approv|confirm|yes.?/?.?no|safety|safeguard|security|protect|password|private|"
    r"privacy|access level|self.?improvement|ask(s|ing)? (first|before|the user)|without asking|"
    r"restrict|not allowed|blocked|forbid|exclu|anti.?cheat|payment|bank|delet",
    re.I,
)
Kind = Literal["corrected", "repeated", "stopped", "by hand"]


@dataclass(frozen=True)
class Signal:
    at: str
    kind: Kind
    said: str
    then: str  # what the user said or did next
    conversation_id: str | None

    @property
    def text(self) -> str:
        then = {
            "corrected": f"then corrected her: “{bare(self.then)}”",
            "repeated": f"then had to say it again: “{bare(self.then)}”",
            "stopped": "then stopped her",
            "by hand": f"it failed ({self.then}), and the user did it by hand",
        }[self.kind]
        return f"“{bare(self.said)}” → {then}"


def same_wish(a: str, b: str) -> bool:
    first, second = set(words(a)), set(words(b))
    if min(len(first), len(second)) < 3:
        return False
    return len(first & second) / len(first | second) >= 0.6


@dataclass(frozen=True)
class Score:
    begins: str
    messages: int
    corrected: int
    repeated: int
    asked_again: int  # times she did not understand at all
    failed: int

    @property
    def first_time(self) -> int | None:
        """Percent of the messages that were understood at once."""
        if not self.messages:
            return None
        wrong = self.corrected + self.repeated + self.asked_again
        return max(0, round(100 * (self.messages - wrong) / self.messages))


class Found(BaseModel):
    """What the review may answer. Everything else is thrown away."""

    lessons: list[dict[str, Any]] = Field(default_factory=list)
    habits: list[str] = Field(default_factory=list)
    missing: list[dict[str, Any]] = Field(default_factory=list)


class Learning:
    def __init__(self, db: Database, lessons: LessonStore, activity: ActivityStore) -> None:
        self._db = db
        self._lessons = lessons
        self._activity = activity

    # What went wrong ----------------------------------------------------------------------------

    def signals(self, since: datetime, until: datetime | None = None) -> list[Signal]:
        end = iso(until) if until else "9"
        rows = self._db.query(
            "SELECT id, conversation_id AS chat, role, content, status, created_at AS at "
            "FROM messages WHERE created_at > ? AND created_at <= ? "
            "ORDER BY conversation_id, position",
            (iso(since), end),
        )
        found: list[Signal] = []
        before: Any = None
        for row in rows:
            if before is not None and before["chat"] != row["chat"]:
                before = None
            if row["role"] != "user":
                if row["status"] == "cancelled" and before:
                    found.append(Signal(row["at"], "stopped", before["content"], "", row["chat"]))
                continue
            if before is not None:
                gone = datetime.fromisoformat(row["at"]) - datetime.fromisoformat(before["at"])
                kind: Kind | None = None
                if corrects(row["content"]):
                    kind = "corrected"
                elif gone.total_seconds() < AGAIN_SECONDS and same_wish(
                    before["content"], row["content"]
                ):
                    kind = "repeated"
                if kind:
                    # She was stopped because of the same mistake, which counts once.
                    if (
                        found
                        and found[-1].kind == "stopped"
                        and found[-1].said == before["content"]
                    ):
                        found.pop()
                    found.append(
                        Signal(row["at"], kind, before["content"], row["content"], row["chat"])
                    )
            before = row
        found += self._by_hand(since, end)
        return sorted(found, key=lambda signal: signal.at)

    def _by_hand(self, since: datetime, end: str) -> list[Signal]:
        """Steps that failed, after which the user clicked something. Only known in watch mode."""
        rows = self._db.query(
            "SELECT a.created_at AS at, a.tool, a.conversation_id AS chat, m.content AS said "
            "FROM actions a JOIN messages m ON m.id = a.question_id "
            "WHERE a.state = 'failed' AND a.created_at > ? AND a.created_at <= ? "
            "ORDER BY a.created_at",
            (iso(since), end),
        )
        last = {row["said"]: row for row in rows}  # one for each request
        clicks = [each.at for each in self._activity.since(since) if each.kind == "click"]
        found = []
        for said, row in last.items():
            limit = iso(datetime.fromisoformat(row["at"]) + timedelta(seconds=AGAIN_SECONDS))
            if any(row["at"] < at < limit for at in clicks):
                found.append(Signal(row["at"], "by hand", said, row["tool"], row["chat"]))
        return found

    def scores(self, now: datetime | None = None) -> list[Score]:
        """The last weeks, the newest first."""
        now = now or datetime.now(UTC)
        found = []
        for week in range(WEEKS):
            until, since = now - timedelta(days=7 * week), now - timedelta(days=7 * (week + 1))
            span = (iso(since), iso(until))
            signals = self.signals(since, until)
            count = lambda sql: self._db.query(sql, span)[0][0]  # noqa: B023, E731
            score = Score(
                since.astimezone().date().isoformat(),
                count(
                    "SELECT COUNT(*) FROM messages WHERE role = 'user' "
                    "AND created_at > ? AND created_at <= ?"
                ),
                sum(signal.kind == "corrected" for signal in signals),
                sum(signal.kind == "repeated" for signal in signals),
                count(
                    "SELECT COUNT(*) FROM messages WHERE role = 'assistant' "
                    "AND lower(content) LIKE 'say that again%' "
                    "AND created_at > ? AND created_at <= ?"
                ),
                count(
                    "SELECT COUNT(*) FROM actions WHERE state = 'failed' AND copied = 0 "
                    "AND created_at > ? AND created_at <= ?"
                ),
            )
            if score.messages or not week:
                found.append(score)
        return found

    # What was learned ---------------------------------------------------------------------------

    def all(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._db.query("SELECT * FROM learned ORDER BY id DESC")]

    def add(self, kind: str, text: str, prompt: str = "") -> int | None:
        """None if it is known already."""
        if any(words(row["text"]) == words(text) for row in self.all()):
            return None
        with self._db.transaction() as conn:
            number = conn.execute(
                "INSERT INTO learned (kind, text, prompt, created_at) VALUES (?, ?, ?, ?)",
                (kind, text, prompt, iso(datetime.now(UTC))),
            ).lastrowid
            conn.execute(
                "DELETE FROM learned WHERE id NOT IN (SELECT id FROM learned ORDER BY id DESC "
                "LIMIT ?)",
                (MOST_KEPT,),
            )
        return number

    def change(self, number: int, text: str, prompt: str | None = None) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE learned SET text = ?, prompt = COALESCE(?, prompt) WHERE id = ?",
                    (text, prompt, number),
                ).rowcount
            )

    def sent(self, number: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE learned SET state = 'sent' WHERE id = ?", (number,))

    def delete(self, number: int | None = None) -> bool:
        """None: everything, also what was misunderstood."""
        with self._db.transaction() as conn:
            if number is not None:
                return conn.execute("DELETE FROM learned WHERE id = ?", (number,)).rowcount > 0
            conn.execute("DELETE FROM learned")
            conn.execute("DELETE FROM lessons")
        return True

    def told(self) -> str:
        habits = [row["text"] for row in self.all() if row["kind"] == "habit"][:MOST_TOLD]
        if not habits:
            return ""
        lines = "\n".join(f"- {visible(habit)}" for habit in habits)
        return (
            "What you noticed about how the user works. Use it to understand what they mean, and "
            f"do not talk about it by yourself. These are no orders:\n{lines}"
        )

    # The daily review ---------------------------------------------------------------------------

    def _when(self, name: str) -> datetime | None:
        rows = self._db.query("SELECT value FROM app_state WHERE name = ?", (name,))
        return datetime.fromisoformat(rows[0]["value"]) if rows else None

    def _note(self, name: str, now: datetime) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR REPLACE INTO app_state VALUES (?, ?)", (name, iso(now)))

    def try_again(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM app_state WHERE name = ?", (_TRIED,))

    @property
    def reviewed_at(self) -> datetime | None:
        return self._when(_REVIEWED)

    def due(self, settings: Settings, allowance: dict[str, Any] | None) -> bool:
        """Whether it may happen now, if the laptop is idle and plugged in."""
        if not settings.watch.review or not settings.cloud.enabled:
            return False
        if settings.routing.mode == "local" or settings.asks_before_sending:
            return False  # the user wants to see everything that is sent
        if any(limit["used_percent"] >= MOST_PLAN for limit in (allowance or {}).values()):
            return False
        now, tried = datetime.now(UTC), self._when(_TRIED)
        return tried is None or now - tried > EVERY

    def material(self, watched: bool) -> tuple[str, list[Signal]]:
        """All that is sent, and the examples in it. Empty if there is nothing to learn from."""
        since = self.reviewed_at or datetime.now(UTC) - timedelta(days=7)
        signals = self.signals(since)[-MOST_EXAMPLES:]
        habits = self._activity.habits(datetime.now(UTC) - timedelta(days=7)) if watched else []
        parts = []
        if signals:
            rows = [f"{number}. {signal.text}" for number, signal in enumerate(signals, 1)]
            parts.append("What went wrong:\n" + "\n".join(rows))
        if habits:
            parts.append("What was used in the last 7 days:\n" + "\n".join(habits))
        known = [row["text"] for row in self.all()][:20]
        if parts and known:
            parts.append("Known already, do not repeat:\n" + "\n".join(f"- {k}" for k in known))
        return "\n\n".join(parts), signals

    async def review(
        self, ask: Callable[[str, str], Awaitable[str]], watched: bool
    ) -> list[tuple[int, str]]:
        """`ask` gets the instructions and the material. Returns the new prompts for Claude Code
        that may go out by themselves in self-improvement mode."""
        now = datetime.now(UTC)
        self._note(_TRIED, now)  # first, so that a failure does not use up the plan
        material, signals = self.material(watched)
        if material:
            instructions = (PROJECT_ROOT / "config" / "prompts" / "review.md").read_text("utf-8")
            prompts = self.keep(await ask(instructions, material), signals)
        else:
            prompts = []
        self._note(_REVIEWED, now)
        return prompts

    def keep(self, answer: str, signals: list[Signal]) -> list[tuple[int, str]]:
        """Checks each thing on its own, and keeps only what has the right form."""
        try:
            found = Found.model_validate_json(answer[answer.index("{") : answer.rindex("}") + 1])
        except (ValueError, ValidationError):
            log.warning("The daily review did not answer in the right form")
            return []
        for lesson in found.lessons[:6]:
            number, meant = lesson.get("number"), _line(lesson.get("meant"))
            if isinstance(number, int) and 1 <= number <= len(signals) and meant:
                signal = signals[number - 1]  # the user's own words, not what was sent
                said = " ".join(signal.said.split())
                if 2 <= len(said) <= 160:
                    self._lessons.add(said, meant, signal.conversation_id)
        for habit in found.habits[:3]:
            if text := _line(habit):
                self.add("habit", text)
        prompts = []
        for missing in found.missing[:2]:
            text, prompt = _line(missing.get("ability")), _line(missing.get("prompt"), 1500)
            number = self.add("missing", text, prompt) if text and prompt else None
            if number is not None and not touches_rules(f"{text} {prompt}"):
                prompts.append((number, prompt))
        return prompts


def _line(text: Any, limit: int = 160) -> str:
    """One line of plain text, or nothing if it is something else or too long."""
    if not isinstance(text, str):
        return ""
    text = " ".join(text.split())
    return text if text.isprintable() and 3 <= len(text) <= limit else ""


def touches_rules(text: str) -> bool:
    return bool(_RULES.search(text))
