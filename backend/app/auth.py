"""Access control for the local API: per-launch token, Host check and Origin check."""

from __future__ import annotations

import asyncio
import hmac
from collections.abc import Callable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocket, WebSocketDisconnect

APP_ORIGINS = frozenset({"http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"})
DEV_ORIGINS = frozenset({"http://localhost:5173", "http://127.0.0.1:5173"})
TOOL_PATH = "/mcp"
WS_AUTH_TIMEOUT_SECONDS = 5
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class AccessPolicy:
    def __init__(self, token: str, dev: bool = False) -> None:
        if len(token) < 32:
            raise ValueError("The access token must have at least 32 characters")
        self._token = token.encode()
        self.is_tool_token: Callable[[str], bool] = lambda token: False
        self.origins = APP_ORIGINS | DEV_ORIGINS if dev else APP_ORIGINS

    def token_ok(self, candidate: str | None, path: str = "") -> bool:
        if path == TOOL_PATH:
            # Claude Code gets a token that is good for the tools of one reply and nothing else.
            return candidate is not None and self.is_tool_token(candidate)
        return candidate is not None and hmac.compare_digest(candidate.encode(), self._token)

    def origin_ok(self, origin: str | None) -> bool:
        # Non-browser clients send no Origin; they still need the token.
        return origin is None or origin in self.origins

    @staticmethod
    def host_ok(host: str | None) -> bool:
        # Rejecting foreign Host values blocks DNS-rebinding attacks from web pages.
        try:
            return urlsplit(f"//{host or ''}").hostname in _LOCAL_HOSTS
        except ValueError:
            return False


class AccessMiddleware:
    """Guards every HTTP route. WebSockets get host and origin checks here and
    authenticate with their first message, because browsers cannot set headers on them."""

    def __init__(self, app: ASGIApp, policy: AccessPolicy) -> None:
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        allowed = self.policy.host_ok(headers.get("host")) and self.policy.origin_ok(
            headers.get("origin")
        )
        if scope["type"] == "websocket":
            if allowed:
                await self.app(scope, receive, send)
            else:
                await receive()
                await send({"type": "websocket.close", "code": 4403})
            return
        if not allowed:
            await JSONResponse({"detail": "Forbidden"}, 403)(scope, receive, send)
            return
        scheme, _, token = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not self.policy.token_ok(token, scope["path"]):
            await JSONResponse({"detail": "Unauthorized"}, 401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


async def authenticate(socket: WebSocket, policy: AccessPolicy) -> bool:
    """Accepts a WebSocket whose first message contains the token. Closes every other one."""
    await socket.accept()
    try:
        async with asyncio.timeout(WS_AUTH_TIMEOUT_SECONDS):
            first = await socket.receive_json()
    except (TimeoutError, ValueError, KeyError):
        await socket.close(4401)
        return False
    except WebSocketDisconnect:
        return False
    supplied = first.get("token") if isinstance(first, dict) else None
    if not isinstance(supplied, str) or not policy.token_ok(supplied):
        await socket.close(4401)
        return False
    return True
