"""Permission checks, approval, execution and the action log. Every tool call goes through here,
whichever model asked for it."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import inspect
import json
import logging
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from app.browser.link import BrowserLink
from app.browser.session import WebSession
from app.claude_code import Watch
from app.config import MOST_TRUSTED, Settings
from app.conversation import Voice
from app.db import Database
from app.desktop import programs, uia
from app.desktop.laptop import Laptop
from app.desktop.session import DesktopSession
from app.logging_setup import Redactor
from app.providers.base import ToolSpec
from app.tools.apps import APP_TOOLS, PICTURE_TOOLS
from app.tools.assistant import ASSISTANT_TOOL, LEVEL_TOOL, RESTART_TOOL
from app.tools.babysit import BABYSIT_TOOLS, MARKS, Afterwards, Babysitter
from app.tools.browser import BROWSER_TOOLS
from app.tools.browser_steps import STEP_TOOLS
from app.tools.calculator import CALCULATOR_TOOL
from app.tools.catalogue import ABILITY, SELDOM, compact, details, in_short, unwrap
from app.tools.codes import CODE_TOOL
from app.tools.coding import CODING_TOOLS
from app.tools.corrections import CORRECTIONS_TOOL
from app.tools.custom import CUSTOM_TOOL
from app.tools.delegate import ASK_CLAUDE
from app.tools.developer_mode import DEVELOPER_TOOL
from app.tools.direct import SPOTIFY_TOOL
from app.tools.files import FILE_TOOLS
from app.tools.guide import GUIDE_TOOL
from app.tools.improving import SELF_IMPROVEMENT_TOOL, Improving
from app.tools.lessons import LESSON_TOOL, LessonStore
from app.tools.levels import REFUSED, verdict
from app.tools.memories import MemoryStore
from app.tools.memory import MEMORY_TOOLS
from app.tools.microphone import MICROPHONE_TOOL, Hearing
from app.tools.morning import DAY_TOOL, Morning
from app.tools.names import HeardNames
from app.tools.night import NIGHT_TOOL
from app.tools.paths import Workspace, personal_folders
from app.tools.pc import PC_TOOLS
from app.tools.pc_rules import is_safe_command
from app.tools.persist import Tries
from app.tools.preferences import PREFERENCE_TOOLS, Preferences
from app.tools.project import PROJECT_TOOLS
from app.tools.recalling import RECALL_TOOL, SEARCH_TOOL
from app.tools.registry import (
    Action,
    Area,
    Choice,
    Context,
    Output,
    Tool,
    ToolError,
    shorten,
    visible,
)
from app.tools.reminders import REMINDER_TOOLS, ReminderStore
from app.tools.research import RESEARCH_TOOLS
from app.tools.review import REVIEW_TOOL, Review
from app.tools.showing import SHOWING_TOOLS
from app.tools.sight import SIGHT_TOOLS
from app.tools.speaking_up import SPEAKING_UP_TOOLS
from app.tools.speaks_up import SpeaksUp
from app.tools.style import STORY_TOOL, STYLE_TOOL
from app.tools.tasks import TASK_TOOL, Task, TaskStore
from app.tools.terminal import TERMINAL_TOOL
from app.tools.undo import UNDO_TOOL, FileChanges
from app.tools.undo_self import UNDO_SELF_TOOL
from app.tools.watching import WATCH_TOOLS
from app.tools.whereabouts import SELF_TOOLS
from app.voice.answers import phrases_for
from app.voice.speakable import is_shortened, question_aloud
from app.watch.learning import Learning
from app.watch.recall import Recall
from app.watch.showing import Showing
from app.watch.watcher import Watcher

if TYPE_CHECKING:
    from app.night.shift import Shift

log = logging.getLogger(__name__)
TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in [
        *FILE_TOOLS,
        UNDO_TOOL,
        *PROJECT_TOOLS,
        *CODING_TOOLS,
        *BABYSIT_TOOLS,
        TASK_TOOL,
        TERMINAL_TOOL,
        CALCULATOR_TOOL,
        ASSISTANT_TOOL,
        RESTART_TOOL,
        LEVEL_TOOL,
        SELF_IMPROVEMENT_TOOL,
        UNDO_SELF_TOOL,
        DEVELOPER_TOOL,
        *APP_TOOLS,
        *PICTURE_TOOLS,
        *SIGHT_TOOLS,
        GUIDE_TOOL,
        *PC_TOOLS,
        SPOTIFY_TOOL,
        *PREFERENCE_TOOLS,
        *BROWSER_TOOLS,
        *STEP_TOOLS,
        CODE_TOOL,
        *RESEARCH_TOOLS,
        *MEMORY_TOOLS,
        *REMINDER_TOOLS,
        DAY_TOOL,
        REVIEW_TOOL,
        STYLE_TOOL,
        CUSTOM_TOOL,
        MICROPHONE_TOOL,
        *SELF_TOOLS,
        CORRECTIONS_TOOL,
        LESSON_TOOL,
        *WATCH_TOOLS,
        *SHOWING_TOOLS,
        NIGHT_TOOL,
        *SPEAKING_UP_TOOLS,
        RECALL_TOOL,
        SEARCH_TOOL,
        STORY_TOOL,
        ASK_CLAUDE,
    ]
}
_CODING = {tool.name for tool in [*CODING_TOOLS, *BABYSIT_TOOLS]}
_APPS = {
    tool.name
    for tool in [
        *APP_TOOLS,
        *PICTURE_TOOLS,
        *SIGHT_TOOLS,
        GUIDE_TOOL,
        *PC_TOOLS,
        SPOTIFY_TOOL,
        *PREFERENCE_TOOLS,
    ]
} | _CODING
_PICTURES = {tool.name for tool in [*PICTURE_TOOLS, *SIGHT_TOOLS, GUIDE_TOOL]}
_STEPS = {tool.name for tool in [*STEP_TOOLS, CODE_TOOL, *RESEARCH_TOOLS]}
_WATCHING = {
    tool.name for tool in [*WATCH_TOOLS, *SHOWING_TOOLS, NIGHT_TOOL, RECALL_TOOL, SEARCH_TOOL]
}
_SITES = {tool.name for tool in BROWSER_TOOLS} | _STEPS
_PROJECTS = {tool.name for tool in PROJECT_TOOLS} | {TASK_TOOL.name} | _CODING
_MEMORY = {tool.name for tool in MEMORY_TOOLS}
_REMINDERS = {tool.name for tool in REMINDER_TOOLS} | {DAY_TOOL.name, REVIEW_TOOL.name}
_TALKING = {
    STYLE_TOOL.name,
    CUSTOM_TOOL.name,
    MICROPHONE_TOOL.name,
    CORRECTIONS_TOOL.name,
    LESSON_TOOL.name,
    *(tool.name for tool in SPEAKING_UP_TOOLS),
}
# These work without access to the laptop too.
ABOUT_TALKING = frozenset({*_MEMORY, *_REMINDERS, *_TALKING, STORY_TOOL.name, ASK_CLAUDE.name})
# What these tools find is private. Websites say it themselves.
_PRIVATE = {
    "read": "your files",
    "command": "the output of a command",
    "app": "another program",
    "memory": "earlier conversations",
}
PICTURES = "your pictures"
# Whoever wrote what these show, it need not have been the user.
_FROM_OUTSIDE = ("read", "command", "app", "site", "memory", "delegate")
MAX_CALLS_PER_REPLY = 60
MAX_CALLS_WITH_PLAN = 200  # a job with a plan can be long, and goes on where it stopped
MAX_HANDOVERS_PER_REPLY = 3  # each one can use a good part of the plan
GIVE_UP_SECONDS = 20
# How long finding the place of a step may take, and how long Luna needs to get there.
POINT_SECONDS, ARRIVE_SECONDS = 1.0, 0.4
_POINTED = {"click", "click_at", "type_text"}
SHOWN_RESULT_CHARS = 4000
DECLINED = "The user declined this. Nothing was done. Do not try it again; ask what they want."

# The company whose model reads the results, or None for the local model.
Reader = Literal["Claude", "ChatGPT"]
Decision = Choice
CHATGPT_MAY_TELL = "ChatGPT has seen a password or key in this reply and may include it."
LONGEST_WARNING = 90  # characters, for the ear


@dataclass(frozen=True)
class ToolResult:
    text: str
    ok: bool
    image: bytes | None = None
    logged: str | None = None
    on_sent: Callable[[], None] | None = None
    source: str = ""


@dataclass(frozen=True)
class Question:
    """An open question to the user, with the answers that it allows."""

    answer: asyncio.Future[Decision]
    choices: list[Decision]
    tool: str
    reader: Reader | None
    phrases: dict[Decision, str]  # what allows it when it is answered by voice


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class ToolService:
    def __init__(
        self,
        db: Database,
        settings: Callable[[], Settings],
        url: str | None = None,
        browser: BrowserLink | None = None,
    ) -> None:
        self.browser = browser
        self.laptop = Laptop()
        # Set by the app, which also has to stop and start what depends on the settings.
        self.change_settings: Callable[[dict[str, Any]], Awaitable[Settings]] | None = None
        self.hearing: Callable[[], Hearing] = lambda: "off"  # set by the app
        self.preferences = Preferences(db)
        self.memory = MemoryStore(db)
        self.lessons = LessonStore(db)
        self.voice = Voice(db)
        self.tasks = TaskStore(db)
        self.reminders = ReminderStore(db)
        self.review = Review(db)
        self.morning = Morning(db, self.reminders, settings, self.review)
        self.names = HeardNames(db)
        self.changes = FileChanges(db)
        self.claude_code = Watch()
        self.babysitter = Babysitter(self.claude_code)
        self.afterwards = Afterwards(self.claude_code)
        self.speaks_up = SpeaksUp(db, settings, self.claude_code, self.morning)
        self.morning.hushed = self.speaks_up.hushed
        self.improving = Improving(db)
        recall = Recall(db, lambda: settings().recall)
        self.watcher = Watcher(db, lambda: settings().watch, browser, recall)
        self.showing = Showing(db, lambda: settings().watch, browser)
        self.learning = Learning(db, self.lessons, self.watcher.store)
        self.night: Shift | None = None  # set by the app, because it needs Claude
        self.notice: dict[str, Any] | None = None  # shown for a moment by the interface
        self.pages: dict[str, set[str]] = {}  # conversation -> private pages it has read
        self.sources: dict[str, list[tuple[str, str]]] = {}  # conversation -> websites, for reports
        self.url = url  # where the cloud programs can reach the tools
        self.db = db
        self.settings = settings
        self.sessions: dict[str, ToolSession | Reserved] = {}  # by token
        self.waiting: dict[str, Question] = {}  # by action
        with db.transaction() as conn:  # left over from a crash
            conn.execute(
                "UPDATE actions SET state = 'interrupted', finished_at = ?, result = "
                "'The app closed before this finished. It may be partly done.' "
                "WHERE state = 'running'",
                (_now(),),
            )
            conn.execute(
                "UPDATE actions SET state = 'stopped', finished_at = ?, result = "
                "'Nothing was done.' WHERE state = 'waiting'",
                (_now(),),
            )

    @property
    def enabled(self) -> bool:
        return self.settings().tools.enabled

    def usable(self, reader: Reader | None, story: bool = False) -> set[str]:
        """All that can be used, also what is only in the catalogue."""
        return {name for name in TOOLS if self.offers(name, reader, story)}

    def reserve(self, specs: tuple[ToolSpec, ...]) -> Reserved:
        place = Reserved(self.url or "", secrets.token_urlsafe(32), specs)
        self.sessions[place.token] = place
        return place

    def adopt(self, token: str, access: ToolSession) -> None:
        """The program that had this place now works on a reply."""
        self.sessions[token] = access

    def release(self, token: str) -> None:
        self.sessions.pop(token, None)

    def specs(self, reader: Reader | None, story: bool = False) -> tuple[ToolSpec, ...]:
        """As the model is told about them."""
        found = tuple(t.spec for name, t in TOOLS.items() if self.offers(name, reader, story))
        if reader is None:  # its room is so small that every word counts
            for spec in found:
                if spec.name == TERMINAL_TOOL.name:
                    spec.parameters["properties"].pop("minutes")
                if spec.name == ASSISTANT_TOOL.name:  # these can be set after switching away
                    for name in ("claude_effort", "opus_for_hard", "chatgpt_effort"):
                        spec.parameters["properties"].pop(name)
        found = tuple(replace(spec, parameters=compact(spec.parameters)) for spec in found)
        return found if reader is None else in_short(found)

    def offers(self, name: str, reader: Reader | None, story: bool = False) -> bool:
        """In a story nothing real can happen, so there are only its own notes."""
        settings = self.settings()
        if story or name == STORY_TOOL.name:
            return story and name == STORY_TOOL.name and reader is not None
        if name in _MEMORY:  # the local model has too little room for these
            return reader is not None and settings.memory.enabled
        if name in _TALKING or name in _REMINDERS:
            return reader is not None
        if name == ASK_CLAUDE.name:  # works without access to the laptop too
            return reader == "ChatGPT" and settings.chatgpt.delegate and settings.cloud.enabled
        if not self.enabled or (name in _APPS and not settings.tools.apps):
            return False
        if name in _STEPS | _PROJECTS | {"show_tab"} and reader is None:
            return False
        if name in _SITES:
            return settings.tools.browser and bool(self.browser and self.browser.available)
        if name == SEARCH_TOOL.name and not settings.recall.enabled:
            return False
        # The local model cannot see pictures, and has little room for more tools.
        others = {RESTART_TOOL.name, LEVEL_TOOL.name, SELF_IMPROVEMENT_TOOL.name, UNDO_TOOL.name}
        others |= {DEVELOPER_TOOL.name, UNDO_SELF_TOOL.name, *_WATCHING}
        return reader is not None or name not in _PICTURES | others

    def tell(self, text: str) -> None:
        """A pop-up over all windows, with nothing to click."""
        self.notice = {"id": (self.notice or {}).get("id", 0) + 1, "text": text}

    async def trust(self, site: str) -> None:
        """Remembers the user's yes for a site. They can take it back in the settings."""
        known = self.settings().tools.trusted_sites
        if self.change_settings is None or site in known or len(known) >= MOST_TRUSTED:
            return
        await self.change_settings({"tools": {"trusted_sites": [*known, site]}})

    def private_sources(self, conversation_id: str) -> frozenset[str]:
        """Where private content in this conversation came from, in all its replies and by all
        models. What was not sent to a model does not count."""
        found = set()
        for row in self.db.query(
            "SELECT DISTINCT tool, source, CASE WHEN tool = ? THEN arguments END AS command "
            "FROM actions WHERE conversation_id = ? AND withheld = 0 "
            "AND state IN ('done', 'failed')",
            (TERMINAL_TOOL.name, conversation_id),
        ):
            if row["command"] is not None:
                given = json.loads(row["command"])
                command = given.get("command") if isinstance(given, dict) else None
                if not isinstance(command, str) or is_safe_command(command):
                    continue  # it never ran, or tells nothing private
            found.update(row["source"].split("\n"))
            if row["tool"] in TOOLS:
                found.add(_PRIVATE.get(TOOLS[row["tool"]].risk, ""))
        if self.has_pictures(conversation_id):
            found.add(PICTURES)
        return frozenset(found - {""})

    def pages_of(self, conversation_id: str) -> set[str]:
        """The private pages read in a conversation. After a restart of the app only their sites
        are known, which counts as another page."""
        if conversation_id not in self.pages:
            sites = self.private_sources(conversation_id) - {*_PRIVATE.values(), PICTURES}
            self.pages[conversation_id] = {f"https://{site}/?unknown" for site in sites}
        return self.pages[conversation_id]

    def has_pictures(self, conversation_id: str) -> bool:
        return bool(
            self.db.query(
                "SELECT 1 FROM pictures p JOIN messages m ON m.id = p.message_id "
                "WHERE m.conversation_id = ? LIMIT 1",
                (conversation_id,),
            )
        )

    def private_sites(self) -> frozenset[str]:
        rows = self.db.query("SELECT DISTINCT source FROM actions WHERE source != ''")
        return frozenset(site for row in rows for site in row["source"].split("\n"))

    def due(self) -> int | None:
        """The number of something that the app has to start by itself now. What the user wanted
        done afterwards comes first, and has negative numbers."""
        return self.afterwards.due() or self.babysitter.due()

    def due_message(self, number: int) -> str | None:
        return self.afterwards.message(number) if number < 0 else self.babysitter.message(number)

    def user_text(self, conversation_id: str) -> str:
        rows = self.db.query(
            "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user'",
            (conversation_id,),
        )
        return "\n".join(r["content"] for r in rows if not r["content"].startswith(MARKS))

    def may_be_noted(self, conversation_id: str) -> str:
        """What a note about the user may come from: their own words, and the answers as well, as
        long as nothing from outside could have got into them."""
        tools = [name for name, tool in TOOLS.items() if tool.risk in _FROM_OUTSIDE]
        marks = ", ".join("?" * len(tools))
        outside = self.db.query(
            f"SELECT 1 FROM actions WHERE conversation_id = ? AND tool IN ({marks}) "  # noqa: S608
            "AND state IN ('done', 'failed', 'running') LIMIT 1",
            (conversation_id, *tools),
        )
        if outside or self.has_pictures(conversation_id):
            return self.user_text(conversation_id)
        rows = self.db.query(
            "SELECT content FROM messages WHERE conversation_id = ?", (conversation_id,)
        )
        return "\n".join(row["content"] for row in rows)

    def message(self, message_id: str) -> str:
        """What the user wrote or said. Nothing from files, windows or websites is ever in it."""
        rows = self.db.query(
            "SELECT content FROM messages WHERE id = ? AND role = 'user'", (message_id,)
        )
        text = rows[0]["content"] if rows else ""
        if text.startswith(MARKS):  # the app wrote that
            return self.afterwards.words(text)
        return text

    def message_before(self, message_id: str) -> str:
        rows = self.db.query(
            "SELECT m.content FROM messages m JOIN messages now ON now.id = ? "
            "AND m.conversation_id = now.conversation_id AND m.position < now.position "
            "WHERE m.role = 'user' ORDER BY m.position DESC LIMIT 1",
            (message_id,),
        )
        text = rows[0]["content"] if rows else ""
        return "" if text.startswith(MARKS) else text

    def workspace(self) -> Workspace:
        settings = self.settings().tools
        own = personal_folders() if settings.level == "full" else []
        return Workspace([*settings.folders, *own])

    def decide(self, action_id: str, decision: Decision, spoken: str = "") -> bool:
        """`spoken` is what the user said, if the question was answered by voice."""
        question = self.waiting.get(action_id)
        if question is None or question.answer.done() or decision not in question.choices:
            return False
        if spoken:
            with self.db.transaction() as conn:
                conn.execute("UPDATE actions SET spoken = ? WHERE id = ?", (spoken, action_id))
        question.answer.set_result(decision)
        return True

    def decline_unavailable(self) -> None:
        """After a change of the settings: questions about tools that were just turned off."""
        for action_id, question in list(self.waiting.items()):
            if not self.offers(question.tool, question.reader):
                self.decide(action_id, "decline")

    def recent(self, limit: int) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT id, created_at, tool, summary, state, approved, sent_to_cloud, "
            "sent_to_openai, withheld, spoken, result FROM actions WHERE copied = 0 "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) | {"result": shorten(r["result"], SHOWN_RESULT_CHARS)} for r in rows]


@dataclass(frozen=True)
class Reserved:
    """For a program that waits for the next message: it can see the tools, but use none."""

    url: str
    token: str
    known: tuple[ToolSpec, ...]
    busy: bool = False

    def specs(self) -> tuple[ToolSpec, ...]:
        return self.known


class ToolSession:
    """The tool calls of one reply."""

    def __init__(
        self,
        service: ToolService,
        *,
        conversation_id: str,
        question_id: str,
        reader: Reader | None,
        max_chars: int,
        emit: Callable[[dict[str, Any]], None],
        # Gets a function that notes that the task was sent, the model and the task.
        delegate: Callable[[Callable[[], None], str, str], Action] | None = None,
        answers_to: Reader | None = None,
        on_task: Callable[[Task], None] | None = None,
    ) -> None:
        self.token = secrets.token_urlsafe(32)  # lets a cloud program reach this session only
        self.url = service.url or ""
        self._service = service
        self._conversation_id = conversation_id
        self._question_id = question_id
        self.reader = reader
        self.story = service.voice.stories.of(conversation_id)
        self._answers_to = answers_to  # the other company that gets the reader's answer
        self._delegate = delegate
        self._on_task = on_task
        self._handovers = 0
        self._secret_sent = False
        self._max_chars = max_chars
        self._emit = emit
        self._reads_allowed = reader is None  # for the rest of this reply
        self._declined: set[str] = set()
        self._calls = 0
        self.tries = Tries("open_page" in service.usable(reader, self.story is not None))
        self.planned = False  # a plan was made or changed in this reply
        self._worked = 1  # steps that worked since the plan was changed
        self._one_at_a_time = asyncio.Lock()
        self._tasks: set[asyncio.Task[ToolResult]] = set()
        self._redact = Redactor()
        self._areas: dict[str, Area] = {}  # action -> where on the screen it happens
        # action -> the websites it read, to show them
        self._pages: dict[str, list[dict[str, Any]]] = {}
        self._to: dict[str, dict[str, Any]] = {}  # action -> where she goes herself
        self._prompts: dict[str, dict[str, str]] = {}  # action -> what it types or sends
        self._desktop = DesktopSession()
        self._web = WebSession(
            service.browser or BrowserLink(Path()),
            lambda: frozenset(service.settings().tools.trusted_sites),
            lambda: service.private_sources(conversation_id),
            service.private_sites,
            lambda: service.user_text(conversation_id),
            lambda: service.settings().asks_before_sending,
            pages=service.pages_of(conversation_id),
        )
        service.sessions[self.token] = self

    @property
    def busy(self) -> bool:
        return bool(self._tasks)

    def specs(self) -> tuple[ToolSpec, ...]:
        return self._service.specs(self.reader, self.story is not None)

    def _details(self, name: str) -> str:
        spec = TOOLS[name].spec
        return details(replace(spec, parameters=compact(spec.parameters)))

    def _offers(self, name: str) -> bool:
        return self._service.offers(name, self.reader, self.story is not None)

    def start(self, name: str, arguments: Any) -> asyncio.Task[ToolResult]:
        task = asyncio.create_task(self.call(name, arguments))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def close(self) -> None:
        self._service.sessions.pop(self.token, None)
        self._desktop.stop.set()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def call(self, name: str, arguments: Any) -> ToolResult:
        async with self._one_at_a_time:
            self._calls += 1
            if self._calls > MAX_CALLS_PER_REPLY:
                planned = self._service.tasks.unfinished(self._conversation_id)
                if not planned or self._calls > MAX_CALLS_WITH_PLAN:
                    return ToolResult(
                        "Too many tool calls in one reply. Tell the user how far you got. They can "
                        "say “go on”.",
                        False,
                    )
            called = name if name != ABILITY else unwrap(arguments)[0]
            if problem := self.tries.blocked(called, arguments):
                return ToolResult(problem, False)
            result = await self._call(name, arguments)
            if result.ok and called == TASK_TOOL.name:
                self._worked = 0
                self.tries.next_step()
            elif result.ok:
                self._worked += 1
            hint = self.tries.after(called, arguments, result.ok, result.text)
            return replace(result, text=f"{result.text}\n\n{hint}") if hint else result

    def left_over(self) -> LeftOver:
        """How the steps of this reply ended."""
        task = self._service.tasks.unfinished(self._conversation_id) if self.planned else None
        stuck = self.tries.given_up or self.tries.refused or self._calls > MAX_CALLS_PER_REPLY
        return LeftOver(None if stuck else task, "" if stuck else self.tries.last)

    async def _call(self, name: str, arguments: Any) -> ToolResult:
        if name == ABILITY:
            name, arguments, given = unwrap(arguments)
            tool = TOOLS.get(name)
            if tool and self._offers(name) and not given and tool.arguments.model_fields:
                needs = any(f.is_required() for f in tool.arguments.model_fields.values())
                if needs:
                    return ToolResult(self._details(name), True)
        action_id = str(uuid.uuid4())
        key = f"{name} {json.dumps(arguments, sort_keys=True, default=str)}"
        try:
            tool, action = await self._prepare(action_id, name, arguments)
        except ToolError as exc:
            self._insert(action_id, name, arguments, f"Tried to use {name}", "failed", str(exc))
            return ToolResult(str(exc), False)
        if key in self._declined:
            return ToolResult(DECLINED, False)

        level = self._service.settings().tools.level
        if (decided := verdict(tool, action, level)) == "refuse":
            self._insert(action_id, name, arguments, action.summary, "failed", REFUSED)
            return ToolResult(REFUSED, False)
        if action.prompt:
            self._prompts[action_id] = {"text": action.prompt, "said": ""}
        asks = decided == "ask" or (self._asks_before_sending and self._shares(tool, action))
        self._insert(action_id, name, arguments, action.summary, "waiting" if asks else "running")
        try:
            if asks:
                decision = await self._ask(action_id, tool, action)
                if decision == "decline":
                    self._declined.add(key)
                    self._finish(action_id, "declined", "Nothing was done.")
                    return ToolResult(DECLINED, False)
                if decision == "allow_reads" and tool.risk in ("read", "memory"):
                    self._reads_allowed = True
                if decision == "allow_app" and action.app:
                    self._desktop.allowed.add(action.app.key)
                if action.on_approved:
                    action.on_approved(decision)
                if action.remember and decision == "allow":
                    await self._service.trust(action.remember)
                # Files and settings may have changed while the question was open.
                _, again = await self._prepare(action_id, name, arguments)
                same = (again.summary, again.detail, again.app, again.place) == (
                    action.summary,
                    action.detail,
                    action.app,
                    action.place,
                )
                if not same or (again.still_valid and not again.still_valid(action)):
                    raise ToolError("Something changed after the approval. Nothing was done.")
                action = again
                self._start_approved(action_id)
            if action.app:
                self._desktop.seen.add(action.app.key)
            elif tool.risk == "site" and action.always_ask and action.on_approved:
                action.on_approved("allow")  # the tools for sites remember which ones may be used
            if tool.risk == "delegate":
                self._handovers += 1
            await self._point_at(action_id, action.area)
            if tool.name in _POINTED and action_id in self._areas:
                await asyncio.sleep(ARRIVE_SECONDS)  # so that she is there when it happens
            output = await self._run(tool, action)
            if isinstance(output, Output):
                if action_id in self._prompts:
                    self._prompts[action_id]["said"] = output.said
                if output.page:
                    self._pages[action_id] = [output.page | {"read": True}]
                result = ToolResult(
                    output.text, True, output.image, output.logged, output.on_sent, output.source
                )
            else:
                result = ToolResult(output, True)
            if action.to:
                self._to[action_id] = action.to
            if action.area_after:
                await self._point_at(action_id, action.area_after, show=False)
        except ToolError as exc:
            result = ToolResult(str(exc), False)
        except asyncio.CancelledError as exc:
            started = self._state(action_id) == "running"
            note = exc.args[0] if exc.args and isinstance(exc.args[0], Finished) else None
            if note:  # a file operation that could not be interrupted, so it completed
                if self.reader:  # the reply ended before the result could be sent
                    self._flag(action_id, "withheld")
                self._finish(action_id, "done" if note.ok else "failed", note.text)
            else:
                text = "Stopped by the user. It may be partly done."
                self._finish(action_id, "stopped", text if started else "Nothing was done.")
            raise
        except Exception:
            log.exception("The tool %s failed unexpectedly", name)
            result = ToolResult("The tool failed unexpectedly.", False)

        secret = self._redact(result.text) != result.text
        if self.reader and self._asks_before_sending and (secret or result.image):
            try:
                result = await self._ask_before_sending(action_id, tool, action, result, secret)
            except asyncio.CancelledError:
                self._flag(action_id, "withheld")
                self._finish(action_id, "done", "It finished, but the result was not sent.")
                raise
        if result.source:
            self._set_source(action_id, result.source)
        self._finish(action_id, "done" if result.ok else "failed", result.logged or result.text)
        if result.on_sent:
            result.on_sent()
        return result

    @property
    def _asks_before_sending(self) -> bool:
        return self._service.settings().asks_before_sending

    def _shares(self, tool: Tool, action: Action) -> bool:
        """Whether a model learns something new. Asked only if the user confirms every message."""
        if tool.risk == "delegate":
            return action.always_ask or self._secret_sent
        if tool.risk in ("read", "memory"):
            return not self._reads_allowed
        if tool.risk == "app" and action.app:
            return action.app.key not in self._desktop.allowed
        return tool.risk == "site" and action.always_ask

    async def _prepare(self, action_id: str, name: str, arguments: Any) -> tuple[Tool, Action]:
        tool = TOOLS.get(name)
        if tool is None or not self._offers(name):
            if not self._service.enabled and not self.story:
                raise ToolError("The user has turned the tools off.")
            names = ", ".join(n for n in TOOLS if self._offers(n))
            raise ToolError(f"There is no tool called {name}. Use one of: {names}.")
        if tool.risk == "delegate" and self._handovers >= MAX_HANDOVERS_PER_REPLY:
            raise ToolError("Claude was asked often enough in this reply. Finish it now.")
        if name in _APPS and not programs.known():  # needed to recognise games
            with contextlib.suppress(uia.Gone):
                await uia.on_worker(programs.catalogue)
        try:
            given = tool.arguments.model_validate(arguments or {})
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
            )
            more = f"\n{self._details(name)}" if name in SELDOM and self.reader else ""
            raise ToolError(f"Wrong arguments for {name}: {problems}{more}") from exc
        try:
            self._desktop.full = self._service.settings().tools.level == "full"
            delegate = self._delegate and partial(
                self._delegate, partial(self._flag, action_id, "sent_to_cloud")
            )
            context = Context(
                self._service.workspace(),
                self._max_chars,
                self._desktop,
                self._web,
                self._service.laptop,
                self._service.preferences,
                self._service.message(self._question_id),
                self._service.message_before(self._question_id),
                self._call,
                delegate,
                self._service.settings,
                self._service.change_settings,
                self._service.memory,
                self._service.voice,
                self.story,
                partial(self._service.may_be_noted, self._conversation_id),
                self._conversation_id or None,
                self._question_id,
                self.reader or "",
                self._service.tasks,
                self._show_task,
                self._service.names,
                self._service.changes,
                self._service.reminders,
                self._service.morning,
                self._service.claude_code.expect,
                self._service.improving,
                self._read_outside,
                hearing=self._service.hearing,
                lessons=self._service.lessons,
                review=self._service.review,
                watcher=self._service.watcher,
                showing=self._service.showing,
                night=self._service.night,
                speaks_up=self._service.speaks_up,
                babysitter=self._service.babysitter,
                afterwards=self._service.afterwards,
                agreed=self._service.afterwards.running,
                sources=self._service.sources.setdefault(self._conversation_id, []),
                point=partial(self._point, action_id),
                show_pages=partial(self._show_pages, action_id),
                wrote=partial(self._service.user_text, self._conversation_id),
                steps_since_plan=lambda: self._worked,
            )
            action = tool.prepare(context, given)
            if inspect.isawaitable(action):
                action = await action
            if action.unasked and self._service.settings().tools.level == "full":
                raise ToolError(f"Nothing was changed. {action.unasked}")
            return tool, replace(action, summary=visible(action.summary))
        except (OSError, ValueError) as exc:
            raise ToolError(f"{name} cannot use this path.") from exc

    @property
    def _readers(self) -> str:
        if self._service.offers(ASK_CLAUDE.name, self.reader):
            return "ChatGPT, which can pass it on to Claude"
        if self._answers_to:
            return f"{self.reader}, whose answer also goes to {self._answers_to}"
        return str(self.reader)

    def _read_outside(self) -> bool:
        names = [name for name, tool in TOOLS.items() if tool.risk in _FROM_OUTSIDE]
        return self._service.has_pictures(
            self._conversation_id
        ) or self._service.improving.read_outside(self._conversation_id, names)

    async def _run(self, tool: Tool, action: Action) -> str | Output:
        if tool.risk in ("pc", "command", "app"):
            self._service.laptop.acted()
        task = asyncio.create_task(action.run())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if tool.risk in ("command", "delegate", "site", "pc"):
                task.cancel()
            if action.interrupt:
                action.interrupt()
            limit = GIVE_UP_SECONDS if action.interrupt else None  # it waits for other programs
            if not (await asyncio.wait({task}, timeout=limit))[0]:
                uia.replace_worker()
                task.cancel()
                text = "The program did not answer. It is unknown whether this step happened."
                raise asyncio.CancelledError(Finished(text, False)) from None
            if task.cancelled():
                raise
            error = task.exception()
            output = str(error) if error else task.result()
            text = output.text if isinstance(output, Output) else output
            finished = Finished(text, error is None)
            raise asyncio.CancelledError(finished) from None

    async def _ask(self, action_id: str, tool: Tool, action: Action) -> Decision:
        notes = list(action.notes)
        choices: list[Decision] = ["allow", "decline"]
        if tool.risk == "app" and action.app:
            if action.confirms:
                pass  # the question is the text itself, and nothing should distract from it
            elif action.always_ask:
                notes.append("This step can have consequences, so it is asked every time.")
            else:
                choices[0] = "allow_app"
                notes.append(
                    f"This lets the assistant read {action.app.name}, click and type in it until "
                    "this reply ends. Steps such as sending or deleting are asked separately."
                )
            if self.reader and self._asks_before_sending:
                notes.append(f"What the window shows is sent to {self._readers}.")
        elif tool.risk == "site":
            choices = list(action.choices)
            if self.reader:
                notes.append(f"What the pages show is sent to {self._readers}.")
        elif self.reader and tool.risk in ("read", "memory"):
            notes.append(f"What it finds is sent to {self._readers}.")
            choices.insert(1, "allow_reads")
        elif self.reader and tool.risk == "command":
            notes.append(f"The output is sent to {self._readers}.")
        elif tool.risk == "delegate" and self._secret_sent:
            notes.append(CHATGPT_MAY_TELL)
        return await self._wait(
            action_id,
            tool.name,
            action.summary,
            action.detail,
            notes,
            choices,
            action.image,
            action.spoken,
            action.phrase or ("delete it" if action.deletes else ""),
            action.in_full,
            title=action.title,
            warn=action.warn or self._warning(tool, action),
        )

    def _warning(self, tool: Tool, action: Action) -> str:
        if tool.risk == "delegate" and self._secret_sent:
            return CHATGPT_MAY_TELL
        # Why a step on the laptop is asked is a short sentence of the app, such as unsaved work.
        first = action.notes[0] if tool.risk == "pc" and action.notes and not action.spoken else ""
        return first if len(first) <= LONGEST_WARNING else ""

    async def _ask_before_sending(
        self, action_id: str, tool: Tool, action: Action, result: ToolResult, secret: bool
    ) -> ToolResult:
        reason = (
            "It seems to contain a password or key."
            if secret
            else f"{self.reader} has not seen it yet."
        )
        decision = await self._wait(
            action_id,
            tool.name,
            f"Send the result to {self.reader}? ({action.summary})",
            result.text,
            [reason, f"It is sent to {self._readers}."],
            ["allow", "decline"],
            result.image,
            title=f"Send the result to {self.reader}",
            warn=reason if secret else "",
        )
        if decision == "decline":
            self._flag(action_id, "withheld")
            how = "It worked" if result.ok else "It failed"
            text = f"{how}, but the user does not want to send the result. Do not try again."
            return ToolResult(text, result.ok)
        self._secret_sent = self._secret_sent or secret
        return result

    async def _wait(
        self,
        action_id: str,
        tool: str,
        summary: str,
        detail: str,
        notes: list[str],
        choices: list[Decision],
        image: bytes | None = None,
        spoken: str = "",
        phrase: str = "",
        in_full: str = "",
        *,
        title: str = "",
        warn: str = "",
    ) -> Decision:
        future = asyncio.get_running_loop().create_future()
        phrases = phrases_for(summary, choices, is_shortened(summary, detail), phrase)
        self._service.waiting[action_id] = Question(future, choices, tool, self.reader, phrases)
        prompt = self._prompts.get(action_id)
        self._emit(
            ({"prompt": dict(prompt)} if prompt else {})
            | {
                "id": action_id,
                "tool": tool,
                "state": "waiting",
                "summary": summary,
                "title": title or summary,
                "warn": warn,
                "detail": detail,
                "notes": notes,
                "choices": choices,
                "aloud": question_aloud(
                    summary, detail, warn, spoken or (f"{title}?" if title else "")
                ),
                "in_full": question_aloud(summary, detail, warn, in_full) if in_full else None,
                "image": f"data:image/png;base64,{base64.b64encode(image).decode()}"
                if image
                else None,
            }
        )
        try:
            return await future
        finally:
            del self._service.waiting[action_id]

    # Log --------------------------------------------------------------------------------

    def _insert(
        self, action_id: str, tool: str, arguments: Any, summary: str, state: str, result: str = ""
    ) -> None:
        with self._service.db.transaction() as conn:
            conn.execute(
                # The conversation may have been deleted meanwhile; then both links stay empty.
                "INSERT INTO actions (id, conversation_id, question_id, created_at, finished_at, "
                "tool, arguments, summary, state, result, sent_to_cloud, sent_to_openai) "
                "VALUES (?, (SELECT id FROM conversations WHERE id = ?), (SELECT id FROM messages "
                "WHERE id = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    action_id,
                    self._conversation_id,
                    self._question_id,
                    _now(),
                    _now() if state == "failed" else None,
                    tool,
                    json.dumps(arguments, ensure_ascii=False, default=str),
                    summary,
                    state,
                    result,
                    self.reader == "Claude",
                    self.reader == "ChatGPT",
                ),
            )
        if state != "waiting":  # the question itself is sent by _wait
            self._show(action_id)

    def _start_approved(self, action_id: str) -> None:
        with self._service.db.transaction() as conn:
            conn.execute(
                "UPDATE actions SET state = 'running', approved = 1 WHERE id = ?", (action_id,)
            )
        self._show(action_id)

    def _finish(self, action_id: str, state: str, result: str) -> None:
        with self._service.db.transaction() as conn:
            conn.execute(
                "UPDATE actions SET state = ?, result = ?, finished_at = ? WHERE id = ?",
                (state, result, _now(), action_id),
            )
        self._show(action_id)

    def _flag(self, action_id: str, column: Literal["withheld", "sent_to_cloud"]) -> None:
        with self._service.db.transaction() as conn:
            conn.execute(f"UPDATE actions SET {column} = 1 WHERE id = ?", (action_id,))  # noqa: S608

    def _set_source(self, action_id: str, source: str) -> None:
        with self._service.db.transaction() as conn:
            conn.execute("UPDATE actions SET source = ? WHERE id = ?", (source, action_id))

    def _state(self, action_id: str) -> str:
        return self._service.db.query("SELECT state FROM actions WHERE id = ?", (action_id,))[0][0]

    async def _point_at(
        self, action_id: str, find: Callable[[], Area | None] | None, show: bool = True
    ) -> None:
        """Tells the interface where a step happens. It is only for the eye, so nothing fails."""
        if find is None:
            return
        try:
            area = await asyncio.wait_for(uia.on_worker(find), POINT_SECONDS)
        except Exception:
            return
        if area:
            self._areas[action_id] = area
            if show:
                self._show(action_id)

    def _point(self, action_id: str, area: Area) -> None:
        self._areas[action_id] = area
        self._show(action_id)

    def _show_pages(self, action_id: str, pages: list[dict[str, Any]]) -> None:
        self._pages[action_id] = list(pages)
        self._show(action_id)

    def _show_task(self, task: Task) -> None:
        self.planned = True
        if self._on_task:
            self._on_task(task)

    def _show(self, action_id: str) -> None:
        row = self._service.db.query(
            "SELECT id, tool, state, summary, result FROM actions WHERE id = ?", (action_id,)
        )[0]
        shown = dict(row) | {"result": shorten(row["result"], SHOWN_RESULT_CHARS)}
        if area := self._areas.get(action_id):
            shown["area"] = area
        if pages := self._pages.get(action_id):
            shown["pages"] = pages
        if to := self._to.get(action_id):
            shown["to"] = to
        if prompt := self._prompts.get(action_id):
            shown["prompt"] = dict(prompt)
        self._emit(shown)


@dataclass(frozen=True)
class LeftOver:
    """What is still open when the model ends its reply."""

    task: Task | None = None  # with steps to do
    problem: str = ""  # of the last step, if it failed and could be tried in another way


@dataclass(frozen=True)
class Finished:
    """What an action achieved although the reply was stopped while it ran."""

    text: str
    ok: bool
