from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.browser import register
from app.browser.link import BrowserLink
from app.config import app_home

log = logging.getLogger(__name__)
browser_router = APIRouter(prefix="/browser")
FOLDER = "browser"


async def start_browser_link(link: BrowserLink) -> None:
    """The app works without a browser, so nothing here may stop it."""
    try:
        folder = app_home() / FOLDER
        registered = register.is_set_up(folder)
        if registered:
            _connect(link)
        await link.start()
        if registered:
            register.register(folder)  # the relay may be new, or the registry was changed
    except (OSError, register.SetupError) as exc:
        log.warning("The browser connection is not complete: %s", exc)


def _connect(link: BrowserLink) -> None:
    link.set_up = True
    if not os.environ.get("PAI_DATA_DIR"):  # a test must not start the user's browser
        link.start_browser = register.start_brave


@browser_router.get("")
def status(request: Request) -> dict[str, Any]:
    link: BrowserLink = request.app.state.browser
    tools = request.app.state.settings.current.tools
    return {
        "enabled": tools.browser,
        "trusted_sites": tools.trusted_sites,
        "set_up": link.set_up,
        "connected": link.state is not None,
        "outdated": link.outdated,
        "all_sites": bool(link.state and link.state.get("all_sites")),
        "paused": bool(link.state and link.state.get("paused")),
        "extension": str(register.EXTENSION),
    }


@browser_router.post("/setup", status_code=204)
def set_up(request: Request) -> None:
    try:
        register.register(app_home() / FOLDER)
    except (OSError, register.SetupError) as exc:
        raise HTTPException(409, str(exc)) from exc
    _connect(request.app.state.browser)


@browser_router.delete("/setup", status_code=204)
def remove(request: Request) -> None:
    request.app.state.browser.disconnect()
    register.unregister(app_home() / FOLDER)
