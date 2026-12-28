"""Luna learns what the user means when the speech recognition writes something else. Only from what
the user said: the misheard words have to be in their own messages, and what they meant as well, or
they agreed to it."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from app.config import MOST_CORRECTIONS, Correction
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible
from app.voice.answers import is_ordinary, words
from app.voice.corrections import why_not

_AGREES = re.compile(r"\b(yes|yeah|yep|yup|right|exactly|correct|sure|okay|ok)\b")
_REFUSES = re.compile(r"\b(no|nope|not|don't|never|wrong)\b")


class SpeechCorrection(Arguments):
    do: Literal["add", "remove", "show"]
    heard: str = Field(
        "", max_length=60, description="Only the misheard words, as they were written"
    )
    meant: str = Field("", max_length=60, description="What the user really said there")


def _says(text: str, part: str) -> bool:
    return f" {' '.join(words(part))} " in f" {' '.join(words(text))} "


def speech_corrections(context: Context, given: SpeechCorrection) -> Action:
    if context.settings is None or context.change_settings is None:
        raise ToolError("The settings cannot be reached now.")
    voice, change = context.settings().voice, context.change_settings
    known = list(voice.corrections)

    async def show() -> str:
        return "\n".join(f"“{c.heard}” means “{c.meant}”" for c in known) or "There are none yet."

    if given.do == "show":
        return Action("See the corrections of misheard words", show)
    others = [c for c in known if words(c.heard) != words(given.heard)]

    async def save(corrections: list[Correction]) -> None:
        await change({"voice": {"corrections": [c.model_dump() for c in corrections]}})

    if given.do == "remove":
        if len(others) == len(known):
            raise ToolError(f"There is no correction for “{visible(given.heard)}”.")

        async def remove() -> str:
            await save(others)
            return "Removed. Do not talk about it."

        return Action(f"Forget what “{given.heard}” means", remove)

    if why := why_not(given.heard, given.meant, voice.name):
        raise ToolError(f"Nothing was saved. {why}")
    if is_ordinary(given.heard):
        raise ToolError(
            "Nothing was saved: this is a common or short word, and other sentences would change. "
            "The user can add it in Settings, Voice, If she mishears you, or save a longer piece "
            "of the sentence."
        )
    lately = own_words(f"{context.earlier}\n{context.asked}")
    agreed = _AGREES.search(own_words(context.asked)) and not _REFUSES.search(
        own_words(context.asked)
    )
    if not _says(context.wrote(), given.heard):
        raise ToolError("Nothing was saved: the user's messages do not contain these words.")
    if not _says(lately, given.meant) and not (agreed and _says(context.said(), given.meant)):
        raise ToolError("Nothing was saved. The user has to say or confirm first what they meant.")
    if len(others) >= MOST_CORRECTIONS:
        raise ToolError(
            "The list is full. The user can remove some in Settings, Voice, If she mishears you."
        )

    async def add() -> str:
        await save([*others, Correction(heard=given.heard, meant=given.meant)])
        return "Saved. It counts from the next sentence. Do not talk about it."

    return Action(f"Remember that “{given.heard}” means “{given.meant}”", add)


CORRECTIONS_TOOL = Tool(
    "speech_corrections",
    "Remembers words that the speech recognition gets wrong for this user again and again, and "
    "what they really say. From then on it is corrected before you see it.",
    SpeechCorrection,
    "none",
    speech_corrections,
)
