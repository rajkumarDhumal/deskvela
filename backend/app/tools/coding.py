"""Claude Code in VS Code: how its work is going, and giving it something to do."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Literal

from pydantic import Field

from app import claude_code
from app.brief import rule
from app.claude_code import Chat, Reading, Turn
from app.desktop import uia, win32
from app.desktop.session import DesktopSession
from app.desktop.uia import Node
from app.desktop.win32 import Window
from app.logging_setup import Redactor
from app.tools import apps, improving, undo_self
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, shorten, visible

log = logging.getLogger(__name__)

LONGEST_PROMPT = 6000
ARRIVES_SECONDS = 12
SHOWS_SECONDS = 15  # how long a busy VS Code may need to show what was typed
STUCK_SECONDS = 5  # without any change in between, the rest of the keys got lost
TRIES = 3
FOCUS_SECONDS = 1.5  # for the prompt to take the keyboard, before it is clicked
OFF = "The mode is off."
TELL_TOOL = "tell_claude_code"
SENT_ALONE = "Self-improvement:"  # how the interface knows what to show for a moment
OLD_ANSWER, LAST_ANSWER = 700, 3500  # characters
_FIELD = "message input"  # what Claude Code calls its prompt
Kind = Literal["question", "plan", "build"]
# Said to Claude Code in words, because its own modes cannot be seen from here.
_KINDS = {
    "question": ("", " Only answer. Do not change anything."),
    "plan": ("Make a plan first and show it to me. Do not change anything yet. ", ""),
    "build": ("", ""),
}
_AGAIN = (
    " Call tell_claude_code again with exactly the same text. The user agreed already and is not "
    "asked again. Do not use other tools for it."
)


class Progress(Arguments):
    project: str = Field("", description="Name of the project. Empty for the one used last")
    prompts: int = Field(4, ge=1, le=20, description="How many of the user's last prompts")


class TellClaudeCode(Arguments):
    prompt: str = Field(
        min_length=2, max_length=LONGEST_PROMPT, description="Complete, in the user's sense"
    )
    kind: Kind = Field(description="question: only answer; plan: change nothing yet; build: do it")
    project: str = Field("", description="Name of the project. Empty for the one used last")


def _ago(at: float) -> str:
    minutes = max(0, round((time.time() - at) / 60))
    if minutes < 2:
        return "just now" if minutes < 1 else "a minute ago"
    if minutes < 120:
        return f"{minutes} minutes ago"
    hours = round(minutes / 60)
    return f"{hours} hours ago" if hours < 48 else f"{round(hours / 24)} days ago"


def _choose(project: str) -> tuple[Chat, list[Chat]]:
    """The chat that is meant, and the others that are open."""
    chats = claude_code.open_chats()
    meant = claude_code.of_project(chats, project) if project.strip() else chats
    if meant:
        return meant[0], [chat for chat in chats if chat is not meant[0]]
    if closed := claude_code.last_chat(project):
        return closed, chats
    there = ", ".join(sorted({chat.project for chat in chats}))
    if there:
        raise ToolError(f"There is no Claude Code chat for {project}. Open are: {there}.")
    raise ToolError("No Claude Code chat is open. The user can open Claude Code in VS Code.")


def _heading(chat: Chat, last: Turn | None) -> str:
    began = claude_code.seconds(last.at) if last else 0.0
    told = {
        "working": f"working, on a prompt from {_ago(began or chat.since)}",
        "waiting": "waiting for the user",
        "resting": f"finished {_ago(chat.since)}, and doing nothing now",
        "closed": f"not open now. It was used last {_ago(chat.since)}",
    }[chat.state]
    named = f", chat “{chat.name}”" if chat.name else ""
    return f"Claude Code in the project {chat.project}{named}: {told}."


def _told(chat: Chat, others: list[Chat], reading: Reading, most: int) -> str:
    turns = reading.turns
    parts = [_heading(chat, turns[-1] if turns else None)]
    if reading.asks:
        parts.append(f"It wants to know from the user: {shorten(reading.asks, 1500)}")
    if not turns:
        parts.append("Nothing was written in this chat yet, or it could not be read.")
    for turn in turns[:-1]:
        answer = shorten(turn.answers[-1], OLD_ANSWER) if turn.answers else "(no answer)"
        parts.append(f"User: {shorten(turn.prompt, OLD_ANSWER)}\nClaude Code: {answer}")
    if turns:
        last = turns[-1]
        lines = [f"Last prompt of the user: {shorten(last.prompt, 1500)}"]
        if last.steps:
            newest = "; ".join(shorten(step, 120) for step in last.steps[-5:])
            lines.append(f"{len(last.steps)} steps since then. The newest: {newest}")
        if last.answers:
            what = "Its answer" if last.ended else "What it said last"
            lines.append(f"{what}: {shorten(last.answers[-1], LAST_ANSWER)}")
        parts.append("\n".join(lines))
    if reading.todos:
        rows = [f"- {text} ({state.replace('_', ' ')})" for text, state in reading.todos[:30]]
        parts.append("Its own list:\n" + "\n".join(rows))
    if others:
        rows = [f"{c.project}{f' “{c.name}”' if c.name else ''}: {c.state}" for c in others[:6]]
        parts.append("Other open chats: " + "; ".join(rows))
    return shorten(Redactor()(visible("\n\n".join(parts))), most)


def progress(context: Context, given: Progress) -> Action:
    async def run() -> str:
        def work() -> str:
            chat, others = _choose(given.project)
            return _told(chat, others, claude_code.read(chat, given.prompts), context.max_chars)

        try:
            return await asyncio.to_thread(work)
        except OSError as exc:
            raise ToolError("The chats of Claude Code could not be read.") from exc

    return Action(
        f"Look at the Claude Code chat{f' of {given.project}' * bool(given.project)}", run
    )


def _editor(project: str) -> Window:
    """The window of the code editor in which the project is open."""
    windows = [w for w in win32.windows() if apps.is_editor(w)]
    if not windows:
        raise ToolError("VS Code is not open. Use open, with the folder of the project if known.")
    if not project:
        return windows[0]
    wanted = re.sub(r"\W|_", "", project).lower()
    fits = [w for w in windows if wanted in re.sub(r"\W|_", "", w.title).lower()]
    if not fits:
        raise ToolError(f"{project} is not open in VS Code. Ask whether to open it.")
    return fits[0]


def _find_field(session: DesktopSession, window: Window) -> Node:
    if win32.is_minimized(window):
        raise uia.Gone(f"{window.app} is minimized. Use open with its name to bring it back.")
    found = [
        node
        for node in session.look(window)
        if node.kind in uia.EDITABLE and node.name.lower() == _FIELD and not node.offscreen
    ]
    if not found:
        raise uia.Gone(
            "The prompt of Claude Code cannot be seen in VS Code. Ask the user to open the Claude "
            "Code panel."
        )
    if len(found) > 1:
        raise uia.Gone(
            "Several Claude Code chats can be seen, so it is not clear which one is meant. Ask the "
            "user to leave only the right one open."
        )
    return found[0]


def _clean(text: str) -> str:
    """One line: a line break would send the first part alone."""
    text = " ".join(visible(text).split())
    if len(text) < 2:
        raise ToolError("The prompt is empty.")
    return text


async def tell(context: Context, given: TellClaudeCode) -> Action:
    before, after = _KINDS[given.kind]
    text = _clean(given.prompt)
    if not text.startswith("/"):  # a command of Claude Code itself
        text = f"{before}{text}{after}"
    session, project = context.desktop, given.project.strip()

    def find() -> tuple[Window, Node, str, str]:
        chats = claude_code.open_chats()
        meant = project or (chats[0].project if chats else "")
        window = _editor(meant)
        node = _find_field(session, window)
        why = _why_asked(context, chats, meant, window)
        return window, node, uia.current_text(node), why

    window, node, old, why = await apps.on_worker(find)
    alone = not why  # sent without a question, in the mode for this app itself
    # The user said yes to exactly this in this reply, but it could not be sent.
    # Something else in the prompt by now may be a draft of the user, so that is asked.
    agreed = not alone and session.unsent == (window.handle, text) and " ".join(old.split()) in text
    entry = ""

    def begin() -> None:
        """Right before it is sent: the mode may have been turned off, and the log comes first."""
        nonlocal entry
        if alone and context.improving:
            if not _improves(context):
                raise uia.Gone("Self-improvement mode was turned off meanwhile. Nothing was sent.")
            entry = context.improving.begin(
                given.kind, text, " ".join(old.split()), undo_self.head()
            )

    def finish(state: improving.State) -> None:
        if entry and context.improving:
            context.improving.finish(entry, state)

    def work() -> str | Output:
        def act() -> None:
            uia.confirm(node)
            if uia.current_text(node) != old:
                raise uia.Gone("Somebody wrote in the prompt meanwhile. Nothing was sent.")
            win32.bring_forward(window)
            for attempt in range(1, TRIES + 1):
                _take_focus(session, window, node)
                # Real keys, because the page does not notice a text that is put into its field.
                win32.press(window, ["ctrl", "a"])
                win32.type_text(window, text, session.stop.is_set)
                if (shown := _shown(session, node, text)) is None:
                    break
                session.check_stop()
                if attempt < TRIES and _keys_were_lost(shown, text, old):
                    log.info("The prompt shows %s of %s characters", len(shown), len(text))
                    continue
                raise uia.Gone(
                    f"Not sent: the prompt shows {len(shown)} of {len(text)} characters, or other "
                    f"ones.{_AGAIN if not alone else ''}"
                )
            session.check_stop()
            uia.focus(node)
            begin()
            win32.press(window, ["enter"])

        began = time.time()
        was_busy = any(
            c.state == "working" for c in claude_code.of_project(claude_code.open_chats(), project)
        )
        if not alone:
            session.unsent = (window.handle, text)
        try:
            session.act(window, act)
        except BaseException:
            finish("not sent")
            raise
        finish("unconfirmed")
        session.typed.pop(window.exe, None)
        end = time.monotonic() + ARRIVES_SECONDS
        while time.monotonic() < end and not session.stop.is_set():
            if found := claude_code.arrived(text, began):
                chat, queued = found
                session.unsent = None
                if context.expect_claude_code:
                    context.expect_claude_code(chat.id)
                finish("arrived")
                name = f" “{chat.name}”" if chat.name else ""
                busy = " It is still working, and reads this in between." * (was_busy or queued)
                return Output(
                    f"It arrived in the chat{name} of {chat.project}.{busy} The app tells the user "
                    f"when Claude Code is finished, so do not wait for it.{told}",
                    said="sent",
                )
            time.sleep(0.5)
        # Claude Code noted nothing, for example for one of its own commands. The prompt itself
        # shows whether it went out.
        try:
            left = " ".join(uia.current_text(node).split())
        except uia.Gone:
            session.unsent = None
            return (
                "Enter was pressed, but the prompt cannot be read any more, so it is not certain "
                "that it was sent. Look with claude_code_progress before you say so."
            )
        if left == text:
            finish("not sent")
            raise uia.Gone(
                "Not sent: the text is still in the prompt, although enter was pressed."
                f"{_AGAIN if not alone else ''}"
            )
        session.unsent = None
        return Output(f"It was sent: the prompt does not contain it any more.{told}", said="sent")

    told = (
        " It was sent without a question, because self-improvement mode is on. The app shows the "
        f"user what it was.{rule('sent')}"
        if alone
        else rule("sent")
        + (
            f" It was asked although self-improvement mode is on: {why} Tell the user only "
            "if they wonder why."
        )
        * (why != OFF)
    )
    if alone:
        # The program is not named as one that still needs a permission, and nothing asks.
        return Action(
            f"{SENT_ALONE} ask {improving.in_short(text)}",
            apps.in_program(session, work),
            text,
            app=apps.access(window),
            interrupt=session.stop.set,
            area=lambda: uia.area(node),
            place=window.handle,
            prompt=text,
        )
    notes: tuple[str, ...] = ()
    if why != OFF:
        notes += (f"Self-improvement mode is on, but this is asked: {why}",)
    if left := " ".join(old.split()):
        notes += (f"This replaces what is in the prompt now: “{shorten(visible(left), 300)}”",)
    return Action(
        f"Send this to Claude Code in {window.app}",
        apps.in_program(session, work),
        text,
        notes,
        app=apps.access(window),
        always_ask=not agreed,
        confirms=not agreed,
        spoken=apps.SEND_THIS,
        in_full=apps.read_in_full("Claude Code", text),
        phrase=apps.SEND,
        interrupt=session.stop.set,
        area=lambda: uia.area(node),
        place=window.handle,
        prompt=text,
    )


def _improves(context: Context) -> bool:
    return context.settings is not None and context.settings().tools.self_improvement


def _why_asked(context: Context, chats: list[Chat], project: str, window: Window) -> str:
    """Why the user is asked before this is sent, or nothing if it goes out at once."""
    if not _improves(context) or context.improving is None:
        return OFF
    same = claude_code.of_project(chats, project)
    if not same or not improving.is_this_app(same[0].project, same, window.title):
        return "It is not clear that it goes to the project of this app."
    return ""


def _take_focus(session: DesktopSession, window: Window, node: Node) -> None:
    """Gives the prompt the keyboard. A panel that was not used for a while needs a moment for it
    after its window came to the front, and sometimes a click."""
    end = time.monotonic() + FOCUS_SECONDS
    while True:
        session.check_stop()
        try:
            return uia.focus(node)
        except uia.Gone:
            if time.monotonic() > end:
                break
        time.sleep(0.2)
    x, y = uia.center(node)
    if not uia.is_at(node, x, y):
        raise uia.Gone("Something covers the prompt of Claude Code. Nothing was typed.")
    session.check_stop()
    win32.click_point(window, x, y)
    time.sleep(0.2)
    uia.focus(node)


def _keys_were_lost(shown: str, text: str, old: str) -> bool:
    """Whether the prompt shows only a part of the text, or still what was there before. Anything
    else was written by somebody, and must not be replaced."""
    if shown in ("", " ".join(old.split())):
        return True
    rest = iter(text)
    in_order = all(char in rest for char in shown)
    return in_order and (len(shown) * 2 > len(text) or text.startswith(shown) or shown in text[-9:])


def _shown(session: DesktopSession, node: Node, text: str) -> str | None:
    """What the prompt shows instead of the text, or nothing if it is right. A busy VS Code works
    through the keys, and tells about it, long after they were pressed."""
    end = time.monotonic() + SHOWS_SECONDS
    before, since = None, time.monotonic()
    while True:
        try:
            now = " ".join(uia.current_text(node).split())
        except uia.Gone:
            now = ""
        if now == text:
            return None
        if now != before:
            before, since = now, time.monotonic()
        stuck = time.monotonic() - since > STUCK_SECONDS
        if stuck or time.monotonic() > end or session.stop.is_set():
            return now
        time.sleep(0.2)


CODING_TOOLS = [
    Tool(
        "claude_code_progress",
        "How the work of Claude Code in VS Code is going, with the user's last prompts there. "
        "Sends nothing.",
        Progress,
        "read",
        progress,
    ),
    Tool(
        TELL_TOOL,
        "Writes a prompt to Claude Code in VS Code and sends it. The app asks the user first, if "
        "that is needed.",
        TellClaudeCode,
        "app",
        tell,
    ),
]
