"""What the user wants to happen each time: "always open Spotify on the laptop screen", or "when I
say work mode, open these two". Only the user's own words create or change one. Each step is an
ordinary tool call, so a preference never gets around a question."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any, Literal

from pydantic import Field, ValidationError

from app.browser.sites import parse
from app.db import Database
from app.desktop import programs, uia
from app.desktop.programs import Program, plain
from app.tools.paths import Workspace
from app.tools.pc import SAYINGS, STEPS, Open, is_address, target_of
from app.tools.pc_rules import is_named
from app.tools.registry import Action, Arguments, Context, Tool, ToolError, visible

log = logging.getLogger(__name__)
MAX_PREFERENCES, MAX_STEPS = 100, 15
LONGEST_VALUE = 300
LONGEST_REQUEST = 600  # more than this was probably pasted and not said
PROMPT_CHARS = 3000
StepName = Literal[
    "open", "arrange_window", "close_window", "sound", "screens", "windows_setting", "power"
]


class Step(Arguments):
    tool: StepName
    arguments: dict[str, Any] = Field(description="The same as when the tool is used directly")


class SavePreference(Arguments):
    name: str = Field(
        min_length=1, max_length=80,
        description="What is opened, or the words that the user will say, such as work mode",
    )  # fmt: skip
    when_opened: bool = Field(
        description="true: applies whenever this is opened, with one open step. false: a list of "
        "steps to do when the user says these words"
    )
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)


class UsePreference(Arguments):
    name: str = Field(min_length=1, max_length=80)


@dataclass(frozen=True)
class Preference:
    id: str
    name: str
    when_opened: bool
    steps: tuple[tuple[str, Arguments], ...]

    @property
    def text(self) -> str:
        said = [SAYINGS[tool](given) for tool, given in self.steps]
        if self.when_opened:
            return f"Always {said[0][:1].lower()}{said[0][1:]}"
        return f"“{self.name}”: " + "; ".join(said)


def checked_steps(steps: list[Step], when_opened: bool) -> tuple[tuple[str, Arguments], ...]:
    found = []
    for number, step in enumerate(steps, 1):
        for value in step.arguments.values():  # the texts are part of the instructions later
            if isinstance(value, str) and (len(value) > LONGEST_VALUE or not value.isprintable()):
                raise ToolError(
                    f"Step {number}: a text is too long or has signs that are not seen."
                )
        try:
            found.append((step.tool, STEPS[step.tool].model_validate(step.arguments)))
        except ValidationError as exc:
            where = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise ToolError(f"Step {number}, {step.tool}: {where}") from exc
    if not found:
        raise ToolError("A preference needs at least one step.")
    if when_opened and (len(found) != 1 or not isinstance(found[0][1], Open)):
        raise ToolError("With when_opened there has to be exactly one step with the tool open.")
    return tuple(found)


class Preferences:
    def __init__(self, db: Database) -> None:
        self._db = db

    def all(self) -> list[Preference]:
        found = []
        for row in self._db.query("SELECT * FROM preferences ORDER BY name COLLATE NOCASE"):
            when_opened = bool(row["when_opened"])
            try:
                steps = [Step.model_validate(step) for step in json.loads(row["steps"])]
                checked = checked_steps(steps, when_opened)
            except (ValueError, ToolError):
                log.warning("The saved preference %s is not understood any more", row["id"])
                continue
            found.append(Preference(row["id"], row["name"], when_opened, checked))
        return found

    def same(self, name: str, when_opened: bool) -> Preference | None:
        """The one that saving under this name would replace."""
        for preference in self.all():
            if preference.when_opened == when_opened and plain(preference.name) == plain(name):
                return preference
        return None

    def find(self, name: str) -> Preference | None:
        wanted, everything = _spoken(name), self.all()
        exact = [p for p in everything if plain(p.name) == plain(name)]
        exact = exact or [p for p in everything if _spoken(p.name) == wanted]
        close = [p for p in everything if wanted and wanted in _spoken(p.name)]
        found = exact or close
        # The same words can be a program and a list of steps. Then the list is meant.
        found = [p for p in found if not p.when_opened] or found
        return found[0] if len(found) == 1 else None

    def for_opening(self, *names: str) -> Open | None:
        """The one for a program, file or website that has one of these names."""
        wanted = {_opened(name) for name in names}
        for preference in self.all():
            given = preference.steps[0][1]
            if not (preference.when_opened and isinstance(given, Open)):
                continue
            if wanted & {_opened(preference.name), _opened(given.what)}:
                return given
        return None

    def save(
        self, name: str, when_opened: bool, steps: list[Step], known: str | None = None
    ) -> Preference:
        """Replaces the one with the id `known`, or the one with the same name."""
        name = " ".join(name.split())
        if not plain(name) or not name.isprintable():
            raise ToolError("The name needs letters or numbers, and no signs that are not seen.")
        checked = checked_steps(steps, when_opened)
        same = [
            p for p in self.all()
            if p.id == known or (p.when_opened == when_opened and plain(p.name) == plain(name))
        ]  # fmt: skip
        for other in self.all():
            alike = other.when_opened == when_opened and _spoken(other.name) == _spoken(name)
            if alike and other not in same:
                raise ToolError(f"“{other.name}” sounds the same. Use another name.")
        if not same and len(self.all()) >= MAX_PREFERENCES:
            raise ToolError("There are too many preferences. Delete some first.")
        number = known or (same[0].id if same else str(uuid.uuid4()))
        text = json.dumps(
            [
                {"tool": tool, "arguments": given.model_dump(exclude_defaults=True)}
                for tool, given in checked
            ]
        )
        with self._db.transaction() as conn:
            conn.executemany("DELETE FROM preferences WHERE id = ?", [(p.id,) for p in same])
            conn.execute(
                "INSERT INTO preferences (id, name, when_opened, steps, changed_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (number, name, when_opened, text, datetime.now(UTC).isoformat(timespec="seconds")),
            )
        return Preference(number, name, when_opened, checked)

    def delete(self, number: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM preferences WHERE id = ?", (number,)).rowcount > 0

    def for_prompt(self) -> str:
        """All of them for the model, as far as there is room."""
        lines, used = [], 0
        for preference in self.all():
            used += len(preference.text) + 3
            if used > PROMPT_CHARS:
                lines.append("- (more, which use_preference finds by name)")
                break
            lines.append(f"- {visible(preference.text)}")
        return "\n".join(lines)


def resolved(
    workspace: Workspace,
    name: str,
    when_opened: bool,
    steps: list[Step],
    everything: tuple[Program, ...],
) -> tuple[str, list[Step]]:
    """With the real names of programs. Raises ToolError if something cannot be opened."""
    found = []
    for step in steps:
        what = step.arguments.get("what")
        if step.tool == "open" and isinstance(what, str) and what.strip():
            real = target_of(workspace, what, everything)
            step = step.model_copy(update={"arguments": step.arguments | {"what": real}})
            if when_opened:
                name = real[:80]
        found.append(step)
    return name, found


def _opened(name: str) -> str:
    return plain(re.sub(r"^(https?://)?(www\.)?", "", name.strip(), flags=re.IGNORECASE))


def _spoken(name: str) -> str:
    """ "Start my work mode, please" is the same as "work mode"."""
    words = re.sub(r"[^\w\s]", " ", name.casefold()).split()
    fillers = {"start", "run", "do", "use", "the", "my", "please", "preference", "activate"}
    return "".join(word for word in words if word not in fillers) or "".join(words)


# Whether these are the user's own words -----------------------------------------------------------
# Saving without a question needs a plain sentence. Whatever is not clear gets one question.

_SAVING = re.compile(
    r"\b(always|remember|(every|each|any) ?time|whenever|from now on|by default|in (the )?future|"
    r"save (this|that|it|these)|preferences?|(when|if) i('m| am| say| tell| ask| open| start)|"
    r"mode means|(create|make|add|set up) an? .{0,30}\b(mode|routine|shortcut))\b"
)
# A question, a complaint, the opposite, or only for once.
_DOUBT = re.compile(
    r"\?|^\W*(why|what|how|who|where|which|does|do|did|is|are|was|has|have)\b|"
    r"\b(never|not|\w+n't|stop|forget|cancel|undo|no longer|any ?more|this time|for now|today|"
    r"tonight|once|except|unless|until|crash\w*|problem|wrong|broken|fail\w*|error)\b"
)
_QUOTED = re.compile(r"[\"“”«»]([^\"“”«»]*)[\"“”«»]")
_REFERS = re.compile(r"\b(it|that|this|them|these|those|so|there|like)\b")
_SMALL = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen""".split()  # noqa: SIM905
_NUMBERS = {word: number for number, word in enumerate(_SMALL)} | {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100, "quarter": 25, "third": 33, "half": 50,
    "full": 100, "maximum": 100, "max": 100,
}  # fmt: skip
# How people say the values that a tool only knows by one word.
_SIDE = r"side by side|next to|beside|split"
_WORDS = {
    "laptop": "laptop|built.?in|internal", "monitor": "monitor|external|(second|big) screen|tv",
    "other": "other screen|other monitor", "maximized": "maximi[sz]e|full ?screen|whole|entire|big",
    "left": f"left|{_SIDE}", "right": f"right|{_SIDE}", "top": "top|upper",
    "bottom": "bottom|lower", "center": "cent(er|re)|middle",
    "minimized": "minimi[sz]e|hide|away|desktop", "restored": "restore|normal",
    "front": "front|focus|show|bring", "extend": "extend|both", "duplicate": "duplicat|mirror",
    "laptop_only": "(only|just)( use| on)?( the| my)? laptop|laptop( screen)? only",
    "monitor_only": "(only|just)( use| on)?( the| my)? (monitor|external)|monitor only",
    "play": "play|music|resume", "pause": "pause|stop", "next": "next|skip", "previous": "previous",
    "stop": "stop", "shut_down": "shut ?down|power off|turn off (the |my )?(laptop|pc|computer)",
    "sign_out": "(sign|log).{0,4} out", "restart": "restart|reboot", "lock": "lock",
    "sleep": "sleep", "all": "all|every", "current": "this window|current",
}  # fmt: skip
_CLOSES = re.compile(r"\b(close|quit|exit|end)\b")
_MORE = re.compile(r"\b(up|louder|brighter|increase|raise|more|higher)\b")
_LESS = re.compile(r"\b(down|quieter|softer|lower|dimm?|dimmer|darker|decrease|reduce|less)\b")
_ON, _OFF = re.compile(r"\b(on|enable|activate)\b"), re.compile(r"\b(off|disable|deactivate)\b")
_TOPICS = {"dark_mode": "dark|light", "bluetooth": "bluetooth", "wifi": r"wi.?fi|wlan",
           "mute": r"(un)?mute|silen\w+|sound|volume|audio"}  # fmt: skip
_COMMON = {"open", "start", "always", "laptop", "monitor", "screen", "volume", "mode", "say", "the",
           "and", "with", "when", "right", "left", "out", "off", "on", "my"}  # fmt: skip


def own_words(text: str) -> str:
    """Without what the user only repeats, such as a sentence out of a mail."""
    text = text.replace("’", "'").replace("‘", "'")
    return _QUOTED.sub(lambda m: m[1] if len(m[1].split()) <= 5 else " ", text).lower().strip()


def why_unclear(asked: str) -> str:
    """Why a message does not clearly ask to save something."""
    text = own_words(asked)
    if len(text) > LONGEST_REQUEST or "\n" in text:
        return "Your message is long or has several parts, so it may not all be your own words."
    if re.match(r"\W*(can|could|would|will) you\b", text):
        text = text.rstrip("? ")
    text = re.sub(r"\b(don't|do not) (forget|ask)\b", "", text)
    if not _SAVING.search(text) or _DOUBT.search(text):
        return "You did not clearly ask to remember something."
    return ""


def _in_words(value: str, words: list[str]) -> bool:
    """Whether a value was said, however its words are written together. "Out" is not Outlook."""
    wanted = plain(value)
    for start in range(len(words)):
        joined = ""
        for word in words[start:]:
            joined += plain(word)
            if len(joined) >= len(wanted):
                break
        if wanted and joined == wanted:
            return True
    return False


def _names_program(words: list[str], name: str, everything: tuple[Program, ...]) -> bool:
    """Whether some of the words mean this program, such as "VS Code"."""
    wanted = {plain(p.name): p for p in programs.matching(name, everything)}
    if len(wanted) != 1:
        return False
    program = next(iter(wanted.values()))
    known = programs.short_forms(program.name) | {PurePath(program.exe).stem}
    for start in range(len(words)):
        for end in range(start + 1, min(start + 4, len(words)) + 1):
            part = words[start:end]
            if not set(part) <= known or len("".join(part)) < 3 or set(part) <= _COMMON:
                continue
            found = programs.matching(" ".join(part), everything)
            if {plain(p.name) for p in found} == set(wanted):
                return True
    return False


def _said_numbers(words: list[str]) -> set[int]:
    found = {int(word) for word in words if word.isdigit()}
    for word, following in zip(words, [*words[1:], ""], strict=True):
        number = _NUMBERS.get(word)
        if number is not None:
            found.add(number)
            if number in range(20, 100, 10) and _NUMBERS.get(following, 0) in range(1, 10):
                found.add(number + _NUMBERS[following])
    return found


def said_numbers(text: str) -> set[int]:
    return _said_numbers(re.findall(r"[^\W_]+", text))


def _said_switch(text: str, key: str, value: bool) -> bool:
    """Whether the user said this and not the opposite, which only one word can tell."""
    for part in re.split(r"[,;.]|\b(?:and|then|but)\b", text):
        if not re.search(rf"\b({_TOPICS[key]})", part):
            continue
        on, off = bool(_ON.search(part)), bool(_OFF.search(part))
        if key == "mute":
            if re.search(r"\bunmute", part):
                return not value
            if re.search(r"\b(mute|silen)", part) or off != on:
                return value == (off or not on)
        elif key == "dark_mode" and not on and not off:
            return value == bool(re.search(r"\bdark", part))
        elif on != off:
            light = key == "dark_mode" and "light" in part
            return value == (on != light)
    return False


def _was_said(tool: str, key: str, value: Any, text: str, everything: tuple[Program, ...]) -> bool:
    words = re.findall(r"[^\W_]+", text)
    if isinstance(value, bool):
        return _said_switch(text, key, value)
    if isinstance(value, int):
        more, less = bool(_MORE.search(text)), bool(_LESS.search(text))
        right_way = key != "change" or (more != less and more == (value > 0))
        return right_way and abs(value) in _said_numbers(words)
    if tool == "close_window" and not _CLOSES.search(text):
        return False
    if key in ("what", "name") and is_address(value):
        address = parse(value)
        tokens = {_opened(token) for token in text.split()}
        return _opened(value) in tokens or (address.is_front_page and is_named(text, address))
    if value in _WORDS or all(part in _WORDS for part in value.split("_")):
        known = [_WORDS[value]] if value in _WORDS else [_WORDS[p] for p in value.split("_")]
        if all(re.search(rf"\b({each})", text) for each in known):
            return True
    return _in_words(value, words) or (
        key in ("name", "what", "using", "window", "program")
        and _names_program(words, value, everything)
    )


def not_said(
    preference: SavePreference,
    said: str,
    everything: tuple[Program, ...] = (),
    old: Preference | None = None,
) -> list[str]:
    """Everything in a preference that is neither in these words nor in the one that it replaces."""
    text = own_words(said)
    known = {(tool, *each) for tool, given in (old.steps if old else ()) for each in given}
    missing = []
    if not old and not _was_said("", "name", preference.name, text, everything):
        missing.append(f"name {preference.name}")
    for step in preference.steps:
        for key, value in STEPS[step.tool].model_validate(step.arguments):
            if value in (None, "") or (step.tool, key, value) in known:
                continue
            if key == "new_window":
                found = not value or "new window" in text
            else:
                found = _was_said(step.tool, key, value, text, everything)
            if not found:
                missing.append(f"{key.replace('_', ' ')} {value}")
    return list(dict.fromkeys(missing))


def _target(tool: str, given: Arguments) -> tuple[str, str]:
    named = (getattr(given, key, "") for key in ("what", "window", "program"))
    return tool, plain(next(filter(None, named), ""))


def lost(old: Preference, new: Preference) -> list[str]:
    """What the old one does and the new one does not do any more."""
    found, there = [], {_target(*step): step[1] for step in new.steps}
    for tool, given in old.steps:
        now = there.get(_target(tool, given))
        if now is None:
            found.append(SAYINGS[tool](given))
            continue
        for key, value in given:
            if value not in (None, "", False) and getattr(now, key) in (None, "", False):
                found.append(f"{key.replace('_', ' ')} {value}")
    return found


# Tools --------------------------------------------------------------------------------------------


async def save_preference(context: Context, given: SavePreference) -> Action:
    try:
        everything = await uia.on_worker(programs.catalogue)
    except uia.Gone:
        everything = ()
    name, steps = await asyncio.to_thread(
        resolved, context.workspace, given.name, given.when_opened, given.steps, everything
    )
    new = Preference("", name, given.when_opened, checked_steps(steps, given.when_opened))
    old = context.preferences.same(name, given.when_opened)

    def check() -> list[str]:
        whys = [why_unclear(context.asked)]
        said = context.asked
        before = context.earlier
        if _REFERS.search(own_words(said)) and not why_unclear(f"always {before}"):
            said = f"{before} , {said}"  # "always do that" is about the message before
        if missing := not_said(given, said, everything, old):
            whys.append(f"You did not say this in these words: {visible(', '.join(missing))}.")
        if old and (gone := lost(old, new)):
            whys.append(f"This removes: {visible('; '.join(gone))}.")
        return whys

    unclear, *others = await asyncio.to_thread(check)
    whys = [unclear, *others] if unclear else others
    instead = f" Instead of: {old.text}" if old else ""

    async def run() -> str:
        saved = context.preferences.save(name, given.when_opened, steps)
        before = f" Before, it was: {old.text}" if old else ""
        return f"Saved. {saved.text}.{before}"

    return Action(
        f"{'Change' if old else 'Remember'} the preference “{name}”",
        run,
        visible(new.text + (f"\n\nUntil now: {old.text}" if old else "")),
        tuple(whys),
        free=not whys,
        unasked=unclear and f"{unclear} Only the user can ask for a preference.",
        place=old,
        spoken=f"Remember this? {new.text}.{instead}" if len(new.text + instead) < 400 else "",
        phrase="remember it",
    )


def _known(context: Context, name: str) -> Preference:
    if found := context.preferences.find(name):
        return found
    names = ", ".join(p.name for p in context.preferences.all()) or "none"
    raise ToolError(f"There is no such preference. There are: {names}.")


def use_preference(context: Context, given: UsePreference) -> Action:
    preference = _known(context, given.name)

    async def run() -> str:
        told = []
        for number, (tool, arguments) in enumerate(preference.steps, 1):
            result = await context.run_step(tool, arguments.model_dump(exclude_defaults=True))
            told.append(f"{number}. {'' if result.ok else 'Not done: '}{result.text}")
        return "\n".join(told)

    return Action(f"Use the preference “{preference.name}”", run, free=True, place=preference)


FORGETTING = re.compile(
    r"\b(delete|remove|forget|drop|clear|cancel|erase|get rid|no longer|not any ?more|don't|do not|"
    r"stop|never)\b"
)


def forget_preference(context: Context, given: UsePreference) -> Action:
    preference = _known(context, given.name)

    async def run() -> str:
        context.preferences.delete(preference.id)
        return f"Deleted the preference “{preference.name}”."

    return Action(
        f"Delete the preference “{preference.name}”",
        run,
        visible(preference.text),
        unasked=""
        if FORGETTING.search(own_words(context.asked))
        else "The user did not ask to delete a preference.",
        place=preference,
        spoken=f"Delete this preference? {preference.text}" if len(preference.text) < 300 else "",
    )


PREFERENCE_TOOLS = [
    Tool("save_preference", "Remembers something for good, or changes it. Only if the user asks "
         "for it.", SavePreference, "pc", save_preference),
    Tool("use_preference", "Does all steps of a saved preference.", UsePreference, "pc",
         use_preference),
    Tool("forget_preference", "Deletes a saved preference.", UsePreference, "pc",
         forget_preference),
]  # fmt: skip
