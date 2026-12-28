"""The copy of a project in which the night shift works: a Git worktree on a branch of its own. The
user's files are never touched. In the morning they say whether the work is taken over."""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config import app_home
from app.tools.project import SKIPPED
from app.tools.undo_self import GitProblem, git

__all__ = ["GitProblem"]

BRANCH = "luna/night"
LEAST_FREE = 8 * 2**30
# Whoever takes the work over should look at changes there with care.
_CAREFUL = re.compile(
    r"levels\.py|_rules\.py|private\.py|permission|approv|security|auth|\.claude/|\.env|\.github/",
    re.I,
)


class NightProblem(Exception):
    """The message is for the user."""


@dataclass(frozen=True)
class Copy:
    project: Path
    folder: Path

    def git(self, *arguments: str) -> str:
        return git(self.folder, *arguments)

    @property
    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def save(self, message: str) -> None:
        """Commits what Claude Code left lying around."""
        if self.git("status", "--porcelain"):
            self.git("add", "-A")
            self.git("commit", "--no-verify", "-m", message)

    def put_aside(self, base: str, number: int) -> str:
        """Takes work that failed off the branch, and keeps it under a name of its own."""
        self.save(f"Night shift: unfinished item {number}")
        name = f"luna/night-failed-{number}"
        self.git("branch", "--force", name, "HEAD")
        self.git("reset", "--hard", base)  # in this copy only, and the work is kept
        return name


def _exists(project: Path, branch: str) -> bool:
    return bool(git(project, "branch", "--list", branch))


def _is_ancestor(folder: Path, older: str, newer: str) -> bool:
    try:
        git(folder, "merge-base", "--is-ancestor", older, newer)
    except GitProblem:
        return False
    return True


def place_of(project: Path) -> Path:
    return app_home() / "night" / f"{project.name}-night"


def open_copy(project: Path) -> Copy:
    """Makes the copy, or goes on with the one from the night before."""
    folder = place_of(project)
    try:
        if Path(git(project, "rev-parse", "--show-toplevel")).resolve() != project.resolve():
            raise NightProblem(f"{project.name} is only a part of a Git project.")
        head = git(project, "rev-parse", "HEAD")
        if folder.exists():
            top = Path(git(folder, "rev-parse", "--git-common-dir"))
            if (folder / top).resolve() != (project / ".git").resolve():
                raise NightProblem(f"The folder {folder} belongs to another project.")
            copy = Copy(project, folder)
            copy.save("Night shift: left over")
            if _is_ancestor(project, BRANCH, head):  # taken over already
                copy.git("reset", "--hard", head)
            return copy
        folder.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder.parent).free < LEAST_FREE:
            raise NightProblem("Less than 8 GB are free on the disk.")
        git(project, "worktree", "prune")
        if _exists(project, BRANCH):
            git(project, "worktree", "add", str(folder), BRANCH)
        else:
            git(project, "worktree", "add", "-b", BRANCH, str(folder), head)
    except GitProblem as exc:
        raise NightProblem(f"Git could not make a copy of {project.name}: {exc}") from exc
    return Copy(project, folder)


# Tests --------------------------------------------------------------------------------------------


def _command(folder: Path) -> list[str] | None:
    if (folder / "pyproject.toml").exists():
        text = (folder / "pyproject.toml").read_text("utf-8", "replace")
        if "pytest" in text:
            uv = shutil.which("uv")
            return [uv, "run", "pytest", "-q"] if uv else None
    if (folder / "package.json").exists():
        try:
            scripts = json.loads((folder / "package.json").read_text("utf-8")).get("scripts", {})
        except (ValueError, AttributeError):
            return None
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if "test" in scripts and npm:
            return [npm, "test"]
    cargo = shutil.which("cargo")
    if (folder / "Cargo.toml").exists() and cargo:
        return [cargo, "test"]
    go = shutil.which("go")
    return [go, "test", "./..."] if (folder / "go.mod").exists() and go else None


def parts(root: Path) -> list[Path]:
    near = [f for f in root.iterdir() if f.is_dir() and f.name.lower() not in SKIPPED]
    return [root, *sorted(f for f in near if not f.name.startswith("."))]


def _belongs(name: str, part: Path) -> bool:
    """Whether a changed file is in this part, or among its tests, as in tests/backend."""
    return part.name in Path(name).parts[:-1]


def tests_for(copy: Copy, base: str) -> list[tuple[Path, list[str]]]:
    """The tests of the parts that were changed. All of them if that cannot be told."""
    changed = [name for name in copy.git("diff", "--name-only", base).splitlines() if name]
    code = [name for name in changed if not name.lower().endswith(".md")]
    if not code:
        return []
    known = [(part, command) for part in parts(copy.folder) if (command := _command(part))]
    touched = {
        part for part, _ in known for name in code if part != copy.folder and _belongs(name, part)
    }
    unknown = [name for name in code if not any(_belongs(name, part) for part in touched)]
    return [(part, command) for part, command in known if unknown or part in touched]


def prepare(folder: Path) -> list[list[str]]:
    """What a fresh copy needs before its tests can run."""
    found = []
    uv, npm = shutil.which("uv"), shutil.which("npm.cmd") or shutil.which("npm")
    if uv and (folder / "uv.lock").exists() and not (folder / ".venv").exists():
        found.append([uv, "sync"])
    locked = (folder / "package-lock.json").exists() and not (folder / "node_modules").exists()
    if npm and locked:
        found.append([npm, "ci", "--prefer-offline"])
    return found


# In the morning -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Offer:
    """What can be taken over."""

    project: Path
    titles: tuple[str, ...]
    careful: tuple[str, ...]  # changed files that deserve a look
    now: str  # of the night branch
    onto: str  # where the user's project is


def offer(project: Path, now: str = "") -> Offer | None:
    """None if there is nothing new. `now` is the last finished commit, if work is going on."""
    try:
        if not _exists(project, BRANCH):
            return None
        onto = git(project, "rev-parse", "HEAD")
        now = now or git(project, "rev-parse", BRANCH)
        titles = git(project, "log", "--format=%s", f"{onto}..{now}").splitlines()
        files = git(project, "diff", "--name-only", f"{onto}...{now}").splitlines()
    except (GitProblem, OSError, subprocess.SubprocessError):
        return None
    careful = tuple(name for name in files if _CAREFUL.search(name))
    return Offer(project, tuple(titles), careful, now, onto) if titles else None


def take_over(offered: Offer) -> None:
    """Joins the night's work with the project. If that does not fit, nothing changes."""
    project = offered.project
    try:
        if git(project, "status", "--porcelain", "--untracked-files=no"):
            raise NightProblem(
                "There are changes in the project that are not committed yet, so nothing was taken "
                "over. Commit or finish them first."
            )
        same = git(project, "rev-parse", "HEAD") == offered.onto
        if not same or not _is_ancestor(project, offered.now, BRANCH):
            raise NightProblem("Something changed meanwhile. Nothing was taken over.")
    except GitProblem as exc:
        raise NightProblem(f"Git could not look at the project: {exc}") from exc
    try:
        git(project, "merge", "--no-edit", offered.now)
    except (GitProblem, subprocess.SubprocessError) as exc:
        with contextlib.suppress(GitProblem):  # it did not even begin
            git(project, "merge", "--abort")
        raise NightProblem(
            "The night's work does not fit together with what changed since. Nothing was taken "
            f"over. Claude Code can join the branch {BRANCH} by hand."
        ) from exc
