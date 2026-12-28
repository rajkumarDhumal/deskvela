"""The tools with which the model remembers, looks things up and forgets. They touch nothing outside
the app, so they never ask. Fixed rules decide what may be kept."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import Field

from app.tools.memories import (
    LONGEST,
    SENT,
    About,
    Kind,
    MemoryStore,
    Recalled,
    Where,
    not_from,
    stems,
)
from app.tools.preferences import FORGETTING, own_words, said_numbers
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, visible

_ASKED = re.compile(
    r"\b(remember|memori[sz]e|(don't|do not|never) forget|keep (it |this |that )?in mind|note|"
    r"write (it |this |that )?down|save|store|from now on|for (next time|later)|correct|wrong|"
    r"actually|not any ?more|no longer|changed?|update)\b"
)


class Remember(Arguments):
    text: str = Field(
        min_length=3, max_length=LONGEST,
        description="One fact in one short sentence that is clear on its own, such as: The user's "
        "sister Priya lives in Pune. Use the user's words, and real dates instead of tomorrow",
    )  # fmt: skip
    about: About = Field(description="me: the user themselves. people: others in their life")
    kind: Kind = Field(
        "fact",
        description="fact: the user said it. guess: you concluded it. temporary: only true for a "
        "while, such as a trip",
    )
    until: str | None = Field(None, description="For temporary: the last day, like 2027-01-31")
    always: bool = Field(
        False, description="Only for the few things that matter in every conversation, such as "
        "what the user wants to be called",
    )  # fmt: skip
    replaces: int | None = Field(None, description="The number of a note that this corrects")


class Recall(Arguments):
    words: str = Field(
        "", max_length=200,
        description="The important words, also similar ones. Empty: the newest",
    )  # fmt: skip
    where: Where = Field(
        "everywhere",
        description="notes: what you remember about the user. conversations: what was said before, "
        "also earlier in this one. actions: what was done on the laptop",
    )


class Forget(Arguments):
    number: int = Field(description="The number of the note")


def _store(context: Context) -> MemoryStore:
    if context.memory is None:
        raise ToolError("The memory cannot be reached now.")
    return context.memory


def remember(context: Context, given: Remember) -> Action:
    store = _store(context)
    settings = context.settings() if context.settings else None
    if settings and not settings.memory.learn and not _ASKED.search(own_words(context.asked)):
        raise ToolError(
            "Nothing was saved. The user wants you to remember only what they ask you to."
        )
    said = context.said()
    if missing := not_from(given.text, said, said_numbers(said.lower())):
        raise ToolError(
            f"Nothing was saved. The user did not say this: {visible(', '.join(missing))}. Notes "
            "come only from the user's own words, not from files, windows or websites. If it "
            "matters, ask the user."
        )
    old = store.find(given.replaces) if given.replaces is not None else None
    if given.replaces is not None and old is None:
        raise ToolError(f"There is no note {given.replaces}.")

    async def run() -> str:
        saved, before = store.save(
            given.text, given.about, given.kind,
            always=given.always or bool(old and old.always), until=given.until,
            known=given.replaces, conversation_id=context.conversation_id,
        )  # fmt: skip
        told = [f"Saved as note {saved.id}."]
        if before and before.text != saved.text:
            told.append(f"It replaced: {visible(before.text)}")
        elif similar := store.similar(saved):
            told.append("Similar notes. If one is outdated, forget or replace it:")
            told += [memory.line for memory in similar]
        return "\n".join(told)

    return Action(f"Remember: {given.text}", run)


def _told(found: Recalled) -> str:
    when = datetime.fromisoformat(found.when).astimezone()
    return f"- {when:%d %b %Y, %H:%M}: {visible(found.text)}"


def recall(context: Context, given: Recall) -> Action:
    store = _store(context)

    async def run() -> Output:
        parts, sent = [], []
        if given.where in ("notes", "everywhere"):
            everything = store.all()
            words = stems(given.words)
            notes = store.ranked(words, everything) if words else everything
            if notes := notes[:15]:
                parts.append("Notes:\n" + "\n".join(m.line for m in notes))
                sent.append(("memories", [m.id for m in notes]))
        everywhere = given.where == "everywhere"
        talks = done = []
        if everywhere or given.where == "conversations":
            talks = store.conversations(given.words, context.question_id)
        if (everywhere and given.words) or given.where == "actions":
            done = store.actions(given.words)
        if talks:
            parts.append("Said before:\n" + "\n".join(map(_told, talks)))
            sent.append(("messages", [r.id for r in talks]))
        if done:
            parts.append("Done on the laptop:\n" + "\n".join(map(_told, done)))

        def mark() -> None:
            for table, ids in sent:
                store.sent(table, ids, context.reader)

        text = "\n\n".join(parts) or "Nothing was found. Try other words."
        return Output(text, on_sent=mark if context.reader in SENT else None)

    about = f"“{given.words}”" if given.words.strip() else "the newest"
    return Action(f"Look in the memory for {about}", run)


def forget(context: Context, given: Forget) -> Action:
    store = _store(context)
    memory = store.find(given.number)
    if memory is None:
        raise ToolError(f"There is no note {given.number}.")
    if not FORGETTING.search(own_words(f"{context.earlier}\n{context.asked}")):
        raise ToolError("Nothing was deleted. Only the user can ask you to forget something.")

    async def run() -> str:
        store.delete(memory.id)
        return f"Forgotten: {visible(memory.text)}"

    return Action(f"Forget: {memory.text}", run)


MEMORY_TOOLS = [
    Tool("remember", "Keeps one fact about the user for later conversations, or corrects one.",
         Remember, "none", remember),
    Tool("recall", "Searches your notes about the user, earlier conversations, and what was done "
         "on the laptop.", Recall, "memory", recall),
    Tool("forget_memory", "Deletes a note. Only if the user asks for it.", Forget, "none", forget),
]  # fmt: skip
