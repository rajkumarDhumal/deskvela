"""Places inside programs that can be reached at once, with the links and commands that the programs
offer themselves. That is quicker and more certain than clicking through their windows."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from pydantic import Field

from app.desktop.programs import Program, plain
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, shorten, visible

_NO_WINDOW = subprocess.CREATE_NO_WINDOW


@dataclass(frozen=True)
class Spot:
    """A place in a program."""

    program: str
    name: str
    address: str
    arguments: str = ""  # with these, the address is a program


_STEAM = {
    "library": "open/games", "games": "open/games", "downloads": "open/downloads",
    "friends": "open/friends", "settings": "open/settings", "screenshots": "open/screenshots",
    "store": "store", "shop": "store",
}  # fmt: skip
_BRAVE = {"settings": "settings", "privacysettings": "settings/privacy",
          "searchsettings": "settings/search", "downloadsettings": "settings/downloads",
          "shieldsettings": "settings/shields"}  # fmt: skip
_CLAUDE = {
    "newchat": ("a new chat", "claude://claude.ai/new?surface=chat"),
    "newcodesession": ("a new Claude Code session", "claude://code/new"),
}
_FILLERS = re.compile(r"\b(the|my|a|page|tab|window|section|list|app|in|on|of|for|open)\b")
_GAME_PAGE = re.compile(
    r"(?:the )?steam page (?:of|for) (?P<a>.+)|(?P<b>.+?)(?:'s)? steam page|"
    r"(?P<c>.+?)(?:'s)? page (?:in|on) steam",
    re.IGNORECASE,
)
_LINE = re.compile(r"(?P<file>.+?)(?::| line )(?P<line>\d{1,6})(?::(?P<column>\d{1,4}))?")


def _program(name: str, everything: tuple[Program, ...]) -> Program | None:
    return next((p for p in everything if plain(p.name) == plain(name)), None)


def spot(what: str, everything: tuple[Program, ...]) -> Spot | None:
    """The place that is meant, such as “Steam downloads”. Only of programs that are installed."""
    if (found := _GAME_PAGE.fullmatch(what.strip())) and _program("Steam", everything):
        game = _program(next(filter(None, found.groups())), everything)
        number = re.search(r"rungameid/(\d+)", game.target) if game else None
        if game and number:
            address = f"steam://nav/games/details/{number.group(1)}"
            return Spot("Steam", f"the page of {game.name}", address)
        return None
    words = " ".join(_FILLERS.sub(" ", what.lower()).split())
    for name in ("steam", "claude", "brave"):
        if not re.search(rf"\b{name}\b", words) or not _program(name, everything):
            continue
        rest = plain(re.sub(rf"\b{name}\b", "", words, count=1).replace("browser", ""))
        if name == "steam" and rest in _STEAM:
            return Spot("Steam", rest, f"steam://{_STEAM[rest]}")
        if name == "claude" and rest in _CLAUDE:
            return Spot("Claude", *_CLAUDE[rest])
        if name == "brave" and rest in _BRAVE:
            exe = _program("Brave", everything)
            if exe and exe.exe:
                return Spot("Brave", _BRAVE[rest], exe.exe, f"brave://{_BRAVE[rest]}")
    return None


def line_of(what: str) -> tuple[str, int, int] | None:
    """The file, the line and the column in “runner.py:120” or “runner.py line 120”."""
    found = _LINE.fullmatch(what.strip())
    if not found or not Path(found["file"]).suffix[1:].isalnum():
        return None
    return found["file"], int(found["line"]), int(found["column"] or 1)


def editor_link(path: Path, line: int, column: int) -> str:
    return f"vscode://file/{quote(path.as_posix(), safe='/:')}:{line}:{column}"


# Spotify ----------------------------------------------------------------------------------------

SECONDS = 20
_URI = re.compile(r"spotify:(track|album|artist|playlist|show|episode):[A-Za-z0-9]{10,40}")
Kind = Literal["track", "album", "artist", "playlist", "show", "episode"]


class Spotify(Arguments):
    do: Literal["play", "search", "queue", "now_playing", "pause", "resume", "next", "previous"]
    what: str = Field(
        "", max_length=200, description="For play, search and queue: a name, or a spotify: address"
    )
    kind: Kind = "track"


def _command() -> str:
    """The command-line program that comes with Spotify."""
    path = Path(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps", "spotify_cli.exe")
    if not os.path.lexists(path):  # it is a link of a special kind
        raise ToolError(
            "This Spotify cannot be controlled directly. Use sound with media to pause or skip."
        )
    return str(path)


async def _spotify(*arguments: str) -> str:
    process = await asyncio.create_subprocess_exec(
        _command(), *arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=_NO_WINDOW,
    )  # fmt: skip
    try:
        async with asyncio.timeout(SECONDS):
            output, problem = await process.communicate()
    except (TimeoutError, asyncio.CancelledError) as exc:
        process.kill()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise ToolError("Spotify did not answer. It is unknown whether this happened.") from exc
    text = output.decode("utf-8", "replace").strip()
    if process.returncode:
        reason = shorten(problem.decode("utf-8", "replace").strip() or text, 300)
        raise ToolError(
            f"Spotify could not do this: {visible(reason)} If it is not open, open it first."
        )
    return text


def _entries(found: Any) -> Iterator[dict[str, Any]]:
    """Everything with an address, however deep it is."""
    if isinstance(found, dict):
        if _URI.fullmatch(str(found.get("uri", ""))):
            yield found
        for value in found.values():
            yield from _entries(value)
    elif isinstance(found, list):
        for value in found:
            yield from _entries(value)


def results(text: str, kind: str) -> list[tuple[str, str]]:
    """The address and the name of what was found, of this kind only."""
    try:
        entries = [(e["uri"], str(e.get("name") or e.get("title") or "")) for e in
                   _entries(json.loads(text))]  # fmt: skip
    except ValueError:
        entries = [(m.group(), " ".join(line.replace(m.group(), "").split()))
                   for line in text.splitlines() if (m := _URI.search(line))]  # fmt: skip
    fitting = [(uri, name) for uri, name in entries if uri.split(":")[1] == kind]
    return list(dict.fromkeys(fitting))


async def _find(what: str, kind: str) -> list[tuple[str, str]]:
    if what.startswith("-"):
        raise ToolError("Give the name of the music.")
    text = await _spotify("search", what, "--type", kind, "--limit", "5", "--format", "json")
    if found := results(text, kind):
        return found
    raise ToolError(f"Spotify found no {kind} called {visible(what)}.")


def spotify(context: Context, given: Spotify) -> Action:
    what = given.what.strip()
    if given.do in ("play", "search", "queue") and not what:
        if given.do != "play":
            raise ToolError("Say what to look for.")
        given = given.model_copy(update={"do": "resume"})

    async def run() -> Output | str:
        if given.do == "now_playing":
            return await _spotify("now-playing") or "Nothing is playing."
        if given.do in ("pause", "resume", "next", "previous"):
            await _spotify(given.do)
            return f"Done. Now: {await _spotify('now-playing') or 'nothing'}"
        if given.do == "search":
            found = await _find(what, given.kind)
            return "\n".join(f"{visible(name)} ({uri})" for uri, name in found)
        uri, name = (what, "") if _URI.fullmatch(what) else (await _find(what, given.kind))[0]
        if given.do == "queue":
            await _spotify("queue", "add", uri)
            return f"Added to the queue: {visible(name) or uri}"
        await _spotify("play", uri)
        await asyncio.sleep(1)
        now = await _spotify("now-playing")
        return f"Started: {visible(name) or uri}. Spotify says it plays now: {visible(now)}"

    says = {"play": f"Play {what} on Spotify", "search": f"Search Spotify for {what}",
            "queue": f"Add {what} to the Spotify queue",
            "now_playing": "Ask Spotify what is playing"}  # fmt: skip
    return Action(says.get(given.do, f"Spotify: {given.do}"), run, free=True)


SPOTIFY_TOOL = Tool(
    "spotify",
    "Plays, searches and queues music in the Spotify app directly, without its window.",
    Spotify,
    "pc",
    spotify,
)
