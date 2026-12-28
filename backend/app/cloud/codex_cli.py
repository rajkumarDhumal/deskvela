"""ChatGPT through OpenAI's Codex program and the user's own ChatGPT sign-in.

`codex app-server` speaks JSON-RPC over stdin and stdout. Codex is a coding agent with tools of its
own, which would bypass the app's approvals. So it starts with all of them switched off and with a
description of the model that offers none, and the reply ends if one is used anyway.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from app.cloud.cli import TOOL_SERVER, CliProvider, pictures_in, render_conversation
from app.config import PROJECT_ROOT, Settings, app_home
from app.processes import kill_tree
from app.providers.base import (
    ChatEvent,
    ChatRequest,
    Completed,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolAccess,
)

log = logging.getLogger(__name__)
# Pinned: what Codex offers and sends changes between versions. After an update, repeat the
# recording: tests/backend/test_codex_recording.py.
CODEX_VERSION = json.loads((PROJECT_ROOT / "config" / "runtime.json").read_text("utf-8"))["codex"][
    "version"
]
PROGRAM = Path("node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe")
# Measured on 25 December 2026 with a recorder in the place of OpenAI.
ADDED_BY_CODEX = ["your ChatGPT account", "your Windows version", "a number for this installation"]
TOKEN_VARIABLE = "TOOL_SERVER_TOKEN"  # noqa: S105 - the name of a variable
FEATURES_OFF = [
    "apps", "auth_elicitation", "browser_annotation_api", "browser_use",
    "browser_use_external", "browser_use_full_cdp_access", "code_mode_host", "computer_use",
    "goals", "hooks", "image_generation", "in_app_browser", "in_app_chat", "in_app_dictation",
    "in_app_local_automation", "in_app_voice", "memories", "multi_agent", "multi_agent_v2",
    "plugins", "remote_plugin", "shell_snapshot", "shell_tool",
    "skill_mcp_dependency_install", "sleep_tool", "tool_suggest", "unified_exec",
    "view_image", "workspace_dependencies",
]  # fmt: skip
CONFIGURATION = {
    "model_provider": "openai",
    "approval_policy": "never",
    "sandbox_mode": "read-only",
    "web_search": "disabled",
    "notify": [],
    "developer_instructions": "",
    "project_doc_max_bytes": 0,
    "include_environment_context": False,
    "include_permissions_instructions": False,
    "include_apps_instructions": False,
    "skills.include_instructions": False,
    "agents.enabled": False,
    "tools.experimental_request_user_input.enabled": False,
    "history.persistence": "none",
    "analytics.enabled": False,
    "feedback.enabled": False,
    "otel.exporter": "none",
    "otel.metrics_exporter": "none",
    "otel.trace_exporter": "none",
}
HARMLESS_ITEMS = {"userMessage", "agentMessage", "reasoning", "plan", "contextCompaction",
                  "functionCallOutput"}  # fmt: skip
LIMITS_CHECK_SECONDS = 600
WINDOWS = {300: "five_hour", 10080: "seven_day", 43200: "thirty_day"}


class ChatGptCodex(CliProvider):
    name = "chatgpt-codex"
    service = "ChatGPT"
    foreign_variables = ("OPENAI", "CODEX_API", "CODEX_ACCESS", "RUST_LOG")
    configuration = CONFIGURATION

    def __init__(self, settings: Callable[[], Settings], work_dir: Path) -> None:
        super().__init__(settings, work_dir)
        self._limits: dict[str, Any] = {}
        self._limits_known_until = 0.0

    def _enabled(self) -> bool:
        return self._settings().chatgpt.enabled

    @staticmethod
    def find() -> str | None:
        program = app_home() / "tools" / f"codex-{CODEX_VERSION}" / PROGRAM
        return str(program) if program.exists() else None

    @property
    def also_sent(self) -> list[str]:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        # No option was found to leave these files out.
        own = [home / "AGENTS.md", home / "AGENTS.override.md"]
        written = [file.name for file in own if file.exists() and file.stat().st_size > 0]
        return [*ADDED_BY_CODEX, *(f"your own instructions for Codex ({n})" for n in written)]

    def status(self) -> dict[str, Any]:
        settings = self._settings().chatgpt
        return {
            "enabled": settings.enabled,
            "model": settings.model,
            "effort": settings.thinking,
            "confirm": settings.confirm,
            "delegate": settings.delegate,
            "installed": self.find() is not None,
            "allowance": self.allowance,
            "also_sent": self.also_sent,
        }

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        stops = self._stops
        self.check_allowed()
        program = self.find()
        if program is None:
            raise ProviderError(
                "Codex is not installed, so ChatGPT cannot be used. Run tools/setup_codex.ps1."
            )
        state = self._work_dir / "codex"  # keeps Codex's own databases out of the user's folder
        state.mkdir(parents=True, exist_ok=True)
        description = await self._describe_model(program, request.model)
        self._check_not_stopped(stops)

        access = request.tool_access
        arguments = _arguments(self.configuration, description)
        async with self._running(
            program,
            *arguments,
            stops=stops,
            CODEX_SQLITE_HOME=str(state),
            **({TOKEN_VARIABLE: access.token} if access else {}),
        ) as process:
            async for event in self._answer(process, request):
                yield event

    async def _answer(
        self, process: asyncio.subprocess.Process, request: ChatRequest
    ) -> AsyncIterator[ChatEvent]:
        server = _Server(process, self._messages(process, request.tool_access))
        thread = await self._start_thread(server, request)
        settings = self._settings().chatgpt
        content = [{"type": "text", "text": render_conversation(request.messages)}]
        for picture in pictures_in(request.messages):
            data = base64.b64encode(picture.data or b"").decode()
            content.append({"type": "image", "url": f"data:{picture.type};base64,{data}"})
        turn = {"threadId": thread, "input": content, "effort": settings.thinking}
        await server.call("turn/start", turn)

        tokens: dict[str, Any] = {}
        writing: str | None = None  # the message that the last text belonged to
        async for method, data in server.notifications():
            match method:
                case "item/started":
                    _check_item(data["item"])
                case "item/agentMessage/delta":
                    if writing not in (None, data["itemId"]):
                        yield TextDelta("\n\n")
                    writing = data["itemId"]
                    yield TextDelta(data["delta"])
                case "item/reasoning/summaryTextDelta" | "item/reasoning/textDelta":
                    yield ThinkingDelta(data["delta"])
                case "thread/tokenUsage/updated":
                    tokens = data["tokenUsage"]["total"]
                case "account/rateLimits/updated":
                    self._read_allowance(data["rateLimits"])
                case "mcpServer/startupStatus/updated":
                    _check_tool_server(data)
                case "turn/completed":
                    finished = data["turn"]
                    if finished["status"] != "completed":
                        reason = (finished.get("error") or {}).get("message", "no reason given")
                        raise ProviderError(f"ChatGPT could not answer: {reason}")
                    yield Completed(
                        "end_turn",
                        tokens.get("inputTokens", 0),
                        tokens.get("outputTokens", 0),
                        model=request.model,
                    )
                    return
        raise ProviderError("Codex ended before finishing its answer.")

    async def _start_thread(self, server: _Server, request: ChatRequest) -> str:
        client = {"name": "personal_ai", "title": "Personal AI", "version": "0.1.0"}
        await server.call("initialize", {"clientInfo": client})
        server.notify("initialized", {})
        account = (await server.call("account/read", {"refreshToken": False})).get("account") or {}
        # Anything else could bill an API account instead of using the subscription.
        if account.get("type") != "chatgpt":
            raise ProviderError(
                "Codex is not signed in with ChatGPT. Sign in with the ChatGPT extension in "
                "VS Code, or open a terminal and run `codex login`."
            )
        await self._check_limits(server)
        # The user's own Codex settings may name other tool servers. They are not for this app.
        configured = await server.call("config/read", {"includeLayers": False})
        servers = {n: {"enabled": False} for n in configured["config"].get("mcp_servers") or {}}
        if request.tool_access:
            servers[TOOL_SERVER] = _tool_server(request.tool_access)
        folder = os.environ.get("PUBLIC", "C:\\")
        started = await server.call(
            "thread/start",
            {
                "model": request.model,
                "cwd": folder,
                "ephemeral": True,  # no copy of the conversation on disk
                "sandbox": "read-only",
                "approvalPolicy": "never",
                "baseInstructions": "\n\n".join(
                    m.content for m in request.messages if m.role == "system"
                ),
                "config": {"mcp_servers": servers},
            },
        )
        return started["thread"]["id"]

    async def _describe_model(self, program: str, model: str) -> Path:
        """Codex's own description of the model, without the tools it would add to it."""
        file = self._work_dir / f"{model}-{CODEX_VERSION}.json"
        if file.exists():
            return file
        process = await self._spawn(program, "debug", "models", "--bundled")
        try:
            async with asyncio.timeout(30):
                output, _ = await process.communicate()
            known = json.loads(output)["models"]
        except (TimeoutError, ValueError, KeyError) as exc:
            if process.returncode is None:
                kill_tree(process.pid)
            raise ProviderError("Codex did not list its models.") from exc
        found = next((m for m in known if m.get("slug") == model), None)
        if found is None:
            raise ProviderError(f"This version of Codex does not know the model {model}.")
        found |= {
            "apply_patch_tool_type": None,  # writes files
            "experimental_supported_tools": [],
            "shell_type": "disabled",
            "supports_search_tool": False,
            "tool_mode": None,  # offers our tools directly instead of through a script tool
            "multi_agent_version": None,
            "default_service_tier": None,  # the faster tier may use up the plan sooner
        }
        unfinished = file.with_suffix(".tmp")
        unfinished.write_text(json.dumps({"models": [found]}), encoding="utf-8")
        unfinished.replace(file)
        return file

    async def _check_limits(self, server: _Server) -> None:
        """Stops before the plan's limit is passed. Later reports only come after an answer."""
        nearly = any(w["used_percent"] >= 95 for w in (self.allowance or {}).values())
        if time.monotonic() < self._limits_known_until and not nearly:
            return
        try:
            known = await server.call("account/rateLimits/read", {})
        except ProviderError as exc:
            log.warning("The use of the ChatGPT plan is unknown: %s", exc)
            return
        self._read_allowance(known.get("rateLimits") or {})

    def _read_allowance(self, news: dict[str, Any]) -> None:
        # Reports may leave out what has not changed.
        limits = self._limits = self._limits | {k: v for k, v in news.items() if v is not None}
        self._limits_known_until = time.monotonic() + LIMITS_CHECK_SECONDS
        windows = [limits.get("primary") or {}, limits.get("secondary") or {}]
        self.allowance = {
            WINDOWS[window["windowDurationMins"]]: {
                "used_percent": window["usedPercent"],
                "resets_at": window.get("resetsAt"),
            }
            for window in windows
            if window.get("windowDurationMins") in WINDOWS
        } or self.allowance
        used_up = any(window.get("usedPercent", 0) >= 100 for window in windows)
        paid = limits.get("credits") or {}
        if used_up and (paid.get("hasCredits") or paid.get("unlimited")):
            raise ProviderError(
                "Your ChatGPT plan's limit is used up. Stopped, because continuing would use "
                "credits that cost extra money."
            )


class _Server:
    """The JSON-RPC conversation with one `codex app-server`."""

    def __init__(
        self, process: asyncio.subprocess.Process, messages: AsyncIterator[dict[str, Any]]
    ) -> None:
        self._process = process
        self._messages = messages
        self._calls = 0
        self._early: list[dict[str, Any]] = []  # arrived while waiting for something else

    def _send(self, message: dict[str, Any]) -> None:
        self._process.stdin.write(json.dumps(message).encode() + b"\n")

    def notify(self, method: str, parameters: dict[str, Any]) -> None:
        self._send({"method": method, "params": parameters})

    async def call(self, method: str, parameters: dict[str, Any]) -> dict[str, Any]:
        self._calls += 1
        self._send({"id": self._calls, "method": method, "params": parameters})
        async for message in self._read():
            if "method" in message:
                self._early.append(message)
            elif message.get("id") == self._calls:
                if error := message.get("error"):
                    raise ProviderError(f"ChatGPT could not answer: {error.get('message')}")
                return message["result"]
        raise ProviderError("Codex ended before finishing its answer.")

    async def notifications(self) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        while self._early:
            message = self._early.pop(0)
            yield message["method"], message.get("params") or {}
        async for message in self._read():
            if "method" in message:
                yield message["method"], message.get("params") or {}

    async def _read(self) -> AsyncIterator[dict[str, Any]]:
        async for message in self._messages:
            if "id" in message and "method" in message:
                # Codex asks for something, such as permission for a command. The answer is no.
                refusal = {"code": -32601, "message": "Not available in this app"}
                self._send({"id": message["id"], "error": refusal})
            else:
                yield message


def _tool_server(access: ToolAccess) -> dict[str, Any]:
    return {
        "url": access.url,
        "bearer_token_env_var": TOKEN_VARIABLE,
        # They need no approval from Codex, because the app asks the user itself.
        "default_tools_approval_mode": "approve",
        "required": True,
        "tool_timeout_sec": 6 * 3600,  # a call may wait for the user's approval
    }


def _arguments(configuration: dict[str, Any], description: Path) -> list[str]:
    values = configuration | {"model_catalog_json": str(description)}
    arguments = ["app-server"]
    for feature in FEATURES_OFF:
        arguments += ["--disable", feature]
    for key, value in values.items():
        arguments += ["-c", f"{key}={json.dumps(value)}"]  # also valid TOML
    return arguments


def _check_tool_server(data: dict[str, Any]) -> None:
    ours = data.get("name") == TOOL_SERVER
    if ours and data.get("status") == "failed":
        raise ProviderError("Codex could not connect to the app's tools.")
    if not ours and data.get("status") in ("starting", "ready"):
        raise ProviderError("Stopped: Codex started with tools it should not have.")


def _check_item(item: dict[str, Any]) -> None:
    kind = item.get("type")
    # "codex" stands for looking up what the tool servers offer besides tools. Ours has nothing.
    if kind == "mcpToolCall" and item.get("server") in (TOOL_SERVER, "codex"):
        return
    if kind not in HARMLESS_ITEMS:
        log.error("Codex used something of its own: %s", kind)
        raise ProviderError("Stopped: ChatGPT used a tool that the app did not offer.")
