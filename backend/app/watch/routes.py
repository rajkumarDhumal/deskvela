"""The page "What I learned", and the switches of watch mode."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.tools.runner import ToolService

SHOWN = 200
watch_router = APIRouter()


def _tools(request: Request) -> ToolService:
    return request.app.state.tools


def _wake(request: Request) -> None:
    """The sign on the screen changes at once."""
    state = request.app.state
    changed, state.changed = state.changed, type(state.changed)()
    changed.set()


@watch_router.get("/watch")
def seen(request: Request) -> dict[str, Any]:
    tools = _tools(request)
    settings = request.app.state.settings.current.watch
    since = datetime.now(UTC) - timedelta(days=settings.keep_days)
    entries = tools.watcher.store.since(since, SHOWN)
    return settings.model_dump() | {
        "state": tools.watcher.state,
        "sign": tools.watcher.sign,
        "seen": [{"id": e.id, "at": e.at, "text": e.text} for e in reversed(entries)],
    }


class Pause(BaseModel):
    minutes: int = Field(10, ge=0, le=720)  # 0: go on


@watch_router.post("/watch/pause", status_code=204)
async def pause(request: Request, body: Pause) -> Response:
    watcher, showing = _tools(request).watcher, _tools(request).showing
    if showing.active and body.minutes:  # the button on the sign ends that instead
        await showing.cancel()
    elif body.minutes:
        watcher.pause(body.minutes)
    else:
        watcher.resume()
    _wake(request)
    return Response(status_code=204)


@watch_router.delete("/watch", status_code=204)
def forget(request: Request, hours: float | None = None) -> None:
    _tools(request).watcher.forget(hours)


@watch_router.get("/learned")
def learned(request: Request) -> dict[str, Any]:
    tools = _tools(request)
    reviewed = tools.learning.reviewed_at
    return {
        "lessons": [asdict(lesson) for lesson in tools.lessons.all()],
        "learned": tools.learning.all(),
        "scores": [asdict(s) | {"first_time": s.first_time} for s in tools.learning.scores()],
        "tasks": [{"id": t.id, "name": t.name, "text": t.text} for t in tools.showing.all()],
        "reviewed_at": reviewed.isoformat() if reviewed else None,
    }


class Change(BaseModel):
    text: str = Field(min_length=3, max_length=160)
    prompt: str | None = Field(None, max_length=1500)


@watch_router.patch("/learned/{number}", status_code=204)
def change(request: Request, number: int, body: Change) -> None:
    if not _tools(request).learning.change(number, body.text, body.prompt):
        raise HTTPException(404, "This does not exist any more")


@watch_router.patch("/lessons/{number}", status_code=204)
def change_lesson(request: Request, number: int, body: Change) -> None:
    if not _tools(request).lessons.change(number, body.text):
        raise HTTPException(404, "This does not exist any more")


@watch_router.delete("/learned/{number}", status_code=204)
def delete(request: Request, number: int) -> None:
    if not _tools(request).learning.delete(number):
        raise HTTPException(404, "This does not exist any more")


@watch_router.delete("/shown/{number}", status_code=204)
def delete_shown(request: Request, number: int) -> None:
    if not _tools(request).showing.delete(number):
        raise HTTPException(404, "This does not exist any more")


@watch_router.delete("/learned", status_code=204)
def delete_all(request: Request) -> None:
    _tools(request).learning.delete()
