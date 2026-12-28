"""What Claude Code is doing in VS Code, read from the files it keeps itself. Nothing here writes.

`sessions/<process>.json` tells for each open chat whether it is busy. `projects/*/<chat>.jsonl` is
the chat, one line for each event. Neither is documented, so whatever is missing or unknown is left
out instead of failing, and an update of Claude Code can make this blind."""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psutil

log = logging.getLogger(__name__)
HOME = Path.home() / ".claude"
FIRST_BYTES, MOST_BYTES = 2 * 2**20, 48 * 2**20  # read from the end of a chat, which can be huge
SHORTEST_WORK, SETTLED = 45, 4  # seconds, before the end of some work is news
_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# What the editor adds to a prompt, and the user did not write.
_ADDED = re.compile(
    r"<(system-reminder|ide_[a-z_]+|local-command-[a-z]+|command-(?:message|args))>.*?</\1>", re.S
)
_TAGS = re.compile(r"</?(command-name|pasted_content)[^>]*>")
State = Literal["working", "waiting", "resting", "closed"]


@dataclass(frozen=True)
class Chat:
    id: str
    folder: str
    name: str
    state: State
    since: float  # when this state began
    prompted: float  # when the user wrote there last

    @property
    def project(self) -> str:
        return Path(self.folder).name or self.folder


@dataclass
class Turn:
    """A prompt of the user, and what came of it."""

    prompt: str
    at: str
    answers: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    ended: bool = False


@dataclass(frozen=True)
class Reading:
    turns: tuple[Turn, ...]
    todos: tuple[tuple[str, str], ...]  # the list Claude Code keeps for itself: text and state
    asks: str  # what it wants to know from the user at the moment
    running: bool = False  # whether the last step has no result yet
    call: str = ""  # the last step, exactly


def _state(status: str) -> State:
    if status == "busy":
        return "working"
    # Only "busy" and "idle" were seen. The others are what a chat that waits could be called.
    return "waiting" if re.search(r"wait|ask|input|permission|approv", status) else "resting"


def _runs(pid: Any, started: float) -> bool:
    try:
        # Windows gives numbers of processes out again.
        return abs(psutil.Process(int(pid)).create_time() - started) < 120
    except (psutil.Error, ValueError, TypeError):
        return False


def open_chats(home: Path = HOME) -> list[Chat]:
    """The chats that are open in an editor or a terminal, the one the user wrote in last first."""
    found = []
    for file in (home / "sessions").glob("*.json"):
        try:
            given = json.loads(file.read_text("utf-8"))
            # Programs start chats of their own, and this app does it as well.
            if given.get("kind") != "interactive" or given.get("entrypoint", "").startswith("sdk"):
                continue
            started = given.get("startedAt", 0) / 1000
            if not _ID.fullmatch(given["sessionId"]) or not _runs(given.get("pid"), started):
                continue
            state = _state(str(given.get("status", "")))
            since = given.get("statusUpdatedAt", given.get("startedAt", 0)) / 1000
            chat = Chat(
                given["sessionId"], str(given.get("cwd", "")), str(given.get("name") or ""),
                state, since, given.get("promptedAt", 0) / 1000,
            )  # fmt: skip
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if state == "working" and chat.state == "working" and _is_asking(chat, home):
            chat = Chat(chat.id, chat.folder, chat.name, "waiting", since, chat.prompted)
        found.append(chat)
    return sorted(found, key=lambda chat: chat.prompted, reverse=True)


def last_chat(project: str, home: Path = HOME) -> Chat | None:
    """The newest chat of a project that is not open any more."""
    wanted = _plain(project)
    folders = [f for f in (home / "projects").glob("*") if _plain(f.name).endswith(wanted)]
    files = [file for folder in folders for file in folder.glob("*.jsonl")]
    files = [file for file in files if _ID.fullmatch(file.stem)]
    if not wanted or not files:
        return None
    file = max(files, key=lambda f: f.stat().st_mtime)
    at = file.stat().st_mtime
    return Chat(file.stem, project, "", "closed", at, at)


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def of_project(chats: Iterable[Chat], project: str) -> list[Chat]:
    wanted = _plain(project)
    return [c for c in chats if wanted and wanted in _plain(c.project)]


def _file(chat_id: str, home: Path) -> Path | None:
    if not _ID.fullmatch(chat_id):
        return None
    return next((home / "projects").glob(f"*/{chat_id}.jsonl"), None)


def _lines(file: Path, size: int) -> list[bytes]:
    """The whole lines in the last `size` bytes."""
    with file.open("rb") as stream:
        length = stream.seek(0, 2)
        stream.seek(max(0, length - size))
        lines = stream.read().split(b"\n")
    if length > size:
        lines = lines[1:]  # the first one is cut
    return lines


def _events(file: Path, size: int) -> list[dict[str, Any]]:
    """The events in the last `size` bytes. Only the kinds that matter are taken apart."""
    events = []
    for line in _lines(file, size):
        kind = re.search(rb'"type":"(user|assistant|attachment)"', line)
        if not kind or (kind[1] == b"attachment" and b'"queued_command"' not in line):
            continue
        try:
            event = json.loads(line)
        except ValueError:  # it is being written at the moment
            continue
        if isinstance(event, dict) and not event.get("isSidechain") and not event.get("isMeta"):
            events.append(event)
    return events


def _texts(content: Any) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def _without_additions(text: str) -> str:
    return _TAGS.sub("", _ADDED.sub("", text)).strip()


def _said(event: dict[str, Any]) -> str | None:
    """What the user wrote, or None if this is something else."""
    if event.get("type") == "attachment":  # written while Claude was still working
        given = event.get("attachment") or {}
        origin = (given.get("origin") or {}).get("kind")
        if given.get("type") != "queued_command" or origin not in (None, "human"):
            return None
        text = _texts(given.get("prompt"))
    elif event.get("type") == "user" and not event.get("isCompactSummary"):
        origin = event.get("origin")
        if isinstance(origin, dict) and origin.get("kind") != "human":
            return None
        text = _texts((event.get("message") or {}).get("content"))
    else:
        return None
    text = _without_additions(text)
    return None if not text or text.startswith("[Request interrupted") else text


def _step(block: dict[str, Any]) -> str:
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    if about := given.get("description"):
        return str(about)
    target = given.get("file_path") or given.get("path") or given.get("pattern") or ""
    return f"{block.get('name', '')} {Path(str(target)).name}".strip()


def _call(block: dict[str, Any]) -> str:
    """Such as "Edit liquid.ts → 64 added, 12 removed"."""
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    lines = lambda key: str(given[key]).count("\n") + 1 if given.get(key) else 0  # noqa: E731
    target = given.get("file_path") or given.get("path") or given.get("pattern")
    what = Path(str(target)).name if target else str(given.get("description") or "")
    text = f"{block.get('name', '')} {what}".strip()
    if "new_string" in given:
        text += f" → {lines('new_string')} added, {lines('old_string')} removed"
    elif "content" in given:
        text += f" → {lines('content')} lines"
    return text[:120]


def _take(events: list[dict[str, Any]]) -> Reading:
    turns: list[Turn] = []
    todos: tuple[tuple[str, str], ...] = ()
    open_question: dict[str, str] = {}
    tasks: dict[str, tuple[str, str]] = {}  # newer versions keep the list one by one
    last, call, running = "", "", False
    for event in events:
        if (said := _said(event)) is not None:
            if not turns or turns[-1].prompt != said:  # a queued prompt can be there twice
                turns.append(Turn(said, str(event.get("timestamp", ""))))
            continue
        content = (event.get("message") or {}).get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        for block in blocks:
            if block.get("type") == "tool_result":
                open_question.pop(str(block.get("tool_use_id")), None)
                running = running and str(block.get("tool_use_id")) != last
        if event.get("type") != "assistant":
            continue
        for block in blocks:
            if block.get("type") == "text" and turns:
                turns[-1].answers.append(block["text"])
            elif block.get("type") == "tool_use":
                name, given = block.get("name"), block.get("input") or {}
                last, call, running = str(block.get("id")), _call(block), True
                if name == "TodoWrite" and isinstance(given.get("todos"), list):
                    todos = tuple(
                        (str(t.get("content", "")), str(t.get("status", "")))
                        for t in given["todos"]
                        if isinstance(t, dict)
                    )
                elif name == "TaskCreate":
                    if tasks and all(state == "completed" for _, state in tasks.values()):
                        tasks = {key: ("", "") for key in tasks}  # a new list; the numbers go on
                    tasks[str(len(tasks) + 1)] = (str(given.get("subject", "")), "pending")
                elif name == "TaskUpdate":
                    if known := tasks.get(str(given.get("taskId"))):
                        tasks[str(given["taskId"])] = (
                            str(given.get("subject") or known[0]),
                            str(given.get("status") or known[1]),
                        )
                elif name == "AskUserQuestion":
                    asked = given.get("questions") or []
                    open_question[str(block.get("id"))] = " ".join(
                        str(q.get("question", "")) for q in asked if isinstance(q, dict)
                    )
                elif name == "ExitPlanMode":
                    plan = str(given.get("plan", ""))
                    open_question[str(block.get("id"))] = f"Approve this plan?\n{plan}"
                elif turns:
                    turns[-1].steps.append(_step(block))
        if turns:
            turns[-1].ended = (event.get("message") or {}).get("stop_reason") == "end_turn"
    listed = tuple(t for t in tasks.values() if t[0] and t[1] != "deleted")
    asks = "\n".join(open_question.values())
    return Reading(tuple(turns), listed or todos, asks, running, call)


def read(chat: Chat, prompts: int, home: Path = HOME) -> Reading:
    """The last prompts of the user in a chat, with the answers."""
    file = _file(chat.id, home)
    if file is None:
        return Reading((), (), "")
    size = FIRST_BYTES
    while True:
        reading = _take(_events(file, size))
        if len(reading.turns) >= prompts or size >= min(file.stat().st_size, MOST_BYTES):
            return replace(reading, turns=reading.turns[-prompts:])
        size *= 3


def _is_asking(chat: Chat, home: Path) -> bool:
    try:
        file = _file(chat.id, home)
        return bool(file and _take(_events(file, 2**18)).asks)
    except OSError:
        return False


def _queued(line: bytes) -> dict[str, Any] | None:
    """While Claude works, a prompt waits in a queue. That is noted at once, but the prompt itself
    only when Claude takes it, which can be much later."""
    if b'"queue-operation"' not in line[:300]:
        return None
    try:
        event = json.loads(line)
    except ValueError:
        return None
    fits = event.get("operation") == "enqueue" and isinstance(event.get("content"), str)
    return event if fits else None


def queue(chat: Chat, home: Path = HOME) -> list[str]:
    """The prompts of the user that wait until Claude takes them. Some are noted without a text."""
    if (file := _file(chat.id, home)) is None:
        return []
    waiting: list[str] = []
    for line in _lines(file, FIRST_BYTES):
        if b'"queue-operation"' not in line[:300]:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        text, did = str(event.get("content") or ""), event.get("operation")
        if text.lstrip().startswith("<task-notification"):  # not of the user
            continue
        text = _without_additions(text)
        if did == "enqueue":
            waiting.append(text)
        elif did == "popAll":
            waiting.clear()
        elif text in waiting:
            waiting.remove(text)
        elif "" in waiting:
            waiting.remove("")
        elif did == "dequeue" and not text and waiting:
            waiting.pop(0)
    return waiting


def arrived(text: str, since: float, home: Path = HOME) -> tuple[Chat, bool] | None:
    """The chat that has received this text since then, and whether it waits in the queue there."""

    def same(said: str) -> bool:
        return _plain(said) == _plain(text) if _plain(text) else said.split() == text.split()

    for chat in open_chats(home):
        if (file := _file(chat.id, home)) is None:
            continue
        # Not in the order of time: a prompt out of the queue has the time when it was sent.
        for event in _events(file, 2**20):
            recent = seconds(event.get("timestamp")) >= since - 2
            if recent and (said := _said(event)) and same(said):
                return chat, False
        for event in filter(None, map(_queued, _lines(file, 2**20))):
            recent = seconds(event.get("timestamp")) >= since - 2
            if recent and same(_without_additions(event["content"])):
                return chat, True
    return None


def seconds(at: Any) -> float:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class Watch:
    """Notices when Claude Code finishes, or waits for the user."""

    def __init__(self, home: Path = HOME) -> None:
        self._home = home
        self._began: dict[str, float] = {}  # chat -> when its work began
        self._told: dict[str, State] = {}
        self._expected: set[str] = set()  # chats that got a prompt from here
        self.open: dict[str, dict[str, Any]] = {}  # chat -> its news, while that is still true

    @property
    def news(self) -> dict[str, Any] | None:
        """The newest."""
        return max(self.open.values(), key=lambda news: news["id"], default=None)

    def working(self, project: str = "") -> bool:
        """Whether it works there now, or was just given something to do."""
        return any(
            (chat.state == "working" or chat.id in self._expected)
            and project.lower() in chat.project.lower()
            for chat in open_chats(self._home)
        )

    def expect(self, chat_id: str) -> None:
        self._expected.add(chat_id)

    def look(self) -> None:
        now, chats = time.time(), open_chats(self._home)
        there = {chat.id for chat in chats}
        self.open = {chat: news for chat, news in self.open.items() if chat in there}
        for chat in chats:
            if chat.state == "working":
                self._began.setdefault(chat.id, chat.since)
                self._told.pop(chat.id, None)
                self.open.pop(chat.id, None)
                continue
            began = self._began.get(chat.id)
            if began is None or self._told.get(chat.id) == chat.state:
                continue  # it did nothing since this app was started, or it is known
            if chat.state == "waiting":
                self._tell(chat, f"Claude Code is waiting for you in {chat.project}.")
            elif now - chat.since >= SETTLED:  # not between two prompts
                self.open.pop(chat.id, None)  # it does not wait any more
                if chat.since - began >= SHORTEST_WORK or chat.id in self._expected:
                    self._tell(chat, f"Claude Code is finished in {chat.project}.")
                self._began.pop(chat.id)
                self._expected.discard(chat.id)

    def _tell(self, chat: Chat, say: str) -> None:
        self._told[chat.id] = chat.state
        self.open[chat.id] = {"id": int(time.time() * 1000), "state": chat.state, "say": say}
