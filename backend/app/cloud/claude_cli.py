"""Claude through the installed Claude Code CLI and the user's own subscription sign-in.

The app never reads or stores that sign-in; it only starts the unmodified `claude` program.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import shutil
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import psutil

from app.cloud.cli import TOOL_SERVER, CliProvider, pictures_in, render_conversation
from app.config import Settings
from app.processes import kill_tree
from app.providers.base import (
    ChatEvent,
    ChatMessage,
    ChatRequest,
    Completed,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolAccess,
    ToolDoor,
    ToolSpec,
)

log = logging.getLogger(__name__)
SIGN_IN_CHECK_SECONDS = 600
WAIT_SECONDS = 600  # how long a started program waits for the next message
FREE_MEMORY = 3 * 1024**3  # with less than this none is kept waiting
# The effort for a hard request. Higher ones stay as the user set them.
HARDER = {"auto": "high", "low": "medium", "medium": "high"}
# Measured on 25 December 2026: Claude Code adds these itself, and no option was found to stop it.
ADDED_BY_CLAUDE_CODE = [
    "your Claude account's email address",
    "your Windows version",
    "today's date",
]


@dataclass(frozen=True)
class _Kind:
    """What is fixed when the program starts. A waiting one is only used if all of it still fits."""

    program: str
    model: str
    effort: str
    system: str
    tools: tuple[ToolSpec, ...] | None


@dataclass(frozen=True)
class _Waiting:
    kind: _Kind
    process: asyncio.subprocess.Process
    token: str
    stops: int
    end: asyncio.TimerHandle


class ClaudeCli(CliProvider):
    name = "claude-cli"
    service = "Claude"
    also_sent = ADDED_BY_CLAUDE_CODE
    foreign_variables = ("ANTHROPIC", "CLAUDE")
    own_variables = {  # noqa: RUF012
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        # A tool call may wait for the user's approval.
        "MCP_TOOL_TIMEOUT": str(6 * 3600 * 1000),
    }

    def __init__(self, settings: Callable[[], Settings], work_dir: Path) -> None:
        super().__init__(settings, work_dir)
        self._signed_in_until = 0.0
        self.door: ToolDoor | None = None  # set by the app. Without it no program waits
        self._waiting: _Waiting | None = None
        self._last: _Kind | None = None
        self._one_waits = asyncio.Lock()
        self._chores: set[asyncio.Task[None]] = set()

    def _enabled(self) -> bool:
        return self._settings().cloud.enabled

    @property
    def strongest(self) -> str:
        return self._settings().cloud.strongest

    @staticmethod
    def find() -> str | None:
        fallback = Path.home() / ".local" / "bin" / "claude.exe"
        return shutil.which("claude.exe") or (str(fallback) if fallback.exists() else None)

    def status(self) -> dict[str, Any]:
        settings = self._settings()
        return {
            "enabled": settings.cloud.enabled,
            "mode": settings.routing.mode,
            "model": settings.cloud.model,
            "effort": settings.cloud.effort,
            "opus_for_hard": settings.cloud.opus_for_hard,
            "confirm": settings.cloud.confirm,
            "installed": self.find() is not None,
            "allowance": self.allowance,
        }

    async def check_ready(self) -> str:
        """The program. Raises a ProviderError if nothing can be sent."""
        stops = self._stops
        self.check_allowed()
        program = self.find()
        if program is None:
            raise ProviderError("Claude Code is not installed, so Claude cannot be used.")
        await self._check_sign_in(program)
        self._check_not_stopped(stops)
        return program

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        stops = self._stops
        program = await self.check_ready()

        access = request.tool_access
        usual = self._settings().cloud.effort
        harder = request.harder and request.model == "sonnet"
        kind = _Kind(
            program,
            request.model,
            HARDER.get(usual, usual) if harder else usual,
            "\n\n".join(m.content for m in request.messages if m.role == "system"),
            access.specs() if access and self.door else None,
        )
        waiting = self._take(kind) if access else None
        if waiting and access and self.door:
            begun: list[bool] = []
            self.door.adopt(waiting.token, access)
            log.info("A waiting Claude takes this message")
            try:
                async with self._running(program, stops=stops, waiting=waiting.process) as process:
                    async for event in self._answer(process, request, begun, waits=True):
                        yield event
                self._prepare(replace(kind, effort=usual))
                return
            except (ProviderError, OSError) as exc:
                if begun or self._stops != stops:
                    raise
                log.info("The waiting Claude could not be used: %s", exc)
            finally:
                self.door.release(waiting.token)
                self._file("waiting.json").unlink(missing_ok=True)
        pictures = bool(pictures_in(request.messages))
        try:
            arguments = self._arguments(kind, access, "", pictures)
            async with self._running(program, *arguments, stops=stops) as process:
                async for event in self._answer(process, request, [], waits=pictures):
                    yield event
        finally:
            self._file("tools.json").unlink(missing_ok=True)
        if access:
            self._prepare(replace(kind, effort=usual))

    def _file(self, name: str) -> Path:
        return self._work_dir / name

    def _arguments(
        self, kind: _Kind, access: ToolAccess | None, waiting: str, as_json: bool
    ) -> list[str]:
        self._work_dir.mkdir(parents=True, exist_ok=True)
        system, tools = (
            self._file(f"{waiting or 'system'}.md"),
            self._file(f"{waiting or 'tools'}.json"),
        )
        system.write_text(kind.system, encoding="utf-8")
        if access:
            tools.write_text(json.dumps(_tool_server(access)), encoding="utf-8")
        arguments = _chat_arguments(kind.model, system, tools if access else None)
        if as_json:
            arguments += ["--input-format", "stream-json"]
        if kind.effort != "auto":
            arguments += ["--effort", kind.effort]
        return arguments

    # Starting takes most of a second, so one program waits for the next message (D134). It gets
    # the instructions and the list of tools, but sends nothing before there is a message.

    def wake(self) -> None:
        """The user begins to speak, so there will be a message in a moment."""
        if self._last and not self._waiting:
            self._prepare(self._last)

    def _prepare(self, kind: _Kind) -> None:
        if self.door is None or kind.tools is None:
            return
        self._last = kind
        self._chore(self._wait_with(kind, self._stops))

    def _chore(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._chores.add(task)
        task.add_done_callback(self._chores.discard)

    async def _wait_with(self, kind: _Kind, stops: int) -> None:
        async with self._one_waits:
            now = self._waiting
            if now and now.kind == kind and now.process.returncode is None:
                return
            await self._drop()
            try:
                self._check_not_stopped(stops)
            except ProviderError:
                return
            if psutil.virtual_memory().available < FREE_MEMORY:
                return
            place = self.door.reserve(kind.tools)
            try:
                arguments = self._arguments(kind, place, "waiting", True)
                process = await self._spawn(kind.program, *arguments)
            except OSError as exc:
                self.door.release(place.token)
                log.info("No Claude could be kept waiting: %s", exc)
                return
            self._processes.add(process)  # so that stop() ends it as well
            end = asyncio.get_running_loop().call_later(
                WAIT_SECONDS, lambda: self._chore(self._drop())
            )
            self._waiting = _Waiting(kind, process, place.token, stops, end)
            if self._stops != stops:  # turned off while it started
                await self._drop()

    def _take(self, kind: _Kind) -> _Waiting | None:
        waiting = self._waiting
        fits = (
            waiting is not None
            and waiting.kind == kind
            and waiting.process.returncode is None
            and waiting.stops == self._stops
        )
        if not fits:
            return None  # the next one takes its place after this reply
        self._waiting = None
        waiting.end.cancel()
        return waiting

    async def _drop(self) -> None:
        waiting, self._waiting = self._waiting, None
        if waiting is None:
            return
        waiting.end.cancel()
        self._processes.discard(waiting.process)
        self.door.release(waiting.token)
        self._file("waiting.json").unlink(missing_ok=True)
        if waiting.process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                await asyncio.to_thread(kill_tree, waiting.process.pid)

    async def _answer(
        self,
        process: asyncio.subprocess.Process,
        request: ChatRequest,
        begun: list[bool],  # filled once the program works on the message
        *,
        waits: bool,  # it was started for messages as JSON
    ) -> AsyncIterator[ChatEvent]:
        process.stdin.write(_input(request.messages, waits).encode())
        process.stdin.close()
        streamed = False
        model = request.model
        async for message in self._messages(process, request.tool_access):
            match message.get("type"):
                case "system" if message.get("subtype") == "init":
                    _check_session(message, tools_expected=request.tool_access is not None)
                    model = message.get("model") or model
                    begun.append(True)
                case "rate_limit_event":
                    self._read_allowance(message.get("rate_limit_info") or {})
                case "stream_event":
                    delta = message["event"].get("delta") or {}
                    if delta.get("type") == "text_delta":
                        streamed = True
                        yield TextDelta(delta["text"])
                    elif delta.get("type") == "thinking_delta":
                        yield ThinkingDelta(delta.get("thinking", ""))
                case "result":
                    text = message.get("result") or ""
                    if message.get("is_error"):
                        self._signed_in_until = 0  # the sign-in may be what failed
                        raise ProviderError(f"Claude could not answer: {text or 'no reason given'}")
                    if text and not streamed:
                        yield TextDelta(text)
                    yield _completed(message, model)
                    return
        raise ProviderError("Claude Code ended before finishing its answer.")

    async def _check_sign_in(self, program: str) -> None:
        if time.monotonic() < self._signed_in_until:
            return
        process = await self._spawn(program, "auth", "status")
        try:
            async with asyncio.timeout(20):
                output, _ = await process.communicate()
            status = json.loads(output)
        except (TimeoutError, ValueError) as exc:
            if process.returncode is None:
                kill_tree(process.pid)
            raise ProviderError("Claude Code did not report its sign-in state.") from exc
        # Anything else could bill an API account instead of using the subscription.
        if not status.get("loggedIn") or status.get("authMethod") != "claude.ai":
            raise ProviderError(
                "Claude Code is not signed in with a Claude subscription. Open a terminal, run "
                "`claude`, and type /login."
            )
        self._signed_in_until = time.monotonic() + SIGN_IN_CHECK_SECONDS

    def note_allowance(self, info: dict[str, Any]) -> None:
        windows = info.get("unifiedWindows") or {}
        self.allowance = {
            name: {
                "used_percent": round(window["utilization"] * 100),
                "resets_at": window.get("resetsAt"),
            }
            for name, window in windows.items()
            if isinstance(window.get("utilization"), int | float)
        } or self.allowance

    def _read_allowance(self, info: dict[str, Any]) -> None:
        self.note_allowance(info)
        if info.get("isUsingOverage"):
            raise ProviderError(
                "Your plan's limit is used up. Stopped, because continuing would cost extra money."
            )


def _input(messages: list[ChatMessage], as_json: bool = False) -> str:
    """Plain text, or one JSON line. Pictures always need that."""
    text, pictures = render_conversation(messages), pictures_in(messages)
    if not pictures and not as_json:
        return text
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for picture in pictures:
        data = base64.b64encode(picture.data or b"").decode()
        source = {"type": "base64", "media_type": picture.type, "data": data}
        content.append({"type": "image", "source": source})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def _tool_server(access: ToolAccess) -> dict[str, Any]:
    server = {
        "type": "http",
        "url": access.url,
        "headers": {"Authorization": f"Bearer {access.token}"},
    }
    return {"mcpServers": {TOOL_SERVER: server}}


# Claude Code 2.1.337 still takes "sonnet" and "opus" for 5.5. Remove a line once it offers
# something newer by itself.
VERSIONS = {"sonnet": "claude-sonnet-5-6", "opus": "claude-opus-5-6"}


def newest(model: str) -> str:
    return VERSIONS.get(model, model)


def _chat_arguments(model: str, system_file: Path, tools_file: Path | None) -> list[str]:
    if tools_file:
        # --safe-mode would switch our tools off as well. Tested on 25 December 2026: with these
        # flags Claude Code ignores CLAUDE.md files and other settings and offers only our tools.
        # They need no approval from Claude Code, because the app asks the user itself.
        mode = ["--restricted", "--mcp-config", str(tools_file)]
        mode += ["--allowedTools", f"mcp__{TOOL_SERVER}"]
    else:
        mode = ["--safe-mode"]
    return [*mode,
        "-p",
        "--model", newest(model),
        "--system-prompt-file", str(system_file),
        "--tools", "",  # no built-in tools
        "--strict-mcp-config",  # and none from the user's other Claude Code settings
        "--setting-sources", "",
        "--no-session-persistence",  # no second copy of the conversation on disk
        "--output-format", "stream-json",
        "--include-partial-messages",
        "--verbose",
    ]  # fmt: skip


def _check_session(message: dict[str, Any], *, tools_expected: bool) -> None:
    servers = {
        server.get("name"): server.get("status") for server in message.get("mcp_servers", [])
    }
    foreign = [t for t in message.get("tools", []) if not t.startswith(f"mcp__{TOOL_SERVER}__")]
    if tools_expected and servers == {TOOL_SERVER: "failed"}:
        raise ProviderError("Claude Code could not connect to the app's tools.")
    if foreign or set(servers) - {TOOL_SERVER} or (servers and not tools_expected):
        raise ProviderError("Stopped: Claude Code started with tools it should not have.")
    if message.get("apiKeySource") not in (None, "none"):
        raise ProviderError("Stopped: Claude Code wanted to bill an API key.")


def _completed(message: dict[str, Any], model: str) -> Completed:
    usage = message.get("usage") or {}
    cached = (usage.get(k) or 0 for k in ("cache_creation_input_tokens", "cache_read_input_tokens"))
    return Completed(
        stop_reason=message.get("stop_reason") or "end_turn",
        input_tokens=(usage.get("input_tokens") or 0) + sum(cached),
        output_tokens=usage.get("output_tokens") or 0,
        model=model,
        api_equivalent_usd=message.get("total_cost_usd"),
    )
