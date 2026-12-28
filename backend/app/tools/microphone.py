"""Lets Luna turn her own microphone on and off. The interface does it, because it holds the
microphone; it sees this step in the reply. What is told is what the microphone then really does."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Literal

from app.tools.registry import Action, Arguments, Context, Tool, ToolError
from app.tools.wishes import named, wished

Hearing = Literal["on", "starting", "off"]
TURN_ON = "Turn the microphone on"  # the interface acts on these two, see frontend/src/Chat.tsx
TURN_OFF = "Turn the microphone off"
BEGINS_SECONDS, LOADS_SECONDS = 8, 60
_WAYS_BACK = (
    "It comes on again with Ctrl+Alt+L, with “Mic on” beside you, or if the user writes it."
)
_ABOUT = re.compile(
    r"\b(mic|mics|mike|microphones?|voice|listen\w*|hear\w*|(un)?mute\w*|deaf|ears?)\b"
)


class Microphone(Arguments):
    turn: Literal["on", "off"] | None = None


def microphone(context: Context, given: Microphone) -> Action:
    state = context.hearing

    async def look() -> str:
        return f"The microphone is {state()}."

    if given.turn is None or state() == given.turn:
        return Action("See whether the microphone is on", look)
    # A text from a file or website must never make this laptop listen. While it is off the user
    # writes, so nothing is misheard. Turning it off is harmless, and the words may be misheard.
    if not (named if given.turn == "on" else wished)(context, _ABOUT):
        raise ToolError(
            "Nothing was changed. Only the user can ask for the microphone. If you think they "
            "did, ask them in a few words."
        )

    async def on() -> str:
        began, starting = time.monotonic(), False
        while (now := state()) != "on":
            starting = starting or now == "starting"
            waited = time.monotonic() - began
            if waited > (LOADS_SECONDS if starting else BEGINS_SECONDS) or (
                starting and now == "off"
            ):
                raise ToolError(
                    "The microphone did not come on. The main window of this app says why, under "
                    "Settings, Voice."
                )
            await asyncio.sleep(0.1)
        return "The microphone is on now, and the user can talk."

    async def off() -> str:
        return (
            "The microphone goes off as soon as this answer was read aloud. Say only that it goes "
            f"off. {_WAYS_BACK}"
        )

    return Action(TURN_ON, on) if given.turn == "on" else Action(TURN_OFF, off)


MICROPHONE_TOOL = Tool(
    "microphone",
    "Turns your own microphone (voice mode) on or off, or tells whether it is on. Use this instead "
    "of keys such as Ctrl+Alt+L.",
    Microphone,
    "none",
    microphone,
)
