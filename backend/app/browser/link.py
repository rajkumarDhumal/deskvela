"""The connection to our extension in the browser. The browser starts the relay
(desktop/src/bin/personal-ai-relay.rs), and the relay calls this app."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import itertools
import json
import logging
import os
import re
import secrets
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT

log = logging.getLogger(__name__)
EXTENSION = PROJECT_ROOT / "extension"
MAX_FRAME = 8_000_000
KEY_SECONDS = 2
START_SECONDS = 15
PATIENCE_SECONDS = 3  # the relay looks for the app every 2 seconds
CALL_SECONDS = 30  # longer than the extension waits for a page


LATE = "The browser did not answer in time. It is unknown whether this step happened."


STEPS = ("look", "act", "move")
STEPS_SINCE = (0, 2)  # the version of the extension that has these. Raise it if they change
RELOAD_SECONDS = 10  # the extension is back after one or two
OUTDATED = (
    "Brave still runs an old version of the extension, which cannot click or type. The user has to "
    "close Brave completely and open it again, or click the round arrow on “Personal AI” in "
    "brave://extensions. Do not try again before that."
)


@functools.cache
def extension_version() -> str:
    return str(json.loads((EXTENSION / "manifest.json").read_text("utf-8"))["version"])


def _number(version: Any) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(version)))


class BrowserError(Exception):
    """A problem to report to the model and the user as it is."""


class BrowserLink:
    """One browser at a time. `file` tells the relay how to reach this app."""

    def __init__(self, file: Path) -> None:
        self.file = file
        self.state: dict[str, Any] | None = None  # what the extension said about itself
        self.set_up = False  # whether the browser knows the relay
        # Starts the browser. False if it is running already.
        self.start_browser: Callable[[], bool] | None = None
        self.numbers = 1  # the next number for a link. Never reused while the app runs
        self._relay_key, self._app_key = secrets.token_hex(32), secrets.token_hex(32)
        self._server: asyncio.Server | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._ids = itertools.count(1)
        self._open: dict[int, asyncio.Future[Any]] = {}
        self._connected = asyncio.Event()
        self._reloading = False
        self._reloaded = False  # once is enough: a second time would bring the same version
        self._handlers: set[asyncio.Task[None]] = set()

    @property
    def outdated(self) -> bool:
        """Whether the browser runs an extension that is too old to click and type."""
        return self.state is not None and _number(self.state.get("version")) < STEPS_SINCE

    @property
    def available(self) -> bool:
        return self.set_up

    @property
    def connected(self) -> bool:
        return self.state is not None and self._writer is not None

    async def at_once(self, command: str, seconds: float) -> Any:
        """Without waiting for a browser that is not there."""
        return await self._call(command, seconds)

    def disconnect(self) -> None:
        """The user does not want the connection any more."""
        self.set_up, self.start_browser = False, None
        if self._writer:
            self._writer.close()
            self._disconnected()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        text = json.dumps({"port": port, "relay": self._relay_key, "app": self._app_key})
        self.file.parent.mkdir(parents=True, exist_ok=True)
        # The relay must never see half a file.
        part = self.file.with_suffix(f".{os.getpid()}.tmp")
        part.write_text(text, "utf-8")
        part.replace(self.file)

    async def stop(self) -> None:
        with contextlib.suppress(OSError):
            if self._relay_key in self.file.read_text("utf-8"):  # not that of a newer start
                self.file.unlink()
        if self._server:
            self._server.close()
        for task in list(self._handlers):
            task.cancel()
        await asyncio.gather(*self._handlers, return_exceptions=True)

    # Connection -------------------------------------------------------------------------

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task  # noqa: S101
        self._handlers.add(task)
        try:
            await self._serve(reader, writer)
        except (OSError, EOFError, ValueError, TimeoutError):
            pass  # not the relay, or it ended
        except asyncio.CancelledError:
            pass  # the app closes
        finally:
            self._handlers.discard(task)
            if self._writer is writer:
                self._disconnected()
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # Any program or web page can call this port. Only the relay knows the key.
        async with asyncio.timeout(KEY_SECONDS):
            key = await reader.readexactly(len(self._relay_key))
        if not secrets.compare_digest(key, self._relay_key.encode()) or not self.set_up:
            return
        writer.write(self._app_key.encode())
        if self._writer:  # the extension is installed in another profile too
            self._send(writer, {"busy": True})
            await writer.drain()
            return
        self._writer = writer
        hello = asyncio.create_task(self._hello())
        try:
            while True:
                (length,) = struct.unpack("<I", await reader.readexactly(4))
                if length > MAX_FRAME:
                    raise ValueError("The message is too long")
                self._received(json.loads(await reader.readexactly(length)))
        finally:
            hello.cancel()

    async def _hello(self) -> None:
        try:
            state = await self._call("hello", 10)
            if state.get("reloads") and state.get("version") != extension_version():
                await self._reload(state)
        except BrowserError as exc:
            log.warning("The browser extension did not introduce itself: %s", exc)
            return
        self._reloading = False
        self.state = state
        self._connected.set()
        log.info("The browser is connected, extension %s", self.state.get("version"))

    async def _reload(self, state: dict[str, Any]) -> None:
        """Has the extension load its new version from the disk. That ends this connection, and
        with it this task. If it does not, the old version goes on."""
        if self._reloaded:
            return
        self._reloading = self._reloaded = True
        log.info("The extension %s loads version %s", state.get("version"), extension_version())
        with contextlib.suppress(BrowserError):
            await self._call("reload", 5)
            await asyncio.sleep(RELOAD_SECONDS)

    def _disconnected(self) -> None:
        self._writer, self.state = None, None
        self._connected.clear()
        waiting, self._open = self._open, {}
        for answer in waiting.values():
            if not answer.done():
                answer.set_exception(BrowserError("The browser was closed during this step."))
                answer.exception()  # it may be that nobody waits any more

    def _received(self, message: Any) -> None:
        if not isinstance(message, dict):
            raise ValueError("Not a message")
        if message.get("event") == "state" and self.state is not None:
            self.state = {name: value for name, value in message.items() if name != "event"}
            return
        answer = self._open.get(message.get("id", 0))
        if answer is None or answer.done():
            return
        if "error" in message:
            answer.set_exception(BrowserError(str(message["error"])[:500]))
        else:
            answer.set_result(message.get("ok"))

    @staticmethod
    def _send(writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
        body = json.dumps(message).encode()
        writer.write(struct.pack("<I", len(body)) + body)

    # Commands ---------------------------------------------------------------------------

    async def call(self, command: str, *, late: str = LATE, **arguments: Any) -> Any:
        """Starts the browser if necessary. Stopping the task also stops the step, as long as it
        has not happened. `late` is the error if there is no answer in time."""
        if not self._connected.is_set():
            await self._wait_for_browser()
        if command in STEPS and self.outdated:
            raise BrowserError(OUTDATED)
        return await self._call(command, CALL_SECONDS, late, **arguments)

    async def _wait_for_browser(self) -> None:
        if not self.start_browser:
            raise BrowserError("The browser is not open, or the extension is not installed in it.")
        if await self._connects(START_SECONDS if self._reloading else PATIENCE_SECONDS):
            return
        # A second start would only open another window.
        started = await asyncio.to_thread(self.start_browser)
        if not started or not await self._connects(START_SECONDS):
            raise BrowserError(
                "Brave did not connect. The user has to check that the Personal AI extension is "
                "installed and turned on in Brave. Do not try again before that."
            )

    async def _connects(self, seconds: float) -> bool:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._connected.wait()
        return self._connected.is_set()

    async def _call(self, command: str, seconds: float, late: str = LATE, **arguments: Any) -> Any:
        writer = self._writer
        if writer is None:
            raise BrowserError("The browser is not connected.")
        number = next(self._ids)
        answer = self._open[number] = asyncio.get_running_loop().create_future()
        try:
            self._send(writer, {"id": number, "cmd": command, **arguments})
            async with asyncio.timeout(seconds):
                return await answer
        except TimeoutError:
            self._cancel(writer, number)
            raise BrowserError(late) from None
        except asyncio.CancelledError:
            self._cancel(writer, number)
            raise
        finally:
            self._open.pop(number, None)

    def _cancel(self, writer: asyncio.StreamWriter, number: int) -> None:
        if self._writer is writer:
            self._send(writer, {"cancel": number})
