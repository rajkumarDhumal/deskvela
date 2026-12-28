from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.desktop import programs, uia
from app.tools.pc import PC_TOOLS, STEPS
from app.tools.preferences import MAX_STEPS, Preference, Step, resolved
from app.tools.registry import ToolError
from app.tools.runner import Decision, Reserved, ToolService, ToolSession

tools_router = APIRouter()
KEEPALIVE_SECONDS = 10


class DecisionBody(BaseModel):
    decision: Decision


def _tools(request: Request) -> ToolService:
    return request.app.state.tools


@tools_router.get("/tools")
def status(request: Request) -> dict[str, Any]:
    everything = _tools(request).settings()
    settings = everything.tools
    usable = set(_tools(request).workspace().roots.values())
    return {
        "enabled": settings.enabled,
        "apps": settings.apps,
        "claude_code_news": settings.claude_code_news,
        "shared_view": settings.shared_view,
        "morning": settings.morning,
        "self_improvement": settings.self_improvement,
        "developer_mode": settings.developer_mode,
        "level": settings.level,
        "confirms_all": everything.asks_before_sending,
        "folders": [
            {"path": folder, "full_path": str(full), "usable": full.resolve() in usable}
            for folder in settings.folders
            for full in [Path(folder).expanduser()]
        ],
    }


@tools_router.get("/actions")
def actions(request: Request, limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
    return _tools(request).recent(limit)


@tools_router.post("/actions/{action_id}/decision", status_code=204)
async def decide(request: Request, action_id: str, body: DecisionBody) -> None:
    if not _tools(request).decide(action_id, body.decision):
        raise HTTPException(409, "This is no longer waiting for a decision")


# Preferences, as the user sees and changes them in the app. Models only have the tools for them.


class PreferenceBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    when_opened: bool
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)


def _shown(preference: Preference) -> dict[str, Any]:
    steps = [
        {"tool": tool, "arguments": given.model_dump(exclude_defaults=True)}
        for tool, given in preference.steps
    ]
    return {
        "id": preference.id,
        "name": preference.name,
        "when_opened": preference.when_opened,
        "text": preference.text,
        "steps": steps,
    }


@tools_router.get("/preferences")
def preferences(request: Request) -> dict[str, Any]:
    return {
        "preferences": [_shown(p) for p in _tools(request).preferences.all()],
        "tools": {tool.name: tool.spec.parameters for tool in PC_TOOLS if tool.name in STEPS},
    }


async def _save(request: Request, body: PreferenceBody, known: str | None) -> dict[str, Any]:
    tools = _tools(request)
    try:
        everything = await uia.on_worker(programs.catalogue)
        name, steps = await asyncio.to_thread(
            resolved, tools.workspace(), body.name, body.when_opened, body.steps, everything
        )
        saved = tools.preferences.save(name, body.when_opened, steps, known)
    except (ToolError, uia.Gone) as exc:
        raise HTTPException(422, str(exc)) from exc
    return _shown(saved)


@tools_router.post("/preferences")
async def add_preference(request: Request, body: PreferenceBody) -> dict[str, Any]:
    return await _save(request, body, None)


@tools_router.patch("/preferences/{preference_id}")
async def change_preference(
    request: Request, preference_id: str, body: PreferenceBody
) -> dict[str, Any]:
    if all(p.id != preference_id for p in _tools(request).preferences.all()):
        raise HTTPException(404, "This preference does not exist any more")
    return await _save(request, body, preference_id)


@tools_router.delete("/preferences/{preference_id}", status_code=204)
def delete_preference(request: Request, preference_id: str) -> None:
    if not _tools(request).preferences.delete(preference_id):
        raise HTTPException(404, "This preference does not exist any more")


# The Model Context Protocol, as far as Claude Code and Codex need it to call our tools. Access
# control has already checked that the token belongs to a running reply.


@tools_router.post("/mcp")
async def mcp(request: Request) -> Response:
    token = request.headers["authorization"].partition(" ")[2]
    session = _tools(request).sessions.get(token)
    message = await request.json()
    if session is None or not isinstance(message, dict):
        return Response(status_code=400)
    if "id" not in message:
        return Response(status_code=202)  # a notification
    parameters = message.get("params") or {}
    match message.get("method"):
        case "initialize":
            result = {
                "protocolVersion": parameters.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pc", "version": "1"},
            }
        case "ping":
            result = {}
        case "tools/list":
            result = {
                "tools": [
                    {"name": s.name, "description": s.description, "inputSchema": s.parameters}
                    for s in session.specs()
                ]
            }
        case "tools/call" if isinstance(session, Reserved):
            error = {"code": -32600, "message": "No reply is running"}
            return JSONResponse({"jsonrpc": "2.0", "id": message["id"], "error": error})
        case "tools/call":
            answer = _call(session, message["id"], parameters)
            return StreamingResponse(answer, media_type="text/event-stream")
        case _:
            error = {"code": -32601, "message": "Method not found"}
            return JSONResponse({"jsonrpc": "2.0", "id": message["id"], "error": error})
    return JSONResponse({"jsonrpc": "2.0", "id": message["id"], "result": result})


async def _call(
    session: ToolSession, message_id: Any, parameters: dict[str, Any]
) -> AsyncIterator[str]:
    """Answers when the tool is done. The user may take minutes to decide, so the connection is
    kept alive until then."""
    task = session.start(str(parameters.get("name")), parameters.get("arguments"))
    while not (await asyncio.wait({task}, timeout=KEEPALIVE_SECONDS))[0]:
        yield ": waiting\n\n"
    if task.cancelled():
        return
    outcome = task.result()
    content = [{"type": "text", "text": outcome.text}]
    if outcome.image:
        data = base64.b64encode(outcome.image).decode()
        content.append({"type": "image", "data": data, "mimeType": "image/png"})
    result = {"content": content, "isError": not outcome.ok}
    answer = {"jsonrpc": "2.0", "id": message_id, "result": result}
    yield f"event: message\ndata: {json.dumps(answer)}\n\n"
