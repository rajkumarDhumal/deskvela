"""Tools that control the laptop: opening things, windows, sound, screens, settings and power. The
rules in pc_rules.py decide which steps need no question. Nothing here reads what a window or a file
contains, and no result holds the title of a window."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psutil
from pydantic import Field, field_validator

from app.browser.sites import Address, AddressError, leads_home
from app.browser.sites import parse as parse_address
from app.desktop import programs, screens, sound, system, uia, usage, win32
from app.desktop.language import is_english
from app.desktop.laptop import Laptop, Wish, bring_forward, fulfil
from app.desktop.programs import Program, plain
from app.desktop.screens import Mode, Place, Screen
from app.desktop.sound import Media
from app.desktop.system import SETTINGS_PAGES, Power
from app.desktop.win32 import Window
from app.tools import direct
from app.tools.apps import find_any_window, is_browser, is_terminal
from app.tools.paths import Workspace, walk
from app.tools.pc_rules import (
    ADDRESS_CARRIES,
    Important,
    looks_like_file,
    names_of_controls,
    runs_files,
    why_ask_before_closing,
    why_ask_before_file,
    why_ask_before_program,
    why_ask_before_switch,
    why_ask_before_website,
)
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten, visible
from app.voice.answers import SEND

SEARCH_SECONDS = 6
MOST_PROGRAMS = 5  # how many are told for each kind of use
# How long to wait for the window of a file: longer if it has to be arranged.
FILE_SECONDS, FILE_ARRANGED_SECONDS = 2, 8
SPOT_SECONDS = 4  # until a new window; mostly the program shows it in the one it has
_SCREEN = "laptop, monitor, other, or part of its name"
_PLAN_WINDOWS = {"five_hour": "5-hour", "seven_day": "weekly", "thirty_day": "monthly"}
NAME_CHARS = 80  # these texts are shown in questions, so there is no room for a story


class _OnScreen(Arguments):
    screen: str = Field("", max_length=40, pattern=r"^[^.!?:;\n]*$", description=_SCREEN)

    @field_validator("screen")
    @classmethod
    def _short(cls, screen: str) -> str:
        """ "The laptop screen" is the same as "laptop"."""
        short = re.sub(r"^(the|my)\s+|\s+(screen|display)$", "", screen.strip(), flags=re.I)
        return short.lower() if short.lower() in ("laptop", "monitor", "other") else short


class Open(_OnScreen):
    what: str = Field(
        min_length=1, max_length=2000,
        description="Program or game as in the Start menu, folder or file such as "
        "Downloads/report.pdf, or web address. Also places: Steam downloads, library or friends, "
        "the Steam page of a game, Claude new chat, Brave settings, or runner.py:120 for a line",
    )  # fmt: skip
    using: str = Field(
        "", max_length=NAME_CHARS, description="Program to open a file, folder or website with"
    )
    place: Place | None = None
    volume: int | None = Field(None, ge=0, le=100, description="Of this program only")
    new_window: bool = Field(False, description="Even if it is open already")


class ArrangeWindow(_OnScreen):
    window: str = Field(
        max_length=NAME_CHARS, description="Program, number from list_windows, current, or all"
    )
    to: Place | Literal["minimized", "restored", "front"] | None = Field(
        None, description="Leave out to only move it to a screen. left, right: half of the screen"
    )
    width: int | None = Field(None, ge=10, le=100, description="Percent of the screen")
    height: int | None = Field(None, ge=10, le=100, description="Percent of the screen")


class CloseWindow(Arguments):
    window: str = Field(
        max_length=NAME_CHARS, description="Program, number from list_windows, or current"
    )


class ControlSound(Arguments):
    volume: int | None = Field(None, ge=0, le=100)
    change: int | None = Field(None, ge=-100, le=100, description="Louder or quieter by this much")
    mute: bool | None = None
    program: str = Field(
        "", max_length=NAME_CHARS, description="Only this program. Empty: everything"
    )
    output: str = Field(
        "", max_length=NAME_CHARS, description="Where sound comes out, such as headphones"
    )
    media: Media | None = None


class ControlScreens(_OnScreen):
    brightness: int | None = Field(None, ge=0, le=100)
    change: int | None = Field(None, ge=-100, le=100, description="Brighter or darker by this much")
    screen: str = Field("", description=f"For the brightness: {_SCREEN}")
    mode: Mode | None = None


class ChangeSetting(Arguments):
    dark_mode: bool | None = None
    bluetooth: bool | None = None
    wifi: bool | None = None
    page: str = Field(
        "", max_length=NAME_CHARS, description="Only opens this settings page, such as night light"
    )


class PowerOff(Arguments):
    what: Power


class LaptopStatus(Arguments):
    program: str = Field(
        "", max_length=NAME_CHARS, description="Only tell whether this one runs and plays something"
    )
    usage: bool = Field(
        False, description="Which programs use the most processor, memory, disk and graphics card"
    )


async def _worker[T](work: Callable[..., T], *arguments: Any) -> T:
    try:
        return await uia.on_worker(work, *arguments)
    except (uia.Gone, win32.InputRefused) as exc:
        raise ToolError(str(exc)) from exc


async def _thread[T](work: Callable[..., T], *arguments: Any) -> T:
    try:
        return await asyncio.to_thread(work, *arguments)
    except (uia.Gone, win32.InputRefused) as exc:
        raise ToolError(str(exc)) from exc


async def _window(context: Context, wanted: str) -> Window:
    if not programs.known():
        await _worker(programs.catalogue)
    return await _thread(find_any_window, context.desktop, wanted)


async def _reported[T](work: Awaitable[T]) -> T:
    try:
        return await work
    except (uia.Gone, win32.InputRefused) as exc:
        raise ToolError(str(exc)) from exc
    except OSError as exc:
        raise ToolError("Windows refused this.") from exc


# What a step is called, for questions, the log and saved preferences ------------------------------

_PLACES = {
    "maximized": "maximized", "left": "in the left half", "right": "in the right half",
    "top": "in the top half", "bottom": "in the bottom half", "top_left": "at the top left",
    "top_right": "at the top right", "bottom_left": "at the bottom left",
    "bottom_right": "at the bottom right", "center": "in the center",
}  # fmt: skip


def _on(screen: str) -> str:
    if not screen:
        return ""
    simple = {"laptop": "the laptop screen", "monitor": "the monitor", "other": "the other screen"}
    return f" on {simple.get(screen.lower(), f'the screen “{screen}”')}"


def say_open(given: Open, name: str = "") -> str:
    text = f"Open {name or given.what}"
    text += f" with {given.using}" if given.using else ""
    text += _on(given.screen)
    text += f", {_PLACES[given.place]}" if given.place else ""
    text += f", at {given.volume}% volume" if given.volume is not None else ""
    return text + (", in a new window" if given.new_window else "")


def say_arrange(given: ArrangeWindow, name: str = "") -> str:
    name = name or {"current": "the current window", "all": "all windows"}.get(
        given.window.lower(), given.window
    )
    size = [f"{n}% {side}" for n, side in ((given.width, "wide"), (given.height, "high")) if n]
    if given.to == "minimized":
        return f"Minimize {name}"
    if given.to == "front":
        text = f"Bring {name} to the front{_on(given.screen)}"
    elif given.to == "restored":
        text = f"Restore {name}{_on(given.screen)}"
    else:
        text = f"Put {name}{_on(given.screen)}" if given.to or given.screen else f"Resize {name}"
        text += f" {_PLACES[given.to]}" if given.to else ""
    return text + (f", {' and '.join(size)}" if size else "")


def say_close(given: CloseWindow, name: str = "") -> str:
    return f"Close {name or given.window}"


def say_sound(given: ControlSound) -> str:
    of = f" of {given.program}" if given.program else ""
    parts = []
    if given.output:
        parts.append(f"play sound through {given.output}")
    if given.volume is not None:
        parts.append(f"set the volume{of} to {given.volume}%")
    if given.change is not None:
        louder = "up" if given.change > 0 else "down"
        parts.append(f"turn the volume{of} {louder} by {abs(given.change)}%")
    if given.mute is not None:
        parts.append(f"{'mute' if given.mute else 'unmute'} {given.program or 'the sound'}")
    if given.media:
        what = {"next": "skip to the next", "previous": "go back to the previous"}
        parts.append(what.get(given.media, f"{given.media} the media") + of)
    return _sentence(parts)


def say_screens(given: ControlScreens) -> str:
    parts = []
    names = {
        "extend": "extend to both screens",
        "duplicate": "show the same on both screens",
        "laptop_only": "use only the laptop screen",
        "monitor_only": "use only the monitor",
    }
    if given.mode:
        parts.append(names[given.mode])
    where = _on(given.screen).replace(" on ", " of ")
    if given.brightness is not None:
        parts.append(f"set the brightness{where} to {given.brightness}%")
    if given.change is not None:
        parts.append(f"change the brightness{where} by {given.change}%")
    return _sentence(parts)


def say_setting(given: ChangeSetting) -> str:
    names = {"dark_mode": "dark mode", "bluetooth": "Bluetooth", "wifi": "Wi-Fi"}
    parts = [
        f"turn {name} {'on' if getattr(given, key) else 'off'}"
        for key, name in names.items()
        if getattr(given, key) is not None
    ]
    if given.page:
        parts.append(f"open the settings page {given.page}")
    return _sentence(parts)


def say_power(given: PowerOff) -> str:
    return {
        "lock": "Lock the laptop", "sleep": "Put the laptop to sleep",
        "sign_out": "Sign out of Windows", "restart": "Restart the laptop",
        "shut_down": "Shut down the laptop",
    }[given.what]  # fmt: skip


def _sentence(parts: list[str]) -> str:
    text = " and ".join(parts)
    return text[:1].upper() + text[1:]


# Opening ------------------------------------------------------------------------------------------


def _roots(workspace: Workspace) -> dict[str, Path]:
    return system.known_folders() | {name.lower(): path for name, path in workspace.roots.items()}


def _shown(workspace: Workspace, path: Path) -> str:
    """Without the name of the Windows user, because the model sees it."""
    for name, root in _roots(workspace).items():
        if path == root:
            return path.name
        if path.is_relative_to(root):
            return "/".join([name.capitalize(), *path.relative_to(root).parts])
    return path.name or str(path)


def _path(workspace: Workspace, text: str) -> Path | None:
    """A file or folder that was named by its place. Shares on other computers are never used: just
    asking for one sends the user's sign-in there."""
    text = text.strip().strip("\"'").replace("/", "\\")
    if text.startswith("\\\\") or re.match(r"[a-z]:(?!\\)", text, re.IGNORECASE):
        raise ToolError("Only files and folders on this laptop can be opened.")
    parts = [part for part in re.sub(r"^[a-z]:\\", "", text, flags=re.I).split("\\") if part]
    if any(":" in part or part != part.rstrip(". ") for part in parts if part != ".."):
        return None
    if re.match(r"[a-z]:\\", text, re.IGNORECASE):
        found = Path(text)
    else:
        root = _roots(workspace).get(parts[0].lower().removeprefix("my ")) if parts else None
        if root is None:
            return None
        found = root.joinpath(*parts[1:])
    if not found.exists():
        return None
    found = found.resolve()  # a link counts as what it leads to
    if str(found).startswith("\\\\"):
        raise ToolError("Only files and folders on this laptop can be opened.")
    return found


def _search(workspace: Workspace, name: str) -> list[Path]:
    """Files with this name in the user's own folders."""
    wanted, end = plain(name), time.monotonic() + SEARCH_SECONDS
    exact, close = {}, {}
    for root in dict.fromkeys(_roots(workspace).values()):
        for path in walk(root):
            if time.monotonic() > end:
                break
            stem, whole = plain(path.stem), plain(path.name)
            if wanted in (stem, whole):
                exact[path] = None
            elif len(wanted) > 3 and wanted in whole:
                close[path] = None
    return list(exact or close)


def _find_program(
    name: str, everything: tuple[Program, ...], context: Context | None = None
) -> Program:
    """With a context, names that were misheard before are understood, and new ones are noted."""
    found = programs.matching(name, everything)
    names = context.names if context else None
    if not found and names and (meant := names.meant(name)):
        found = _programs_called(meant, everything)
    if len(found) == 1:
        return found[0]
    if found:
        names = ", ".join(sorted(p.name for p in found)[:15])
        raise ToolError(f"Several programs match: {names}. Use the exact name.")
    hint = programs.similar(name, everything)
    if context and names:
        names.missed(context.conversation_id, context.question_id, name, context.asked, hint)
    raise ToolError(
        f"No program, file or folder called {name} was found. It may have been misheard."
        + (
            f" Similar: {', '.join(hint)}. Ask in one short question if they mean the likeliest."
            if hint
            else " Ask which program they mean."
        )
    )


def _site(text: str) -> Address | None:
    if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I) and not re.match("https?:", text, re.I):
        raise ToolError("Only web pages can be opened by their address, with https:// or http://.")
    host = re.sub(r"^https?://", "", text.strip(), flags=re.IGNORECASE)
    if "://" not in text and "/" not in text and looks_like_file(text):
        return None
    if "://" not in text and not re.match(
        r"[\w-]+(\.[\w-]+)*\.[a-z]{2,}(:\d+)?([/?#]|$)", host, re.I
    ):
        return None
    try:
        return parse_address(text)
    except AddressError as exc:
        raise ToolError(str(exc)) from exc


# What people call by its name only. A program with that name comes first.
_SITES = {
    "amazon": "amazon.in", "chatgpt": "chatgpt.com", "claude": "claude.ai",
    "facebook": "facebook.com", "github": "github.com", "gmail": "mail.google.com",
    "google": "google.com", "googlecalendar": "calendar.google.com",
    "googledocs": "docs.google.com", "googledrive": "drive.google.com",
    "googlemaps": "maps.google.com", "googlemeet": "meet.google.com",
    "googletranslate": "translate.google.com", "grok": "grok.com", "gemini": "gemini.google.com",
    "instagram": "instagram.com", "linkedin": "linkedin.com", "netflix": "netflix.com",
    "outlook": "outlook.com", "perplexity": "perplexity.ai", "pinterest": "pinterest.com",
    "primevideo": "primevideo.com", "reddit": "reddit.com", "spotify": "open.spotify.com",
    "stackoverflow": "stackoverflow.com", "twitch": "twitch.tv", "twitter": "x.com",
    "whatsapp": "web.whatsapp.com", "whatsappweb": "web.whatsapp.com",
    "wikipedia": "wikipedia.org", "youtube": "youtube.com", "youtubemusic": "music.youtube.com",
}  # fmt: skip


def _site_called(name: str) -> Address | None:
    address = _SITES.get(re.sub(r"(website|site|page|com)$", "", plain(name)))
    return parse_address(address) if address else None


def is_address(text: str) -> bool:
    try:
        return _site(text) is not None
    except ToolError:
        return True  # it looks like one that is not allowed


def target_of(workspace: Workspace, what: str, everything: tuple[Program, ...]) -> str:
    """What a saved step opens: the real name of a program, or the file or address as it is."""
    what = what.strip()
    if direct.spot(what, everything):
        return what
    if not _programs_called(what, everything):
        if "://" not in what and _path(workspace, what):
            return what
        if _site(what):
            return what
    try:
        return _find_program(what, everything).name
    except ToolError as exc:
        hint = " Use the address of a website, or the folder and name of a file."
        raise ToolError(f"{exc}{hint}") from exc


def _programs_called(what: str, everything: tuple[Program, ...]) -> list[Program]:
    """What looks like an address only means a program with exactly this name: x.com is no game."""
    found = programs.matching(what, everything)
    if is_address(what):
        return [p for p in found if plain(p.name) == plain(what)]
    return found


async def open_anything(context: Context, given: Open) -> Action:
    what = given.what.strip()
    everything = await _worker(programs.catalogue)
    if not given.using and (place := direct.spot(what, everything)):
        return _open_spot(context, given, place, everything)
    if at := direct.line_of(what):
        file = await _thread(_path, context.workspace, at[0]) or await _only_file(context, at[0])
        editor = next((p for p in everything if plain(p.name) == "visualstudiocode"), None)
        if file and file.is_file() and editor:
            name = f"{_shown(context.workspace, file)}, line {at[1]}"
            link = direct.editor_link(file, *at[1:])
            place = direct.Spot(editor.name, name, link)
            return _open_spot(context, given, place, everything)
    has_address = "://" in what or what.lower().startswith("www.")
    path = None if has_address else await _thread(_path, context.workspace, what)
    exact = [] if has_address or path else _programs_called(what, everything)
    if not (has_address or path or exact) and context.names:
        exact = _programs_called(context.names.meant(what) or "", everything)
    if path is None and len(exact) != 1:
        looks_like_file = Path(what).suffix[1:].isalnum() and not has_address
        site = None
        if looks_like_file and "/" not in what and "\\" not in what:
            path = await _only_file(context, what)
        if path is None:
            site = _site(what)
        if site:
            return await _open_site(context, given, site, everything)
        nothing = not exact and not programs.matching(what, everything)
        if path is None and nothing and (site := _site_called(what)):
            return await _open_site(context, given, site, everything)
        if path is None and not exact:
            path = await _only_file(context, what)
    if path:
        return _open_path(context, given, path, everything)
    if given.using:
        raise ToolError("“using” is only for files, folders and websites.")
    program = exact[0] if len(exact) == 1 else _find_program(what, everything, context)
    return _open_program(context, given, program)


async def _only_file(context: Context, name: str) -> Path | None:
    found = await _thread(_search, context.workspace, name)
    if len(found) > 1:
        # Their names can be private, so the model only learns where they are.
        places = sorted({_shown(context.workspace, path).split("/")[0] for path in found})
        raise ToolError(
            f"{len(found)} files match “{name}”, in {', '.join(places)}. Ask the user for more of "
            "the name, or for the folder."
        )
    return found[0].resolve() if found else None


def _open_spot(
    context: Context, given: Open, spot: direct.Spot, everything: tuple[Program, ...]
) -> Action:
    program = next(p for p in everything if plain(p.name) == plain(spot.program))
    wish = Wish(given.screen, given.place, None, given.volume)

    async def run() -> str:
        handles = {w.handle for w in await _thread(win32.windows)}
        link = (spot.address, spot.arguments) if spot.arguments else (spot.address,)
        await _worker(uia.checked, lambda: programs.shell_open(*link))
        window = await context.laptop.arrival(
            lambda w: programs.may_own(program, w), handles, SPOT_SECONDS
        )
        if window is None:  # it is shown in the window that was there
            there = await _thread(win32.windows)
            window = next((w for w in there if programs.owns(program, w)), None)
        told = f"{program.name} was told to show {spot.name}, with its own link."
        return await _arranged(context.laptop, program, window, wish, told, handles)

    return Action(
        say_open(given, f"{spot.name} in {program.name}"),
        run,
        free=True,
        place=(spot, wish),
    )


def _open_program(context: Context, given: Open, program: Program) -> Action:
    why = why_ask_before_program(program)
    given, note = _with_saved(context, given, program.name)
    wish = Wish(given.screen, given.place, None, given.volume)

    async def run() -> str:
        if context.names:
            context.names.opened(
                context.conversation_id, context.question_id, context.asked, program
            )
        known = await _thread(win32.windows)
        there = [w for w in known if programs.owns(program, w)]
        window, handles = None, {w.handle for w in known}
        if there and not given.new_window:
            window = there[0]
            told = f"{program.name} was open already."
            try:
                await _thread(bring_forward, window)
            except ToolError:
                told += " Windows kept another window in front of it."
        else:
            await _worker(programs.start, program)
            told = f"{program.name} was opened."
            window = await context.laptop.arrival(lambda w: programs.may_own(program, w), handles)
        return await _arranged(context.laptop, program, window, wish, told + note, handles)

    return Action(
        say_open(given, program.name),
        run,
        visible(program.exe or program.target) if why else "",
        (why,) if why else (),
        free=not why,
        important=isinstance(why, Important),
        place=(program, wish),
    )


def _with_saved(context: Context, given: Open, *names: str) -> tuple[Open, str]:
    """Adds what the user wants each time. What was said now counts more."""
    saved = context.preferences.for_opening(given.what, *names)
    if saved is None:
        return given, ""
    new = {
        "using": given.using or saved.using,
        "volume": saved.volume if given.volume is None else given.volume,
        "new_window": given.new_window or saved.new_window,
    }
    if not given.screen and not given.place:
        new |= {"screen": saved.screen, "place": saved.place}
    merged = given.model_copy(update=new)
    return merged, "" if merged == given else " The saved preference for it was used."


# Not "click yes": whether a program may change the system is for the user to judge.
ONLY_THE_USER = (
    "Windows is asking the user for permission to change the system. Only the user can answer "
    "that, on the screen; no program can. Tell them so in one sentence. Do not try to click it, "
    "and do not tell them which answer to give. It goes on by itself after their answer."
)


async def _arranged(
    laptop: Laptop,
    program: Program,
    window: Window | None,
    wish: Wish,
    told: str,
    known: set[int],
) -> str:
    if window is None:
        laptop.watch(program, wish, known)
        slow = " Games and their launchers can take minutes." if program.game else ""
        later = " It is arranged as soon as it appears." if wish.moves else ""
        if await _thread(win32.asks_for_permission):
            return f"{program.name} is not open yet. {ONLY_THE_USER}{later}"
        return f"{told} No window of it has appeared yet.{slow}{later}"
    try:
        told += f" {await laptop.settle(window, wish)}"
    except (uia.Gone, win32.InputRefused) as exc:
        told += f" It could not be arranged: {exc}"
    volume = wish.volume
    if volume is not None:
        if await _reported(laptop.set_volume(program, volume)) is None:
            told += f" Its volume is set to {volume}% as soon as it makes a sound."
        else:
            told += f" Its volume is {volume}%."
            wish = Wish(wish.screen, wish.place, wish.size)
    laptop.watch(program, wish, known | {window.handle})
    return " ".join(told.split())


def _open_path(
    context: Context, given: Open, path: Path, everything: tuple[Program, ...]
) -> Action:
    name = _shown(context.workspace, path)
    given, note = _with_saved(context, given, name)
    is_folder = path.is_dir()
    explorer = os.path.join(os.environ["SYSTEMROOT"], "explorer.exe").lower()
    opener = explorer if path.is_dir() else programs.program_for(path.suffix)
    using = None
    if given.using:
        using = _find_program(given.using, everything, context)
        if runs_files(using):
            raise ToolError(f"{using.name} runs what it opens. Use run_command for that.")
        if not using.exe and not using.packaged:
            raise ToolError(f"{using.name} cannot be given a file.")
        opener = using.exe
    why = why_ask_before_file(path, opener)
    if using and not why:
        why = why_ask_before_program(using)
    program = using or Program(win32.app_name(opener) or name, "", exe=opener)
    wish = Wish(given.screen, given.place, None, given.volume)

    # The model learns the name of a file only if it knew it before.
    knew = plain(path.name) in plain(given.what) or plain(path.stem) == plain(given.what)
    told = f"{name} was opened." if knew else f"The file was opened, in {name.split('/')[0]}."

    async def run() -> str:
        handles = {w.handle for w in await _thread(win32.windows)}
        if using:
            await _worker(programs.open_with, using, str(path))
        else:
            # A folder and a program can have the same name, so Explorer is told what to show.
            what = (explorer, f'"{path}"') if is_folder else (str(path),)
            await _worker(uia.checked, lambda: programs.shell_open(*what))
        title = path.name.casefold()

        def belongs(window: Window) -> bool:
            return programs.may_own(program, window) or title in window.title.casefold()

        wait = FILE_ARRANGED_SECONDS if wish else FILE_SECONDS
        window = await context.laptop.arrival(belongs, handles, wait)
        if window is None and await _thread(win32.asks_for_permission):
            return f"{name} is not open yet. {ONLY_THE_USER}"
        if window is None:  # some programs show a file in the window they have already
            return f"{told} It has no new window, so nothing was arranged."
        return await _arranged(context.laptop, program, window, wish, f"{told}{note}", handles)

    return Action(
        say_open(given, name),
        run,
        visible(str(path)),
        (why,) if why else (),
        free=not why,
        important=isinstance(why, Important),
        place=(path, opener, wish),
        phrase="run it" if why else "",
    )


async def _open_site(
    context: Context, given: Open, address: Address, everything: tuple[Program, ...]
) -> Action:
    why = why_ask_before_website(context.web, address)
    given, note = _with_saved(context, given, address.url, address.site)
    browser = Program("the browser", "", exe=programs.program_for("https"))
    if given.using:
        browser = _find_program(given.using, everything, context)
        if not is_browser(browser.exe) or why_ask_before_program(browser):
            raise ToolError(f"{browser.name} is not a known browser.")
    wish = Wish(given.screen, given.place, None, given.volume)
    site = visible(address.site)

    async def run() -> str:
        if await asyncio.to_thread(leads_home, address.host):
            raise ToolError("This address leads to this laptop or the home network.")
        handles = {w.handle for w in await _thread(win32.windows)}
        if given.using:
            await _worker(programs.open_with, browser, address.url)
        else:
            await _worker(uia.checked, lambda: programs.shell_open(address.url))
        window = await context.laptop.arrival(lambda w: programs.owns(browser, w), handles, 3)
        if window is None and wish.moves:  # it opened as a tab, so arrange the window it is in
            there = await _thread(win32.windows)
            window = next((w for w in there if programs.owns(browser, w)), None)
        if window is None:
            return f"{site} was opened in the browser."
        return await _arranged(
            context.laptop, browser, window, wish, f"{site} was opened.{note}", handles
        )

    return Action(
        say_open(given, site),
        run,
        visible(address.url),
        (why,) if why else (),
        free=not why,
        important=isinstance(why, Important),
        place=(address.url, browser.exe, wish),
        spoken=f"Open {site}?" if why else "",
        warn=why if len(why) <= 90 else ADDRESS_CARRIES,
        phrase=SEND if why else "",
    )


# Windows ------------------------------------------------------------------------------------------


async def arrange_window(context: Context, given: ArrangeWindow) -> Action:
    if given.window.strip().lower() in ("all", "everything", "all windows"):
        if given.to != "minimized":
            raise ToolError("All windows can only be minimized together. Name one window.")

        async def minimize_all() -> str:
            await _worker(uia.checked, _show_desktop)
            return "All windows are minimized."

        return Action("Minimize all windows", minimize_all, free=True)
    if not (given.to or given.screen or given.width or given.height):
        raise ToolError("Say where the window should go: to, screen, width or height.")
    window = await _window(context, given.window)

    def work() -> str:
        if given.to == "minimized":
            screens.minimize(window)
            return f"{window.app} is minimized."
        told = ""
        if given.to == "restored":
            screens.leave_maximized(window)
        size = None
        if given.width or given.height:
            size = given.width or 100, given.height or 100
        place = None if given.to in ("restored", "front") else given.to
        if given.screen or place or size:
            told = fulfil(window, Wish(given.screen, place, size))
        if given.to in ("front", "restored") or win32.is_minimized(window):
            bring_forward(window)
        told = told or f"It is {screens.describe(window)}."
        if not given.screen:  # so that nobody concludes that there is only this screen
            now = screens.screen_of(window, there := screens.screens())
            if others := [screen.title for screen in there if screen.handle != now.handle]:
                told += f" Also connected: {', '.join(others)}."
        return f"{window.app}: {told}"

    return Action(
        say_arrange(given, window.app),
        lambda: _thread(work),
        area=lambda: win32.area(window.handle),
        area_after=lambda: win32.area(window.handle),
        free=True,
        place=window.handle,
    )


def _show_desktop() -> None:
    import comtypes.client

    comtypes.client.CreateObject("Shell.Application", dynamic=True).MinimizeAll()


def _why_ask_to_close(window: Window) -> str:
    if is_terminal(window):
        return Important("A command may still be running in it.")
    if win32.is_minimized(window) or not window.exe or programs.is_game(window):
        return why_ask_before_closing(window.title, [], False, False)
    if win32.blocked_by(window):
        return Important("It is waiting for an answer in a dialog.")
    try:
        nodes = uia.read(window.handle)
        words = names_of_controls(nodes)[:40]
        english = sum(map(is_english, words)) * 2 > len(words)
    except uia.Gone:
        nodes, english = [], False
    return why_ask_before_closing(window.title, nodes, len(nodes) < uia.MAX_NODES, english)


async def close_window(context: Context, given: CloseWindow) -> Action:
    window = await _window(context, given.window)
    why = await _worker(_why_ask_to_close, window)

    def work() -> str:
        if screens.ask_to_close(window):
            return f"{window.app} was closed."
        if win32.blocked_by(window):
            return f"{window.app} asks something before it closes. The user has to answer that."
        return f"{window.app} was asked to close, but its window is still there."

    return Action(
        say_close(given, window.app),
        lambda: _thread(work),
        f"Window: “{visible(window.title)}”" if why else "",
        (why, "The program can still offer to save.") if why else (),
        area=lambda: win32.area(window.handle),
        free=not why,
        important=isinstance(why, Important),
        place=window.handle,
        phrase="close it" if why else "",
    )


# Sound, screens, settings, power ------------------------------------------------------------------


async def control_sound(context: Context, given: ControlSound) -> Action:
    if all(value in (None, "") for name, value in given if name != "program"):
        raise ToolError("Say what to change: volume, change, mute, output or media.")
    if given.volume is not None and given.change is not None:
        raise ToolError("Use either volume or change.")
    program = None
    if given.program and any(v is not None for v in (given.volume, given.change, given.mute)):
        program = _find_program(given.program, await _worker(programs.catalogue), context)

    async def run() -> str:
        told = []
        if given.output:
            told.append(f"Sound comes out of {await _worker(sound.use_output, given.output)}.")
        if program:
            told.append(await _program_volume(context.laptop, program, given))
        elif any(value is not None for value in (given.volume, given.change, given.mute)):
            level = given.volume
            if given.change is not None:
                now = await _worker(sound.sound)
                level = min(max(now.volume + given.change, 0), 100)
            muted = given.mute if given.mute is not None else (False if level else None)
            await _worker(sound.set_volume, level, muted)
            now = await _worker(sound.sound)
            state = " and muted" if now.muted else ""
            told.append(f"The volume of {now.device} is {now.volume}%{state}.")
        if given.media:
            told.append(await _reported(sound.control_media(given.media, given.program)))
        return " ".join(told)

    return Action(say_sound(given), run, free=True)


async def _program_volume(laptop: Laptop, program: Program, given: ControlSound) -> str:
    level = given.volume
    now = await _reported(laptop.set_volume(program, None))
    if now is not None:
        if given.change is not None:
            level = min(max(now + given.change, 0), 100)
        now = await _reported(laptop.set_volume(program, level, given.mute))
        muted = {True: " and muted", False: ""}.get(given.mute, "")
        return f"The volume of {program.name} is {now}%{muted}."
    if level is None:
        raise ToolError(f"{program.name} is not making any sound.")
    laptop.watch(program, Wish(volume=level), set())
    return f"{program.name} is silent now. It gets {level}% if it makes a sound soon."


def _the_screen(wanted: str) -> tuple[Screen, str]:
    there = screens.screens()
    primary = next((s for s in there if s.primary), there[0])
    return screens.choose(wanted, there, primary) if wanted else (primary, "")


async def control_screens(context: Context, given: ControlScreens) -> Action:
    if given.brightness is None and given.change is None and given.mode is None:
        raise ToolError("Say what to change: brightness, change or mode.")

    async def run() -> str:
        told = []
        if given.mode:
            await _thread(screens.switch, given.mode)
            await asyncio.sleep(2)
            names = [s.title for s in await _thread(screens.screens)]
            told.append(f"In use now: {' and '.join(names)}.")
        if given.brightness is not None or given.change is not None:
            told.append(await _worker(brighten))
        return " ".join(told)

    def brighten() -> str:
        screen, missing = _the_screen(given.screen)
        level = given.brightness
        if level is None:
            level = min(max(system.brightness(screen) + (given.change or 0), 0), 100)
        system.set_brightness(screen, level)
        return f"{missing} The brightness of {screen.title} is {level}%.".strip()

    return Action(say_screens(given), run, free=True)


async def change_setting(context: Context, given: ChangeSetting) -> Action:
    switches = {
        name: getattr(given, name)
        for name in ("dark_mode", "bluetooth", "wifi")
        if getattr(given, name) is not None
    }
    page = next((n for n in SETTINGS_PAGES if plain(n) == plain(given.page)), None)
    if given.page and page is None:
        raise ToolError(f"There is no such page. There are: {', '.join(SETTINGS_PAGES)}.")
    if not switches and page is None:
        raise ToolError("Say what to change, or which page to open.")
    whys = tuple(filter(None, (why_ask_before_switch(n, on) for n, on in switches.items())))

    async def run() -> str:
        told = []
        for name, on in switches.items():
            if name == "dark_mode":
                await _thread(system.set_dark, on)
            else:
                await _reported(system.set_radio(name, on))
            told.append(f"{name.replace('_', ' ').capitalize()} is {'on' if on else 'off'}.")
        if page is not None:
            await _worker(
                uia.checked, lambda: programs.shell_open(f"ms-settings:{SETTINGS_PAGES[page]}")
            )
            told.append(f"The settings page {page} is open. Nothing on it was changed.")
        return " ".join(told)

    important = any(isinstance(why, Important) for why in whys)
    return Action(say_setting(given), run, notes=whys, free=not whys, important=important)


def power_off(context: Context, given: PowerOff) -> Action:
    async def run() -> str:
        await _thread(system.power, given.what)
        return "Windows accepted it. A program with unsaved work can still hold it up."

    notes = () if given.what == "lock" else ("Unsaved work can be lost if a program does not ask.",)
    harmless, important = given.what == "lock", given.what not in ("lock", "sleep")
    return Action(say_power(given), run, notes=notes, free=harmless, important=important)


def _is_running(name: str) -> str:
    """Says nothing about its windows. Launchers often run without one."""
    meant = programs.matching(name, programs.catalogue())
    if not meant:
        near = programs.similar(name, programs.catalogue())
        hint = f" Similar names: {', '.join(near)}" if near else ""
        return f"No program called {name} is installed.{hint}"
    running = set()
    for process in psutil.process_iter(["exe", "name"]):
        exe = (process.info["exe"] or "").lower()
        stem = Path(process.info["name"] or "").stem
        running.add(Window(0, "", process.pid, exe, stem))
    lines = []
    for program in meant[:5]:
        name = programs.plain(program.name)
        runs = any(programs.owns(program, each) for each in win32.windows()) or any(
            (each.exe and each.exe == program.exe)
            or programs.plain(each.app) == name
            or (program.game and programs.owns(program, each))  # its launcher starts another one
            for each in running
        )
        lines.append(f"{program.name}: {'running' if runs else 'not running'}")
    return "\n".join(lines)


def plan_use(plans: dict[str, dict[str, Any] | None]) -> list[str]:
    """How much of the user's AI plans is used, as the services last reported it."""
    lines = []
    for name, windows in plans.items():
        parts = []
        for window, use in (windows or {}).items():
            text = f"{use['used_percent']}% of the {_PLAN_WINDOWS.get(window, window)} limit"
            if resets := use.get("resets_at"):
                text += f" (resets {datetime.fromtimestamp(resets):%A %H:%M})"
            parts.append(text)
        known = ", ".join(parts) or "not known until it has answered once since this app started"
        lines.append(f"Used of the {name} plan: {known}")
    return lines


async def _media(program: str = "") -> list[str]:
    """What plays. The title is told only for the program that was asked for: what the user watches
    is nobody's business in a question about the battery."""
    try:
        found = await sound.players(program)
    except (win32.InputRefused, OSError):
        return []
    lines = []
    for each in found:
        title = shorten(visible(" ".join(each.title.split())), 120) if program else ""
        lines.append(f"Media in {each.name}: {each.state}" + (f", “{title}”" if title else ""))
    return lines


def heaviest(found: list[usage.Usage], program: str = "") -> str:
    """The programs that use the most of each, or only what one of them uses."""
    kinds = {
        "Processor": ("cpu", 0.5, lambda value: f"{value:.0f}%"),
        "Memory": ("memory", 50 * 2**20, lambda value: f"{value / 2**30:.1f} GB"),
        "Disk and other data": ("disk", 100_000, lambda value: f"{value / 1e6:.1f} MB/s"),
        "Graphics card": ("gpu", 0.5, lambda value: f"{value:.0f}%"),
    }
    if program:
        wanted = programs.plain(program)
        found = [
            each
            for each in found
            if wanted in (name := programs.plain(each.name)) or (len(name) > 3 and name in wanted)
        ]
        if not found:
            return f"Nothing called {program} is running."
        # Without its small helpers, such as the updater of a browser.
        found = [each for each in found if each.memory > 50 * 2**20] or found
    lines = []
    for title, (kind, least, text) in kinds.items():
        top = sorted(found, key=lambda each, kind=kind: -getattr(each, kind))[:MOST_PROGRAMS]
        shown = [
            f"{visible(each.name)} {text(getattr(each, kind))}"
            for each in top
            if program or getattr(each, kind) >= least
        ]
        lines.append(f"{title}: {', '.join(shown) or 'nothing uses much'}")
    return "\n".join(lines)


async def _usage(program: str) -> Action:
    def look() -> str:
        try:
            told = heaviest(usage.usage(), program)
        except OSError as exc:
            raise ToolError(str(exc)) from exc
        if program:
            return told
        memory = psutil.virtual_memory()
        used = (memory.total - memory.available) / 2**30
        return (
            f"All together: processor {psutil.cpu_percent(0.3):.0f}%, memory {used:.1f} of "
            f"{memory.total / 2**30:.1f} GB\nThe most, measured over one second:\n{told}"
        )

    async def run() -> str:
        return await _thread(look)

    return Action(f"See what {program or 'each program'} uses", run, free=True)


async def laptop_status(context: Context, given: LaptopStatus) -> Action:
    if given.usage:
        return await _usage(given.program.strip())
    if name := given.program.strip():

        async def look() -> str:
            return "\n".join([await _worker(_is_running, name), *await _media(name)])

        return Action(f"See whether {name} is running", look, free=True)

    def read() -> str:
        there = screens.screens()
        lines = [f"Time: {datetime.now():%A %d %B %Y, %H:%M}"]
        for screen in there:
            left, top, right, bottom = screen.area
            text = f"Screen: {screen.title}, {right - left} x {bottom - top}"
            with contextlib.suppress(uia.Gone, win32.InputRefused):
                text += f", brightness {system.brightness(screen)}%"
            lines.append(text + (", main screen" if screen.primary else ""))
        try:
            now = sound.sound()
            lines.append(f"Sound: {now.device}, {now.volume}%{', muted' if now.muted else ''}")
            lines.append(f"Possible sound outputs: {', '.join(sound.outputs())}")
        except (uia.Gone, win32.InputRefused):
            lines.append("Sound: no device")
        if battery := psutil.sensors_battery():
            plugged = "charging or plugged in" if battery.power_plugged else "on battery"
            lines.append(f"Battery: {round(battery.percent)}%, {plugged}")
        disk = shutil.disk_usage(os.environ["SYSTEMDRIVE"] + "\\")
        lines.append(f"Disk: {disk.free / 2**30:.0f} GB free of {disk.total / 2**30:.0f} GB")
        memory = psutil.virtual_memory()
        lines.append(f"Memory: {memory.available / 2**30:.1f} GB free")
        lines.append(f"Dark mode: {'on' if system.is_dark() else 'off'}")
        lines += plan_use(context.laptop.plans())
        return "\n".join(lines)

    async def run() -> str:
        lines = [await _worker(read), *await _media()]
        for name, title in (("bluetooth", "Bluetooth"), ("wifi", "Wi-Fi")):
            with contextlib.suppress(win32.InputRefused, OSError):
                lines.append(f"{title}: {'on' if await system.is_radio_on(name) else 'off'}")
        return "\n".join(lines)

    return Action("Look at screens, sound, battery and settings", run, free=True)


PC_TOOLS = [
    Tool("open", "Opens a program, game, file, folder or website, or switches to it. Does not read "
         "it.", Open, "pc", open_anything),
    Tool("arrange_window", "Moves, resizes, snaps, minimizes or shows a window.", ArrangeWindow,
         "pc", arrange_window),
    Tool("close_window", "Closes a window.", CloseWindow, "pc", close_window),
    Tool("sound", "Volume, mute, sound output, and play, pause or skip media.", ControlSound, "pc",
         control_sound),
    Tool("screens", "Brightness, and which screens are used.", ControlScreens, "pc",
         control_screens),
    Tool("windows_setting", "Switches a Windows setting, or opens a settings page.", ChangeSetting,
         "pc", change_setting),
    Tool("power", "Lock, sleep, sign out, restart or shut down. Asks the user.", PowerOff, "pc",
         power_off),
    Tool("laptop_status", "Time, screens, sound, battery, disk, settings and the used part of the "
         "Claude and ChatGPT plans at the moment. With program: whether it is running, and what it "
         "plays or has paused, also a browser. With usage: which programs use the most processor, "
         "memory, disk and graphics card, as in Task Manager.",
         LaptopStatus, "pc", laptop_status),
]  # fmt: skip
# How each step is told to the user. Only these can be a part of a saved preference.
SAYINGS: dict[str, Callable[[Any], str]] = {
    "open": say_open,
    "arrange_window": say_arrange,
    "close_window": say_close,
    "sound": say_sound,
    "screens": say_screens,
    "windows_setting": say_setting,
    "power": say_power,
}
STEPS = {tool.name: tool.arguments for tool in PC_TOOLS if tool.name in SAYINGS}
