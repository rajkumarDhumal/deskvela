"""The weekly look at what went wrong: what was misunderstood, what had to be said again and which
steps failed. The app counts it itself, on this laptop."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.db import Database
from app.thought import corrects
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten, visible

DAYS = 7
EXAMPLES = 6
_SAID_AGAIN = "say that again"
_TOLD = "weekly check told"


@dataclass(frozen=True)
class Week:
    messages: int
    again: int  # how often she asked to repeat something
    wrong: tuple[tuple[str, str], ...]  # what was said, and how the user corrected her
    failed: tuple[tuple[str, int, str], ...]  # tool, how often, and the last reason

    @property
    def steps(self) -> int:
        return sum(count for _, count, _ in self.failed)

    @property
    def short(self) -> str:
        """One sentence for the morning, or nothing if all went well."""
        parts = []
        if self.wrong:
            parts.append(f"I misunderstood you {_times(len(self.wrong))}")
        if self.again:
            parts.append(f"I asked you to repeat something {_times(self.again)}")
        if self.steps:
            parts.append(f"{self.steps} {'step' if self.steps == 1 else 'steps'} failed")
        if not parts:
            return ""
        last = parts.pop()
        return f"This week {f'{", ".join(parts)} and ' if parts else ''}{last}"

    @property
    def text(self) -> str:
        lines = [
            f"The last {DAYS} days, {self.messages} messages of the user.",
            f"Corrected by the user: {len(self.wrong)}. Asked to repeat: {self.again}. "
            f"Failed steps: {self.steps}.",
        ]
        if self.wrong:
            lines.append("Misunderstood (what was heard, then what the user said about it):")
            lines += [f"- “{said}” → “{then}”" for said, then in self.wrong[:EXAMPLES]]
        if self.failed:
            lines.append("What failed most (step, how often, the last reason):")
            lines += [f"- {tool}: {n}. {why}" for tool, n, why in self.failed[:EXAMPLES]]
        return "\n".join(lines)


def _times(count: int) -> str:
    return {1: "once", 2: "twice"}.get(count, f"{count} times")


class Review:
    def __init__(self, db: Database) -> None:
        self._db = db

    def week(self, now: datetime | None = None) -> Week:
        since = ((now or datetime.now(UTC)) - timedelta(days=DAYS)).astimezone(UTC).isoformat()
        rows = self._db.query(
            "SELECT conversation_id AS chat, role, content FROM messages WHERE created_at > ? "
            "ORDER BY conversation_id, created_at, rowid",
            (since,),
        )
        messages, again, wrong = 0, 0, []
        chat, before = None, ""
        for row in rows:
            if row["chat"] != chat:
                chat, before = row["chat"], ""
            if row["role"] != "user":
                again += row["content"].strip().lower().startswith(_SAID_AGAIN)
                continue
            messages += 1
            if before and corrects(row["content"]):
                wrong.append((_line(before), _line(row["content"])))
            before = row["content"]
        failed: Counter[str] = Counter()
        why: dict[str, str] = {}
        for row in self._db.query(
            "SELECT tool, result FROM actions WHERE state = 'failed' AND created_at > ? "
            "ORDER BY created_at",
            (since,),
        ):
            failed[row["tool"]] += 1
            why[row["tool"]] = _line(row["result"] or "")
        most = tuple((tool, count, why[tool]) for tool, count in failed.most_common())
        return Week(messages, again, tuple(reversed(wrong)), most)

    def due(self, now: datetime) -> str:
        """The sentence for the morning, once in seven days."""
        rows = self._db.query("SELECT value FROM app_state WHERE name = ?", (_TOLD,))
        if rows and now - datetime.fromisoformat(rows[0]["value"]) < timedelta(
            days=DAYS, hours=-12
        ):
            return ""
        return self.week(now).short

    def told(self, now: datetime) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR REPLACE INTO app_state VALUES (?, ?)", (_TOLD, now.isoformat()))


def _line(text: str) -> str:
    return visible(shorten(" ".join(text.split()), 110))


class WeeklyCheck(Arguments):
    pass


def weekly_check(context: Context, given: WeeklyCheck) -> Action:
    review = context.review
    if review is None:
        raise ToolError("This is not available now.")

    async def run() -> str:
        return review.week().text

    return Action("Look at what went wrong this week", run)


REVIEW_TOOL = Tool(
    "weekly_check",
    "What you misunderstood, had to ask again and failed at in the last seven days. For “how did "
    "you do this week” and “what went wrong”. Name the two or three things that matter most.",
    WeeklyCheck,
    "memory",
    weekly_check,
)
