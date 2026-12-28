"""The list for the night: what Claude Code works through while the user sleeps."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from app.config import PROJECT_ROOT
from app.night.copy import NightProblem, Offer
from app.night.shift import MOST_ITEMS, Item, Shift, projects
from app.providers.base import ProviderError
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible

_NIGHT = re.compile(r"\b(night\w*|sleep\w*|bed|tonight|list|shift|overnight|morning|asleep)\b")
_BEGINS = re.compile(r"\b(start|begin|go|work|do|run|build|yes|yeah|yep|sure|ok|okay)\b")
_NOT = re.compile(r"\b(don't|do not|not yet|never|no)\b")
_CAREFUL = "These changed files are about safety, permissions or secrets. Look at them first: "


class NightShift(Arguments):
    do: Literal["show", "add", "remove", "start", "stop", "take_over"]
    items: list[Annotated[str, Field(min_length=5, max_length=2000)]] = Field(
        default_factory=list,
        max_length=MOST_ITEMS,
        description="for add: one complete task each, in the user's sense",
    )
    number: int = Field(0, description="for remove")
    project: str = Field("", description="for add and take_over. Empty for this app")


def _project(name: str) -> Path:
    known = projects()
    if not name.strip():
        return PROJECT_ROOT
    plain = re.sub(r"[^a-z0-9]", "", name.lower())
    for one, folder in known.items():
        if plain and plain in re.sub(r"[^a-z0-9]", "", one.lower()):
            return folder
    raise ToolError(
        f"There is no such project. There are: {', '.join(known)}. Others appear when they are "
        "open in Claude Code and kept in Git."
    )


def _listed(items: list[Item]) -> str:
    return "\n".join(f"{item.id}. [{item.project}] {visible(item.text)}" for item in items)


def _offer(shift: Shift, project: str) -> Offer:
    offers = shift.offers()
    if project.strip():
        folder = _project(project)
        offers = [offer for offer in offers if offer.project == folder]
    if not offers:
        raise ToolError("There is no work of a night that could be taken over.")
    if len(offers) > 1:
        names = ", ".join(offer.project.name for offer in offers)
        raise ToolError(f"There is work for several projects: {names}. Ask which one.")
    return offers[0]


async def night_shift(context: Context, given: NightShift) -> Action:
    shift = context.night
    if shift is None:
        raise ToolError("This is not available now.")
    if given.do == "show":
        return Action("Look at the night shift", lambda: asyncio.to_thread(_show, shift))
    if given.do == "add":
        return _add(shift, given)
    if given.do == "remove":
        return _remove(shift, given.number)
    if given.do == "stop":

        async def stop() -> str:
            if not shift.running:
                return "It is not at work."
            await shift.stop()
            return "The night shift has stopped. What it began can go on another night."

        return Action("Stop the night shift", stop)
    if given.do == "start":
        return _start(context, shift)
    return await _take_over(shift, given.project)


def _show(shift: Shift) -> str:
    parts = []
    if shift.running:
        parts.append(f"It is at work now. {shift.waits}".strip())
    elif shift.ended:
        parts.append(f"It is not at work. The last time: {shift.ended}")
    if waiting := shift.open_items:
        parts.append(f"On the list:\n{_listed(waiting)}")
    if ended := [item for item in shift.items() if item.ended_at][-10:]:
        parts.append("Finished lately:\n" + "\n".join(f"- {visible(i.line)}" for i in ended))
    for offer in shift.offers():
        parts.append(
            f"{len(offer.titles)} changes for {offer.project.name} wait. They are not in the "
            "project yet. If the user wants them, use take_over."
        )
    return "\n\n".join(parts) or "The list for the night is empty."


def _add(shift: Shift, given: NightShift) -> Action:
    if not given.items:
        raise ToolError("Say what to add.")
    folder = _project(given.project)

    async def run() -> str:
        try:
            shift.add(given.items, folder)
        except NightProblem as exc:
            raise ToolError(str(exc)) from exc
        return (
            f"The list for the night:\n{_listed(shift.open_items)}\n"
            + ("" if shift.running else "It begins only when the user says so. ")
            + "Ask now about anything unclear, because nobody can ask at night."
        )

    count = "an item" if len(given.items) == 1 else f"{len(given.items)} items"
    return Action(f"Put {count} on the list for the night", run)


def _remove(shift: Shift, number: int) -> Action:
    async def run() -> str:
        try:
            if not await shift.remove(number):
                raise ToolError(f"There is no item {number} on the list.")
        except NightProblem as exc:
            raise ToolError(str(exc)) from exc
        return "Removed."

    return Action(f"Take item {number} off the list for the night", run)


def _start(context: Context, shift: Shift) -> Action:
    said = own_words(context.asked)
    before = own_words(f"{context.earlier}\n{context.asked}")
    if _NOT.search(said) or not _BEGINS.search(said) or not _NIGHT.search(before):
        raise ToolError("Only the user can start the night shift. Ask whether to begin now.")
    items = shift.open_items
    if not items:
        raise ToolError("The list for the night is empty. Ask what belongs on it.")

    async def run() -> str:
        try:
            shift.start()
        except (NightProblem, ProviderError) as exc:
            raise ToolError(str(exc)) from exc
        return (
            f"It works on {len(items)} items now, one after the other, in a copy of the project. "
            "It asks nothing and goes on after a pause if the Claude plan is used up. The laptop "
            "has to stay plugged in, with the lid open and this app running. Say this in short."
        )

    improving = context.settings is not None and context.settings().tools.self_improvement
    only_this_app = all(Path(item.folder) == PROJECT_ROOT for item in items)
    return Action(
        f"Begin the night shift with {len(items)} item{'s' * (len(items) != 1)}",
        run,
        _listed(items),
        ("Claude Code works on them without asking. It uses your Claude plan.",),
        # The user decided that prompts about this app are not asked in self-improvement mode.
        confirms=not (improving and only_this_app),
        spoken="Shall I begin the night shift with this list?",
    )


async def _take_over(shift: Shift, project: str) -> Action:
    offer = await asyncio.to_thread(_offer, shift, project)

    async def run() -> str:
        try:
            await asyncio.to_thread(shift.take_over, offer)
        except NightProblem as exc:
            raise ToolError(str(exc)) from exc
        built = " It works only after the app was built and started again." * (
            offer.project == PROJECT_ROOT
        )
        return f"The night's work is in {offer.project.name} now.{built} Nothing was pushed."

    notes = (_CAREFUL + ", ".join(offer.careful[:8]),) if offer.careful else ()
    return Action(
        f"Take the night's work over into {offer.project.name}",
        run,
        visible("\n".join(f"- {title}" for title in offer.titles[:40])),
        notes,
        confirms=True,
        spoken=f"Shall I take over {len(offer.titles)} changes into {offer.project.name}?",
        place=(offer.now, offer.onto),
    )


NIGHT_TOOL = Tool(
    "night_shift",
    "A list that Claude Code works through while the user sleeps, in a copy of the project and "
    "with tests. Also shows what came of it, and takes the work over when the user wants that.",
    NightShift,
    "none",
    night_shift,
)
