"""Volume of the laptop and of single programs, where sound comes out, and what is playing. The
functions without `async` run on the worker thread, because of COM."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from app.desktop.programs import plain
from app.desktop.uia import checked
from app.desktop.win32 import InputRefused

Media = Literal["play", "pause", "next", "previous", "stop"]
_ACTIVE = 1


@dataclass(frozen=True)
class Sound:
    device: str
    volume: int
    muted: bool


def _speakers() -> Any:
    from pycaw.pycaw import AudioUtilities

    device = AudioUtilities.GetSpeakers()
    if device is None:
        raise InputRefused("No loudspeakers or headphones are connected.")
    return device


def sound() -> Sound:
    def read() -> Sound:
        device = _speakers()
        volume = device.EndpointVolume
        level = round(volume.GetMasterVolumeLevelScalar() * 100)
        return Sound(device.FriendlyName, level, bool(volume.GetMute()))

    return checked(read)


def set_volume(level: int | None = None, muted: bool | None = None) -> None:
    def change() -> None:
        volume = _speakers().EndpointVolume
        if level is not None:
            volume.SetMasterVolumeLevelScalar(level / 100, None)
        if muted is not None:
            volume.SetMute(muted, None)

    checked(change)


def set_program_volume(
    belongs: Callable[[str], bool], level: int | None = None, muted: bool | None = None
) -> int | None:
    """Volume of one program, or None if it has not made any sound since it started. `belongs`
    gets the lower-case path of a program."""

    def change() -> int | None:
        import psutil
        from pycaw.pycaw import AudioUtilities

        found = None
        for session in AudioUtilities.GetAllSessions():
            try:
                if session.Process is None or not belongs(session.Process.exe().lower()):
                    continue
            except psutil.Error:
                continue
            volume = session.SimpleAudioVolume
            if level is not None:
                volume.SetMasterVolume(level / 100, None)
            if muted is not None:
                volume.SetMute(muted, None)
            found = round(volume.GetMasterVolume() * 100)
        return found

    return checked(change)


def _outputs() -> dict[str, str]:
    """Name to id of everything that sound can come out of at the moment."""
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioUtilities

    found = AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
    return {device.FriendlyName: device.id for device in found}


def outputs() -> list[str]:
    return sorted(checked(_outputs))


def use_output(wanted: str) -> str:
    """Plays all sound there. Returns the full name of the device."""

    def change() -> str:
        from pycaw.pycaw import AudioUtilities

        devices, text = _outputs(), plain(wanted)
        names = [name for name in devices if text and text in plain(name)]
        if len(names) != 1:
            raise InputRefused(
                f"“{wanted}” does not name exactly one of: {', '.join(sorted(devices)) or 'none'}."
            )
        AudioUtilities.SetDefaultDevice(devices[names[0]])
        return names[0]

    return checked(change)


_STATES = {4: "playing", 5: "paused"}  # everything else means that nothing is loaded
MEDIA_SECONDS = 2  # how long a program gets to do what it accepted


@dataclass(frozen=True)
class Player:
    """What a program reports to the media controls of Windows. A browser reports one of its tabs,
    and hides the title of a private window."""

    name: str
    state: str  # playing, paused or stopped
    title: str = ""
    session: Any = field(default=None, compare=False)


async def players(program: str = "") -> list[Player]:
    """The one that Windows would control comes first."""
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )

    manager = await Manager.request_async()
    if manager is None:
        raise InputRefused("Windows does not offer its media controls at the moment.")
    current = manager.get_current_session()
    first = current.source_app_user_model_id if current else ""
    found = []
    for session in manager.get_sessions():
        name = session.source_app_user_model_id
        if program and not is_player(program, name):
            continue
        title = ""
        with contextlib.suppress(OSError):  # a program can close in between
            title = (await session.try_get_media_properties_async()).title or ""
        found.append(Player(player_name(name), _state(session), title, session))
    return sorted(found, key=lambda each: each.session.source_app_user_model_id != first)


def _state(session: Any) -> str:
    try:
        return _STATES.get(int(session.get_playback_info().playback_status), "stopped")
    except OSError:
        return "stopped"


def is_player(program: str, app_id: str) -> bool:
    """Also finds Brave for "Brave Browser", and MSEdge for "Microsoft Edge"."""
    wanted, short = plain(program), plain(player_name(app_id)).removeprefix("ms")
    return wanted in plain(app_id) or (len(short) > 2 and short in wanted)


async def control_media(action: Media, program: str = "") -> str:
    """Works with every program that shows up in the media controls of Windows. No keys are sent, so
    nothing can end up in a game. Tells what Windows reports afterwards."""
    found = await players(program)
    if not found:
        others = ", ".join(f"{each.name} ({each.state})" for each in await players())
        what = f"{program} has nothing" if program else "No program has anything"
        hint = f" These have: {others}." if others and program else " Open it first."
        raise InputRefused(f"{what} to play or pause at the moment.{hint}")
    if action in ("pause", "stop"):  # what can be heard is meant, not what is paused already
        found.sort(key=lambda each: each.state != "playing")
    player = found[0]
    goal = {"play": "playing", "pause": "paused"}.get(action)
    if player.state == goal:
        return f"{player.name} was {goal} already."
    session = player.session
    done = {
        "play": session.try_play_async,
        "pause": session.try_pause_async,
        "next": session.try_skip_next_async,
        "previous": session.try_skip_previous_async,
        "stop": session.try_stop_async,
    }[action]
    if not await done():
        raise InputRefused(f"{player.name} did not accept “{action}”.")
    if goal is None:
        return f"{player.name} accepted “{action}”."
    end = time.monotonic() + MEDIA_SECONDS
    while (state := _state(session)) != goal and time.monotonic() < end:  # noqa: ASYNC110
        await asyncio.sleep(0.1)
    if state != goal:
        raise InputRefused(f"{player.name} accepted “{action}”, but it is still {state}.")
    return f"{player.name} is {goal} now."


def player_name(app_id: str) -> str:
    """Spotify for SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify, and brave for brave.exe."""
    return app_id.rsplit("!", 1)[-1].rsplit("\\", 1)[-1].removesuffix(".exe")
