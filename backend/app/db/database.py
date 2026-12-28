"""SQLite access with numbered SQL migrations."""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    """One shared connection guarded by a lock. Queries are short and local."""

    def __init__(self, path: Path, migrations_dir: Path = MIGRATIONS_DIR) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            self._migrate(migrations_dir)
        except BaseException:
            self._conn.close()
            raise

    @property
    def version(self) -> int:
        return self._conn.execute("PRAGMA user_version").fetchone()[0]

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _migrate(self, directory: Path) -> None:
        migrations = sorted(
            (int(match[1]), file)
            for file in directory.glob("*.sql")
            if (match := re.match(r"(\d+)_", file.name))
        )
        latest = migrations[-1][0] if migrations else 0
        current = self.version
        if current > latest:
            raise RuntimeError(
                f"The database is version {current}, but this app only supports {latest}. "
                "Update the app instead of opening newer data."
            )
        pending = [(number, file) for number, file in migrations if number > current]
        if pending and current > 0:
            self._backup(current)
        for number, file in pending:
            # Statements run one by one so a failure rolls the whole migration back.
            # (executescript would commit first.)
            with self.transaction() as conn:
                for statement in _statements(file.read_text(encoding="utf-8")):
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
            log.info("Applied database migration %s", file.name)

    def _backup(self, version: int) -> None:
        target = self.path.with_name(f"{self.path.stem}.v{version}.backup.db")
        copy = sqlite3.connect(target)
        try:
            self._conn.backup(copy)
            # A backup stays, but what the user did is kept only for some days.
            copy.execute("PRAGMA secure_delete = ON")
            for name in ("activity", "opened"):
                if copy.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone():
                    copy.execute(f"DELETE FROM {name}")  # noqa: S608
                    if name == "opened":  # its index too
                        copy.execute("INSERT INTO opened_words (opened_words) VALUES ('rebuild')")
            copy.commit()
        finally:
            copy.close()
        log.info("Backed up the database to %s", target.name)


def _statements(script: str) -> Iterator[str]:
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if re.sub(r"--.*", "", buffer).strip():
        raise ValueError("The migration ends with an incomplete statement")
