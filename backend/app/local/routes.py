from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.local.provider import LoadingBlocked, LocalProvider, LowMemory
from app.providers.base import ProviderError

local_router = APIRouter(prefix="/local")


class LoadRequest(BaseModel):
    force: bool = False  # load even when little RAM is free


def _provider(request: Request) -> LocalProvider:
    return request.app.state.local


@local_router.get("")
async def status(request: Request) -> dict[str, Any]:
    provider = _provider(request)
    return await provider.status() | {"installed": provider.installed()}


@local_router.post("/load")
async def load(request: Request, body: LoadRequest) -> dict[str, Any]:
    provider = _provider(request)
    try:
        await provider.load(force=body.force)
    except LoadingBlocked as exc:
        raise HTTPException(409, {"code": "blocked", "message": str(exc)}) from exc
    except LowMemory as exc:
        raise HTTPException(409, {"code": "low_memory", "message": str(exc)}) from exc
    except ProviderError as exc:
        raise HTTPException(502, {"code": "failed", "message": str(exc)}) from exc
    return await provider.status()


@local_router.post("/unload")
async def unload(request: Request) -> dict[str, Any]:
    provider = _provider(request)
    await provider.unload()
    return await provider.status()
