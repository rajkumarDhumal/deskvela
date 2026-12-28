"""Perfect memory: which windows and pages were open when, to find them again. The watcher tells it
what is in front, after private.py has decided what may be kept. Nothing here leaves the laptop by
itself; only what a search finds goes to the model that asked."""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from app.config import RecallSettings
from app.db import Database
from app.desktop import win32
from app.tools.memories import stems
from app.watch.store import MOST_SECONDS, iso

Kind = Literal["window", "page"]
SITTING = timedelta(minutes=30)  # the same thing again within this time is one entry
WRITE_SECONDS, LONGEST_STEP = 30, 5  # a longer step means that the laptop slept
REBUILD = "INSERT INTO opened_words (opened_words) VALUES ('rebuild')"
CANDIDATES, SHOWN = 1000, 100
# Counters and marks for unsaved files change all the time, and it is still the same page or file.
_MARKS = re.compile(r"^(\(\d+\+?\)|[●•*])\s*")


@dataclass(frozen=True)
class Opened:
    id: int
    first: str
    last: str
    seconds: int
    kind: Kind
    app: str
    title: str
    site: str
    address: str
    whole: bool
    words: str

    @property
    def begin(self) -> datetime:
        return datetime.fromisoformat(self.first).astimezone()

    @property
    def end(self) -> datetime:
        return datetime.fromisoformat(self.last).astimezone()


@dataclass
class _InFront:
    id: int
    last: datetime
    seconds: float  # not written down yet
    looked: float


class Recall:
    def __init__(self, db: Database, settings: Callable[[], RecallSettings]) -> None:
        self._db = db
        self._settings = settings
        self._front: _InFront | None = None
        self._lock = threading.RLock()  # deleting comes from another thread
        db.query("PRAGMA secure_delete = ON")  # deleted text is overwritten in the file

    @property
    def enabled(self) -> bool:
        return self._settings().enabled

    @property
    def keep_days(self) -> int:
        return self._settings().keep_days

    # Keeping ------------------------------------------------------------------------------------

    def see(
        self, at: datetime, kind: Kind, app: str, title: str = "", site: str = "",
        address: str = "", whole: bool = True,
    ) -> None:  # fmt: skip
        """Something came to the front."""
        now = datetime.now(UTC)
        title = _MARKS.sub("", title)
        today = at.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        with self._lock:
            self.rest()
            with self._db.transaction() as conn:
                same = conn.execute(
                    "SELECT id FROM opened WHERE last > ? AND first >= ? AND kind = ? AND app = ? "
                    "AND title = ? AND site = ? AND address = ? ORDER BY last DESC LIMIT 1",
                    (iso(at - SITTING), iso(today), kind, app, title, site, address),
                ).fetchone()
                number = same["id"] if same else conn.execute(
                    "INSERT INTO opened (first, last, kind, app, title, site, address, whole, "
                    "words) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (iso(at), iso(at), kind, app, title, site, address, whole,
                     " ".join(sorted(stems(f"{title} {site} {app}")))),
                ).lastrowid  # fmt: skip
            gone = min(max((now - at).total_seconds(), 0), LONGEST_STEP)
            self._front = _InFront(number, now, gone, time.monotonic())
            self._write()

    def stays(self) -> None:
        """It is still in front. Not counted once the user is probably away."""
        with self._lock:
            if (front := self._front) is None:
                return
            now = time.monotonic()
            step, front.looked = now - front.looked, now
            if win32.quiet_seconds() > MOST_SECONDS:
                return
            front.seconds += min(step, LONGEST_STEP)
            front.last = datetime.now(UTC)
            if front.seconds >= WRITE_SECONDS:
                self._write()

    def rest(self) -> None:
        """It is no longer in front."""
        with self._lock:
            self._write()
            self._front = None

    def _write(self) -> None:
        if (front := self._front) is None:
            return
        whole = int(front.seconds)
        front.seconds -= whole
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE opened SET last = max(last, ?), seconds = seconds + ? WHERE id = ?",
                (iso(front.last), whole, front.id),
            )

    # Forgetting ---------------------------------------------------------------------------------

    def forget_since(self, at: datetime | None) -> int:
        """None: everything. What was open before that time too, is kept until then."""
        with self._lock:
            self._front = None
            with self._db.transaction() as conn:
                since = iso(at) if at else ""
                count = conn.execute("DELETE FROM opened WHERE first > ?", (since,)).rowcount
                if at:
                    conn.execute(
                        "UPDATE opened SET last = ?, seconds = min(seconds, "
                        "CAST((julianday(?) - julianday(first)) * 86400 AS INTEGER)) "
                        "WHERE last > ?",
                        (since, since, since),
                    )
                conn.execute(REBUILD)
        self._db.query("PRAGMA wal_checkpoint(TRUNCATE)")
        return count

    def clean(self) -> None:
        before = iso(datetime.now(UTC) - timedelta(days=self.keep_days))
        with self._db.transaction() as conn:
            if conn.execute("DELETE FROM opened WHERE last < ?", (before,)).rowcount:
                conn.execute(REBUILD)

    def delete(self, number: int) -> bool:
        with self._db.transaction() as conn:
            found = conn.execute("DELETE FROM opened WHERE id = ?", (number,)).rowcount > 0
            conn.execute(REBUILD)
        return found

    # Finding ------------------------------------------------------------------------------------

    def search(
        self,
        words: str = "",
        since: datetime | None = None,
        until: datetime | None = None,
        kind: Kind | None = None,
        limit: int = SHOWN,
    ) -> list[Opened]:
        """What fits best first, and among those the newest and longest used."""
        oldest = datetime.now(UTC) - timedelta(days=self.keep_days)
        since = max(since, oldest) if since else oldest
        until = until or datetime.now(UTC)
        where = "o.last >= ? AND o.first <= ?" + (" AND o.kind = ?" if kind else "")
        values = [iso(since), iso(until), *([kind] if kind else [])]
        wanted = stems(words)
        if words.strip() and not wanted:
            wanted = {word.lower() for word in re.findall(r"[^\W_]+", words)}
            if not wanted:
                return []

        def score(one: Opened) -> float:
            there = one.words.split()
            fits = sum(any(_same(word, each) for each in there) for word in wanted)
            days = max((until - one.end).total_seconds(), 0) / 86400
            return fits + 0.5 * math.exp(-days / 3) + 0.4 * min(one.seconds / MOST_SECONDS, 1)

        found: dict[int, Opened] = {}
        for together in (" AND ", " OR ") if wanted else ("",):
            # Only letters and digits are in a stem, so nothing has to be escaped.
            match = together.join(f'"{w}"*' if len(w) > 2 else f'"{w}"' for w in sorted(wanted))
            source, first = "opened o", []
            if wanted:
                source = "opened_words JOIN opened o ON o.id = opened_words.rowid"
                first = [match]
            rows = self._db.query(
                f"SELECT o.* FROM {source} WHERE "  # noqa: S608
                f"{'opened_words MATCH ? AND ' if wanted else ''}{where} "
                f"ORDER BY o.last DESC LIMIT {CANDIDATES}",
                (*first, *values),
            )
            for row in rows:
                found.setdefault(row["id"], Opened(**dict(row) | {"whole": bool(row["whole"])}))
            if len(found) >= limit:
                break
        return sorted(found.values(), key=lambda one: (-score(one), -one.id))[:limit]


def _same(wanted: str, there: str) -> bool:
    return there.startswith(wanted) if len(wanted) > 2 else there == wanted


# What the user sees and deletes. Forgetting the last hour or everything is for both, see routes.py.

recall_router = APIRouter()


@recall_router.get("/recall")
def opened(request: Request, q: str = Query("", max_length=200)) -> dict[str, Any]:
    watcher = request.app.state.tools.watcher
    recall: Recall = watcher.recall
    found = recall.search(q)
    if not q.strip():
        found.sort(key=lambda one: (one.last, one.id), reverse=True)
    return {
        "enabled": recall.enabled,
        "keep_days": recall.keep_days,
        "sign": watcher.sign,
        "opened": [
            {key: value for key, value in asdict(one).items() if key != "words"} for one in found
        ],
    }


@recall_router.delete("/recall/{number}", status_code=204)
def delete(request: Request, number: int) -> None:
    if not request.app.state.tools.watcher.recall.delete(number):
        raise HTTPException(404, "This does not exist any more")
