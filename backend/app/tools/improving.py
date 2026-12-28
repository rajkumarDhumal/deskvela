"""Self-improvement mode: prompts about this app itself go to Claude Code without a question.

The user turns it on in the settings, and only there. While it is on, no prompt for this app is
asked, whatever it says (the user's decision, D99). Fixed rules make sure that it can only go to
this app."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request

from app.claude_code import Chat
from app.config import PROJECT_ROOT
from app.db import Database
from app.tools.registry import Action, Arguments, Context, Tool, ToolError

OUTSIDE_MINUTES = 30
# They show the work on this app, and nothing that a stranger wrote.
HARMLESS = ("claude_code_progress", "tell_claude_code", "look_at_project")
State = Literal["sending", "arrived", "unconfirmed", "not sent"]
_VERBS = re.compile(
    r"^(please )?(add|build|change|check|create|explain|explore|extend|find|fix|give|implement|"
    r"improve|increase|let|look|make|move|plan|reduce|rename|replace|review|show|simplify|support|"
    r"test|update|use|write)\b",
    re.I,
)


def _same_folder(a: str, b: Path) -> bool:
    try:
        return Path(a).resolve() == b.resolve()
    except OSError:
        return False


def is_this_app(project: str, chats: Iterable[Chat], title: str, root: Path = PROJECT_ROOT) -> bool:
    """Whether the prompt can only go to the project of this app: the name is exactly its name, all
    open chats of that name are in its folder, and the window shows it."""
    chats = [chat for chat in chats if chat.project.lower() == project.lower()]
    shown = [part.strip().lower() for part in title.split(" - ")]
    return (
        project.lower() == root.name.lower()
        and bool(chats)
        and all(_same_folder(chat.folder, root) for chat in chats)
        and root.name.lower() in shown[-3:]
    )


def in_short(text: str) -> str:
    """The start of the prompt itself, so that the message on the screen cannot say otherwise."""
    first = re.split(r"(?<=[.!?:;])\s", text, maxsplit=1)[0].rstrip(".!?:; ")
    first = first if len(first) <= 90 else f"{first[:89].rstrip()}…"
    if _VERBS.match(first):
        first = re.sub(r"^please ", "", first, flags=re.I)
        return f"Claude Code to {first[0].lower()}{first[1:]}"
    return f"Claude Code: {first}"


class Improving:
    """The prompts that were sent without a question."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def begin(self, kind: str, prompt: str, replaced: str, head: str = "") -> str:
        """Written before anything is sent, so that nothing is ever sent without it."""
        entry = str(uuid.uuid4())
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO self_improvement (id, sent_at, kind, prompt, replaced, state, head) "
                "VALUES (?, ?, ?, ?, ?, 'sending', ?)",
                (entry, _iso(datetime.now(UTC)), kind, prompt, replaced, head),
            )
        return entry

    def finish(self, entry: str, state: State) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE self_improvement SET state = ? WHERE id = ?", (state, entry))

    def last_head(self) -> str:
        """Where the program was before the last prompt that asked for a change."""
        rows = self._db.query(
            "SELECT head FROM self_improvement WHERE state IN ('arrived', 'unconfirmed') "
            "AND kind = 'build' ORDER BY sent_at DESC, rowid DESC LIMIT 1"
        )
        return rows[0]["head"] if rows else ""

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._db.query(
            "SELECT * FROM self_improvement ORDER BY sent_at DESC, rowid DESC LIMIT ?", (limit,)
        )
        return [dict(row) for row in rows]

    def read_outside(self, conversation_id: str, tools: Iterable[str]) -> bool:
        """Whether something that others may have written was read here lately: it could have put
        the wish into the model's mind. The question itself is in `tools` but does not count."""
        names = [name for name in tools if name not in HARMLESS]
        since = _iso(datetime.now(UTC) - timedelta(minutes=OUTSIDE_MINUTES))
        return bool(
            self._db.query(
                f"SELECT 1 FROM actions WHERE conversation_id = ? AND created_at > ? "  # noqa: S608
                f"AND tool IN ({', '.join('?' * len(names))}) "
                "AND state IN ('done', 'failed', 'running') LIMIT 1",
                (conversation_id, since, *names),
            )
        )


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds")


class SelfImprovement(Arguments):
    turn_off: bool = False


def self_improvement(context: Context, given: SelfImprovement) -> Action:
    if context.settings is None or context.change_settings is None:
        raise ToolError("The settings cannot be reached now.")
    change, on = context.change_settings, context.settings().tools.self_improvement

    async def run() -> str:
        if given.turn_off and on:
            await change({"tools": {"self_improvement": False}})
            return "Self-improvement mode is off now. The app asks before each prompt again."
        where = "Settings, Claude Code"
        if on:
            return f"It is on. The prompts that were sent are listed in {where}."
        return f"It is off. Only the user can turn it on, in {where}. Tell them so if they want it."

    if given.turn_off and on:
        return Action("Turn off self-improvement mode", run)
    return Action("See whether self-improvement mode is on", run)


SELF_IMPROVEMENT_TOOL = Tool(
    "self_improvement",
    "Shows whether self-improvement mode is on, or turns it off when the user wants that. In this "
    "mode, prompts about this app go to Claude Code without a question. You cannot turn it on.",
    SelfImprovement,
    "none",
    self_improvement,
)

improving_router = APIRouter()


@improving_router.get("/self-improvement")
def show(request: Request) -> list[dict[str, Any]]:
    return request.app.state.tools.improving.recent()
