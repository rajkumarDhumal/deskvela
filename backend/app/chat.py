"""Conversations: storage, context selection and streaming replies."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from functools import partial
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.brief import MOST_SENTENCES, ON_THE_WAY, Said, brief, only
from app.cloud.claude_cli import ClaudeCli
from app.cloud.cli import pictures_in
from app.cloud.codex_cli import ChatGptCodex
from app.config import PROJECT_ROOT, Settings
from app.conversation import Story
from app.db import Database
from app.earlier import Earlier
from app.local.provider import LocalProvider, LowMemory
from app.logging_setup import Redactor
from app.pictures import MOST, SHOWN, PictureStore, read_picture
from app.place import told as place_told
from app.place import without_numbers
from app.providers.base import (
    ChatEvent,
    ChatMessage,
    ChatRequest,
    Completed,
    Picture,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolCall,
    ToolSpec,
)
from app.routing import Decision, Target, decide
from app.summary import (
    LONGEST,
    QUIET_SECONDS,
    ROUNDS,
    Summary,
    SummaryStore,
    material,
    split,
    told,
)
from app.thought import has_parts, is_hard, misunderstood, needs_thought
from app.tools import ToolService, ToolSession
from app.tools.delegate import ASK_CLAUDE
from app.tools.lessons import LESSON_TOOL
from app.tools.memories import Memory
from app.tools.registry import Action, Output, ToolError, shorten, visible
from app.tools.reminders import told as reminders_told
from app.tools.runner import ABOUT_TALKING, DECLINED, Reader
from app.tools.sight import glance
from app.tools.tasks import TASK_TOOL
from app.tools.tasks import told as task_told
from app.varied import told as worn_out
from app.voice.speaking import VOICES

log = logging.getLogger(__name__)
CHARS_PER_TOKEN = 3  # deliberately low, so the estimate errs on the safe side
PICTURE_TOKENS = 1600  # about what the largest one costs
POOR_SOUND = 0.5  # below this, two speech models heard different things
TITLE_LENGTH = 60
MAX_STEPS = 30  # model turns in one reply
MOST_ROUNDS = 4  # how often the app itself lets a reply go on
READERS: dict[Target, Reader | None] = {"local": None, "cloud": "Claude", "chatgpt": "ChatGPT"}
# Where the database notes that a company has received a text.
SENT_COLUMNS: dict[Target, str] = {"cloud": "sent_to_cloud", "chatgpt": "sent_to_openai"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 8


def _size(message: ChatMessage) -> int:
    return _tokens(as_text(message)) + PICTURE_TOKENS * len(pictures_in([message]))


def as_text(message: ChatMessage) -> str:
    calls = [f"{c.name} {json.dumps(c.arguments, ensure_ascii=False)}" for c in message.tool_calls]
    pictures = ["[Picture]" if p.data is not None else "[Picture, not sent again]"
                for p in message.pictures]  # fmt: skip
    return "\n".join([*([message.content] if message.content else []), *pictures, *calls])


def select_context(
    system: str, history: list[ChatMessage], context_length: int, reserved: int = 0
) -> list[ChatMessage]:
    """The system prompt plus the newest messages that fit, leaving a quarter for the reply."""
    budget = context_length * 3 // 4 - _tokens(system) - reserved
    kept: list[ChatMessage] = []
    for message in reversed(history):
        budget -= _size(message)
        if budget < 0 and kept:
            break
        kept.append(message)
    kept.reverse()
    while len(kept) > 1 and kept[0].role != "user":
        kept.pop(0)  # a conversation has to start with the user
    return [ChatMessage("system", system), *kept]


def fit(messages: list[ChatMessage], question: int, budget: int) -> list[ChatMessage]:
    """Makes room while tools fill the context: first older conversation goes, then the oldest
    tool results of this reply. `question` is the position of the message being answered."""
    messages = list(messages)
    total = sum(map(_size, messages))
    while total > budget and question > 1:
        total -= _size(messages.pop(1))
        question -= 1
        while question > 1 and messages[1].role != "user":
            total -= _size(messages.pop(1))
            question -= 1
    for index in range(question + 1, len(messages) - 1):
        if total <= budget:
            break
        if messages[index].role == "tool":
            total -= _size(messages[index])
            messages[index] = replace(messages[index], content="[Removed to save space]")
            total += _size(messages[index])
    return messages


@dataclass(frozen=True)
class Entry:
    """One message of the history and the database row it came from."""

    message: ChatMessage
    table: str
    id: str
    sent_to: frozenset[Target]


def _sent_to(row: dict[str, Any]) -> frozenset[Target]:
    return frozenset(target for target, column in SENT_COLUMNS.items() if row[column])


@dataclass(frozen=True)
class Plan:
    """Exactly what will be sent, and to whom. Fixed before anything is stored or sent."""

    text: str
    conversation_id: str | None
    decision: Decision
    request: ChatRequest
    history: tuple[Entry, ...]  # the earlier messages contained in the request
    tools: tuple[ToolSpec, ...] = ()
    memories: tuple[Memory, ...] = ()  # the notes about the user contained in the request
    fitting: tuple[Memory, ...] = ()  # those of them that were chosen for this message
    story_id: str | None = None
    again: str | None = None  # the question that is answered once more
    edit: str | None = None  # the question that this one replaces, in a copy of the conversation
    room: int = 0  # for the conversation, in tokens

    @property
    def digest(self) -> str:
        content = [self.request.model, *((m.role, as_text(m)) for m in self.request.messages)]
        code = hashlib.sha256(json.dumps(content).encode())
        for picture in pictures_in(self.request.messages):
            code.update(picture.data or b"")
        return code.hexdigest()


class ApprovalRequired(Exception):
    def __init__(self, plan: Plan, reasons: list[str], also_sent: list[str]) -> None:
        super().__init__("approval required")
        self.preview = {
            "code": "approval_required",
            "message": "Nothing has been sent yet.",
            "approval": plan.digest,
            "target": plan.decision.target,
            "service": READERS[plan.decision.target],
            "passes_on": any(tool.name == ASK_CLAUDE.name for tool in plan.tools),
            "model": plan.request.model,
            "reasons": reasons,
            "messages": [{"role": m.role, "content": as_text(m)} for m in plan.request.messages],
            "also_sent": also_sent,
        }


class CannotRepeat(Exception):
    pass


@dataclass(frozen=True)
class System:
    """The instructions for one reply, with what can be used in it."""

    text: str
    tools: tuple[ToolSpec, ...]
    memories: tuple[Memory, ...] = ()
    fitting: tuple[Memory, ...] = ()
    now: str = ""  # for a cloud program: what differs from message to message

    @classmethod
    def of(cls, parts: list[str], *rest: Any) -> System:
        return cls("\n\n".join(part for part in parts if part), *rest)


class Reply:
    """What is written in one reply. That is one message, unless ChatGPT hands the task to Claude:
    then each of them has messages of its own."""

    def __init__(
        self, emit: Callable[[dict[str, Any]], None], save: Callable[..., str | None]
    ) -> None:
        self.emit = emit
        self._save = save
        self._ended: str | None = None  # how the message of the previous author ended

    def begin(self, provider: str, model: str, sent_to: frozenset[Target]) -> None:
        if self._ended:
            event = {"type": "author", "provider": provider, "model": model}
            self.emit(event | {"previous_status": self._ended})
        self.provider, self.model, self._sent_to = provider, model, sent_to
        self._parts: list[str] = []
        self._separate = False  # text after a tool call starts a new paragraph
        self._since = 0  # how many parts there were at the last step
        self._prompt = ""  # the last prompt that was typed or sent in this message
        self._held: list[str] = []  # what is written after that, until it was made short
        self._ending = ""  # the state in which that step ended
        self._said: Said = ""  # what certainly happened
        self._more = False  # something else was done as well, and belongs in the answer

    def show_action(self, action: dict[str, Any]) -> None:
        if prompt := action.get("prompt"):
            action = {key: value for key, value in action.items() if key != "prompt"}
            self._around_prompt(action["state"], prompt)
        elif action["state"] == "done" and action["tool"] not in ON_THE_WAY:
            self._more = True
        self._separate = bool(self._parts)
        self._since = len(self._parts)
        if self._held:
            self._held.append("\n\n")
        self.emit({"type": "action", "action": action})

    def _around_prompt(self, state: str, prompt: dict[str, Any]) -> None:
        self._prompt = prompt["text"]
        before = "".join(self._parts[self._since :])
        if (short := brief(before, self._prompt, None)) != before.strip():
            gap = "\n\n" if self._since and short else ""
            self._parts[self._since :] = [gap + short] if short else []
            self.emit({"type": "rewrite", "text": "".join(self._parts)})
        if state in ("done", "declined", "failed"):
            self._ending, self._said = state, prompt["said"] if state == "done" else ""

    def _shortened(self) -> str:
        """What is left of the words after a prompt."""
        text = "".join(self._held)
        if self._said and not self._more:
            short = only(text, self._prompt, self._said)
        else:
            most = None if self._more or self._ending == "failed" else MOST_SENTENCES
            nothing = {"typed": "Typed.", "sent": "Sent."}.get(self._said, "")
            if self._ending == "declined":
                nothing = "Not sent."
            short = brief(text, self._prompt, most) or nothing
        if len(short) < len(text.strip()):
            log.info("Words around a prompt: %d of %d characters kept", len(short), len(text))
        return short

    def take(self, event: ChatEvent) -> None:
        if isinstance(event, Completed):
            self.model = event.model or self.model
            self._separate = bool(self._parts)  # if the reply goes on
        elif isinstance(event, ThinkingDelta):
            self.emit({"type": "thinking", "text": event.text})
        elif isinstance(event, TextDelta) and self._ending:
            self._held.append(event.text)
        elif isinstance(event, TextDelta):
            text = f"\n\n{event.text.lstrip()}" if self._separate else event.text
            if not self._parts:
                text = text.lstrip("\r\n")
            self._separate = self._separate and not event.text.strip()
            if text and not self._separate:
                self._parts.append(text)
                self.emit({"type": "text", "text": text})

    @property
    def about_prompt(self) -> bool:
        """Whether the words after a prompt are being shortened."""
        return bool(self._ending)

    def end(self, status: str) -> tuple[str, str | None]:
        """What was written, and the id under which it was saved."""
        if self._ending:
            short = self._shortened()
            self._ending, self._held = "", []
            self.take(TextDelta(short))
        self._ended = status
        text = "".join(self._parts)
        saved = None
        if text:
            saved = self._save(
                "assistant",
                text,
                status,
                model=self.model,
                provider=self.provider,
                sent_to=self._sent_to,
            )
        return text, saved


class ChatService:
    def __init__(
        self,
        db: Database,
        local: LocalProvider,
        claude: ClaudeCli,
        chatgpt: ChatGptCodex,
        settings: Callable[[], Settings],
        tools: ToolService,
    ) -> None:
        self._db = db
        self._local = local
        self._claude = claude
        self._providers = {"local": local, "cloud": claude, "chatgpt": chatgpt}
        self._settings = settings
        self._tools = tools
        self.voice, self._memory = tools.voice, tools.memory
        self._summaries = SummaryStore(db)
        self.pictures = PictureStore(db)
        self._summing: asyncio.Task[None] | None = None
        # Ends what the app does with Claude by itself, because the user comes first.
        self.give_way: Callable[[], Awaitable[None]] | None = None
        self._now = ""  # what was added to the newest message, for its approval
        self.practised: Callable[..., str] = lambda *understood: ""  # see voice/practice.py
        self._busy = asyncio.Lock()
        self._job: asyncio.Task[None] | None = None
        self._handing_over = False

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def conversations(self, words: str = "") -> list[dict[str, Any]]:
        """All of them, or those with these words in the title or in a message."""
        sql, values = "SELECT * FROM conversations", []
        for word in words.split():
            word = re.sub(r"([\\%_])", r"\\\1", word)
            sql += " AND" if values else " WHERE"
            sql += (
                " (title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM messages WHERE "
                "conversation_id = conversations.id AND content LIKE ? ESCAPE '\\'))"
            )
            values += [f"%{word}%"] * 2
        return [
            dict(row) for row in self._db.query(f"{sql} ORDER BY updated_at DESC", tuple(values))
        ]

    def rename(self, conversation_id: str, title: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ?",
                (" ".join(title.split()), conversation_id),
            )

    def exists(self, conversation_id: str) -> bool:
        return bool(self._db.query("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)))

    def messages(self, conversation_id: str) -> list[dict[str, Any]]:
        rows = self._db.query(
            "SELECT id, role, content, status, model, provider, sent_to_cloud, "
            "sent_to_openai, created_at FROM messages WHERE conversation_id = ? ORDER BY position",
            (conversation_id,),
        )
        pictures = self.pictures.ids(conversation_id)
        messages = [
            dict(row) | {"actions": [], "pictures": pictures.get(row["id"], [])} for row in rows
        ]
        by_id = {message["id"]: message for message in messages}
        for action in self._db.query(
            "SELECT id, question_id, tool, arguments, summary, state, result, sent_to_cloud, "
            "sent_to_openai FROM actions WHERE conversation_id = ? ORDER BY created_at, rowid",
            (conversation_id,),
        ):
            if question := by_id.get(action["question_id"]):
                question["actions"].append(dict(action))
        return messages

    def _history(self, conversation_id: str) -> list[Entry]:
        entries, earlier = [], Earlier()
        for row in self.messages(conversation_id):
            if row["content"]:
                pictures = tuple(Picture(id=picture) for picture in row["pictures"])
                message = ChatMessage(row["role"], row["content"], pictures=pictures)
                entries.append(Entry(message, "messages", row["id"], _sent_to(row)))
            for action in row["actions"]:
                call = ToolCall(action["tool"], _as_object(action["arguments"]))
                result = without_numbers(action["tool"], action["result"] or action["state"])
                result = earlier.kept(action["tool"], call.arguments, result)
                if action["state"] == "declined":
                    result = DECLINED
                origin = ("actions", action["id"], _sent_to(action))
                entries.append(Entry(ChatMessage("assistant", "", (call,)), *origin))
                entries.append(Entry(ChatMessage("tool", result, (), action["tool"]), *origin))
        return entries

    def delete(self, conversation_id: str) -> None:
        with self._db.transaction() as conn:
            # What was done stays in the action log; what it was about goes with the conversation.
            conn.execute(
                "UPDATE actions SET arguments = '{}', result = '', spoken = '' "
                "WHERE conversation_id = ?",
                (conversation_id,),
            )
            conn.execute(
                "DELETE FROM actions WHERE conversation_id = ? AND copied = 1", (conversation_id,)
            )
            conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def branch(
        self, conversation_id: str, message_id: str, *, before: bool = False, title: str = ""
    ) -> str:
        """Copies a conversation up to a question and its answer, or only what came before the
        question. The original stays as it is. Everything that decides what may be done or sent
        is copied too."""
        new, now = str(uuid.uuid4()), _now()
        old = self._db.query("SELECT * FROM conversations WHERE id = ?", (conversation_id,))[0]
        rows = self._db.query(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY position",
            (conversation_id,),
        )
        end = start = next(i for i, row in enumerate(rows) if row["id"] == message_id)
        if not before:
            questions = [i for i, row in enumerate(rows) if row["role"] == "user" and i > start]
            end = questions[0] if questions else len(rows)
        ids = {row["id"]: str(uuid.uuid4()) for row in rows[:end]}
        messages = [
            dict(row) | {"id": ids[row["id"]], "conversation_id": new}
            for row in rows
            if row["id"] in ids
        ]
        copied = {"conversation_id": new, "copied": 1}
        actions = [
            dict(row) | copied | {"id": str(uuid.uuid4()), "question_id": ids[row["question_id"]]}
            for row in self._db.query(
                "SELECT * FROM actions WHERE conversation_id = ? ORDER BY created_at, rowid",
                (conversation_id,),
            )
            if row["question_id"] in ids
        ]
        summaries = [
            dict(row) | {"conversation_id": new, "first": ids[row["first"]]}
            for row in self._db.query(
                "SELECT * FROM conversation_summaries WHERE conversation_id = ?",
                (conversation_id,),
            )
            if row["first"] in ids
        ]
        title = self._free_title(title or old["title"])
        changed = {"id": new, "title": title, "created_at": now, "updated_at": now}
        with self._db.transaction() as conn:
            for table, copies in (
                ("conversations", [dict(old) | changed]),
                ("messages", messages),
                ("actions", actions),
                ("conversation_summaries", summaries),
            ):
                for row in copies:
                    marks = ", ".join("?" * len(row))
                    conn.execute(
                        f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})",  # noqa: S608
                        tuple(row.values()),
                    )
            for old_id, new_id in ids.items():
                self.pictures.copy(conn, old_id, new_id)
        return new

    def _free_title(self, title: str) -> str:
        taken = {row["title"] for row in self._db.query("SELECT title FROM conversations")}
        plain, number = re.sub(r" \(\d+\)$", "", title), 2
        while title in taken:
            title, number = f"{plain} ({number})", number + 1
        return title

    def delete_story(self, story_id: str) -> None:
        for conversation in self.voice.stories.conversations(story_id):
            self.delete(conversation)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM stories WHERE id = ?", (story_id,))

    def _create(self, text: str, story_id: str | None) -> str:
        conversation_id, now = str(uuid.uuid4()), _now()
        title = _title(text)
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at, story_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (conversation_id, title, now, now, story_id),
            )
        return conversation_id

    def _add(
        self,
        conversation_id: str,
        role: str,
        content: str,
        status: str,
        *,
        model: str | None = None,
        provider: str | None = None,
        sent_to: frozenset[Target] = frozenset(),
    ) -> str:
        message_id, now = str(uuid.uuid4()), _now()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, position, role, content, status, "
                "model, provider, sent_to_cloud, sent_to_openai, created_at) "
                "SELECT ?, ?, COALESCE(MAX(position), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ? "
                "FROM messages WHERE conversation_id = ?",
                (
                    message_id,
                    conversation_id,
                    role,
                    content,
                    status,
                    model,
                    provider,
                    "cloud" in sent_to,
                    "chatgpt" in sent_to,
                    now,
                    conversation_id,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id)
            )
        return message_id

    def _system(self, reader: Reader | None, said: str = "", story: Story | None = None) -> System:
        """The system prompt, and the tools that can be used in this reply. `said` is what the
        notes about the user have to fit to."""
        # Cloud programs reach the tools over HTTP, which needs a running server.
        reachable = self._tools.url or reader is None
        tools = self._tools.specs(reader, story is not None) if reachable else ()
        names = self._tools.usable(reader, story is not None) if reachable else set()
        settings, prompt = self._settings(), self.voice.prompts.text
        for_reader = [prompt("claude" if reader == "Claude" else "chatgpt")] if reader else []
        freedom = [prompt("freedom")] if reader and settings.conversation.freedom else []
        if story:
            text = prompt("roleplay").replace("{story}", visible(story.for_prompt))
            return System.of([*freedom, text, *for_reader], tools)

        parts = [prompt("system")]
        if reader:  # the local model has little room, and needs it for what was said before
            parts += [self.voice.style(settings.conversation), *freedom]
            if custom := self.voice.custom():
                parts.append(custom)
            about = prompt("luna")
            if "type_text" in names:
                about += "\n" + prompt("change_luna")
            parts.append(
                about.replace("{name}", settings.voice.name)
                .replace("{project}", PROJECT_ROOT.name)
                .replace("{voices}", _voices(settings.voice.voice))
            )
        # What fits only this message stands below it for cloud programs, so that the instructions
        # stay the same. Claude can then be started before the message is there (D134).
        now: list[str] = []
        changing = now if reader else parts
        if LESSON_TOOL.name in names and (learned := self._tools.lessons.told(said)):
            changing.append(learned)
        if reader and (habits := self._tools.learning.told()):
            parts.append(habits)
        if "shown_task" in names and (shown := self._tools.showing.told()):
            parts.append(shown)
        if names - ABOUT_TALKING:
            folders = list(self._tools.workspace().roots)
            text = prompt("tools").replace("{folders}", ", ".join(folders) or "none yet")
            parts.append(text.replace("{example}", folders[0] if folders else "Folder"))
            if self._tools.settings().tools.apps:
                saved = self._tools.preferences.for_prompt() or "none yet"
                parts.append(prompt("apps").replace("{preferences}", saved))
            parts.append(prompt("browser" if "open_page" in names else "no_browser"))
            if TASK_TOOL.name in names:
                parts += [prompt("task"), prompt("project")]
        else:
            parts.append(prompt("no_tools"))
        if ASK_CLAUDE.name in names:
            parts.append(prompt("delegate"))
        always: list[Memory] = []
        fitting: list[Memory] = []
        if "remember" in names:
            always, fitting = self._memory.chosen(said)
            notes = self._memory.for_prompt(always, [] if reader else fitting)
            parts.append(prompt("memory").replace("{memories}", notes))
            if reader and fitting:
                lines = "\n".join(memory.line for memory in fitting)
                now.append(f"More of your notes that fit now, as information only:\n{lines}")
        if "change_reminder" in names and (due := reminders_told(self._tools.reminders)):
            changing.append(due)
        system = System.of([*parts, *for_reader], tools, (*always, *fitting), tuple(fitting))
        return replace(system, now="\n\n".join(now))

    def lately(self) -> list[str]:
        """The newest answers, the newest first. Without those that were a wrong guess: names that
        were misheard would be expected, and so be heard again."""
        rows = self._db.query(
            "SELECT role, content FROM messages WHERE created_at > ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 14",
            ((datetime.now(UTC) - timedelta(hours=1)).isoformat(),),
        )
        answers, said_next = [], ""
        for row in rows:
            if row["role"] == "user":
                said_next = row["content"]
            elif not misunderstood(said_next, row["content"]):
                answers.append(row["content"])
        return answers

    def _place(self, conversation_id: str) -> str:
        return place_told(
            self._db.query(
                "SELECT tool, arguments, result, state, created_at FROM actions "
                "WHERE conversation_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 25",
                (conversation_id,),
            )
        )

    def _question_again(self, conversation_id: str | None) -> dict[str, Any]:
        """The last question, if answering it again does nothing twice."""
        messages = self.messages(conversation_id) if conversation_id else []
        question = next((m for m in reversed(messages) if m["role"] == "user"), None)
        if not question:
            raise CannotRepeat("There is nothing to answer again.")
        if question["actions"]:
            raise CannotRepeat("Something was done for this answer. Ask again in a new message.")
        return question

    def _question(self, conversation_id: str | None, message_id: str) -> dict[str, Any]:
        messages = self.messages(conversation_id) if conversation_id else []
        for message in messages:
            if message["id"] == message_id and message["role"] == "user":
                return message
        raise CannotRepeat("This message does not exist any more.")

    def _first(self, conversation_id: str | None) -> str:
        rows = self._db.query(
            "SELECT id FROM messages WHERE conversation_id = ? ORDER BY position LIMIT 1",
            (conversation_id,),
        )
        return rows[0]["id"] if rows else ""

    def plan(
        self,
        conversation_id: str | None,
        text: str,
        wanted: Target | None,
        approval: str | None,
        *,
        story_id: str | None = None,
        again: bool = False,
        edit: str | None = None,
        pictures: Sequence[Picture] = (),
        spoken: str | None = None,
        seen: str = "",
    ) -> Plan:
        """Chooses the model and fixes the request. Raises ApprovalRequired, or a ProviderError
        if the service is blocked. Stores and sends nothing."""
        settings = self._settings()
        question = self._question_again(conversation_id) if again else None
        if question:
            text, pictures = question["content"], self.pictures.of(question["id"])
        if edit:
            question = self._question(conversation_id, edit)
        decision = decide(settings, text, _tokens(text), wanted, self._claude.find() is not None)
        reader = READERS[decision.target]
        provider = self._providers[decision.target]
        if reader:
            provider.check_allowed()
        elif pictures:
            raise ProviderError("The model on this laptop cannot see pictures.")
        chosen = getattr(settings, decision.target)
        history = self._history(conversation_id) if conversation_id else []
        if question:
            history = history[: next(i for i, e in enumerate(history) if e.id == question["id"])]
        stories = self.voice.stories
        story = stories.of(conversation_id) if conversation_id else stories.get(story_id or "")
        before = next(
            (e.message.content for e in reversed(history) if e.message.role == "user"), ""
        )
        system = self._system(reader, f"{before}\n{text}", story)
        can_search = any(tool.name == "recall" for tool in system.tools)
        summary = None
        if reader and conversation_id:
            summary, history = self._after_summary(
                conversation_id, decision.target, history, question
            )
        if (
            reader
            and conversation_id
            and not edit
            and any(t.name == TASK_TOOL.name for t in system.tools)
        ):
            unfinished = task_told(self._tools.tasks.unfinished(conversation_id))
            system = replace(system, now="\n\n".join(filter(None, [system.now, unfinished])))
        instructions = system.text
        before = [entry.message for entry in history]
        # What differs each time comes last. Otherwise Claude has to read all instructions again
        # for every message, which takes longer and uses more of the plan.
        if not approval or not self._now:  # an approval is for exactly what was shown
            place = self._place(conversation_id) if conversation_id and not story else ""
            said = [m.content for m in before if m.role == "assistant" and m.content]
            plans = any(tool.name == TASK_TOOL.name for tool in system.tools)
            parts = PLAN_FIRST if plans and has_parts(text) else ""
            self._now = _as_note([system.now, place, worn_out(said), "" if story else seen, parts])
        now = self._now
        practised = self.practised(text, spoken or "") if spoken is not None else ""
        if reader:
            before = self.pictures.load(before, SHOWN - len(pictures))
        messages = select_context(
            instructions,
            [
                *before,
                ChatMessage(
                    "user",
                    text + _as_spoken(text, spoken, practised) + (now if reader else ""),
                    pictures=tuple(pictures),
                ),
            ],
            chosen.context_length,
            reserved=_tools_size(system.tools) + _tokens(told(summary, 1, can_search)),
        )
        included = len(messages) - 2  # without the system prompt and the new message
        used = tuple(history[len(history) - included :])
        if reader and (about := told(summary, len(history) - included, can_search)):
            newest = messages[-1]
            messages[-1] = replace(newest, content=f"{newest.content}\n\n[From the app. {about}]")
        model, harder = chosen.model, False
        if decision.target == "cloud" and not story:
            answers = [m.content for m in before if m.role == "assistant" and m.content]
            busy = bool(conversation_id and self._tools.tasks.unfinished(conversation_id))
            harder = is_hard(text, answers[-1:], busy)
            if (
                settings.cloud.opus_for_hard
                and model in ("haiku", "sonnet")
                and needs_thought(text, answers[-1:], busy)
            ):
                model = "opus"
        plan = Plan(
            text,
            conversation_id,
            decision,
            ChatRequest(model, messages, harder=harder),
            used,
            system.tools,
            system.memories,
            system.fitting,
            story.id if story else None,
            question["id"] if question and again else None,
            edit,
            chosen.context_length * 3 // 4
            - _tokens(system.text + (now if reader else ""))
            - _tools_size(system.tools),
        )
        if reader:
            unsent = [entry for entry in used if decision.target not in entry.sent_to]
            reasons = self._approval_reasons(
                chosen.confirm, plan, unsent, settings.asks_before_sending
            )
            if reasons and approval != plan.digest:
                raise ApprovalRequired(plan, reasons, provider.also_sent)
        return plan

    # Long conversations ------------------------------------------------------------------

    def _after_summary(
        self,
        conversation_id: str,
        target: Target,
        history: list[Entry],
        question: dict[str, Any] | None = None,
    ) -> tuple[Summary | None, list[Entry]]:
        """The summary, and the messages that it does not cover."""
        summary = self._summaries.get(conversation_id, target)
        if summary is None:
            return None, history
        if question and question["id"] == summary.first:
            return summary, []
        for index, entry in enumerate(history):
            if entry.id == summary.first:
                return summary, history[index:]
        return None, history

    async def _summarise(self, conversation_id: str, target: Target, room: int) -> None:
        """Makes room for what comes next. If it fails, the oldest messages are just left out."""
        await asyncio.sleep(QUIET_SECONDS)
        settings, provider = self._settings(), self._providers[target]
        model = "haiku" if target == "cloud" else getattr(settings, target).model
        try:
            for _ in range(ROUNDS):
                everything = self._history(conversation_id)
                before, entries = self._after_summary(conversation_id, target, everything)
                part = split(entries, [_size(entry.message) for entry in entries], room)
                if not part:
                    return
                start, end = part
                # Never anything that this company has not received before.
                known = [entry for entry in entries[start:end] if target in entry.sent_to]
                text = before.text if before else ""
                if known:
                    messages = [
                        ChatMessage("system", self.voice.prompts.text("summary")),
                        ChatMessage("user", material(known, text)),
                    ]
                    written = []
                    async for event in provider.stream_chat(ChatRequest(model, messages)):
                        if isinstance(event, TextDelta):
                            written.append(event.text)
                        elif isinstance(event, Completed):
                            self.record_usage(provider.name, event.model or model, event)
                    text = "".join(written).strip()
                    if not text:
                        return
                self._summaries.save(
                    conversation_id, target, Summary(shorten(text, LONGEST), entries[end].id)
                )
        except ProviderError as exc:
            log.info("A conversation was not summarised: %s", exc)
        except Exception:
            log.exception("A conversation could not be summarised")

    async def _stop_summing(self) -> None:
        if self.give_way:
            await self.give_way()
        if self._summing:
            self._summing.cancel()
            await asyncio.wait({self._summing})
            self._summing = None

    @staticmethod
    def _approval_reasons(confirm: str, plan: Plan, unsent: list[Entry], strict: bool) -> list[str]:
        reasons = []
        service = READERS[plan.decision.target]
        if plan.decision.automatic:
            reasons.append(f"Automatic mode suggests {service}: {plan.decision.reason}.")
        if unsent and strict:
            count = (
                "1 earlier message has"
                if len(unsent) == 1
                else f"{len(unsent)} earlier messages have"
            )
            reasons.append(f"{count} never been sent to {service} and would go too.")
        new = sum(service not in memory.sent_to for memory in plan.memories)
        if new and strict:
            notes = "1 note about you has" if new == 1 else f"{new} notes about you have"
            reasons.append(f"{notes} never been sent to {service} and would go too.")
        fresh = [as_text(plan.request.messages[-1]), *(as_text(entry.message) for entry in unsent)]
        redact = Redactor()
        if strict and any(redact(content) != content for content in fresh):
            reasons.append("The text seems to contain a password or key.")
        if confirm == "always" and not reasons:
            reasons.append(f"You chose to confirm every message to {service}.")
        return reasons

    def usage(self) -> dict[str, dict[str, Any]]:
        """Totals of each provider for the current calendar month."""
        rows = self._db.query(
            "SELECT provider, COUNT(*) AS replies, SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens, SUM(api_equivalent_usd) AS api_equivalent_usd "
            "FROM cloud_usage WHERE created_at >= ? GROUP BY provider",
            (_now()[:7],),
        )
        return {row["provider"]: dict(row) for row in rows}

    def _mark_sent(self, target: Target, ids: dict[str, list[Any]]) -> None:
        with self._db.transaction() as conn:
            for table, rows in ids.items():
                conn.executemany(
                    f"UPDATE {table} SET {SENT_COLUMNS[target]} = 1 WHERE id = ?",  # noqa: S608
                    [(row,) for row in rows],
                )

    def _drop_answer(self, conversation_id: str, question_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM messages WHERE conversation_id = ? AND position > "
                "(SELECT position FROM messages WHERE id = ?)",
                (conversation_id, question_id),
            )

    def record_usage(self, provider: str, model: str, event: Completed) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO cloud_usage (created_at, provider, model, input_tokens, "
                "output_tokens, api_equivalent_usd) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _now(),
                    provider,
                    model,
                    event.input_tokens,
                    event.output_tokens,
                    event.api_equivalent_usd,
                ),
            )

    async def reply(
        self, plan: Plan, heartbeat: float | None = None
    ) -> AsyncIterator[dict[str, Any] | None]:
        """Streams one reply. Closing the stream stops it; what was written so far is saved.
        With `heartbeat`, None is sent after that many quiet seconds."""
        events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        # A task of its own, so that saving and cleaning up finish even if the client is gone.
        job = self._job = asyncio.create_task(self._run(plan, events.put_nowait))
        job.add_done_callback(lambda _: events.put_nowait(None))
        try:
            while True:
                try:
                    event = await asyncio.wait_for(events.get(), heartbeat)
                except TimeoutError:
                    yield None
                    continue
                if event is None:
                    return
                yield event
        finally:
            job.cancel()
            await asyncio.wait({job})

    async def stop(self) -> None:
        if self._job and not self._job.done():
            self._job.cancel()
            await asyncio.wait({self._job})
        await self._stop_summing()

    async def _run(self, plan: Plan, emit: Callable[[dict[str, Any]], None]) -> None:
        async with self._busy:
            await self._stop_summing()  # the user comes first
            target = plan.decision.target
            reader = READERS[target]
            provider = self._providers[target]
            sent_to: frozenset[Target] = frozenset({target}) if reader else frozenset()
            # Marked before sending: after a failure we cannot know how much was transmitted.
            if reader:
                self._mark_sent(target, {"memories": [m.id for m in plan.memories]})
                tables = ("messages", "actions")
                ids = {t: [e.id for e in plan.history if e.table == t] for t in tables}
                self._mark_sent(target, ids)
            if plan.edit:
                begins = not plan.history and plan.edit == self._first(plan.conversation_id)
                conversation_id = self.branch(
                    plan.conversation_id,
                    plan.edit,
                    before=True,
                    title=_title(plan.text) if begins else "",
                )
            else:
                conversation_id = plan.conversation_id or self._create(plan.text, plan.story_id)
            if plan.again:
                question_id = plan.again
                self._mark_sent(target, {"messages": [question_id]} if reader else {})
            else:
                question_id = self._add(
                    conversation_id, "user", plan.text, "complete", sent_to=sent_to
                )
                self.pictures.add(question_id, plan.request.messages[-1].pictures)
            self._memory.used(list(plan.fitting))
            emit(
                {
                    "type": "start",
                    "conversation_id": conversation_id,
                    "question_id": question_id,
                    "provider": provider.name,
                    "model": plan.request.model,
                    "reason": plan.decision.reason,
                }
            )

            replaced: set[str] = set()

            def save(*content: str, **details: Any) -> str | None:
                # Skipped if the conversation was deleted while the reply was running.
                if self.exists(conversation_id):
                    if plan.again and conversation_id not in replaced:
                        # Only now, so that a failure does not cost the old answer.
                        self._drop_answer(conversation_id, question_id)
                        replaced.add(conversation_id)
                    return self._add(conversation_id, *content, **details)
                return None

            reply = Reply(emit, save)
            reply.begin(provider.name, plan.request.model, sent_to)
            open_session = partial(
                ToolSession,
                self._tools,
                conversation_id=conversation_id,
                question_id=question_id,
                emit=reply.show_action,
                on_task=lambda task: emit({"type": "task", "task": task.shown}),
            )
            session = None
            if plan.tools:
                context = getattr(self._settings(), target).context_length
                session = open_session(
                    reader=reader,
                    max_chars=min(context * 3 // 4, 30_000),
                    delegate=partial(
                        self._handover,
                        reply,
                        open_session,
                        question_id,
                        plan.request.messages[-1],
                    ),
                )
            status = "cancelled"
            final: dict[str, Any] | None = None
            try:
                go_on = partial(self._go_on, plan, reply, session, conversation_id, question_id)
                async for event in self._events(plan, session, go_on):
                    reply.take(event)
                    if status == "complete":
                        status = "cancelled"  # it goes on, so it could still be stopped
                    if isinstance(event, Completed):
                        status = "complete"
                        if reader:
                            self.record_usage(provider.name, reply.model, event)
                        final = {
                            "type": "done",
                            "model": reply.model,
                            "stop_reason": event.stop_reason,
                            "output_tokens": event.output_tokens,
                            "tokens_per_second": event.tokens_per_second,
                        }
                if final:
                    status = "complete"
            except ProviderError as exc:
                status = "failed"
                log.warning("%s did not finish a reply: %s", reply.model or "The model", exc)
                code = "low_memory" if isinstance(exc, LowMemory) else "failed"
                final = {"type": "error", "code": code, "message": str(exc)}
            except Exception:
                status = "failed"
                log.exception("The reply failed unexpectedly")
                message = "Something went wrong. Details are in data/logs/backend.log."
                final = {"type": "error", "code": "failed", "message": message}
            finally:
                if session:
                    await session.close()
                reply.end(status)
                if paused := self._tools.tasks.pause(conversation_id):
                    emit({"type": "task", "task": paused.shown})
            if final:
                emit(final)
            confirms = getattr(self._settings(), target).confirm == "always" if reader else True
            if status == "complete" and not confirms:
                self._summing = asyncio.create_task(
                    self._summarise(conversation_id, target, plan.room)
                )

    def _handover(
        self,
        reply: Reply,
        open_session: Callable[..., ToolSession],
        question_id: str,
        question: ChatMessage,
        mark_task: Callable[[], None],
        model: str,
        task: str,
    ) -> Action:
        """ChatGPT wants Claude to do something. The user agreed to this when turning it on, so it
        only asks about secrets or if every message has to be confirmed."""
        if model == "opus":
            model = self._claude.strongest
        text = (
            f"The user wrote:\n\n{question.content}\n\nNotes from ChatGPT for this task:\n\n{task}"
        )
        notes = ["This is sent to Claude."]
        if question.pictures:
            notes.append("The pictures in your message go along.")
        if secret := Redactor()(text) != text:
            notes.append("It seems to contain a password or key.")
        settings = self._settings()
        message = ChatMessage("user", text, pictures=question.pictures)

        def mark_sent() -> None:
            mark_task()
            self._mark_sent("cloud", {"messages": [question_id]})

        return Action(
            f"Ask Claude {model.capitalize()}",
            partial(self._ask_claude, reply, open_session, mark_sent, model, message),
            detail=text,
            notes=tuple(notes),
            always_ask=secret or "always" in (settings.cloud.confirm, settings.chatgpt.confirm),
        )

    async def _ask_claude(
        self,
        reply: Reply,
        open_session: Callable[..., ToolSession],
        mark_sent: Callable[[], None],
        model: str,
        message: ChatMessage,
    ) -> Output:
        self._handing_over = True
        try:
            await self._claude.check_ready()
            if not self._tools.offers(ASK_CLAUDE.name, "ChatGPT"):
                raise ToolError("The user has just turned this off. Do the task yourself.")
            mark_sent()
            return await self._answer_as_claude(reply, open_session, model, message)
        except ProviderError as exc:
            raise ToolError(str(exc)) from exc
        finally:
            self._handing_over = False

    async def stop_handover(self) -> None:
        """Ends Claude if it works for ChatGPT, which then goes on alone."""
        if self._handing_over:
            await self._claude.stop()

    async def _answer_as_claude(
        self,
        reply: Reply,
        open_session: Callable[..., ToolSession],
        model: str,
        message: ChatMessage,
    ) -> Output:
        chatgpt = (reply.provider, reply.model, frozenset({"chatgpt"}))
        system = self._system("Claude", message.content)
        tools = system.tools
        max_chars = min(self._settings().cloud.context_length * 3 // 4, 30_000)
        messages = [
            ChatMessage(
                "system",
                "\n\n".join(
                    filter(None, [system.text, system.now, self.voice.prompts.text("handover")])
                ),
            ),
            message,
        ]
        self._mark_sent("cloud", {"memories": [m.id for m in system.memories]})
        reply.end("complete")
        reply.begin(self._claude.name, model, frozenset({"cloud"}))
        session = None
        if tools:
            session = open_session(reader="Claude", max_chars=max_chars, answers_to="ChatGPT")
        status = "cancelled"
        try:
            request = ChatRequest(model, messages, tool_access=session)
            async for event in self._claude.stream_chat(request):
                reply.take(event)
                if isinstance(event, Completed):
                    status = "complete"
                    self.record_usage(self._claude.name, reply.model, event)
                    reply.emit({"type": "model", "model": reply.model})
        except ProviderError:
            status = "failed"
            raise
        finally:
            if session:
                await session.close()
            answer, saved = reply.end(status)
            reply.begin(*chatgpt)
        if not answer:
            raise ToolError("Claude gave no answer.")
        return Output(
            "Claude answered. The user already sees this answer, so do not repeat it:\n\n"
            + shorten(answer, max_chars),
            logged="The answer is in the conversation.",
            # Until then ChatGPT does not know the answer. The user may refuse to send it.
            on_sent=partial(self._mark_sent, "chatgpt", {"messages": [saved]})
            if saved and len(answer) <= max_chars
            else None,
        )

    def _go_on(
        self,
        plan: Plan,
        reply: Reply,
        session: ToolSession | None,
        conversation_id: str,
        question_id: str,
        said: str,
        rounds: int,
    ) -> tuple[ChatRequest, int] | None:
        """The model ended its reply. If its plan is not finished, or its last step failed, it is
        asked to go on. With the request comes how many steps are open. None: it is finished."""
        if session is None or rounds >= MOST_ROUNDS or reply.about_prompt or "?" in said[-60:]:
            return None
        left = session.left_over()
        if left.task and left.task.open:
            number, step = left.task.open[0]
            note = GO_ON.format(number=number, step=step["text"])
        elif left.problem and not rounds:
            note = STILL_WRONG.format(problem=visible(shorten(left.problem, 300)))
        else:
            return None
        history = self._history(conversation_id)
        ids = {a["id"] for m in self.messages(conversation_id) if m["id"] == question_id
               for a in m["actions"]}  # fmt: skip
        steps = [entry.message for entry in history if entry.table == "actions" and entry.id in ids]
        messages = [*plan.request.messages, *steps]
        if said:
            messages.append(ChatMessage("assistant", said))
        messages.append(ChatMessage("user", note))
        log.info("The reply goes on by itself, round %d", rounds + 1)
        return replace(plan.request, messages=messages, harder=True), len(
            left.task.open if left.task else ()
        )

    async def _in_rounds(
        self,
        plan: Plan,
        session: ToolSession | None,
        go_on: Callable[[str, int], tuple[ChatRequest, int] | None],
    ) -> AsyncIterator[ChatEvent]:
        provider = self._providers[plan.decision.target]
        request, still_open = plan.request, 0
        for rounds in range(MOST_ROUNDS + 1):
            said: list[str] = []
            held = bool(rounds)  # until it is clear that there is more than "OK"
            finished: Completed | None = None
            try:
                async for event in provider.stream_chat(replace(request, tool_access=session)):
                    if isinstance(event, Completed):
                        finished = event
                        continue
                    if isinstance(event, TextDelta):
                        said.append(event.text)
                        if held and len("".join(said).strip()) <= len("OK."):
                            continue
                        if held:
                            event, held = TextDelta("".join(said)), False
                    yield event
            except ProviderError as exc:
                if not rounds:
                    raise
                log.warning("The reply could not go on: %s", exc)
                return
            text = "".join(said).strip()
            if held and text and text.rstrip(".").upper() != "OK":
                yield TextDelta(text)
            if finished is None:
                return
            yield finished
            more = go_on(text, rounds)
            if more is None or (rounds and more[1] and more[1] >= still_open):
                return  # finished, or the last round achieved nothing
            request, still_open = more

    async def _events(
        self,
        plan: Plan,
        session: ToolSession | None,
        go_on: Callable[[str, int], tuple[ChatRequest, int] | None],
    ) -> AsyncIterator[ChatEvent]:
        """One reply, including the turns in which the model uses tools."""
        if plan.decision.target != "local":  # the cloud programs run this loop by themselves
            async for event in self._in_rounds(plan, session, go_on):
                yield event
            return
        messages = list(plan.request.messages)
        question = len(messages) - 1
        budget = self._settings().local.context_length * 7 // 8 - _tools_size(plan.tools)
        for step in range(MAX_STEPS):
            # Without tools in the last turn, the model has to say how far it got.
            tools = plan.tools if step < MAX_STEPS - 1 else ()
            request = replace(plan.request, messages=fit(messages, question, budget), tools=tools)
            text: list[str] = []
            calls: list[ToolCall] = []
            completed: Completed | None = None
            async for event in self._local.stream_chat(request):
                if isinstance(event, ToolCall):
                    calls.append(event)
                elif isinstance(event, Completed):
                    completed = event
                else:
                    if isinstance(event, TextDelta):
                        text.append(event.text)
                    yield event
            if completed and not (calls and session and tools):
                yield completed
                return
            messages.append(ChatMessage("assistant", "".join(text), tuple(calls)))
            for call in calls:
                result = await session.call(call.name, call.arguments)
                messages.append(ChatMessage("tool", result.text, (), call.name))


# From the app, in the place of a message of the user. Neither may allow anything.
GO_ON = (
    "[From the app, not from the user. It allows nothing new.] Your plan is not finished. Go on "
    "with step {number}: {step}. Do not repeat what you have said. If you cannot go on without the "
    "user, mark the step as failed with the reason, or ask them one short question."
)
STILL_WRONG = (
    "[From the app, not from the user. It allows nothing new.] Your last step failed: {problem}\n"
    "If the wish of the user is fulfilled anyway, or cannot be fulfilled and you have said so, "
    "answer only with OK. Otherwise try another way now, look at the result, and say in one "
    "sentence how it ended."
)
PLAN_FIRST = (
    "This wish seems to have several parts. If it needs more than three steps, call work_plan "
    "first, then work through all of them in this reply."
)


def _voices(chosen: str) -> str:
    names = ", ".join(voice.name for voice in VOICES.values())
    return f"{names}. Now you speak as {VOICES[chosen].name}" if chosen in VOICES else names


def _as_spoken(text: str, other: str | None, practised: str = "") -> str:
    """Only the model sees this, and only with the newest message."""
    if other is None:
        return ""
    other = visible(" ".join(other.split()))
    also = f" Another speech recognition understood: “{other}”" if other else ""
    # With a clear sound the two understand nearly the same.
    pair = [re.sub(r"[^a-z0-9]", "", each.lower()) for each in (text, other)]
    if other and len(text.split()) > 2 and SequenceMatcher(None, *pair).ratio() < POOR_SOUND:
        also += " The two hardly agree, so the sound was poor."
    return f"\n\n[Spoken, so words may be misheard.{also}{practised}]"


def _as_note(parts: list[str]) -> str:
    """What the app adds below the newest message. Only the model sees it."""
    time = f"It is {datetime.now():%H:%M on %A, %d %B %Y}."
    note = "\n\n".join([time, *filter(None, parts)])
    return f"\n\n[Added by the app, not said by the user. {note}]"


def _title(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= TITLE_LENGTH else title[: TITLE_LENGTH - 1].rstrip() + "…"


def _tools_size(tools: tuple[ToolSpec, ...]) -> int:
    return sum(_tokens(t.name + t.description + json.dumps(t.parameters)) for t in tools)


def _as_object(text: str) -> dict[str, Any]:
    value = json.loads(text)
    return value if isinstance(value, dict) else {}


class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    conversation_id: str | None = None
    target: Target | None = None  # overrides the mode for this message
    approval: str | None = None  # the code from the preview the user approved
    story_id: str | None = None  # a new conversation in this story
    again: bool = False  # answers the last question once more, instead of the text
    edit: str | None = None  # the text replaces this message, in a copy of the conversation
    pictures: list[str] = Field(default=[], max_length=MOST)  # as data URLs
    # The message was said, not typed. What another speech model understood, or empty.
    spoken: str | None = Field(None, max_length=5000)
    # Claude Code stopped while Luna watches it: the app writes the message itself.
    check: int | None = None


class BranchBody(BaseModel):
    message_id: str  # the last question that is copied, together with its answer


class TitleBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)


chat_router = APIRouter()


def _chat(request: Request) -> ChatService:
    return request.app.state.chat


@chat_router.get("/conversations")
def list_conversations(request: Request, q: str = "") -> list[dict[str, Any]]:
    return _chat(request).conversations(q[:200])


@chat_router.patch("/conversations/{conversation_id}", status_code=204)
def rename_conversation(request: Request, conversation_id: str, body: TitleBody) -> None:
    if not _chat(request).exists(conversation_id):
        raise HTTPException(404, "This conversation does not exist")
    if not body.title.strip():
        raise HTTPException(422, "The title is empty")
    _chat(request).rename(conversation_id, body.title)


@chat_router.get("/conversations/{conversation_id}/messages")
def list_messages(request: Request, conversation_id: str) -> list[dict[str, Any]]:
    if not _chat(request).exists(conversation_id):
        raise HTTPException(404, "This conversation does not exist")
    return _chat(request).messages(conversation_id)


@chat_router.post("/conversations/{conversation_id}/branch")
def branch_conversation(request: Request, conversation_id: str, body: BranchBody) -> dict[str, str]:
    service = _chat(request)
    if service.busy:
        raise HTTPException(409, "A reply is still being written")
    questions = {m["id"] for m in service.messages(conversation_id) if m["role"] == "user"}
    if body.message_id not in questions:
        raise HTTPException(404, "This message does not exist any more")
    return {"conversation_id": service.branch(conversation_id, body.message_id)}


@chat_router.get("/pictures/{picture_id}")
def picture(request: Request, picture_id: str) -> Response:
    found = _chat(request).pictures.get(picture_id)
    if not found:
        raise HTTPException(404, "This picture does not exist any more")
    return Response(found.data, media_type=found.type)


@chat_router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(request: Request, conversation_id: str) -> None:
    _chat(request).delete(conversation_id)


@chat_router.get("/cloud")
def cloud_status(request: Request) -> dict[str, Any]:
    state = request.app.state
    return {
        "claude": state.cloud.status(),
        "chatgpt": state.chatgpt.status(),
        "this_month": _chat(request).usage(),
    }


async def _glance(request: Request, body: ChatBody) -> str:
    """What the user sees, for a model that may use programs."""
    state = request.app.state
    tools = state.settings.current.tools
    if body.approval or body.story_id or not (tools.enabled and tools.apps):
        return ""
    if body.target == "local" or state.settings.current.routing.mode == "local":
        return ""
    seen = await glance(state.browser, tools.level == "full") if tools.shared_view else ""
    return "\n\n".join(filter(None, [seen, state.tools.watcher.told()]))


@chat_router.post("/chat")
async def chat(request: Request, body: ChatBody) -> StreamingResponse:
    service = _chat(request)
    if not body.text.strip():
        raise HTTPException(422, "The message is empty")
    if body.conversation_id and not service.exists(body.conversation_id):
        raise HTTPException(404, "This conversation does not exist")
    if body.story_id and not service.voice.stories.get(body.story_id):
        raise HTTPException(404, "This story does not exist any more")
    if service.busy:
        raise HTTPException(409, "Another reply is still being written")

    tools = request.app.state.tools
    tools.babysitter.checking = body.check is not None
    tools.afterwards.running = body.check is not None and body.check < 0
    if body.check is not None:
        if not (text := tools.due_message(body.check)):
            raise HTTPException(409, "There is nothing to check")
        body = body.model_copy(
            update={"text": text, "spoken": None, "pictures": [], "again": False}
        )

    try:
        pictures = [read_picture(url) for url in body.pictures]
    except ValueError as exc:
        raise HTTPException(422, f"{exc}.") from exc
    try:
        plan = service.plan(
            body.conversation_id, body.text, body.target, body.approval,
            story_id=body.story_id, again=body.again, edit=body.edit, pictures=pictures,
            spoken=body.spoken, seen=await _glance(request, body),
        )  # fmt: skip
    except CannotRepeat as exc:
        raise HTTPException(409, str(exc)) from exc
    except ApprovalRequired as exc:
        raise HTTPException(409, exc.preview) from exc
    except ProviderError as exc:
        raise HTTPException(409, {"code": "blocked", "message": str(exc)}) from exc

    async def lines() -> AsyncIterator[str]:
        events = service.reply(plan, heartbeat=1)
        try:
            async for event in events:
                if event is None and await request.is_disconnected():
                    return  # nothing is being written, so a closed connection is not noticed
                yield (json.dumps(event, ensure_ascii=False) if event else "") + "\n"
        finally:
            await events.aclose()  # saves the partial reply right away after a disconnect

    return StreamingResponse(lines(), media_type="application/x-ndjson")
