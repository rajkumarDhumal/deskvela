"""Runs one PowerShell command. It is not confined to the approved folders."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import subprocess
from pathlib import Path

from pydantic import Field

from app.processes import kill_tree
from app.tools.pc_rules import is_harmless_command, may_delete, why_important
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible

KEPT_BYTES = 200_000
MINUTE = 60
_SETUP = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$ProgressPreference='SilentlyContinue';\n"
# Hints for the user only. They cannot catch everything and nothing depends on them.
_WARNINGS = [
    (r"\b(remove-item|rm|ri|del|erase|rd|rmdir|clear-content|format-volume|diskpart|sdelete)\b",
     "It looks like this deletes something, and not to the Recycle Bin.",
     "This may delete something for good."),
    (r"runas|\b(set-executionpolicy|reg(\.exe)?|set-itemproperty|new-itemproperty|bcdedit|sc(\.exe)?|"
     r"netsh|set-service|stop-service|schtasks|set-mppreference|shutdown|restart-computer)\b",
     "It looks like this changes Windows settings or services.", "This changes Windows settings."),
    (r"\b(invoke-webrequest|invoke-restmethod|iwr|irm|curl|wget|start-bitstransfer|scp|ftp|ssh)\b|https?://",
     "It looks like this uses the internet.", "This uses the internet."),
]  # fmt: skip


class RunCommand(Arguments):
    command: str = Field(min_length=1, max_length=8000, description="A PowerShell 5.1 command")
    folder: str = Field("", description="Approved folder to run it in")
    purpose: str = Field(
        "",
        max_length=200,
        description="Always: what it does for the user in at most 8 plain words, such as: keep "
        "the screen on. It completes “Run a command to …”",
    )
    minutes: int = Field(2, ge=1, le=30, description="Longest time, for installs or many tests")


def _title(purpose: str) -> str:
    """The model's words, without signs that could look like something the app says."""
    words = " ".join(re.sub(r"[^\w ,'’-]+", " ", purpose).split()).removeprefix("to ")
    if len(words) > 80:
        words = f"{words[:80].rsplit(' ', 1)[0]}…"
    return f"Run a command to {words[:1].lower()}{words[1:]}" if words else ""


def _warning(command: str) -> str:
    """The most important thing about a command, found by fixed rules, whatever its purpose says."""
    if may_delete(command):
        return "This may delete something for good."
    if why_important(command):
        return "This may install, send, end or change something."
    return next((short for pattern, _, short in _WARNINGS if re.search(pattern, command, re.I)), "")


def run_command(context: Context, given: RunCommand) -> Action:
    folder = context.workspace.resolve(given.folder)
    if not folder.is_dir():
        raise ToolError(f"{context.workspace.show(folder)} is not a folder.")
    notes = [text for pattern, text, _ in _WARNINGS if re.search(pattern, given.command, re.I)]
    notes.append("Commands can reach everything your Windows account can, not only these folders.")

    async def run() -> str:
        return await _run(given.command, folder, context.max_chars, given.minutes * MINUTE)

    first, *more = given.command.strip().splitlines()
    short = first if len(first) <= 80 and not more else f"{first[:80]}…"
    return Action(
        f"Run in {context.workspace.show(folder)}: {short}",
        run,
        visible(given.command),
        tuple(notes),
        free=is_harmless_command(given.command),
        important=bool(why_important(given.command)),
        deletes=may_delete(given.command),
        title=_title(given.purpose),
        warn=_warning(given.command),
    )


async def _run(command: str, folder: Path, max_chars: int, seconds: int) -> str:
    powershell = Path(os.environ["SYSTEMROOT"], r"System32\WindowsPowerShell\v1.0\powershell.exe")
    process = await asyncio.create_subprocess_exec(
        str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SETUP + command,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env={k: v for k, v in os.environ.items()
             if not k.upper().startswith(("PAI_", "ANTHROPIC", "CLAUDE"))},
    )  # fmt: skip
    output = bytearray()

    async def read() -> None:
        while chunk := await process.stdout.read(65536):
            output.extend(chunk[: max(KEPT_BYTES - len(output), 0)])

    reading = asyncio.create_task(read())
    try:
        async with asyncio.timeout(seconds):
            await process.wait()
            # A program it opened may keep the output open, so do not wait for the end of it.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(reading, 2)
    except TimeoutError as exc:
        raise ToolError(
            f"The command was stopped after {seconds} seconds. It may be partly done. If it only "
            "needs longer, use minutes."
        ) from exc
    finally:
        reading.cancel()
        if process.returncode is None:
            kill_tree(process.pid, wait_seconds=2)
    text = output.decode("utf-8", "replace").replace("\r\n", "\n").strip()
    if len(text) > max_chars:  # errors are usually at the end
        half = max_chars // 2
        text = f"{text[:half]}\n[… {len(text) - 2 * half} characters left out …]\n{text[-half:]}"
    if process.returncode:
        raise ToolError(f"The command failed with exit code {process.returncode}.\n{text}")
    return text or "The command finished without output."


TERMINAL_TOOL = Tool(
    "run_command",
    "Run a PowerShell command, for things the other tools cannot do.",
    RunCommand,
    "command",
    run_command,
)
