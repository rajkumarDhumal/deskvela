"""Lets the user choose by voice who answers: ChatGPT or Claude, which Claude model, and how much
effort they make. Only services that the user turned on in the app can be chosen."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import Field

from app.config import ClaudeEffort, Level, Settings
from app.tools.levels import NAMES, ORDER, WHAT
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Tool, ToolError
from app.tools.wishes import named

# Also as the speech recognition writes them. A text in a file or on a website is never looked at.
_ABOUT_MODELS = re.compile(
    r"\b(claude|cloud|clod|clawed|chat ?g ?p? ?t|gpt|open ?ai|anthropic|opus|sonnet|haiku|switch|"
    r"models?|efforts?|thinking|think|reasoning|smarter|stronger|faster|quicker)\b"
)
_NAMES = {"chatgpt": "ChatGPT", "cloud": "Claude"}


class AssistantSettings(Arguments):
    answered_by: Literal["chatgpt", "claude"] | None = Field(
        None, description="Who answers from now on"
    )
    claude_model: Literal["haiku", "sonnet", "opus"] | None = Field(
        None, description="haiku is the fastest, opus the strongest"
    )
    claude_effort: ClaudeEffort | None = None
    opus_for_hard: bool | None = Field(None, description="Harder requests go to Opus")
    chatgpt_effort: Literal["low", "medium", "high"] | None = None


def describe(settings: Settings) -> str:
    who = _NAMES.get(settings.routing.mode, "the local model")
    claude, chatgpt = settings.cloud, settings.chatgpt
    lines = [
        f"Answered by: {who}",
        f"Claude: {claude.model}, effort {claude.effort}{'' if claude.enabled else ', turned off'}",
        f"Opus for requests that need more thought: {'on' if claude.opus_for_hard else 'off'}",
        f"ChatGPT: {chatgpt.model}, effort {chatgpt.thinking}"
        f"{'' if chatgpt.enabled else ', turned off'}",
    ]
    return "\n".join(lines)


def assistant_settings(context: Context, given: AssistantSettings) -> Action:
    if context.settings is None or context.change_settings is None:
        raise ToolError("The settings cannot be reached now.")
    change = context.change_settings
    now = context.settings()
    changes: dict[str, dict[str, Any]] = {}
    if given.answered_by:
        mode = "cloud" if given.answered_by == "claude" else "chatgpt"
        if not getattr(now, mode).enabled:  # the user has to read first what is sent there
            raise ToolError(
                f"{_NAMES[mode]} is turned off. The user has to turn it on once at the top of the "
                "app's window, where it says what is sent."
            )
        changes["routing"] = {"mode": mode}
    claude = {"model": given.claude_model, "effort": given.claude_effort}
    if given.opus_for_hard is not None:
        claude["opus_for_hard"] = given.opus_for_hard
    if claude := {name: value for name, value in claude.items() if value is not None}:
        changes["cloud"] = claude
    if given.chatgpt_effort:
        changes["chatgpt"] = {"thinking": given.chatgpt_effort}

    async def look() -> str:
        return describe(now)

    if not changes:
        return Action("See who answers", look)
    said = own_words(f"{context.earlier}\n{context.asked}")
    if not _ABOUT_MODELS.search(said):
        raise ToolError("Nothing was changed. Only the user can ask for another model or effort.")

    async def run() -> str:
        after = await change(changes)
        note = ""
        if given.claude_model and after.routing.mode != "cloud":
            note = (
                "\nClaude does not answer at the moment, so its model matters only after a switch."
            )
        return f"Changed. It applies from the next message on.\n{describe(after)}{note}"

    parts = [
        f"answers by {_NAMES[changes['routing']['mode']]}" if "routing" in changes else "",
        f"Claude {given.claude_model}" if given.claude_model else "",
        f"Claude effort {given.claude_effort}" if given.claude_effort else "",
        f"ChatGPT effort {given.chatgpt_effort}" if given.chatgpt_effort else "",
    ]
    return Action(f"Change the assistant: {', '.join(filter(None, parts))}", run)


_ABOUT_RESTART = re.compile(
    r"\b(re ?-?start\w*|reload|re ?-?open|re ?-?boot|re ?-?launch|restore)\b"
)


class RestartApp(Arguments):
    pass


def restart_app(context: Context, given: RestartApp) -> Action:
    """The interface does it once the answer was given and read aloud."""
    # The words may have been misheard, so without the right ones the app asks, and a yes is enough.
    clear = named(context, _ABOUT_RESTART)

    async def run() -> str:
        return (
            "This app restarts as soon as this answer was read, and the microphone comes back if "
            "it was on. Say only that you will be right back."
        )

    # In this mode nothing about the app itself should happen by a misunderstanding.
    # Asked for in advance ("when Claude Code is done, restart"), it is no misunderstanding.
    asks = (
        context.settings is not None
        and context.settings().tools.self_improvement
        and not (context.agreed and clear)
    )
    return Action(
        "Restart Personal AI",
        run,
        free=True,
        important=asks or not clear,
        spoken="" if clear and not asks else "Restart the app now?",
    )


RESTART_TOOL = Tool(
    "restart_app",
    "Restarts this app, Personal AI, which is you. Not for the laptop or other programs.",
    RestartApp,
    "pc",
    restart_app,
)


_ABOUT_LEVEL = re.compile(
    r"\b(level|access|look only|only look|read only|everyday|careful\w*|cautious|allowed|"
    r"permission\w*|restrict\w*|limit\w*|safe\w*|lower|less|"
    r"ask me (more|before|first)|don.t (change|touch))\b"
)


class AccessLevel(Arguments):
    lower_to: Level | None = Field(None, description="look or everyday. Empty: only show it")


def access_level(context: Context, given: AccessLevel) -> Action:
    """By voice the level only goes down, so that nothing misheard or read gives more access."""
    if context.settings is None or context.change_settings is None:
        raise ToolError("This is not possible now.")
    now, change = context.settings().tools.level, context.change_settings

    async def look() -> str:
        return f"The access level is “{NAMES[now]}”. {WHAT[now]}"

    if given.lower_to in (None, now):
        return Action("See the access level", look)
    if ORDER.index(given.lower_to) > ORDER.index(now):
        raise ToolError(
            f"It is “{NAMES[now]}” now. A higher level can only be chosen by the user in this app: "
            "main window, Settings, Permissions, Access level. Tell them so."
        )
    if not _ABOUT_LEVEL.search(own_words(f"{context.earlier}\n{context.asked}")):
        raise ToolError("Nothing was changed. Only the user can ask for another access level.")

    async def run() -> str:
        await change({"tools": {"level": given.lower_to}})
        return f"The access level is “{NAMES[given.lower_to]}” now. {WHAT[given.lower_to]}"

    return Action(f"Lower the access level to “{NAMES[given.lower_to]}”", run)


LEVEL_TOOL = Tool(
    "access_level",
    "Shows how much you may do on this laptop, or lowers it if the user asks for that.",
    AccessLevel,
    "none",
    access_level,
)


ASSISTANT_TOOL = Tool(
    "assistant_settings",
    "Shows or changes who answers in this app: ChatGPT or Claude, the model and the effort. "
    "Not for Claude Code in VS Code.",
    AssistantSettings,
    "none",
    assistant_settings,
)
