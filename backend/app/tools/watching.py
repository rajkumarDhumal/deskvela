"""Turning watch mode on and off by voice, and looking at what the user did."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, shorten
from app.tools.wishes import wished

PAUSE_MINUTES = 10
_WATCH = re.compile(
    r"\b(watch|monitor|observe|follow|look at|keep an eye on|learn from|pay attention to) "
    r"(me\b|what i|how i|my (screen|activity|work|steps|clicks))|"
    r"\b(watch|monitor|watching|monitoring|observation)( |-)?mode\b|\bstart (watching|monitoring)\b"
)
_NOT = re.compile(r"\b(stop|don't|do not|dont|never|off|quit|end|no longer|without|disable|not)\b")

ABOUT = re.compile(
    r"\bmemory\b|\b(watch|monitor|paus|resum|record)\w*\b|\b(go|carry) on\b|\bcontinue\b|"
    r"\b(forget|delete)\b"
)


def wants_watching(text: str) -> bool:
    """Whether the user's own words ask to be watched. Doubt means no."""
    said = own_words(text)
    return len(said.split()) <= 40 and bool(_WATCH.search(said)) and not _NOT.search(said)


class WatchMode(Arguments):
    do: Literal["on", "off", "pause", "go_on", "forget_last_hour", "state"]


def watch_mode(context: Context, given: WatchMode) -> Action:
    watcher, change = context.watcher, context.change_settings
    if watcher is None or change is None:
        raise ToolError("Watch mode is not available now.")

    async def state() -> str:
        remembers = " Perfect memory is on." if watcher.remembers else ""
        return {
            "off": "Watch mode is off.",
            "on": "Watch mode is on. The sign on the screen shows it.",
            "paused": f"Watch mode is paused until {(watcher.sign or {}).get('until')}.",
        }[watcher.state] + remembers

    async def on() -> str:
        await change({"watch": {"enabled": True}})
        watcher.resume()
        return (
            "Watch mode is on now, and a sign on the screen shows it. Say in one short sentence "
            "that you see which programs, windows and pages they use and what they click, never "
            "what they type, and that “stop watching” ends it."
        )

    async def off() -> str:
        await change({"watch": {"enabled": False}})
        return "Watch mode is off now. What was seen stays until it is deleted."

    async def pause() -> str:
        watcher.pause(PAUSE_MINUTES)
        return f"Paused until {(watcher.sign or {}).get('until')}, perfect memory too."

    async def go_on() -> str:
        watcher.resume()
        return await state()

    async def forget() -> str:
        count = watcher.forget(1)
        return f"Deleted what was seen in the last hour ({count} entries)."

    asked = wants_watching(context.asked) or wished(context, ABOUT)
    resumes = given.do == "go_on" or (given.do == "on" and watcher.state == "paused")
    if (resumes or given.do == "forget_last_hour") and not asked:
        raise ToolError("Nothing was changed. The user did not ask for it.")
    if given.do == "on" and watcher.state != "on":
        if watcher.state == "off" and not wants_watching(context.asked):
            raise ToolError(
                "Nothing was turned on. The user has to ask for it in this message, such as "
                "“watch me”. If you think they did, ask them to say exactly that."
            )
        return Action("Turn on watch mode", on)
    if given.do in ("pause", "go_on") and watcher.sign is None:
        return Action("See whether watch mode is on", state)
    return {
        "off": Action("Turn off watch mode", off),
        "pause": Action(f"Pause watch mode for {PAUSE_MINUTES} minutes", pause),
        "go_on": Action("Go on with watch mode", go_on),
        "forget_last_hour": Action("Forget what was seen in the last hour", forget),
    }.get(given.do, Action("See whether watch mode is on", state))


class RecentActivity(Arguments):
    minutes: int = Field(60, ge=1, le=60 * 24)


def recent_activity(context: Context, given: RecentActivity) -> Action:
    watcher = context.watcher
    if watcher is None or watcher.state == "off":
        raise ToolError("Watch mode is off, so nothing is known. The user can say “watch me”.")

    async def run() -> str | Output:
        lines = watcher.recent(given.minutes, 200)
        if not lines:
            return "Nothing was seen in this time."
        return Output(
            shorten("\n".join(lines), context.max_chars),
            # The log is kept for longer than the days that the user chose.
            logged=f"{len(lines)} things. What they were is not kept here.",
        )

    return Action(f"Look at what you did in the last {given.minutes} minutes", run)


WATCH_TOOLS = [
    Tool(
        "watch_mode",
        "Watch mode: you see which programs, windows and pages the user uses and what they click. "
        "“on” only if the user asks for it in this message, such as “watch me”.",
        WatchMode,
        "none",
        watch_mode,
    ),
    Tool(
        "recent_activity",
        "What the user used and clicked, in order, while watch mode was on. For “what did I just "
        "do” and “what did I have open before” if the note below the message is not enough.",
        RecentActivity,
        "memory",
        recent_activity,
    ),
]
