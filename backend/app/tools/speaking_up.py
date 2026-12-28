"""“Be quiet for an hour”, “you can speak up again” and “what did you want to tell me?”"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible
from app.tools.wishes import named

About = Literal["claude_code", "battery", "plans", "prompts"]
_NAMES: dict[str, str] = {
    "claude_code": "Claude Code",
    "battery": "the battery",
    "plans": "unfinished work",
    "prompts": "prompts that wait",
}
_ABOUT = re.compile(
    r"\b(quiet|silen\w+|hush|shut up|(un)?mute|disturb\w*|interrupt\w*|bother\w*|notif\w+|"
    r"notices?|alerts?|(speak|talk)(ing)? (up|again|first)|stop (speaking|talking|telling)|"
    r"(tell|warn|inform)(ing)? me\b.{0,40}\b(battery|claude|prompts?|plans?|unfinished|yourself)|"
    r"battery warnings?|on your own|by yourself)\b"
)


class SpeakingUp(Arguments):
    do: Literal["quiet", "stop", "start"]
    about: About | None = Field(None, description="For stop and start. Empty: everything")
    minutes: int = Field(60, ge=1, le=1440, description="For quiet")


def speaking_up(context: Context, given: SpeakingUp) -> Action:
    speaks_up, change = context.speaks_up, context.change_settings
    if speaks_up is None or change is None or context.settings is None:
        raise ToolError("This cannot be changed now.")
    settings = context.settings
    # To be quiet does no harm, and the words may be misheard. But no page or file may ask for it.
    if not named(context, _ABOUT) and (given.do == "start" or context.read_outside()):
        raise ToolError(
            "Nothing was changed, because the user's words do not ask for it. If you think they "
            "did, ask them to say “be quiet for an hour” or “you can speak up again”."
        )

    async def quiet() -> str:
        until = speaks_up.quiet_for(given.minutes)
        return (
            f"Nothing is told by itself until {until:%H:%M}. Reminders and timers still come. What "
            "is still true then is told afterwards. Now confirm it in two or three words."
        )

    async def switch() -> str:
        on = given.do == "start"
        if given.about == "claude_code":
            changes: dict[str, Any] = {"tools": {"claude_code_news": on}}
        else:
            changes = {"speaks_up": {given.about or "enabled": on}}
        if on and given.about:
            changes["speaks_up"] = {**changes.get("speaks_up", {}), "enabled": True}
        await change(changes)
        if not on:
            what = _NAMES[given.about] if given.about else "anything, except reminders and timers"
            return f"From now on the app does not tell {what} by itself."
        speaks_up.quiet_for(0)
        what = f" about {_NAMES[given.about]}" if given.about else ""
        hours = settings().speaks_up
        night = f", but not from {hours.quiet_from} to {hours.quiet_to}" * hours.quiet_hours
        return f"The app speaks up by itself{what} again{night}."

    about = f" about {_NAMES[given.about]}" if given.about else ""
    if given.do == "quiet":
        return Action(f"Be quiet for {given.minutes} minutes", quiet)
    word = "Speak" if given.do == "start" else "Stop speaking"
    return Action(f"{word} up by herself{about}", switch)


class HeldBack(Arguments):
    pass


def held_back(context: Context, given: HeldBack) -> Action:
    speaks_up = context.speaks_up
    if speaks_up is None:
        raise ToolError("This is not available now.")

    async def run() -> str:
        said = speaks_up.said(hours=12)[:10]
        lines = [f"- {visible(say)}" for say in speaks_up.ask()]
        parts = ["Not told yet:\n" + "\n".join(lines)] if lines else ["Nothing was held back."]
        if said:
            told = [
                f"- {datetime.fromisoformat(each['at']):%H:%M} {visible(each['say'])}"
                for each in said
            ]
            parts.append("Told already, the newest first:\n" + "\n".join(told))
        return "\n".join(parts)

    return Action("Look at what there is to tell you", run)


SPEAKING_UP_TOOLS = [
    Tool(
        "speaking_up",
        "The notices the app gives by itself: quiet for a time, or stop or start them.",
        SpeakingUp,
        "none",
        speaking_up,
    ),
    Tool(
        "held_back",
        "For “what did you want to tell me?”: notices held back, and those told lately.",
        HeldBack,
        "memory",
        held_back,
    ),
]
