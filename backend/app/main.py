"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from app import __version__
from app.auth import TOOL_PATH, AccessMiddleware, AccessPolicy, authenticate
from app.browser.link import BrowserLink
from app.browser.routes import browser_router, start_browser_link
from app.chat import ChatService, chat_router
from app.cloud.claude_cli import ClaudeCli
from app.cloud.codex_cli import ChatGptCodex
from app.config import PROJECT_ROOT, Settings, SettingsStore, app_home, data_dir, link_file
from app.conversation import conversation_router
from app.db import Database
from app.developer import Developer
from app.idle import idle_router
from app.local.provider import LocalProvider
from app.local.routes import local_router
from app.local.server import OllamaServer
from app.logging_setup import configure_logging
from app.metrics import MetricsSampler
from app.night.routes import night_router
from app.night.shift import Shift
from app.tools import ToolService
from app.tools.improving import improving_router
from app.tools.lessons import lesson_router
from app.tools.memories import memory_router
from app.tools.morning import morning_router
from app.tools.names import names_router
from app.tools.reminders import reminder_router
from app.tools.routes import tools_router
from app.tools.speaks_up import speaks_up_router
from app.tools.tasks import task_router
from app.voice.compare import compare_router
from app.voice.routes import VoiceService, voice_router
from app.watch.daily import Daily
from app.watch.recall import recall_router
from app.watch.routes import watch_router

log = logging.getLogger(__name__)


def create_app(
    token: str, *, data: Path | None = None, dev: bool = False, port: int | None = None
) -> FastAPI:
    browser_file = link_file(data)
    data = data or data_dir()
    policy = AccessPolicy(token, dev)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = SettingsStore(PROJECT_ROOT / "config" / "default.toml", data / "settings.json")
        configure_logging(store.current.logging, data / "logs", token)
        for warning in store.warnings:
            log.warning(warning)
        app.state.settings = store
        app.state.db = Database(data / "personal_ai.db")
        app.state.metrics = MetricsSampler()
        app.state.policy = policy
        app.state.voice = VoiceService(app_home() / "voice", data)
        app.state.local = LocalProvider(
            OllamaServer(app_home(), data / "logs" / "ollama.log"),
            lambda: store.current.local,
            app.state.metrics.free_vram_mb,
        )
        app.state.cloud = ClaudeCli(lambda: store.current, data / "cloud")
        app.state.chatgpt = ChatGptCodex(lambda: store.current, data / "cloud")
        url = f"http://127.0.0.1:{port}{TOOL_PATH}" if port else None
        app.state.browser = BrowserLink(browser_file)
        await start_browser_link(app.state.browser)
        app.state.tools = ToolService(app.state.db, lambda: store.current, url, app.state.browser)
        app.state.tools.laptop.plans = lambda: {
            "Claude": app.state.cloud.allowance,
            "ChatGPT": app.state.chatgpt.allowance,
        }
        app.state.developer = Developer()
        app.state.tools.change_settings = partial(_change_settings, app)
        app.state.tools.hearing = lambda: app.state.voice.hearing
        policy.is_tool_token = app.state.tools.sessions.__contains__
        app.state.cloud.door = app.state.tools
        app.state.chat = ChatService(
            app.state.db,
            app.state.local,
            app.state.cloud,
            app.state.chatgpt,
            lambda: store.current,
            app.state.tools,
        )
        app.state.chat.practised = app.state.voice.practice.told
        app.state.tools.speaks_up.busy = lambda: app.state.chat.busy
        app.state.changed = asyncio.Event()
        app.state.daily = Daily(
            app.state.tools, app.state.chat, app.state.cloud, lambda: store.current
        )
        night = Shift(app.state.db, app.state.cloud, lambda: store.current, partial(_wake, app))
        app.state.tools.night = app.state.tools.morning.night = night
        night.go_on()
        background = [
            asyncio.create_task(app.state.tools.watcher.run()),
            asyncio.create_task(app.state.daily.run()),
        ]
        log.info("Backend %s started", __version__)
        try:
            yield
        finally:
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            await night.pause()
            await app.state.chat.stop()
            await app.state.tools.showing.cancel()
            await app.state.tools.laptop.close()
            await app.state.browser.stop()
            await app.state.cloud.stop()
            await app.state.chatgpt.stop()
            await app.state.local.close()
            await asyncio.to_thread(app.state.voice.close)
            app.state.db.close()
            log.info("Backend stopped")

    app = FastAPI(
        title="Personal AI",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # CORS is added last so that it is outermost and answers preflight requests itself.
    app.add_middleware(AccessMiddleware, policy=policy)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(policy.origins),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "database_version": app.state.db.version,
            "warnings": app.state.settings.warnings,
        }

    @app.get("/settings")
    def read_settings() -> dict[str, Any]:
        return app.state.settings.current.model_dump()

    @app.patch("/settings")
    async def change_settings(changes: dict[str, Any]) -> dict[str, Any]:
        try:
            return (await _change_settings(app, changes)).model_dump()
        except ValidationError as exc:
            problems = [
                {"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors()
            ]
            raise HTTPException(422, problems) from exc

    app.include_router(chat_router)
    app.include_router(idle_router)
    app.include_router(local_router)
    app.include_router(tools_router)
    app.include_router(voice_router)
    app.include_router(compare_router)
    app.include_router(browser_router)
    app.include_router(memory_router)
    app.include_router(lesson_router)
    app.include_router(task_router)
    app.include_router(names_router)
    app.include_router(improving_router)
    app.include_router(reminder_router)
    app.include_router(morning_router)
    app.include_router(conversation_router)
    app.include_router(watch_router)
    app.include_router(night_router)
    app.include_router(speaks_up_router)
    app.include_router(recall_router)

    @app.websocket("/events")
    async def events(socket: WebSocket) -> None:
        if not await authenticate(socket, policy):
            return
        await socket.send_json({"type": "ready", "version": __version__})
        sender = asyncio.create_task(_send_metrics(socket, app))
        try:
            while True:  # notices when the interface disconnects
                await socket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            sender.cancel()

    return app


async def _change_settings(app: FastAPI, changes: dict[str, Any]) -> Settings:
    """Raises ValidationError if they are not valid."""
    store = app.state.settings
    before = store.current
    updated = store.update(changes)
    app.state.tools.decline_unavailable()
    if before.chatgpt.delegate and not updated.chatgpt.delegate:
        await app.state.chat.stop_handover()
    if not updated.cloud.enabled or updated.routing.mode == "local":
        await app.state.cloud.stop()
    if not updated.chatgpt.enabled or updated.routing.mode == "local":
        await app.state.chatgpt.stop()
    mode = updated.routing.mode
    cloud_only = mode in ("cloud", "chatgpt") and mode != before.routing.mode
    if updated.local != before.local or cloud_only:
        # Runtime options only take effect on a fresh start. This also enforces the load gate,
        # and frees memory when the local model is not needed.
        await app.state.local.unload()
    # Wake every event stream so that the interface shows the change at once.
    _wake(app)
    return updated


def _wake(app: FastAPI) -> None:
    changed, app.state.changed = app.state.changed, asyncio.Event()
    changed.set()


async def _send_metrics(socket: WebSocket, app: FastAPI) -> None:
    try:
        while True:
            sample = await asyncio.to_thread(app.state.metrics.sample)
            local = await app.state.local.status()
            services = {"cloud": app.state.cloud.status(), "chatgpt": app.state.chatgpt.status()}
            # Windows may ask at any time after a step, for example when a launcher updates itself.
            sample["permission"] = await asyncio.to_thread(
                app.state.tools.laptop.waits_for_permission
            )
            if app.state.settings.current.tools.developer_mode:
                sample["developer"] = await app.state.developer.look()
            due = await asyncio.to_thread(app.state.tools.reminders.due)
            now = datetime.now().astimezone()
            sample["reminders"] = [r.shown(now) for r in due]
            sample["morning"] = await asyncio.to_thread(app.state.tools.morning.look)
            sample["watching"] = app.state.tools.showing.sign or app.state.tools.watcher.sign
            sample["speaks_up"] = await asyncio.to_thread(app.state.tools.speaks_up.look)
            sample["notice"] = app.state.tools.notice
            sample["check"] = await asyncio.to_thread(app.state.tools.due)
            await socket.send_json({"type": "metrics", **sample, "local": local, **services})
            interval = app.state.settings.current.monitoring.interval_seconds
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(app.state.changed.wait(), interval)
    except (WebSocketDisconnect, RuntimeError):
        return  # the socket closed between two samples
