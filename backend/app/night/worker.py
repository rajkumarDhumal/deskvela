"""One piece of work for Claude Code without a window, in a folder of its own.

Nobody can answer at night. So what may run is a fixed list, everything else is refused by Claude
Code itself, and what was refused is told in the morning."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.cloud.claude_cli import ClaudeCli, newest
from app.cloud.cli import MAX_LINE_BYTES
from app.processes import kill_tree
from app.providers.base import ProviderError

LONGEST_SECONDS = 2 * 3600
STOP_AT = 0.97  # of a limit of the plan
_FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
# No packages that the lock file does not name, and not every core for Rust.
QUIET = {"UV_FROZEN": "1", "CARGO_BUILD_JOBS": "2"}
TOOLS = "Bash,Read,Edit,Write,Glob,Grep,TodoWrite"
# No push, no network, no deleting, no other programs. The tests run code that Claude wrote.
COMMANDS = (
    "git status", "git diff", "git log", "git show", "git add", "git commit", "git mv",
    "uv sync", "uv run pytest", "uv run ruff", "python -m pytest", "pytest",
    "npm ci", "npm test", "npm run typecheck", "npm run lint", "npm run test", "npm run build",
    "npx tsc", "npx eslint", "npx vitest", "node --test",
    "cargo test", "cargo check", "cargo clippy", "cargo fmt", "go test", "go vet", "dotnet test",
)  # fmt: skip
ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", "TodoWrite"] + [
    f"Bash({command}{end})" for command in COMMANDS for end in ("", " *")
]


class PlanLimit(Exception):
    """The plan is used up. `until` is when it is free again, in seconds since 1970."""

    def __init__(self, until: float | None) -> None:
        super().__init__("The limit of the plan is reached")
        self.until = until


@dataclass(frozen=True)
class Work:
    text: str
    refused: list[str] = field(default_factory=list)  # what Claude Code wanted and may not do


def arguments(session: str, resume: bool, model: str = "sonnet") -> list[str]:
    return [
        "-p", "--restricted", "--tools", TOOLS, "--allowedTools", ",".join(ALLOWED),
        "--permission-mode", "dontAsk", "--strict-mcp-config", "--setting-sources", "",
        "--model", newest(model), *(["--resume", session] if resume else ["--session-id", session]),
        "--output-format", "stream-json", "--verbose",
    ]  # fmt: skip


async def work(claude: ClaudeCli, folder: Path, prompt: str, session: str, resume: bool) -> Work:
    """Raises PlanLimit or a ProviderError."""
    program = await claude.check_ready()
    process = await asyncio.create_subprocess_exec(
        program, *arguments(session, resume, claude.strongest),
        cwd=folder, env=claude.environment() | QUIET,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=_FLAGS,
        limit=MAX_LINE_BYTES,
    )  # fmt: skip
    claude.started(process)
    try:
        process.stdin.write(prompt.encode())
        process.stdin.close()
        async with asyncio.timeout(LONGEST_SECONDS):
            return await _follow(claude, process)
    except TimeoutError as exc:
        raise ProviderError("It took longer than two hours.") from exc
    finally:
        claude.ended(process)
        if process.returncode is None:
            await asyncio.to_thread(kill_tree, process.pid)


async def _follow(claude: ClaudeCli, process: asyncio.subprocess.Process) -> Work:
    limit: float | None = None
    while line := await process.stdout.readline():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        kind = message.get("type")
        if kind == "system" and message.get("subtype") == "init":
            if message.get("apiKeySource") not in (None, "none"):
                raise ProviderError("Stopped: Claude Code wanted to bill an API key.")
        elif kind == "rate_limit_event":
            info = message.get("rate_limit_info") or {}
            full, limit = _limit(info)
            claude.note_allowance(info)
            if full:
                raise PlanLimit(limit)
        elif kind == "result":
            text = str(message.get("result") or "")
            if message.get("is_error"):
                if "limit" in text.lower():
                    raise PlanLimit(limit)
                raise ProviderError(text[:300] or "Claude Code gave no reason.")
            return Work(text, _refused(message.get("permission_denials") or []))
    raise ProviderError("Claude Code ended before it was finished.")


def _limit(info: dict[str, Any]) -> tuple[bool, float | None]:
    """Whether to stop, and when the fullest limit begins again."""
    windows = [w for w in (info.get("unifiedWindows") or {}).values() if isinstance(w, dict)]
    windows = [w for w in windows if isinstance(w.get("utilization"), int | float)]
    full = [w for w in windows if w["utilization"] >= STOP_AT]
    asked = full or sorted(windows, key=lambda w: -w["utilization"])[:1]
    resets = [w["resetsAt"] for w in asked if isinstance(w.get("resetsAt"), int | float)]
    stop = bool(full) or bool(info.get("isUsingOverage")) or info.get("status") == "rejected"
    return stop, max(resets, default=None)


def _refused(denials: list[Any]) -> list[str]:
    found = []
    for denial in denials:
        if not isinstance(denial, dict):
            continue
        given = denial.get("tool_input") or {}
        what = given.get("command") or given.get("file_path") or ""
        found.append(f"{denial.get('tool_name', '?')} {str(what)[:160]}".strip())
    return list(dict.fromkeys(found))[:6]


async def run_tests(folder: Path, command: list[str], seconds: float) -> tuple[bool, str]:
    """Whether they pass, and the end of what they said."""
    kept = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PAI_", "CLAUDE"))}
    try:
        process = await asyncio.create_subprocess_exec(
            *command, cwd=folder, env=kept | QUIET, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=_FLAGS,
        )  # fmt: skip
    except OSError as exc:
        return False, f"{command[0]} could not be started: {exc.strerror}"
    try:
        async with asyncio.timeout(seconds):
            output, _ = await process.communicate()
    except TimeoutError:
        return False, f"It did not end within {seconds / 60:.0f} minutes."
    finally:
        if process.returncode is None:
            await asyncio.to_thread(kill_tree, process.pid)
    return process.returncode == 0, output.decode("utf-8", "replace")[-4000:]
