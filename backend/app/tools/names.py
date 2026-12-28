"""Misheard names of programs. After a miss, what the user says next shows which one they meant.
Only a name from their own message is learned, and it never replaces the real name of a program."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, Request

from app.db import Database
from app.desktop.programs import Program, plain, spoken_names

REMEMBERED_SECONDS = 600
SHORTEST = 3
_YES = re.compile(r"\b(yes|yeah|yep|yup|right|exactly|correct|sure|okay|ok|that one)\b", re.I)
_CORRECTS = re.compile(r"^\W*no\b|\b(mean|meant|said|called|it.?s)\b", re.I)
_NO = re.compile(r"\b(no|nope|not|don.?t|never|cancel|stop)\b", re.I)


@dataclass(frozen=True)
class _Miss:
    question: str  # the message it happened in
    heard: str
    offered: tuple[str, ...]
    at: float


class HeardNames:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._missed: dict[str, _Miss] = {}  # conversation -> what was not found last

    def all(self) -> list[dict[str, str]]:
        rows = self._db.query("SELECT heard AS id, shown, meant FROM heard_names ORDER BY shown")
        return [dict(row) for row in rows]

    def meant(self, name: str) -> str | None:
        rows = self._db.query("SELECT meant FROM heard_names WHERE heard = ?", (plain(name),))
        return rows[0]["meant"] if rows else None

    def forget(self, heard: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM heard_names WHERE heard = ?", (heard,))

    def missed(
        self, conversation: str | None, question: str, name: str, asked: str, offered: list[str]
    ) -> None:
        """Nothing with this name was found. Kept only if the user really said it."""
        if conversation and len(plain(name)) >= SHORTEST and plain(name) in plain(asked):
            self._missed[conversation] = _Miss(question, name, tuple(offered), time.monotonic())

    def opened(self, conversation: str | None, question: str, asked: str, program: Program) -> None:
        """A program was opened. If the user named or confirmed it after a miss, that was meant."""
        miss = self._missed.get(conversation or "")
        if miss is None or miss.question == question:
            return  # the user has not said anything since
        del self._missed[conversation or ""]
        if time.monotonic() - miss.at > REMEMBERED_SECONDS:
            return
        forms = {plain(n) for n in (program.name, *spoken_names((program,), []))}
        # "Open Spotify" after a miss is a new wish, and says nothing about the old one.
        only = plain(re.sub(r"\b(luna|deskvela)\b", "", asked, flags=re.I)) in forms
        named = any(form in plain(asked) for form in forms) and (
            only or program.name in miss.offered or bool(_CORRECTS.search(asked))
        )
        agreed = program.name in miss.offered and _YES.search(asked) and not _NO.search(asked)
        if (named or agreed) and plain(miss.heard) != plain(program.name):
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO heard_names VALUES (?, ?, ?, ?)",
                    (plain(miss.heard), miss.heard, program.name, datetime.now(UTC).isoformat()),
                )


names_router = APIRouter()


@names_router.get("/heard-names")
def show(request: Request) -> list[dict[str, str]]:
    return request.app.state.tools.names.all()


@names_router.delete("/heard-names/{heard}", status_code=204)
def forget(request: Request, heard: str) -> None:
    request.app.state.tools.names.forget(heard)
