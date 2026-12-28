"""Where watch mode keeps what it saw. Nothing here leaves the laptop by itself."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from app.db import Database

MOST_SECONDS = 1800  # longer without a change, and the user was probably away


@dataclass(frozen=True)
class Seen:
    id: int
    at: str
    kind: str  # window, page or click
    app: str
    title: str
    site: str
    what: str

    @property
    def time(self) -> datetime:
        return datetime.fromisoformat(self.at).astimezone()

    @property
    def text(self) -> str:
        if self.kind == "click":
            return f"clicked {self.what} in {self.app}"
        name = f"“{self.title}”" if self.title else ""
        if self.kind == "page":
            return " ".join(filter(None, [self.app, "page", name, f"on {self.site}"]))
        return " ".join(filter(None, [self.app, name]))


class ActivityStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, at: datetime, kind: str, app: str, title="", site="", what="") -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO activity (at, kind, app, title, site, what) VALUES (?, ?, ?, ?, ?, ?)",
                (iso(at), kind, app, title, site, what),
            )

    def since(self, at: datetime, limit: int = 100_000) -> list[Seen]:
        """In order, the newest `limit` of them."""
        rows = self._db.query(
            "SELECT * FROM activity WHERE at > ? ORDER BY at DESC, id DESC LIMIT ?",
            (iso(at), limit),
        )
        return [Seen(**dict(row)) for row in reversed(rows)]

    def forget_since(self, at: datetime | None) -> int:
        with self._db.transaction() as conn:
            return conn.execute(
                "DELETE FROM activity WHERE at > ?", (iso(at) if at else "",)
            ).rowcount

    def forget_before(self, at: datetime) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM activity WHERE at < ?", (iso(at),))

    def habits(self, since: datetime) -> list[str]:
        """How often and when programs and sites were used, and what follows what. Names of
        programs and sites only: no titles, and nothing that was clicked."""
        days: dict[str, set[str]] = defaultdict(set)
        hours: dict[str, list[int]] = defaultdict(list)
        seconds: Counter[str] = Counter()
        follows: Counter[tuple[str, str]] = Counter()
        last: tuple[str, datetime] | None = None
        for seen in self.since(since):
            if seen.kind == "click":
                continue
            name, now = seen.site or seen.app, seen.time
            if last:
                gone = (now - last[1]).total_seconds()
                seconds[last[0]] += int(min(gone, MOST_SECONDS))
                if last[0] != name and gone < MOST_SECONDS:
                    follows[last[0], name] += 1
            day = now.date().isoformat()
            if day not in days[name]:
                hours[name].append(now.hour)
            days[name].add(day)
            last = (name, now)
        lines = [
            f"{name}: on {len(days[name])} days, {seconds[name] // 60} minutes, first used about "
            f"{sorted(hours[name])[len(hours[name]) // 2]}:00"
            for name in sorted(days, key=lambda name: (-len(days[name]), -seconds[name]))[:12]
        ]
        lines += [f"{a}, then {b}: {n} times" for (a, b), n in follows.most_common(8) if n >= 3]
        return lines


def iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds")
