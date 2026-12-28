"""Changing by voice how the assistant talks, and the notes of a story. Neither touches anything
outside the app."""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from app.config import Amount
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Tool, ToolError

_ABOUT_STYLE = re.compile(
    r"\b(style|profile|personalit\w+|persona|mode|tone|fun\w*|humou?r\w*|jok\w+|serious\w*|"
    r"formal\w*|casual\w*|direct\w*|blunt\w*|honest\w*|gentl\w+|soft\w*|polite\w*|kind\w*|"
    r"companion|technical|developer|analy\w+|creative|writ\w+|freedom|freely|uncensored|open\w*|"
    r"talk\w*|speak\w*|sound\w*|be (more|less|a|an|my)|like a|friend\w*|relax\w*|professional\w*)\b"
)


class ConversationStyle(Arguments):
    personality: str | None = Field(None, max_length=60, description="One of those that it shows")
    humour: Amount | None = None
    directness: Amount | None = None
    formality: Amount | None = None
    freedom: bool | None = Field(
        None, description="Conversational Freedom Mode: open talk about every subject"
    )


def conversation_style(context: Context, given: ConversationStyle) -> Action:
    if not (context.settings and context.change_settings and context.voice):
        raise ToolError("The settings cannot be reached now.")
    change, now, profiles = context.change_settings, context.settings, context.voice.profiles

    def describe() -> str:
        current = now().conversation
        return (
            f"Personality: {profiles.get(current.profile).name}. Humour: {current.humour}, "
            f"directness: {current.directness}, formality: {current.formality}. Freedom Mode: "
            f"{'on' if current.freedom else 'off'}.\n"
            f"Personalities: {', '.join(p.name for p in profiles.all())}"
        )

    changes: dict[str, Any] = given.model_dump(exclude_none=True)

    async def look() -> str:
        return describe()

    if not changes:
        return Action("See how she talks", look)
    if wanted := changes.pop("personality", None):
        found = profiles.find(wanted)
        if not found:
            names = ", ".join(p.name for p in profiles.all())
            raise ToolError(f"There is no such personality. There are: {names}.")
        changes["profile"] = found.id
    if not _ABOUT_STYLE.search(own_words(f"{context.earlier}\n{context.asked}")):
        raise ToolError("Nothing was changed. Only the user can ask for another way of talking.")

    async def run() -> str:
        await change({"conversation": changes})
        return f"Changed. It applies from the next message on, so talk like that now.\n{describe()}"

    told = ", ".join(
        f"{k.replace('profile', 'personality')} {v}" for k, v in given if v is not None
    )
    return Action(f"Change how she talks: {told}", run)


class StoryNotes(Arguments):
    notes: str = Field(
        min_length=1, max_length=6000,
        description="All that has to be known later, in short sentences. Replaces the old notes",
    )  # fmt: skip


def story_notes(context: Context, given: StoryNotes) -> Action:
    if not (context.story and context.voice):
        raise ToolError("There is no story in this conversation.")
    stories, story = context.voice.stories, context.story

    async def run() -> str:
        stories.note(story.id, given.notes.strip())
        return "Saved."

    return Action("Update the notes of the story", run)


STYLE_TOOL = Tool(
    "conversation_style",
    "Shows or changes how you talk: personality, humour, directness, formality and Freedom Mode.",
    ConversationStyle,
    "none",
    conversation_style,
)
STORY_TOOL = Tool(
    "story_notes",
    "Keeps what has happened in this story, for when it gets long.",
    StoryNotes,
    "none",
    story_notes,
)
