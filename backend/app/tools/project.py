"""Software projects: a first look, and searching for text in all their files."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

from pydantic import Field

from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten, visible

SEARCH_SECONDS = 15
MAX_MATCHES = 80
MAX_FILE_BYTES = 2 * 2**20
MAX_LINE = 240
TREE_LINES = 120
# What is made or downloaded, not written.
SKIPPED = {
    "node_modules", "__pycache__", "venv", "env", "dist", "build", "target", "out", "bin", "obj",
    "coverage", "vendor", "site-packages", "bower_components",
}  # fmt: skip
_BINARY = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".pdf", ".zip", ".exe", ".dll", ".pyd",
           ".so", ".woff", ".woff2", ".ttf", ".mp3", ".mp4", ".wav", ".db", ".sqlite", ".onnx",
           ".bin", ".lock", ".map", ".jar", ".class", ".pyc"}  # fmt: skip
_SECRET = re.compile(r"^(\.env(\..+)?|.*\.(pem|key|pfx|p12)|id_(rsa|ed25519|ecdsa))$", re.I)


class LookAtProject(Arguments):
    folder: str = Field(description="The folder of the project")


class SearchText(Arguments):
    text: str = Field(min_length=1, max_length=300, description="What to find in the files")
    folder: str = Field("", description="Where. Leave empty for all approved folders")
    files: str = Field("*", description="Only files such as *.py")
    regex: bool = Field(False, description="The text is a regular expression")


def _files(folder: Path):
    """All files that people write, the ones near the top first."""
    waiting = [folder]
    while waiting:
        current = waiting.pop(0)
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink() or os.path.isjunction(entry.path):
                continue
            if entry.is_dir():
                if entry.name.lower() not in SKIPPED and not entry.name.startswith("."):
                    waiting.append(Path(entry.path))
            else:
                yield Path(entry.path)


def _tree(folder: Path) -> list[str]:
    """Folders with their files. Large folders are only counted."""
    inside: dict[str, list[str]] = {}
    end = time.monotonic() + SEARCH_SECONDS
    for path in _files(folder):
        inside.setdefault(path.parent.relative_to(folder).as_posix(), []).append(path.name)
        if time.monotonic() > end:
            break
    lines = []
    for name, files in sorted(inside.items()):
        shown = ", ".join(files[:12]) + (f", and {len(files) - 12} more" if len(files) > 12 else "")
        lines.append(f"{'(top)' if name == '.' else name + '/'}: {shown}")
    if len(lines) > TREE_LINES:
        rest = len(lines) - TREE_LINES
        lines = [
            *lines[:TREE_LINES],
            f"[{rest} more folders. Look at one of them with list_folder]",
        ]
    return lines


def _read(path: Path) -> str:
    try:
        return path.read_text("utf-8", errors="replace")[:200_000]
    except OSError:
        return ""


def _about(folder: Path) -> list[str]:
    """The kind of project, and the commands it names itself."""
    found = []
    if text := _read(folder / "package.json"):
        try:
            package = json.loads(text)
            scripts = package.get("scripts", {})
            runner = next(
                (name for name, lock in [("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock")]
                 if (folder / lock).exists()), "npm"
            )  # fmt: skip
            names = ", ".join(f"{name} = {shorten(str(c), 80)}" for name, c in scripts.items())
            found.append(f"Node project, runs with {runner}. Scripts: {names or 'none'}")
        except (ValueError, AttributeError):
            found.append("Node project, but package.json is damaged.")
    if text := _read(folder / "pyproject.toml"):
        try:
            project = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            found.append("Python project, but pyproject.toml is damaged.")
        else:
            how = "uv run pytest" if (folder / "uv.lock").exists() else "python -m pytest"
            tests = f" Tests: {how}" if "pytest" in text or (folder / "tests").is_dir() else ""
            needs = project.get("project", {}).get("dependencies", [])
            found.append(f"Python project. Uses: {', '.join(map(str, needs[:20])) or '?'}.{tests}")
    elif any((folder / name).exists() for name in ("requirements.txt", "setup.py", "manage.py")):
        found.append("Python project. Tests, if there are any: python -m pytest")
    python = next(
        (p for p in (".venv", "venv") if (folder / p / "Scripts/python.exe").exists()), None
    )
    if python:
        found.append(f"Its own Python: {python}\\Scripts\\python.exe. Use it instead of python.")
    for name, kind, tests in [
        ("Cargo.toml", "Rust", "cargo test"), ("go.mod", "Go", "go test ./..."),
        ("pom.xml", "Java with Maven", "mvn test"),
        ("build.gradle", "Java with Gradle", "gradlew test"), ("composer.json", "PHP", ""),
        ("Gemfile", "Ruby", ""), ("pubspec.yaml", "Flutter or Dart", "flutter test"),
    ]:  # fmt: skip
        if (folder / name).exists():
            found.append(f"{kind} project." + (f" Tests: {tests}" if tests else ""))
    if list(folder.glob("*.sln")) or list(folder.glob("*.csproj")):
        found.append(".NET project. Tests: dotnet test")
    return found


def _git(folder: Path, *arguments: str) -> str:
    program = shutil.which("git")
    if not program:
        return ""
    # Settings of a project may name programs that Git starts. These switches keep them off.
    safe = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=NUL", "--no-optional-locks"]
    try:
        done = subprocess.run(  # noqa: S603
            [program, *safe, *arguments], cwd=folder, capture_output=True, timeout=10,
            stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""


def _folder(context: Context, name: str) -> Path:
    folder = context.workspace.resolve(name)
    if not folder.is_dir():
        raise ToolError(f"{context.workspace.show(folder)} is not a folder that exists.")
    return folder


def look_at_project(context: Context, given: LookAtProject) -> Action:
    folder = _folder(context, given.folder)
    name = context.workspace.show(folder)

    def work() -> str:
        parts = [f"{name}/", *(_about(folder) or ["No known kind of project was recognised."])]
        if status := _git(folder, "status", "--short", "--branch"):
            lines = status.splitlines()
            parts.append("Git: " + lines[0].removeprefix("## "))
            changed = lines[1:]
            parts.append(
                "Changed, not committed:\n" + "\n".join(changed[:40]) if changed else "No changes."
            )
            if log := _git(folder, "log", "--oneline", "-5"):
                parts.append(f"Newest commits:\n{log}")
        else:
            parts.append("Not in Git, so changes cannot be undone with it.")
        for readme in ("README.md", "readme.md", "README.txt", "README.rst"):
            if text := _read(folder / readme).strip():
                parts.append(f"{readme} begins:\n{shorten(text, 1500)}")
                break
        parts.append("Files:\n" + "\n".join(_tree(folder)))
        return shorten(visible("\n\n".join(parts)), context.max_chars)

    async def run() -> str:
        return await asyncio.to_thread(work)

    return Action(f"Look at the project {name}", run)


def search_text(context: Context, given: SearchText) -> Action:
    space = context.workspace
    folders = [_folder(context, given.folder)] if given.folder else list(space.roots.values())
    if not folders:
        raise ToolError("The user has not approved any folder that exists.")
    try:
        wanted = re.compile(given.text if given.regex else re.escape(given.text), re.IGNORECASE)
    except re.error as exc:
        raise ToolError(f"This is not a valid regular expression: {exc}") from exc
    # A repeated group can take for ever, and a running search cannot be stopped.
    if given.regex and re.search(r"\([^)]*[+*}][^)]*\)\s*[+*{]", given.text):
        raise ToolError("Repeating a group that repeats is too slow. Use a simpler expression.")
    pattern = given.files.strip().lower() or "*"

    def work() -> str:
        end, found, files, complete = time.monotonic() + SEARCH_SECONDS, [], 0, True
        for path in (path for folder in folders for path in _files(folder)):
            if time.monotonic() > end or len(found) >= MAX_MATCHES:
                complete = False
                break
            if not fnmatch.fnmatch(path.name.lower(), pattern) or _SECRET.match(path.name):
                continue
            try:
                if path.suffix.lower() in _BINARY or path.stat().st_size > MAX_FILE_BYTES:
                    continue
                text = path.read_text("utf-8", errors="replace")
            except OSError:
                continue
            before = len(found)
            for number, line in enumerate(text.splitlines(), 1):
                if match := wanted.search(line[:5000]):
                    start = max(0, match.start() - MAX_LINE // 2)
                    short = line[start : start + MAX_LINE].strip()
                    found.append(f"{space.show(path)}:{number}: {short}")
                    if len(found) >= MAX_MATCHES:
                        break
            files += len(found) > before
        head = f"{len(found)} lines in {files} files:" if found else "Nothing was found."
        if not complete:
            head += " There can be more. Search in one folder, or for something more exact."
        return shorten("\n".join([head, *found]), context.max_chars)

    async def run() -> str:
        return await asyncio.to_thread(work)

    where = space.show(folders[0]) if given.folder else "the approved folders"
    return Action(f"Search {where} for “{visible(given.text)}”", run)


PROJECT_TOOLS = [
    Tool(
        "look_at_project",
        "A first look at a software project: its kind, structure, Git and how to test it.",
        LookAtProject,
        "read",
        look_at_project,
    ),
    Tool(
        "search_text",
        "Finds lines with a text in all files of a folder, with their line numbers.",
        SearchText,
        "read",
        search_text,
    ),
]
