"""Takes back what Claude Code changed in this app after the last prompt that was sent to it in
self-improvement mode.

Nothing is lost: Git keeps the old commits, and the undo is a new commit that can be undone too.
The user sees the titles of the changes and says yes first, because others may have worked on the
app since then."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app import claude_code
from app.config import PROJECT_ROOT
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten, visible

MOST_COMMITS = 10
MIGRATIONS = "backend/app/db/migrations/"


class GitProblem(Exception):
    pass


def git(folder: Path, *arguments: str) -> str:
    program = shutil.which("git")
    if not program:
        raise GitProblem("Git is not installed.")
    done = subprocess.run(  # noqa: S603
        [program, "-c", "core.fsmonitor=false", *arguments], cwd=folder, capture_output=True,
        timeout=60, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )  # fmt: skip
    if done.returncode:
        raise GitProblem(done.stderr.decode("utf-8", "replace").strip()[:300])
    return done.stdout.decode("utf-8", "replace").strip()


def head(folder: Path = PROJECT_ROOT) -> str:
    try:
        return git(folder, "rev-parse", "HEAD")
    except (GitProblem, OSError, subprocess.SubprocessError):
        return ""


@dataclass(frozen=True)
class Changes:
    since: str
    now: str
    titles: tuple[str, ...]


def changes_since(folder: Path, since: str) -> Changes:
    """What can be taken back. Raises a ToolError that says why not."""
    try:
        now = git(folder, "rev-parse", "HEAD")
        if now == since:
            unsaved = " There are changes that were not committed yet." if _is_dirty(folder) else ""
            raise ToolError(
                f"Nothing was committed since the last prompt, so nothing can be undone.{unsaved} "
                "Claude Code can take back what it has not committed: ask the user whether to "
                "send it that."
            )
        git(folder, "merge-base", "--is-ancestor", since, now)
        if _is_dirty(folder):
            raise ToolError(
                "Nothing was undone: there are changes that were not committed yet, and they could "
                "be lost. Claude Code has to commit or finish them first."
            )
        titles = git(folder, "log", "--format=%s", f"{since}..{now}").splitlines()
        if len(titles) > MOST_COMMITS or git(folder, "rev-list", "--merges", f"{since}..{now}"):
            raise ToolError(
                f"{len(titles)} changes were made since the last prompt. That is more than one "
                "change of yours, so Claude Code should take back the right one. Ask the user "
                "which one it was, and offer to send that."
            )
        if git(folder, "diff", "--name-only", since, now, "--", MIGRATIONS):
            raise ToolError(
                "This change also altered how the data is stored, so the app would not start "
                "without it. Claude Code has to take it back. Offer to send that."
            )
    except GitProblem as exc:
        raise ToolError("Git could not find out what changed. Nothing was undone.") from exc
    return Changes(since, now, tuple(titles))


def _is_dirty(folder: Path) -> bool:
    return bool(git(folder, "status", "--porcelain", "--untracked-files=no"))


def take_back(folder: Path, changes: Changes) -> None:
    if git(folder, "rev-parse", "HEAD") != changes.now or _is_dirty(folder):
        raise ToolError("Something changed meanwhile. Nothing was undone.")
    try:
        git(folder, "revert", "--no-commit", f"{changes.since}..{changes.now}")
        undone = "\n".join(f"- {title}" for title in changes.titles)
        note = f"Undo: {changes.titles[0]}\n\nTaken back by the assistant:\n{undone}"
        git(folder, "commit", "-m", note)
    except (GitProblem, subprocess.SubprocessError) as exc:
        # The files were clean before, and are put back to exactly that.
        git(folder, "reset", "--hard", changes.now)
        raise ToolError("Git could not take it back. Everything is as it was before.") from exc


class UndoSelfChange(Arguments):
    pass


async def undo_self_change(context: Context, given: UndoSelfChange) -> Action:
    since = context.improving.last_head() if context.improving else ""
    if not since:
        raise ToolError("No prompt about yourself was sent in self-improvement mode yet.")
    chats = await asyncio.to_thread(claude_code.open_chats)
    if any(c.state == "working" for c in claude_code.of_project(chats, PROJECT_ROOT.name)):
        raise ToolError("Claude Code is still working on you. Stop it there or wait for it first.")
    found = await asyncio.to_thread(changes_since, PROJECT_ROOT, since)

    async def run() -> str:
        await asyncio.to_thread(take_back, PROJECT_ROOT, found)
        return (
            "It is undone, and can be brought back from Git. It works after a restart of this app: "
            "ask the user whether to restart now. If the change was to the window or the floating "
            "bar, Claude Code also has to build it again."
        )

    titles = "\n".join(f"- {visible(shorten(title, 120))}" for title in found.titles)
    count = "the last change" if len(found.titles) == 1 else f"the last {len(found.titles)} changes"
    return Action(
        f"Undo {count} to this app",
        run,
        titles,
        important=True,
        place=(found.since, found.now),
        spoken=f"Undo {count} to me?",
    )


UNDO_SELF_TOOL = Tool(
    "undo_self_change",
    "Takes back what Claude Code changed in you after your last prompt in self-improvement mode. "
    "For “undo your last change”. The app asks the user first.",
    UndoSelfChange,
    "change",
    undo_self_change,
)
