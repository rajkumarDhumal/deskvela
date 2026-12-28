"""File tools. All of them stay inside the approved folders."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import fnmatch
import os
import shutil
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pydantic import Field
from send2trash import send2trash

from app.tools.documents import is_document, lines_of
from app.tools.paths import walk
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten, visible
from app.tools.undo import Change, find_in_bin, missing_parents, stamp_of

MAX_FILE_BYTES = 20 * 2**20
SEARCH_SECONDS = 10
MAX_ENTRIES = 100


class ListFolder(Arguments):
    path: str = Field("", description="Folder. Leave empty to see the approved folders.")


class FindFiles(Arguments):
    name: str = Field("*", description="Part of the file name, or a pattern such as *.txt")
    contains: str = Field("", description="Text that must be inside the file")
    folder: str = Field("", description="Where to look. Leave empty for all approved folders.")


class ReadFile(Arguments):
    path: str
    start_line: int = Field(1, ge=1, description="For long files")
    start_char: int = Field(1, ge=1, description="Only for going on inside a very long line")


class WriteFile(Arguments):
    path: str
    content: str = Field(description="The complete text of the file")


class EditFile(Arguments):
    path: str
    old_text: str = Field(min_length=1, description="Exact text that is in the file once")
    new_text: str = Field(description="What to put in its place")


class MoveFile(Arguments):
    source: str
    destination: str = Field(description="New path, or a folder to move it into")


class DeleteFile(Arguments):
    path: str


def in_thread(work: Callable[[], str]):
    async def run() -> str:
        try:
            return await asyncio.to_thread(work)
        except OSError as exc:
            # The message of an OSError can contain the full path, so only its reason is used.
            raise ToolError(f"Windows refused: {exc.strerror or type(exc).__name__}") from exc

    return run


def _note(context: Context, change: Change) -> None:
    if context.changes:
        context.changes.note(context.question_id, change)


def _describe(path: Path, name: str) -> str:
    info = path.stat()
    changed = f"{datetime.fromtimestamp(info.st_mtime):%Y-%m-%d %H:%M}"
    if path.is_dir():
        return f"{name}/  (folder, changed {changed})"
    size = f"{info.st_size / 1024:.1f} KB" if info.st_size >= 1024 else f"{info.st_size} bytes"
    return f"{name}  ({size}, changed {changed})"


def _existing(context: Context, text: str) -> Path:
    path = context.workspace.resolve(text)
    if not path.exists():
        raise ToolError(f"{context.workspace.show(path)} does not exist.")
    return path


def _existing_file(context: Context, text: str) -> Path:
    path = _existing(context, text)
    if not path.is_file():
        raise ToolError(f"{context.workspace.show(path)} is a folder, not a file.")
    return path


def _read_text(path: Path) -> str:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"{path.name} is larger than {MAX_FILE_BYTES // 2**20} MB.")
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    if b"\0" in data:
        raise ToolError(f"{path.name} is not a text file, so it cannot be read.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _contents(path: Path) -> str:
    """For reading only: the text of a Word file is not the file."""
    return "\n".join(lines_of(path)) if is_document(path) else _read_text(path)


def list_folder(context: Context, given: ListFolder) -> Action:
    space = context.workspace
    if not given.path.strip(" ./\\"):
        if len(space.roots) != 1:
            names = "\n".join(f"{label}/" for label in space.roots) or "None"
            return Action("List the approved folders", in_thread(lambda: names))
        folder = next(iter(space.roots.values()))
    else:
        folder = _existing(context, given.path)
    if not folder.is_dir():
        raise ToolError(f"{space.show(folder)} is a file. Use read_file.")

    def work() -> str:
        entries = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        lines = [_describe(p, p.name) for p in entries[:MAX_ENTRIES] if p.exists()]
        if len(entries) > MAX_ENTRIES:
            lines.append(f"[{len(entries) - MAX_ENTRIES} more, use find_files]")
        text = "\n".join(lines) or "The folder is empty."
        return shorten(f"{space.show(folder)}/ contains:\n{text}", context.max_chars)

    return Action(f"List {space.show(folder)}", in_thread(work))


def find_files(context: Context, given: FindFiles) -> Action:
    space = context.workspace
    folders = [_existing(context, given.folder)] if given.folder else list(space.roots.values())
    pattern = given.name.strip().lower() or "*"
    if not any(char in pattern for char in "*?["):
        pattern = f"*{pattern}*"
    wanted = given.contains.lower()

    def work() -> str:
        end = time.monotonic() + SEARCH_SECONDS
        found: dict[Path, float] = {}
        complete = True
        for path in (path for folder in folders for path in walk(folder)):
            if time.monotonic() > end:
                complete = False
                break
            if not fnmatch.fnmatch(path.name.lower(), pattern):
                continue
            with contextlib.suppress(OSError, ToolError):  # unreadable files are not matches
                if not wanted or wanted in _contents(path).lower():
                    found[path] = path.stat().st_mtime
        newest = sorted(found, key=lambda p: found[p], reverse=True)
        lines = [_describe(path, space.show(path)) for path in newest[:MAX_ENTRIES]]
        head = f"{len(found)} files found, newest first:" if found else "No files found."
        if not complete:
            head += f" The search was stopped after {SEARCH_SECONDS} seconds and is incomplete."
        return shorten("\n".join([head, *lines]), context.max_chars)

    where = space.show(folders[0]) if given.folder else "the approved folders"
    text = f" containing “{visible(given.contains)}”" if wanted else ""
    return Action(f"Search {where} for {visible(pattern)}{text}", in_thread(work))


def _goes_on(last: int, total: int) -> str:
    return f"[Continue with start_line={last + 1}.]" if last < total else "[The file ends here.]"


def read_file(context: Context, given: ReadFile) -> Action:
    path = _existing_file(context, given.path)
    name = context.workspace.show(path)

    def work() -> str:
        lines = _contents(path).splitlines()
        total, first = len(lines), given.start_line
        if first > max(total, 1):
            raise ToolError(f"{name} has only {total} lines.")
        if not lines:
            return "The file is empty."
        begin = given.start_char - 1
        rest = lines[first - 1][begin:]
        if begin or len(rest) > context.max_chars:  # a line that is too long for one part
            length = begin + len(rest)
            if not rest:
                raise ToolError(f"Line {first} of {name} has no character {given.start_char}.")
            piece = rest[: context.max_chars]
            head = f"[Line {first} of {total}, characters {begin + 1}-{begin + len(piece)} of "
            if len(piece) < len(rest):
                end = f"[Continue with start_line={first}, start_char={begin + len(piece) + 1}.]"
            else:
                end = _goes_on(first, total)
            return f"{head}{length}.]\n{piece}\n{end}"
        kept, size = [], 0
        for line in lines[first - 1 :]:
            size += len(line) + 1
            if size > context.max_chars and kept:
                break
            kept.append(line)
        last, text = first + len(kept) - 1, "\n".join(kept)
        if first == 1 and last == total:
            return text
        # At the beginning, because only that is kept for later replies (app/earlier.py).
        return f"[Lines {first}-{last} of {total}.]\n{text}\n{_goes_on(last, total)}"

    return Action(f"Read {name}", in_thread(work))


def write_file(context: Context, given: WriteFile) -> Action:
    path = context.workspace.resolve(given.path)
    if path.is_dir():
        raise ToolError(f"{context.workspace.show(path)} is a folder.")
    _refuse_document(path)
    return write(context, path, given.content)


def edit_file(context: Context, given: EditFile) -> Action:
    path = _existing_file(context, given.path)
    _refuse_document(path)
    text = _read_text(path).replace("\r\n", "\n")
    old = given.old_text.replace("\r\n", "\n")
    if (count := text.count(old)) != 1:
        raise ToolError(
            f"old_text is in the file {count} times, but must be there exactly once. "
            "Read the file again and copy the text exactly."
        )
    return write(context, path, text.replace(old, given.new_text))


def _refuse_document(path: Path) -> None:
    if is_document(path):
        raise ToolError(
            f"Text cannot be written into a {path.suffix} file, it would be broken afterwards. "
            "Write a .md, .txt or .csv file, or use the program for it."
        )


def write(context: Context, path: Path, content: str) -> Action:
    name = context.workspace.show(path)
    content = content.replace("\r\n", "\n")
    exists = path.exists()
    detail = content
    crlf = False
    if exists:
        try:
            before = _read_text(path)
            crlf = "\r\n" in before
            changes = difflib.unified_diff(
                before.splitlines(), content.splitlines(), "before", "after", lineterm=""
            )
            detail = "\n".join(changes) or "The text stays the same."
        except ToolError:
            detail = f"This replaces a file that is not text. The new text:\n{content}"

    def work() -> str:
        made, trashed = missing_parents(path), ""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(content, encoding="utf-8", newline="\r\n" if crlf else "\n")
            if exists:
                send2trash(path)
                trashed = find_in_bin(path)
            os.rename(temporary, path)  # fails instead of overwriting a file that appeared since
        finally:
            temporary.unlink(missing_ok=True)
        if _read_text(path).replace("\r\n", "\n") != content:
            raise ToolError(f"{name} was written, but reading it back gave something else.")
        kind = "replaced" if exists else "created"
        _note(context, Change(kind, path, None, trashed, made, stamp_of(path)))
        return f"{'Replaced' if exists else 'Created'} {name} ({path.stat().st_size} bytes)."

    notes = ("The previous version goes to the Recycle Bin.",) if exists else ()
    return Action(
        f"{'Change' if exists else 'Create'} {name}", in_thread(work), visible(detail), notes
    )


def move_file(context: Context, given: MoveFile) -> Action:
    space = context.workspace
    source = _existing(context, given.source)
    space.refuse_root(source)
    target = space.resolve(given.destination)
    into_folder = given.destination.strip().endswith(("/", "\\")) or (
        source.is_file() and source.suffix and not target.suffix
    )
    if target != source and (target.is_dir() or (into_folder and not target.exists())):
        target = target / source.name
    if target.exists():
        raise ToolError(f"{space.show(target)} already exists. Choose another name.")
    if target.is_relative_to(source):
        raise ToolError("A folder cannot be moved into itself.")
    before, after = space.show(source), space.show(target)

    def work() -> str:
        made = missing_parents(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ToolError(f"{after} already exists. Nothing was moved.")
        shutil.move(source, target)
        if source.exists() or not target.exists():
            raise ToolError(f"Moving {before} did not complete. Check both places.")
        _note(context, Change("moved", source, target, "", made, stamp_of(target)))
        return f"Moved {before} to {after}."

    return Action(f"Move {before} to {after}", in_thread(work))


def delete_file(context: Context, given: DeleteFile) -> Action:
    path = _existing(context, given.path)
    context.workspace.refuse_root(path)
    name = context.workspace.show(path)
    detail = ""
    if path.is_dir():
        inside = [context.workspace.show(file) for file in walk(path)]
        listed = "\n".join(inside[:MAX_ENTRIES])
        detail = shorten(f"This folder contains {len(inside)} files.\n{listed}", 10_000)

    def work() -> str:
        send2trash(path)
        if path.exists():
            raise ToolError(f"{name} is still there.")
        _note(context, Change("deleted", path, trashed=find_in_bin(path)))
        return f"Moved {name} to the Recycle Bin."

    return Action(
        f"Delete {name}", in_thread(work), detail, ("It goes to the Recycle Bin.",), deletes=True
    )


FILE_TOOLS = [
    Tool("list_folder", "List the files in a folder.", ListFolder, "read", list_folder),
    Tool("find_files", "Find files by name or content.", FindFiles, "read", find_files),
    Tool(
        "read_file",
        "Read a text, PDF or Office file. A long one comes in parts.",
        ReadFile,
        "read",
        read_file,
    ),
    Tool("write_file", "Create a text file or replace all of it.", WriteFile, "change", write_file),
    Tool("edit_file", "Change one part of a text file.", EditFile, "change", edit_file),
    Tool("move_file", "Move or rename a file or folder.", MoveFile, "change", move_file),
    Tool(
        "delete_file",
        "Move a file to the Recycle Bin.",
        DeleteFile,
        "change",
        delete_file,
    ),
]
