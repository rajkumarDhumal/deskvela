"""The switch for Developer mode by voice. What the mode shows is made in app/developer.py."""

from __future__ import annotations

import re
from typing import Literal

from app.tools.registry import Action, Arguments, Context, Tool, ToolError
from app.tools.wishes import wished


class DeveloperMode(Arguments):
    turn: Literal["on", "off"]


# The mode only shows things on the user's own screen, so a request is enough, also one that was
# misheard, such as "turn on your phone": the model works out what was meant.
_ABOUT = re.compile(r"\b(develop\w*|dev|coding|programming|progress|overlay|mode|board)\b")


def developer_mode(context: Context, given: DeveloperMode) -> Action:
    if context.change_settings is None or context.settings is None:
        raise ToolError("The settings cannot be reached now.")
    change, on = context.change_settings, given.turn == "on"
    if not wished(context, _ABOUT):
        raise ToolError(
            "Nothing was changed, because the user's words do not ask to switch anything. If you "
            "think they meant Developer mode, ask them. A yes is enough."
        )

    async def run() -> str:
        await change({"tools": {"developer_mode": on}})
        if not on:
            return "Developer mode is off."
        return (
            "Developer mode is on. Beside the code in VS Code, the screen shows how Claude Code is "
            "going and your answers. The user says “show it” for a full answer and “close it” to "
            "put it away; the app does that itself. Say only that it is on."
        )

    return Action(f"Turn Developer mode {given.turn}", run)


DEVELOPER_TOOL = Tool(
    "developer_mode",
    "Turns Developer mode on or off, when the user wants that, also if the words were misheard but "
    "that is what they meant. It shows the progress of Claude "
    "Code, your full answers and the pages you read on the screen, beside the code in VS Code.",
    DeveloperMode,
    "none",
    developer_mode,
)
