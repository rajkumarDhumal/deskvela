"""Undoing what the file tools did. Files come back from the Recycle Bin, so no second copy of
anything private is kept. Whatever changed since then is left alone."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field

from app.db import Database
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible

Kind = Literal["created", "replaced", "moved", "deleted"]
KEPT_DAYS = 30
BIN_SECONDS = 1.0
_UNDO = re.compile(
    r"\b(undo\w*|revert\w*|roll ?back|bring \w+( \w+){0,3} back|put \w+( \w+){0,3} back|"
    r"(take|get) \w+( \w+){0,3} back|restore|recover|as (it|they) (was|were)|like before)\b"
)


@dataclass(frozen=True)
class Change:
    kind: Kind
    path: Path
    target: Path | None = None
    trashed: str = ""
    made: tuple[str, ...] = ()
    stamp: str = ""
    id: int = field(default=0, compare=False)


def stamp_of(path: Path) -> str:
    if path.is_dir():
        return "folder"
    info = path.stat()
    return f"{info.st_size} {info.st_mtime_ns}"


def missing_parents(path: Path) -> tuple[str, ...]:
    """The folders that have to be created for a file, the innermost first."""
    return tuple(str(parent) for parent in path.parents if not parent.exists())


def find_in_bin(path: Path) -> str:
    """Where the Recycle Bin put this file, or "". Windows sometimes needs a moment to note it."""
    end = time.monotonic() + BIN_SECONDS
    while not (found := _look_in_bin(path)) and time.monotonic() < end:
        time.sleep(0.05)
    return found


def _look_in_bin(path: Path) -> str:
    """For each file the bin keeps one that starts with $R, and one that starts with $I with the
    old path."""
    newest = (0.0, "")
    wanted = os.path.normcase(path)
    with contextlib.suppress(OSError):
        for own in os.scandir(Path(path.anchor, "$Recycle.Bin")):
            with contextlib.suppress(OSError):  # those of other users cannot be opened
                for entry in os.scandir(own.path):
                    if not entry.name.startswith("$I"):
                        continue
                    changed = entry.stat().st_mtime
                    if changed <= newest[0] or _old_path(Path(entry.path)) != wanted:
                        continue
                    kept = Path(own.path, f"$R{entry.name[2:]}")
                    if kept.exists():
                        newest = changed, str(kept)
    return newest[1]


def _old_path(note: Path) -> str:
    data = note.read_bytes()
    version = struct.unpack_from("<q", data)[0] if len(data) > 24 else 0
    start = {1: 24, 2: 28}.get(version)  # Windows 7, and 10 and later
    if start is None:
        return ""
    return os.path.normcase(data[start:].decode("utf-16-le", "ignore").split("\0")[0])


class FileChanges:
    def __init__(self, db: Database) -> None:
        self._db = db

    def note(self, question_id: str, change: Change) -> None:
        now = datetime.now(UTC)
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM file_changes WHERE created_at < ?",
                ((now - timedelta(days=KEPT_DAYS)).isoformat(),),
            )
            conn.execute(
                "INSERT INTO file_changes (created_at, question_id, kind, path, target, trashed, "
                "made, stamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now.isoformat(),
                    question_id,
                    change.kind,
                    str(change.path),
                    str(change.target or ""),
                    change.trashed,
                    json.dumps(change.made),
                    change.stamp,
                ),
            )

    def last(self, only_one: bool) -> list[Change]:
        """The newest changes that were not undone yet, the newest first."""
        rows = self._db.query(
            "SELECT * FROM file_changes WHERE undone_at IS NULL AND question_id = (SELECT "
            "question_id FROM file_changes WHERE undone_at IS NULL ORDER BY id DESC LIMIT 1) "
            "ORDER BY id DESC"
        )
        found = [
            Change(
                row["kind"],
                Path(row["path"]),
                Path(row["target"]) if row["target"] else None,
                row["trashed"],
                tuple(json.loads(row["made"])),
                row["stamp"],
                row["id"],
            )
            for row in rows
        ]
        return found[:1] if only_one else found

    def undone(self, change: Change) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE file_changes SET undone_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), change.id),
            )


def take_back(change: Change, trash: Callable[[Path], None]) -> None:
    """Undoes one change, or tells why not. Never replaces or loses anything that is there now."""
    now = change.target if change.kind == "moved" else change.path
    if change.kind == "deleted":
        if change.path.exists():
            raise ToolError("something with this name is there again")
    elif now is None or not now.exists():
        raise ToolError("it is not there any more")
    elif change.stamp != stamp_of(now):
        raise ToolError("it was changed since then")
    if change.kind in ("replaced", "deleted") and not (
        change.trashed and Path(change.trashed).exists()
    ):
        raise ToolError("the old one is not in the Recycle Bin any more")

    if change.kind in ("created", "replaced"):
        trash(change.path)
    if change.kind in ("replaced", "deleted"):
        kept = Path(change.trashed)
        change.path.parent.mkdir(parents=True, exist_ok=True)
        os.rename(kept, change.path)  # fails instead of replacing something
        with contextlib.suppress(OSError):
            kept.with_name(f"$I{kept.name[2:]}").unlink()
    if change.kind == "moved" and now:
        if change.path.exists():
            raise ToolError("something with the old name is there again")
        change.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(now, change.path)
    for folder in change.made:
        with contextlib.suppress(OSError):  # only empty folders can be removed this way
            os.rmdir(folder)


class UndoFiles(Arguments):
    only_last: bool = Field(
        False, description="Only the very last change, not all of the last answer that changed any"
    )


def undo_files(context: Context, given: UndoFiles) -> Action:
    store, space = context.changes, context.workspace
    changes = store.last(given.only_last) if store else []
    if not changes:
        raise ToolError("There is no change of a file that can be undone.")
    if any(not space.contains(change.path) for change in changes):
        raise ToolError("These files are in a folder that is not approved any more.")

    def about(change: Change) -> str:
        name = space.show(change.path)
        return {
            "created": f"{name} goes to the Recycle Bin",
            "replaced": f"{name} gets its old text back",
            "moved": f"{space.show(change.target or change.path)} goes back to {name}",
            "deleted": f"{name} comes back from the Recycle Bin",
        }[change.kind]

    def work() -> str:
        from app.tools import files  # it uses this module too

        done, left = [], []
        for change in changes:
            try:
                take_back(change, files.send2trash)
            except ToolError as exc:
                left.append(f"{space.show(change.path)}: not undone, {exc}.")
            except OSError as exc:
                left.append(f"{space.show(change.path)}: not undone. {exc.strerror}.")
            else:
                store.undone(change)
                done.append(f"{about(change)}.")
        if not done:
            raise ToolError("\n".join(left))
        return "\n".join([f"Undone: {len(done)} of {len(changes)}.", *done, *left])

    from app.tools.files import in_thread

    asked = bool(_UNDO.search(own_words(context.asked)))
    count = f"{len(changes)} changes" if len(changes) > 1 else "the last change"
    return Action(
        f"Undo {count} of files",
        in_thread(work),
        visible("\n".join(map(about, changes))),
        free=asked,
        important=not asked,
        place=tuple(change.id for change in changes),
    )


UNDO_TOOL = Tool(
    "undo_files",
    "Undoes what your file tools did in the last answer that changed files: creating, changing, "
    "moving and deleting. Not for commands or programs.",
    UndoFiles,
    "change",
    undo_files,
)
