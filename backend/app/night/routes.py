"""The page "Night shift"."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from app.night.copy import NightProblem
from app.night.shift import Shift, projects
from app.providers.base import ProviderError

night_router = APIRouter()


def _shift(request: Request) -> Shift:
    return request.app.state.tools.night


@night_router.get("/night")
def show(request: Request) -> dict[str, Any]:
    shift = _shift(request)
    return {
        "running": shift.running,
        "waits": shift.waits,
        "ended": shift.ended,
        "projects": list(projects()),
        "items": [
            {"id": i.id, "text": i.text, "project": i.project, "state": i.state, "note": i.note,
             "asks": i.asks, "tests": i.tests}
            for i in shift.items()
        ],
        "offers": [
            asdict(offer) | {"project": offer.project.name} for offer in shift.offers()
        ],
    }  # fmt: skip


class NewItem(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]
    project: str


class TakeOver(BaseModel):
    project: str
    now: str = Field(pattern=r"^[0-9a-f]{40,64}$")  # what the user saw
    onto: str = Field(pattern=r"^[0-9a-f]{40,64}$")


@night_router.post("/night/items", status_code=204)
def add(request: Request, body: NewItem) -> Response:
    folder = projects().get(body.project)
    if folder is None:
        raise HTTPException(404, "There is no such project.")
    try:
        _shift(request).add([body.text], folder)
    except NightProblem as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)


@night_router.delete("/night/items/{number}", status_code=204)
async def remove(request: Request, number: int) -> Response:
    try:
        if not await _shift(request).remove(number):
            raise HTTPException(404, "This item is not on the list any more.")
    except NightProblem as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)


@night_router.post("/night/start", status_code=204)
async def start(request: Request) -> Response:
    try:
        _shift(request).start()
    except (NightProblem, ProviderError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)


@night_router.post("/night/stop", status_code=204)
async def stop(request: Request) -> Response:
    await _shift(request).stop()
    return Response(status_code=204)


@night_router.post("/night/take-over", status_code=204)
async def take_over(request: Request, body: TakeOver) -> Response:
    shift = _shift(request)
    offers = await asyncio.to_thread(shift.offers)
    seen = (body.project, body.now, body.onto)
    offer = next((o for o in offers if (o.project.name, o.now, o.onto) == seen), None)
    if offer is None:
        raise HTTPException(409, "Something changed meanwhile. Look at the list again.")
    try:
        await asyncio.to_thread(shift.take_over, offer)
    except NightProblem as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)
