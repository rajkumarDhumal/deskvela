"""Stands in for the Ollama process and its HTTP API."""

import asyncio
import json

import httpx2 as httpx

from app.config import LocalSettings
from app.local.provider import LocalProvider

MODEL = LocalSettings().model


class FakeServer:
    url = "http://ollama.test"

    def __init__(self):
        self.running = False
        self.starts = 0
        self.stopped = asyncio.Event()

    def installed(self):
        return {MODEL: 100 * 2**20}

    async def start(self, settings):
        if not self.running:
            self.running, self.starts = True, self.starts + 1
            self.stopped.clear()

    async def stop(self):
        self.running = False
        self.stopped.set()


class FakeOllama:
    """`words` are streamed. `hang` waits after the first word until the server is stopped."""

    def __init__(self, words=("Hel", "lo"), hang=False, tail=None, script=()):
        self.script = list(script)  # per model turn, the tool calls it makes instead of answering
        self.server = FakeServer()
        self.settings = LocalSettings()
        self.words, self.hang, self.tail = words, hang, tail
        self.loaded = False
        self.requests = []
        self.provider = LocalProvider(
            self.server, lambda: self.settings, lambda: 4096, httpx.MockTransport(self._handle)
        )

    async def _handle(self, request):
        path = request.url.path
        if not self.server.running:
            raise httpx.ConnectError("stopped")
        if path == "/api/ps":
            model = {"name": MODEL, "size": 2**30, "size_vram": 2**29}
            return httpx.Response(200, json={"models": [model] if self.loaded else []})
        self.requests.append((path, json.loads(request.content)))
        if path == "/api/generate":
            self.loaded = True
            return httpx.Response(200, json={"done": True})
        return httpx.Response(200, content=self._stream())

    async def _stream(self):
        if self.script:
            calls = [{"function": {"name": n, "arguments": a}} for n, a in self.script.pop(0)]
            message = {"role": "assistant", "content": "", "tool_calls": calls}
            yield json.dumps({"message": message, "done": False}).encode() + b"\n"
            yield json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n"
            return
        for word in self.words:
            yield json.dumps({"message": {"content": word}, "done": False}).encode() + b"\n"
            if self.hang:
                await self.server.stopped.wait()
                raise httpx.ReadError("stopped")
        yield (
            json.dumps(
                self.tail
                or {
                    "message": {"content": ""},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 5,
                    "eval_count": 20,
                    "eval_duration": 2_000_000_000,
                }
            ).encode()
            + b"\n"
        )
