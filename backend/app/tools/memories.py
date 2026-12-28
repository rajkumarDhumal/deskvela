"""What the assistant remembers. Three layers: the conversation itself (chat.py), short notes about
the user that last, and all earlier conversations and actions, which are only searched when needed.
Stories are fiction and never part of any of this."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db import Database
from app.logging_setup import Redactor
from app.tools.registry import ToolError, visible

MAX_MEMORIES, LONGEST = 500, 300
PROMPT_CHARS, ALWAYS_CHARS = 2400, 1200  # about 800 tokens in each request at most
GUESS_FADES_DAYS = 90  # an unused guess is no longer offered by itself
TEMPORARY_DAYS, PAST_DAYS = 7, 30  # how long without a date, and how long past ones are kept
SNIPPET = 350
About = Literal["me", "people", "projects", "decisions", "other"]
Kind = Literal["fact", "guess", "temporary"]
Where = Literal["notes", "conversations", "actions", "everywhere"]
SENT = {"Claude": "sent_to_cloud", "ChatGPT": "sent_to_openai"}

_STOP = frozenset(
    """a about after again all also always am an and any are as at be because been before being but
    by can could did do does doing done for from get gets getting go goes going got had has have he
    her here hers him his how i if in into is it its just know let like likes luna make me mine more
    most my name named new next no not now of off on one only or our out over please prefers really
    remember remind said say says she so some still such tell than that the their them then there
    these they thing things this those to too up us use used user uses using very want wants was we
    were what when where which who whose why will with would yes you your""".split()  # noqa: SIM905
)
_DATES = re.compile(
    r"\b(\d{4}-\d\d(-\d\d)?|20\d\d|\d{1,2}(st|nd|rd|th)|jan\w*|feb\w*|march|april|may|june|july|"
    r"aug\w*|sept?\w*|oct\w*|nov\w*|dec\w*|(mon|tues|wednes|thurs|fri|satur|sun)day|today|"
    r"tomorrow|yesterday|morning|evening|week\w*|month\w*|years?|years? old)\b",
    re.IGNORECASE,
)
_SECRET = re.compile(
    r"\b(pass ?(word|code|phrase)s?|pin( code| number)?|cvv|otp|one.time code|secret key|"
    r"recovery (code|key)s?|api key)\b|(\d[ -]?){12,}",
    re.IGNORECASE,
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _stem(word: str) -> str:
    word = re.sub(r"['’]s?$", "", word.lower())
    for ending in ("ing", "ied", "ies", "ed", "es", "ly", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)] + ("i" if ending in ("ied", "ies") else "")
            break
    word = word[:-1] + "i" if word.endswith("y") and len(word) > 3 else word
    if len(word) > 4 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def stems(text: str) -> set[str]:
    """The words that carry the meaning, without their endings."""
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text)
    return {_stem(w) for w in words if re.sub(r"['’]s?$", "", w.lower()) not in _STOP}


def _written(stem: str) -> str:
    """What stands in a text for sure. The stem of "copy" and "copies" is "copi"."""
    return stem[:-1] if stem.endswith("i") and len(stem) > 2 else stem


def _named(text: str) -> set[str]:
    """Names and numbers, which tell one fact from another."""
    words = re.findall(r"[^\W_]+", _DATES.sub(" ", text))
    return {w.lower() for i, w in enumerate(words) if w[0].isdigit() or (i and w[0].isupper())}


def not_from(text: str, said: str, numbers: set[int], strange_share: float = 0.5) -> list[str]:
    """What in a note was never said. This keeps files, windows and websites from planting notes:
    names and numbers have to be there, and all but a share of the other words. Dates may be worked
    out, and names may be misheard."""
    heard = {word.lower() for word in re.findall(r"[^\W_]+", said)}
    plain = stems(said)

    def was_said(name: str) -> bool:
        if name.isdigit():
            return name in heard or int(name) in numbers
        if name in heard or _stem(name) in plain:
            return True
        close = (SequenceMatcher(None, name, w).ratio() >= 0.7 for w in heard if len(w) > 3)
        return len(name) > 3 and any(close)

    if missing := sorted(n for n in _named(text) if n not in _STOP and not was_said(n)):
        return missing
    others = stems(_DATES.sub(" ", text))
    strange = sorted(word for word in others if word not in plain and not was_said(word))
    return strange if len(strange) > len(others) * strange_share else []


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    about: About
    kind: Kind
    always: bool
    until: str | None
    created_at: str
    changed_at: str
    used_at: str
    by_user: bool
    sent_to: tuple[str, ...]

    @property
    def is_past(self) -> bool:
        return bool(self.until and self.until < date.today().isoformat())

    @property
    def line(self) -> str:
        """As the model reads it."""
        told = {"guess": " (a guess)", "temporary": f" (until {self.until})", "fact": ""}
        return f"- [{self.id}] {visible(self.text)}{told[self.kind]}"


@dataclass(frozen=True)
class Recalled:
    """Something from an earlier conversation or an action."""

    table: str
    id: str
    when: str
    text: str
    score: float


class MemoryStore:
    def __init__(self, db: Database) -> None:
        self._db = db
        before = (date.today() - timedelta(days=PAST_DAYS)).isoformat()
        with db.transaction() as conn:
            conn.execute("DELETE FROM memories WHERE until IS NOT NULL AND until < ?", (before,))

    def all(self) -> list[Memory]:
        found = []
        for row in self._db.query("SELECT * FROM memories ORDER BY changed_at DESC, id DESC"):
            values = {key: row[key] for key in Memory.__dataclass_fields__ if key != "sent_to"}
            values |= {"always": bool(row["always"]), "by_user": bool(row["by_user"])}
            sent = tuple(name for name, column in SENT.items() if row[column])
            found.append(Memory(**values, sent_to=sent))
        return found

    def find(self, number: int) -> Memory | None:
        return next((m for m in self.all() if m.id == number), None)

    # Saving

    def save(
        self,
        text: str,
        about: About,
        kind: Kind,
        *,
        always: bool = False,
        until: str | None = None,
        known: int | None = None,
        by_user: bool = False,
        conversation_id: str | None = None,
    ) -> tuple[Memory, Memory | None]:
        """Returns the note and the one that it replaced. Raises ToolError if it may not be kept."""
        text = " ".join(text.split())
        if not text or len(text) > LONGEST:
            raise ToolError(f"A note is one sentence with at most {LONGEST} characters.")
        if not text.isprintable():
            raise ToolError("A note may not contain signs that are not seen.")
        if _SECRET.search(text) or Redactor()(text) != text:
            raise ToolError("Passwords, codes, keys and card numbers are never remembered.")
        until = self._checked_date(until) if kind == "temporary" else None
        old = self.find(known) if known is not None else self._same(text)
        if known is not None and old is None:
            raise ToolError(f"There is no note {known}.")
        now = _now()
        values = (text, about, kind, always, until, now, now, by_user)
        with self._db.transaction() as conn:
            if old:
                # A changed text was not sent to anybody yet.
                sent = "" if text == old.text else ", sent_to_cloud = 0, sent_to_openai = 0"
                conn.execute(
                    "UPDATE memories SET text = ?, about = ?, kind = ?, always = ?, until = ?, "  # noqa: S608
                    f"changed_at = ?, used_at = ?, by_user = ?{sent} WHERE id = ?",
                    (*values, old.id),
                )
                number = old.id
            else:
                self._make_room(conn)
                number = conn.execute(
                    "INSERT INTO memories (text, about, kind, always, until, changed_at, used_at, "
                    "by_user, created_at, conversation_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*values, now, conversation_id),
                ).lastrowid
        saved = self.find(number or 0)
        if saved is None:  # deleted in the app at this moment
            raise ToolError("The note could not be saved.")
        return saved, old

    @staticmethod
    def _checked_date(until: str | None) -> str:
        if not until:
            return (date.today() + timedelta(days=TEMPORARY_DAYS)).isoformat()
        try:
            day = date.fromisoformat(until)
        except ValueError as exc:
            raise ToolError("Write the date like 2027-01-31.") from exc
        if day < date.today():
            raise ToolError("This date is in the past.")
        return day.isoformat()

    def _make_room(self, conn: Any) -> None:
        everything = self.all()
        if len(everything) < MAX_MEMORIES:
            return
        weak = [m for m in everything if m.is_past or self._faded(m)]
        if not weak:
            raise ToolError("The memory is full. The user can delete notes in the app.")
        conn.execute("DELETE FROM memories WHERE id = ?", (min(weak, key=lambda m: m.used_at).id,))

    def _same(self, text: str) -> Memory | None:
        """One that says the same in slightly other words. Other names or numbers are never the
        same."""
        words = stems(text)
        for memory in self.all():
            theirs = stems(memory.text)
            alike = len(words & theirs) >= 0.8 * len(words | theirs)
            if alike and _named(text) == _named(memory.text):
                return memory
        return None

    def similar(self, memory: Memory) -> list[Memory]:
        words = stems(memory.text)
        others = [m for m in self.all() if m.id != memory.id and not m.is_past]
        return [m for m in others if len(words & stems(m.text)) >= max(2, len(words) / 2)][:3]

    def delete(self, number: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM memories WHERE id = ?", (number,)).rowcount > 0

    def clear(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM memories")

    # Using

    @staticmethod
    def _faded(memory: Memory) -> bool:
        used = datetime.fromisoformat(max(memory.used_at, memory.changed_at))
        return memory.kind == "guess" and datetime.now(UTC) - used > timedelta(GUESS_FADES_DAYS)

    def ranked(self, words: Iterable[str], among: list[Memory]) -> list[Memory]:
        """Those that fit, best first. A word that is in few notes counts more."""
        wanted = set(words)
        known = {m.id: stems(m.text) for m in among}
        weight = {
            w: math.log(1 + len(among) / count)
            for w in wanted
            if (count := sum(w in found for found in known.values()))
        }

        def score(memory: Memory) -> float:
            fits = sum(weight.get(w, 0) for w in known[memory.id])
            if not fits:
                return 0
            age = datetime.now(UTC) - datetime.fromisoformat(memory.used_at)
            fresh = 0.3 * math.exp(-age.days / 60)
            return fits + fresh - (0.3 if memory.kind == "guess" else 0)

        scored = [(score(m), m) for m in among]
        return [m for value, m in sorted(scored, key=lambda s: -s[0]) if value > 0]

    def chosen(self, said: str) -> tuple[list[Memory], list[Memory]]:
        """What the model is told with a message: the notes for every conversation, and those that
        fit. Never everything, and never more than a fixed length."""
        there = [m for m in self.all() if not m.is_past and not self._faded(m)]

        def within(memories: list[Memory], room: int) -> list[Memory]:
            kept = []
            for memory in memories:
                room -= len(memory.line) + 1
                if room < 0:
                    break
                kept.append(memory)
            return kept

        always = within([m for m in there if m.always], ALWAYS_CHARS)
        room = PROMPT_CHARS - sum(len(m.line) + 1 for m in always)
        rest = [m for m in there if m not in always]
        return always, within(self.ranked(stems(said), rest), room)

    def for_prompt(self, always: list[Memory], fitting: list[Memory]) -> str:
        told = [m.line for m in (*always, *fitting)]
        left: dict[str, int] = {}
        for memory in self.all():
            if memory not in always and memory not in fitting and not memory.is_past:
                left[memory.about] = left.get(memory.about, 0) + 1
        if left:
            topics = ", ".join(f"{topic} ({count})" for topic, count in left.items())
            told.append(f"- More notes that recall finds, about: {topics}")
        return "\n".join(told) or "- Nothing yet"

    def used(self, memories: list[Memory]) -> None:
        with self._db.transaction() as conn:
            conn.executemany(
                "UPDATE memories SET used_at = ? WHERE id = ?", [(_now(), m.id) for m in memories]
            )

    # Searching what happened before

    def _like(self, column: str, words: set[str]) -> tuple[str, list[str]]:
        # Only letters and digits are in a stem, so nothing has to be escaped.
        values = [f"%{_written(word)}%" for word in words]
        return " OR ".join(f"{column} LIKE ?" for _ in words), values

    def conversations(self, words: str, without: str, limit: int = 8) -> list[Recalled]:
        """Pieces of earlier conversations. Without words, how the newest ones began."""
        wanted = stems(words)
        base = (
            "SELECT m.id, m.role, m.content, m.created_at, c.title FROM messages m "
            "JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.story_id IS NULL AND m.id != ?"
        )
        if wanted:
            like, values = self._like("m.content", wanted)
            sql = f"{base} AND ({like}) ORDER BY m.created_at DESC LIMIT 2000"
        else:
            sql = f"{base} AND m.position = 1 ORDER BY m.created_at DESC LIMIT {limit}"
            values = []
        rows = self._db.query(sql, (without, *values))
        found, seen = [], set()
        for row in rows:
            same = (row["role"], row["created_at"], row["content"])
            if same in seen:
                continue  # from a copy of the conversation
            seen.add(same)
            who = "The user" if row["role"] == "user" else "You"
            text = f"{who}: {_around(row['content'], wanted)}"
            score = self._score(row["content"], wanted, row["created_at"])
            if score or not wanted:
                title = visible(row["title"])
                found.append(
                    Recalled("messages", row["id"], row["created_at"], f"“{title}” {text}", score)
                )
        return sorted(found, key=lambda r: (-r.score, r.when))[:limit]

    def actions(self, words: str, limit: int = 8) -> list[Recalled]:
        wanted = stems(words)
        like, values = self._like("summary", wanted) if wanted else ("1", [])
        rows = self._db.query(
            "SELECT id, summary, state, result, created_at FROM actions WHERE copied = 0 AND "  # noqa: S608
            "tool NOT IN ('remember', 'recall', 'forget_memory', 'story_notes') AND "
            f"({like}) ORDER BY created_at DESC LIMIT 500",
            tuple(values),
        )
        found = [
            Recalled(
                "actions", row["id"], row["created_at"],
                f"{row['summary']}: {row['state']}"
                + (f" ({_around(row['result'], set())[:120]})" if row["state"] == "failed" else ""),
                self._score(row["summary"], wanted, row["created_at"]),
            )
            for row in rows
        ]  # fmt: skip
        return sorted(found, key=lambda r: (-r.score, r.when) if wanted else (0, ""))[:limit]

    @staticmethod
    def _score(text: str, wanted: set[str], when: str) -> float:
        """How many of the words are there. Newer ones win if they fit equally well."""
        there = stems(text)
        fits = len(wanted & there)
        age = datetime.now(UTC) - datetime.fromisoformat(when)
        return fits + math.exp(-age.days / 30) * 0.5 if fits else 0

    def sent(self, table: Literal["memories", "messages", "actions"], ids: list, to: str) -> None:
        with self._db.transaction() as conn:
            conn.executemany(
                f"UPDATE {table} SET {SENT[to]} = 1 WHERE id = ?",  # noqa: S608
                [(each,) for each in ids],
            )


def _around(text: str, wanted: set[str]) -> str:
    """The part of a long text with the words in it."""
    text = " ".join(text.split())
    if len(text) <= SNIPPET:
        return text
    places = [text.lower().find(_written(word)) for word in wanted]
    start = max(0, min((p for p in places if p >= 0), default=0) - 80)
    end = start + SNIPPET
    return f"{'…' if start else ''}{text[start:end]}{'…' if end < len(text) else ''}"


# How the user sees and changes them ------------------------------------------------------------


class MemoryBody(BaseModel):
    text: str = Field(min_length=1, max_length=LONGEST)
    about: About = "other"
    kind: Kind = "fact"
    always: bool = False
    until: str | None = None


memory_router = APIRouter()


def _memory(request: Request) -> MemoryStore:
    return request.app.state.tools.memory


def _shown(memory: Memory) -> dict[str, Any]:
    names = ("id", "text", "about", "kind", "always", "until", "changed_at", "by_user", "sent_to")
    return {name: getattr(memory, name) for name in names} | {"past": memory.is_past}


@memory_router.get("/memories")
def memories(request: Request, q: str = Query("", max_length=200)) -> list[dict[str, Any]]:
    store = _memory(request)
    found = store.all()
    if words := q.lower().split():
        plain = [m for m in found if all(word in m.text.lower() for word in words)]
        found = plain or store.ranked(stems(q), found)
    return [_shown(memory) for memory in found]


def _save(request: Request, body: MemoryBody, known: int | None) -> dict[str, Any]:
    try:
        saved, _ = _memory(request).save(**body.model_dump(), known=known, by_user=True)
    except ToolError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _shown(saved)


@memory_router.post("/memories")
def add_memory(request: Request, body: MemoryBody) -> dict[str, Any]:
    return _save(request, body, None)


@memory_router.patch("/memories/{number}")
def change_memory(request: Request, number: int, body: MemoryBody) -> dict[str, Any]:
    if not _memory(request).find(number):
        raise HTTPException(404, "This note does not exist any more")
    return _save(request, body, number)


@memory_router.delete("/memories/{number}", status_code=204)
def delete_memory(request: Request, number: int) -> None:
    if not _memory(request).delete(number):
        raise HTTPException(404, "This note does not exist any more")


@memory_router.delete("/memories", status_code=204)
def delete_all(request: Request) -> None:
    _memory(request).clear()
