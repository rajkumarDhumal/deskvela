"""What a tool is. The model only ever names a tool and its arguments; the app does the rest."""

from __future__ import annotations

import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from app.brief import Said
from app.providers.base import ToolSpec

if TYPE_CHECKING:
    from app.browser.session import WebSession
    from app.config import Settings
    from app.conversation import Story, Voice
    from app.desktop.laptop import Laptop
    from app.desktop.session import DesktopSession
    from app.night.shift import Shift
    from app.tools.babysit import Afterwards, Babysitter
    from app.tools.improving import Improving
    from app.tools.lessons import LessonStore
    from app.tools.memories import MemoryStore
    from app.tools.microphone import Hearing
    from app.tools.morning import Morning
    from app.tools.names import HeardNames
    from app.tools.paths import Workspace
    from app.tools.preferences import Preferences
    from app.tools.reminders import ReminderStore
    from app.tools.review import Review
    from app.tools.speaks_up import SpeaksUp
    from app.tools.tasks import Task, TaskStore
    from app.tools.undo import FileChanges
    from app.watch.showing import Showing
    from app.watch.watcher import Watcher

# none: touches nothing. read: looks at approved folders. change: alters files there.
# command: can do anything the user can. app: uses a program the user allowed for this reply.
# site: uses a website, and decides for itself when to ask.
# pc: controls the laptop. The rules in pc_rules.py decide when it happens without a question.
# memory: looks at earlier conversations and what is known about the user.
# delegate: hands the task to another model, whose own tool calls are checked like all others.
Risk = Literal["none", "read", "change", "command", "app", "site", "pc", "memory", "delegate"]
Choice = Literal["allow", "allow_reads", "allow_app", "decline"]


Area = tuple[int, int, int, int]  # left, top, right, bottom in real pixels


class ToolError(Exception):
    """A problem to report to the model and the user as it is."""


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StepResult(Protocol):
    text: str
    ok: bool


@dataclass(frozen=True)
class Context:
    workspace: Workspace
    max_chars: int  # longest result the current model can take in
    desktop: DesktopSession
    web: WebSession
    laptop: Laptop
    preferences: Preferences
    asked: str  # the message of the user that this reply answers
    earlier: str  # the one before it in this conversation
    # Carries out another tool of the kind "pc", with all its rules and questions.
    run_step: Callable[[str, dict[str, Any]], Awaitable[StepResult]]
    # Starts Claude with a task. Only set for models that may do that.
    delegate: Callable[[str, str], Action] | None = None
    settings: Callable[[], Settings] | None = None
    # Changes settings like the interface does. Only set in the running app.
    change_settings: Callable[[dict[str, Any]], Awaitable[Settings]] | None = None
    memory: MemoryStore | None = None
    voice: Voice | None = None
    story: Story | None = None  # only in a conversation that belongs to one
    # All that a note about the user may come from.
    said: Callable[[], str] = str
    conversation_id: str | None = None
    question_id: str = ""
    reader: str = ""  # the company that reads the results
    tasks: TaskStore | None = None
    show_task: Callable[[Task], None] | None = None  # in the interface
    names: HeardNames | None = None
    changes: FileChanges | None = None  # what can be undone
    reminders: ReminderStore | None = None
    morning: Morning | None = None
    # Told which Claude Code chat got a prompt, so that its end is news for the user.
    expect_claude_code: Callable[[str], None] | None = None
    improving: Improving | None = None
    # Whether something that others may have written was read in this conversation lately.
    read_outside: Callable[[], bool] = lambda: True
    # Whether the microphone is on, starting or off.
    hearing: Callable[[], Hearing] = lambda: "off"
    review: Review | None = None
    lessons: LessonStore | None = None
    watcher: Watcher | None = None
    showing: Showing | None = None
    night: Shift | None = None
    speaks_up: SpeaksUp | None = None
    babysitter: Babysitter | None = None
    afterwards: Afterwards | None = None
    agreed: bool = False  # the app does what the user asked for earlier, for a certain moment
    sources: list[tuple[str, str]] = field(default_factory=list)  # address and title of pages read
    # Pop-ups of several pages, while a tool is still reading them.
    show_pages: Callable[[list[dict[str, Any]]], None] = lambda pages: None
    # Shows where a step happens while it still runs.
    point: Callable[[Area], None] = lambda area: None
    wrote: Callable[[], str] = str  # all that the user wrote or said in this conversation
    steps_since_plan: Callable[[], int] | None = None  # that worked, since work_plan was called


@dataclass(frozen=True)
class AppAccess:
    key: str  # what is allowed, normally the path of the program
    name: str


@dataclass(frozen=True)
class Output:
    """A result with more than text."""

    text: str
    image: bytes | None = None  # PNG
    logged: str | None = None  # kept in the log and the conversation instead of the text
    on_sent: Callable[[], None] | None = None  # called once the model may read the text
    source: str = ""  # the private websites it comes from, one per line
    page: dict[str, Any] | None = None  # a website, for the pop-up in Developer mode; never stored
    said: Said = ""  # what certainly happened to the prompt of the action


@dataclass(frozen=True)
class Action:
    """A checked call that has not run yet. Summary and detail are what the user approves, so they
    are written by the app and never by the model."""

    summary: str
    run: Callable[[], Awaitable[str | Output]]
    detail: str = ""
    notes: tuple[str, ...] = ()
    app: AppAccess | None = None  # the program it uses, for tools with the risk "app"
    always_ask: bool = False  # ask even if the program is allowed. For sites: whether to ask
    free: bool = False  # for "pc", "command" and "change": a fixed rule says it is harmless
    deletes: bool = False  # deletes files, or may do it. This is asked at every level
    confirms: bool = False  # sends the user's words to Claude Code. Asked at every level too
    important: bool = False  # sends, installs, or cannot be undone. Asked at every level too
    visit: bool = False  # for sites: it only asks because the site is new in this reply
    unasked: str = ""  # why it must not happen without a question
    interrupt: Callable[[], None] | None = None  # makes a running action end soon
    image: bytes | None = None  # shown with the question
    # Compares this action, prepared again after the approval, with the approved one.
    still_valid: Callable[[Action], bool] | None = None
    spot: Any = None  # what still_valid compares
    # Where on the screen it happens, and where its result is. For the overlay, which goes there.
    area: Callable[[], Area | None] | None = None
    area_after: Callable[[], Area | None] | None = None
    place: Any = None  # which window and document it is about; must also be the same afterwards
    # Only for sites: the possible answers, what a yes changes, and the question for the ear.
    choices: tuple[Choice, ...] = ("allow", "decline")
    on_approved: Callable[[Choice], None] | None = None
    remember: str = ""  # the site that needs no question any more after the user's own yes
    spoken: str = ""
    title: str = ""  # what it does in a few words, if the summary is not that. For card and ear
    warn: str = ""  # the one thing the user has to know before a yes, in a few words
    in_full: str = ""  # the longer question, read only if the user asks for it
    phrase: str = ""  # has to be said after "yes", if the usual one is not clear enough
    # Only for her own moves: what the interface should do, see whereabouts.py.
    to: dict[str, Any] = field(default_factory=dict)
    prompt: str = ""  # a prompt or message that is typed or sent. The answer must not repeat it


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[Arguments]
    risk: Risk
    prepare: Callable[[Context, Any], Action | Awaitable[Action]]

    @property
    def spec(self) -> ToolSpec:
        schema = self.arguments.model_json_schema()
        schema.pop("title", None)
        for about in schema.get("properties", {}).values():
            about.pop("title", None)
        return ToolSpec(self.name, self.description, schema)


def visible(text: str) -> str:
    """Makes invisible and direction-changing characters visible, so that approved text cannot look
    different from what it is."""
    return "".join(
        char
        if char in "\n\t" or unicodedata.category(char) not in ("Cc", "Cf", "Co", "Cs")
        else f"⟨U+{ord(char):04X}⟩"
        for char in text.replace("\r\n", "\n")
    )


def shorten(text: str, limit: int, hint: str = "") -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n[Cut off here: {len(text) - limit} more characters.{hint}]"
