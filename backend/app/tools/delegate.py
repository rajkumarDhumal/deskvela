"""Lets ChatGPT hand hard tasks to a stronger Claude model."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.tools.registry import Action, Arguments, Context, Tool, ToolError

ClaudeModel = Literal["sonnet", "opus"]


class AskClaudeArguments(Arguments):
    model: ClaudeModel = Field(
        description="sonnet: substantial work with a clear path. opus: the hardest problems, where "
        "several demands conflict or a mistake is costly, such as finding the cause of a subtle "
        "bug, concurrency, security, architecture, proofs and large migrations."
    )
    task: str = Field(
        min_length=1,
        max_length=20_000,
        description="What Claude should do, with everything it needs from the conversation. The "
        "user's last message is added word for word, so do not repeat it.",
    )


def _ask_claude(context: Context, given: AskClaudeArguments) -> Action:
    if context.delegate is None:
        raise ToolError("Claude is not available now. Do the task yourself.")
    return context.delegate(given.model, given.task)


ASK_CLAUDE = Tool(
    "ask_claude",
    "Hand a hard task to a stronger Claude model. It can use the same tools as you. The user sees "
    "its answer directly, and you get it as the result.",
    AskClaudeArguments,
    "delegate",
    _ask_claude,
)
