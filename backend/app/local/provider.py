"""The local model: loading, unloading, the load gate and streaming chat."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any, Literal

import httpx2 as httpx
import psutil

from app.config import LocalSettings
from app.local.server import OllamaServer
from app.providers.base import (
    ChatEvent,
    ChatMessage,
    ChatRequest,
    Completed,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolCall,
)

log = logging.getLogger(__name__)
RAM_RESERVE_MB = 1024
# Loading reads several GB from disk, so the first byte of a reply can take a while.
TIMEOUT = httpx.Timeout(10, read=300)

State = Literal["unloaded", "loading", "loaded"]


class LoadingBlocked(ProviderError):
    pass


class LowMemory(ProviderError):
    pass


class LocalProvider:
    """Unloading ends the whole Ollama process. That frees everything at once, and with no
    server running nothing can reload the model behind the user's back."""

    name = "local"
    is_cloud = False

    def __init__(
        self,
        server: OllamaServer,
        settings: Callable[[], LocalSettings],
        free_vram_mb: Callable[[], int],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._server = server
        self._settings = settings
        self._free_vram_mb = free_vram_mb
        self._http = httpx.AsyncClient(timeout=TIMEOUT, trust_env=False, transport=transport)
        self._load_lock = asyncio.Lock()
        self._loading = False
        self._stops = 0  # lets a running load or chat notice that it was stopped on purpose

    # Status -----------------------------------------------------------------------------

    async def status(self) -> dict[str, Any]:
        settings = self._settings()
        result: dict[str, Any] = {
            "state": "loading" if self._loading else "unloaded",
            "allow_loading": settings.allow_loading,
            "model": settings.model,
            "size_mb": None,
            "vram_mb": None,
        }
        if self._loading or not self._server.running:
            return result
        for model in await self._loaded_models():
            if model["name"] == settings.model:
                result |= {
                    "state": "loaded",
                    "size_mb": model["size"] // 2**20,
                    "vram_mb": model["size_vram"] // 2**20,
                }
        return result

    def installed(self) -> list[dict[str, Any]]:
        """Models to choose from. A model with a text-only twin is left out: the app cannot use
        images yet, and the twin is much faster on a small GPU."""
        models = self._server.installed()
        return [
            {"name": name, "size_mb": size // 2**20}
            for name, size in models.items()
            if name.replace(":", "-text:", 1) not in models
        ]

    async def _loaded_models(self) -> list[dict[str, Any]]:
        try:
            response = await self._http.get(f"{self._server.url}/api/ps", timeout=5)
            response.raise_for_status()
            return response.json()["models"] or []
        except httpx.HTTPError:
            return []  # the server is stopping, or too busy to answer

    # Loading ----------------------------------------------------------------------------

    async def load(self, *, force: bool = False) -> None:
        settings = self._settings()
        self._check_gate()
        stops = self._stops
        async with self._load_lock:
            if (await self.status())["state"] == "loaded":
                return
            self._loading = True
            try:
                self._check_stopped(stops)
                self._check_memory(settings.model, force)
                await self._server.start(settings)
                # The gate may have closed while the server was starting.
                self._check_stopped(stops)
                response = await self._http.post(
                    f"{self._server.url}/api/generate", json=self._common(settings)
                )
                if response.is_error:
                    raise ProviderError(_error_text(response.content, settings.model))
            except httpx.HTTPError as exc:
                self._check_stopped(stops)
                raise ProviderError(f"The local model could not be loaded: {exc!r}") from exc
            finally:
                self._loading = False
        log.info("Loaded %s", settings.model)

    async def unload(self) -> None:
        self._stops += 1
        await self._server.stop()

    async def close(self) -> None:
        await self.unload()
        await self._http.aclose()

    def _check_gate(self) -> None:
        if not self._settings().allow_loading:
            raise LoadingBlocked("Local model loading is turned off. Turn it on to chat locally.")

    def _check_stopped(self, stops: int) -> None:
        if self._stops != stops:
            raise ProviderError("Stopped because the local model was unloaded.")

    def _check_memory(self, model: str, force: bool) -> None:
        size = self._server.installed().get(model)
        if size is None:
            raise ProviderError(f"{model} is not installed. Run tools/pull_models.ps1.")
        needed = max(size // 2**20 - self._free_vram_mb(), 0) + RAM_RESERVE_MB
        available = psutil.virtual_memory().available // 2**20
        if available < needed and not force:
            raise LowMemory(
                f"{model} needs about {needed / 1024:.1f} GB of free RAM, but only "
                f"{available / 1024:.1f} GB is free. Close some programs, or load it anyway."
            )

    @staticmethod
    def _common(settings: LocalSettings) -> dict[str, Any]:
        # Must be the same for every call: Ollama reloads the model when options change.
        options: dict[str, Any] = {"num_ctx": settings.context_length}
        if settings.gpu_layers >= 0:
            options["num_gpu"] = settings.gpu_layers
        return {
            "model": settings.model,
            "keep_alive": f"{settings.keep_alive_minutes}m",
            "options": options,
        }

    # Chat -------------------------------------------------------------------------------

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        stops = self._stops
        await self.load()
        settings = self._settings()
        body = self._common(settings) | {
            "messages": [_message(m) for m in request.messages],
            "think": settings.thinking,
            "stream": True,
        }
        body["options"] |= request.options
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in request.tools
            ]
        self._check_gate()
        self._check_stopped(stops)
        finished = False
        try:
            async with self._http.stream(
                "POST", f"{self._server.url}/api/chat", json=body
            ) as response:
                if response.is_error:
                    raise ProviderError(_error_text(await response.aread(), settings.model))
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise ProviderError(f"The local model failed: {chunk['error']}")
                    message = chunk.get("message", {})
                    if message.get("thinking"):
                        yield ThinkingDelta(message["thinking"])
                    if message.get("content"):
                        yield TextDelta(message["content"])
                    for call in message.get("tool_calls") or []:
                        function = call["function"]
                        yield ToolCall(function["name"], function.get("arguments") or {})
                    if chunk.get("done"):
                        finished = True
                        yield _completed(chunk)
        except httpx.HTTPError as exc:
            self._check_stopped(stops)
            raise ProviderError("The connection to the local model was lost.") from exc
        if not finished:
            self._check_stopped(stops)
            raise ProviderError("The local model stopped before finishing its answer.")


def _message(message: ChatMessage) -> dict[str, Any]:
    result: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        result["tool_calls"] = [
            {"function": {"name": c.name, "arguments": c.arguments}} for c in message.tool_calls
        ]
    if message.tool_name:
        result["tool_name"] = message.tool_name
    return result


def _completed(chunk: dict[str, Any]) -> Completed:
    tokens, nanoseconds = chunk.get("eval_count", 0), chunk.get("eval_duration", 0)
    return Completed(
        stop_reason=chunk.get("done_reason", "stop"),
        input_tokens=chunk.get("prompt_eval_count", 0),
        output_tokens=tokens,
        tokens_per_second=round(tokens / nanoseconds * 1e9, 1) if nanoseconds else None,
    )


def _error_text(body: bytes, model: str) -> str:
    try:
        detail = json.loads(body)["error"]
    except (ValueError, KeyError, TypeError):
        detail = "unknown error"
    return f"{model} could not answer: {detail}"
