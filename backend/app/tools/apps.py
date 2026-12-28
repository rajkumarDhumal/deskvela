"""Tools for other programs. A program is used only after the user allowed it for this reply, and
steps with consequences ask every time."""

from __future__ import annotations

import io
import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw
from pydantic import Field

from app.brief import rule
from app.desktop import ocr, programs, uia, win32
from app.desktop.language import is_english
from app.desktop.session import MENU_SECONDS, DesktopSession
from app.desktop.uia import Node
from app.desktop.win32 import Window
from app.tools.pc_rules import DELETES, IMPORTANT, PAYS, may_delete, why_important
from app.tools.registry import (
    Action,
    AppAccess,
    Arguments,
    Context,
    Output,
    Tool,
    ToolError,
    shorten,
    visible,
)
from app.voice.answers import SEND

log = logging.getLogger(__name__)
TYPING_CHECK_SECONDS = 30
MOST_FIELDS = 8
CHANGES_CHARS = 3000
PICTURE_PIXELS = 1400
# These can be opened, but not operated. Typing into a terminal would go around the approval of
# commands. Browsers hold signed-in accounts and will get their own, narrower way in.
_TERMINALS = {"windowsterminal", "cmd", "powershell", "pwsh", "powershell_ise", "conhost",
              "openconsole", "wt", "bash", "mintty", "wsl", "ubuntu", "alacritty", "wezterm-gui",
              "putty"}  # fmt: skip
# A console shows the program that runs in it, such as python.exe, so look at the window too.
_TERMINAL_WINDOWS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow"}
_NO_TERMINALS = "Terminals are not operated directly. Use run_command."
_BROWSERS = {"brave", "chrome", "msedge", "firefox", "opera", "vivaldi", "arc", "iexplore",
             "chromium", "librewolf", "zen", "msedgewebview2"}  # fmt: skip
_SECRETS = {"1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "protonpass",
            "securityhealthui", "sechealthui", "credentialuibroker", "consent", "regedit",
            "claude", "personal-ai-desktop"}  # fmt: skip
# At the level "full" the user lets Luna use this one too.
_ASSISTANTS = {"claude"}
# Code editors, where Claude Code and similar assistants take instructions and then change files and
# run commands. The user wants to hear what is sent to them, and to allow it.
_EDITORS = {"code", "code - insiders", "vscodium", "cursor", "windsurf"}
_PROMPT = re.compile(r"\b(message|prompt|chat|ask)\b", re.IGNORECASE)
_SEND = re.compile(r"^(send|submit)\b", re.IGNORECASE)
SEND_THIS = "Send this?"  # the text is on the screen, and the user wants no more words
LONGEST_READ_BACK = 3000  # characters, about three minutes. Read only if the user wants it
# How Claude Code and code editors ask whether something may be done.
_PERMITS = re.compile(r"^\W*(\d\W*)?(yes|allow|accept|approve|proceed|run|trust|continue)\b", re.I)
# Enter in such a field looks something up, and sends nothing to anybody.
_LOOKS_UP = re.compile(
    r"\b(search|find|filter|look ?up|look for|address|url|location|go to|jump|zoom|page)\b", re.I
)
_LEAVES_PAYING = (
    "Payments are for the user, at every access level. Nothing was pressed. Tell them which button "
    "it is."
)
_SETTINGS = {"systemsettings", "control", "mmc", "taskmgr", "msconfig", "rundll32"}
# Old settings pages belong to File Explorer, so there the kinds that folders do not have ask.
_NOT_IN_FOLDERS = {"link", "radio button", "checkbox", "combobox", "slider", "spinner"}
# Words on a control that may have consequences, or confirm something. Labels that are not English
# always ask.
CONSEQUENCES = re.compile(
    r"\b(send|resend|submit|post|publish|share|reply|forward|invite|call|join|delete|remove|erase|"
    r"wipe|discard|empty|(don.?t|do not) save|clear|buy|sell|pay|purchase|order|check ?out|"
    r"withdraw|subscribe|unsubscribe|transfer|donate|book|install|uninstall|update|upgrade|reset|"
    r"restore|format|sign ?(out|in|up)|log ?(out|in|off)|shut ?down|restart|reboot|deactivate|"
    r"(cancel|close|end|stop)\b.{0,20}\b(subscription|account|membership|order|booking|plan)|"
    r"save|overwrite|replace|rename|"
    r"upload|print|run|execute|end task|disable|enable|allow|accept|agree|approve|ok|okay|yes|"
    r"confirm|continue|proceed|apply|finish|move|cut|paste|change|turn (on|off)|disconnect|eject|"
    r"unlock|(show|reveal|view|display|unmask)\b.{0,20}\b(password|passcode|pin|key|secret))\b",
    re.IGNORECASE,
)
_CONFIRM_KEYS = {"enter", "space", "y"}
REFUSES = re.compile(r"\b(no|cancel|close|keep|back|don.?t|skip)\b", re.IGNORECASE)
CONFIRMS = re.compile(r"\b(yes|ok|okay|confirm|continue|proceed|apply|sure)\b", re.IGNORECASE)
# Nothing in these programs has consequences.
_ALWAYS_HARMLESS = {"calculatorapp"}
# Kinds whose names are contents, such as files and people, and say nothing about what happens.
_CONTENTS = {"list item", "tree item", "row", "tab", "header item", "list", "tree", "grid", "table",
             "pane", "field", "document", "combobox"}  # fmt: skip
# Keys that only move around or can be undone. Every other key or shortcut asks.
_HARMLESS_KEYS = {"tab", "shift+tab", "escape", "home", "end", "pageup", "pagedown", "left", "up",
                  "right", "down", "ctrl+home", "ctrl+end", "ctrl+a", "ctrl+c", "ctrl+f",
                  "ctrl+z"}  # fmt: skip
_FORBIDDEN_KEYS = {("alt", "tab"), ("ctrl", "escape"), ("alt", "escape"),
                   ("ctrl", "shift", "escape")}  # fmt: skip


class ListWindows(Arguments):
    pass


class ReadWindow(Arguments):
    window: str = Field(description="Program name, or the window's number")
    contains: str = Field("", description="Show only lines with this text")
    picture: bool = Field(
        False, description="Also the text in its picture with positions, for what is not listed"
    )


class Click(Arguments):
    label: str = Field(description="The control's text in quotes, such as Seven")
    control: int = Field(description="The number before it in square brackets")
    double: bool = Field(False, description="Double-click, for example to open a file")


class Scroll(Arguments):
    control: int = Field(description="Number of something that can be scrolled")
    up: bool = Field(False, description="Up instead of down")


class TypeText(Arguments):
    control: int = Field(description="Number of the field from read_window")
    text: str = Field(max_length=20_000)
    append: bool = Field(False, description="Add to the text that is there instead of replacing it")


class PressKeys(Arguments):
    window: str = Field(description="Program name, or the window's number")
    keys: str = Field(description="One key or shortcut, such as enter or ctrl+s")


class LookAtWindow(Arguments):
    window: str = Field(description="Program name, or the window's number")


class ClickAt(Arguments):
    window: str = Field(description="Program name, or the window's number")
    x: int = Field(ge=0, description="Pixels from the left of the picture")
    y: int = Field(ge=0, description="Pixels from the top of the picture")
    label: str = Field(description="What is there in the picture, such as: trash icon, Save button")


# Finding things ---------------------------------------------------------------------------------


def _stem(window: Window) -> str:
    return Path(window.exe).stem.lower()


def is_browser(exe: str) -> bool:
    return Path(exe).stem.lower() in _BROWSERS


def is_terminal(window: Window) -> bool:
    return _stem(window) in _TERMINALS or win32.window_class(window) in _TERMINAL_WINDOWS


def is_editor(window: Window) -> bool:
    return _stem(window) in _EDITORS


def protected(window: Window, full: bool = False) -> bool:
    """Whether what it shows is only for the user. Terminals may be seen, but not operated."""
    secret = _stem(window) in _SECRETS and not (full and _stem(window) in _ASSISTANTS)
    return not _stem(window) or window.app == win32.PERMISSION or secret


def _obstacle(window: Window, full: bool = False) -> str | None:
    """Why a program may not be operated at all."""
    stem = _stem(window)
    kind = win32.window_class(window)
    if window.app == win32.PERMISSION:
        return (
            "Windows asks the user here for permission to change the system. Only the user can "
            "answer it, on the screen. Tell them so."
        )
    if not stem:
        if win32.is_minimized(window):
            return "It is minimized. Use open with its name to bring it back."
        return "Windows does not let this app control it. It may run as administrator."
    if is_terminal(window):
        return _NO_TERMINALS
    if stem == "explorer" and kind == "#32770" and win32.has_child(window, "ComboBox"):
        return "This dialog starts programs. Use open or run_command."
    if stem in _BROWSERS:
        return (
            "Pages have their own tools: list_tabs, read_page, click_in_page, fill_in_page and "
            "move_in_page. Use them now instead. If you do not have them, what works is open with "
            "a web address, sound with media to pause or resume, and laptop_status with the name "
            "of the browser for what it plays."
        )
    if stem in _SECRETS and not (full and stem in _ASSISTANTS):
        return "This program is protected and cannot be operated."
    if programs.is_game(window):
        return "Games are never read, clicked or typed in, because of protection against cheating."
    return None


# Store apps cannot be recognised while they are minimized.
_LOST = "This window was closed, or it is minimized. open with its name brings it back."


# Otherwise a page or project about her would be taken for her, because of its title.
_HERSELF = re.compile(
    r"(the )?(luna|deskvela|personal ai|yourself|overlay)('s)?( (app|window|chat|overlay))?"
)


def _not_herself(text: str) -> None:
    if _HERSELF.fullmatch(text) and not any(w.app.lower() == text for w in win32.windows()):
        raise ToolError(
            "That is you, not another program. show_yourself shows or hides you or your chat "
            "window, and move_yourself moves you. Do not use another window instead."
        )


def _find_window(session: DesktopSession, wanted: str) -> Window:
    wanted = wanted.strip().strip("[]\"'")
    _not_herself(wanted.lower())
    if wanted.isdigit():
        window = session.windows.get(int(wanted))
        if window is None:
            raise ToolError(f"There is no window {wanted}. Use list_windows.")
        window = win32.current(window)
        if window is None:
            raise ToolError(_LOST)
    else:
        window = _named_window(session, wanted.lower())
        if window is None:
            raise ToolError(f"No window of {wanted} was found. Use list_windows or open.")
    if problem := _obstacle(window, session.full):
        raise ToolError(f"{window.app}: {problem}")
    session.id_of(window)
    session.last[window.exe] = window
    return window


def find_any_window(session: DesktopSession, wanted: str) -> Window:
    """For moving and closing windows, which is possible with every program."""
    text = wanted.strip().strip("[]\"'").lower()
    _not_herself(text)
    if text.isdigit():
        window = session.windows.get(int(text))
        window = win32.current(window) if window else None
    elif text in ("current", "this", "it", "front"):
        window = next((w for w in win32.windows() if not win32.is_minimized(w)), None)
    else:
        window = _named_window(session, text)
        if window is None:
            there = win32.windows()
            for program in programs.matching(wanted, programs.known()):
                window = next((w for w in there if programs.owns(program, w)), window)
    if window is None:
        raise ToolError(f"No window of {wanted} is open. Use open, or list_windows.")
    session.last[window.exe] = window
    return window


def _named_window(session: DesktopSession, text: str) -> Window | None:
    everything = win32.windows()
    if not text:
        return None
    window = next((w for w in everything if text == w.app.lower()), None) or next(
        (w for w in everything if text in w.app.lower() or text == _stem(w)), None
    )
    if window:
        # The front-most window of a program, unless this reply already works with another one.
        used = session.last.get(window.exe)
        return (win32.current(used) if used else None) or window
    # Finding a title tells the model that it exists.
    known = (w for w in everything if session.shows(w))
    return next((w for w in known if text in w.title.lower()), None)


def find_control(session: DesktopSession, number: int) -> tuple[Window, Node]:
    if number not in session.nodes:
        raise ToolError(
            f"There is no control {number}. Numbers are only valid in the reply that listed them. "
            "Use read_window with the name of the program first."
        )
    window, node = session.nodes[number]
    window = win32.current(window)
    if window is None:
        raise ToolError(_LOST)
    if problem := _obstacle(window, session.full):
        raise ToolError(f"{window.app}: {problem}")
    if waiting := _waiting(session, window):
        raise ToolError(waiting)
    session.last[window.exe] = window
    return window, node


def _check_label(session: DesktopSession, given: Click, window: Window, node: Node) -> None:
    """Small models mix up numbers. A name that does not fit prevents a click on something else."""

    def plain(text: str) -> str:
        return " ".join(re.findall(r"\w+", text.lower())) or text.strip()

    wanted, actual = plain(given.label).removeprefix(f"{node.kind} "), plain(node.name)
    if not actual or wanted == actual or (wanted and f" {wanted} " in f" {actual} "):
        return
    fitting = [
        number
        for number, (other, found) in session.nodes.items()
        if other.handle == window.handle
        and plain(found.name) == wanted
        and session.is_listed(number)
    ]
    right = f"[{fitting[0]}] is “{given.label}”."
    hint = right if len(fitting) == 1 else f"Its label is: {shorten(node.name, 80)}"
    raise ToolError(f"Nothing was clicked: [{given.control}] is {_named(node)}. {hint}")


def _place(window: Window, asks: bool) -> tuple[int, str]:
    """What must not change while a question is open. Counters and marks for unsaved changes may."""
    title = re.sub(r"\(\d+\+?\)|[*•●]", "", window.title) if asks else ""
    return window.handle, " ".join(title.split())


def _notes(session: DesktopSession, window: Window) -> tuple[str, ...]:
    """Tells the user which window is meant, and what a dialog is asking. The model does not get
    this."""
    notes = [f"Window: “{visible(window.title)}”"]
    if win32.is_dialog(window) and (texts := session.texts.get(window.handle)):
        notes.append(f"It says: “{shorten(visible(' '.join(texts)), 600)}”")
    return tuple(notes)


def _typed_before(session: DesktopSession, window: Window) -> str:
    """Typing alone does nothing, but the next step may send it or run it. So show it then."""
    typed = "\n".join(session.typed.get(window.exe, []))
    return f"Typed before this, without a question:\n{visible(typed)}" if typed else ""


def access(window: Window) -> AppAccess:
    return AppAccess(window.exe, window.app)


def in_program(session: DesktopSession, work: Callable[[], Output | str]):
    async def run() -> Output | str:
        def start() -> Output | str:
            session.check_stop()
            return work()

        try:
            return await uia.on_worker(start)
        except (uia.Gone, win32.InputRefused) as exc:
            raise ToolError(str(exc)) from exc

    return run


def _named(node: Node) -> str:
    name = node.name if len(node.name) <= 80 else f"{node.name[:80]}…"
    return f"{node.kind} “{name}”" if name else f"a {node.kind} without a name"


# The tools --------------------------------------------------------------------------------------


def list_windows(context: Context, given: ListWindows) -> Action:
    session = context.desktop

    def work() -> str:
        lines = []
        for window in win32.windows():
            line = f"[{session.id_of(window)}] {window.app}"
            if session.shows(window):
                line += f": {window.title}"
            if Path(window.exe).stem.lower() in _BROWSERS:
                line += " (its pages: list_tabs and read_page)"
            elif _obstacle(window, session.full):
                line += " (cannot be operated)"
            lines.append(line)
        return "Open windows, front to back:\n" + "\n".join(lines) if lines else "None are open."

    return Action("List the open programs", in_program(session, work), interrupt=session.stop.set)


def _waiting(session: DesktopSession, window: Window) -> str:
    dialog = win32.blocked_by(window)
    if dialog is None or not session.shows(dialog):
        return ""
    number = session.id_of(dialog)
    return f"This window waits until the dialog [{number}] “{dialog.title}” is answered. Read that."


def _text_in_picture(session: DesktopSession, window: Window, contains: str) -> str:
    """What the text recognition of Windows sees. Nothing is sent anywhere for it."""
    image, (left, top) = win32.picture(window)
    draw = ImageDraw.Draw(image)
    for area in session.secret_areas(window):
        draw.rectangle((area[0] - left, area[1] - top, area[2] - left, area[3] - top), fill="black")
    lines = [each for each in ocr.read(image) if contains.lower() in each.text.lower()]
    if not lines:
        return ""
    session.pictures[window.handle] = 1.0  # the positions are pixels of the window
    head = (
        "Text in its picture, with positions for click_at, instead of those of an earlier picture "
        "(recognised, so letters can be wrong):"
    )
    return "\n".join([head, *(f"{x},{y} “{e.text}”" for e in lines for x, y in [e.middle])])


def _shown(
    context: Context, window: Window, head: str, contains: str = "", picture: bool = False
) -> str:
    win32.restore(window)
    view = context.desktop.outline_awake(window, contains)
    seen = ""
    if picture or (not view.lines if contains else context.desktop.is_poor(window, view)):
        try:
            seen = _text_in_picture(context.desktop, window, contains)
        except Exception as exc:  # it is only a second way of looking
            log.info("The text in a window could not be recognised: %s", exc)
    window = win32.current(window) or window
    context.desktop.parts.clear()  # this shows the beginning of long texts again
    title = f"{head} Window [{context.desktop.id_of(window)}] “{window.title}”:"
    if waiting := _waiting(context.desktop, window):
        title = f"{waiting}\n{title}"
    if view.hidden and not contains:
        title += (
            f"\n({view.hidden} more controls or texts are out of view. Use scroll or contains.)"
        )
    if not view.complete:
        title += "\n(The window is very long. Not everything that is out of view was read.)"
    if view.lines or seen:
        text = "\n".join([*view.lines, *([seen] if seen else [])])
    elif contains:
        text = (
            f"Nothing in it contains “{contains}”. That does not mean that it is not there: it can "
            "have another name, or be in a closed menu, another tab or a settings page of this "
            "program, or further down in a list. Open those that fit and look before you answer."
        )
    else:
        text = "Nothing readable. The program may not describe its window."
    # The field of a chat is at the very end, and its name is rarely what one searches for.
    if view.fields and (contains or len(title) + len(text) >= context.max_chars):
        missing = [line for line in view.fields if not contains or line not in view.lines]
        if missing:
            title += "\nFields to type in: " + "; ".join(missing[:MOST_FIELDS])
    return shorten(f"{title}\n{text}", context.max_chars, " Use contains to search.")


def read_window(context: Context, given: ReadWindow) -> Action:
    window = _find_window(context.desktop, given.window)
    return Action(
        f"Read the window of {window.app}",
        in_program(
            context.desktop,
            lambda: _shown(context, window, "", given.contains, given.picture).strip(),
        ),
        area=lambda: win32.area(window.handle),
        app=access(window),
    )


def _report(
    context: Context, done: str, changes: list[str], new: list[Window], sure: bool = False
) -> str:
    """Tells the model what was observed, so that it does not have to assume success."""
    lines = [done]
    for window in new:
        if context.desktop.shows(window):
            number = context.desktop.id_of(window)
            lines.append(f"A new window opened: [{number}] “{window.title}”. Read it.")
        else:
            lines.append(f"A window of another program opened: {window.app}.")
    if changes:
        limit = min(CHANGES_CHARS, context.max_chars // 2)
        text = shorten("\n".join(changes), limit, " Use read_window to see the window.")
        lines.append(f"Changes in the window (+ new, - gone):\n{text}")
    elif not new and not sure:
        lines.append("Nothing visible changed. Check whether it worked before going on.")
    return shorten("\n".join(lines), context.max_chars)


def _press(session: DesktopSession, window: Window, node: Node, double: bool = False) -> None:
    session.check_stop()  # finding the control again can take seconds
    if not double and uia.activate(node):
        return
    win32.bring_forward(window)
    if node.offscreen:
        uia.bring_into_view(node)
    x, y = uia.center(node)
    if not uia.is_at(node, x, y):
        raise uia.Gone("Something else covers this control. Nothing was clicked.")
    session.check_stop()
    win32.click_point(window, x, y, double)


def _ready(session: DesktopSession, window: Window, number: int, node: Node) -> Node:
    """The control, if it is still what was shown. Menus close when the user answers a question, so
    the menu of an item is opened again if necessary."""
    if not session.is_current(number):
        raise uia.Gone(
            "Another menu was opened since. Open the right one again."
            if session.menus[number]
            else "The window changed, and this number may mean something else. Read it again."
        )
    opener = session.menus[number]
    if not opener:
        uia.confirm(node)
        return node
    if now := session.visible(window, node):
        return now
    _press(session, window, _ready(session, window, opener, session.nodes[opener][1]))
    end = time.monotonic() + MENU_SECONDS
    while time.monotonic() < end:
        time.sleep(0.2)
        if now := session.visible(window, node):
            session.outline(window)  # so that the entries of this menu are known to be there
            return now
    raise uia.Gone("Its menu closed and did not open again. Nothing was clicked in it.")


def read_in_full(reader: str, text: str) -> str:
    """The question before a prompt is sent, with its text, for the ear."""
    text = " ".join(text.split())
    said = re.sub(r"(?<!\S)/(?=\w)", "slash ", text[:LONGEST_READ_BACK])
    if len(text) > LONGEST_READ_BACK:
        said += f". That is only the beginning of {len(text)} characters. The rest is on the screen"
    return f"Send this to {reader}: {said}."


@dataclass(frozen=True)
class _Prompt:
    """What is written to an assistant in a code editor, and not sent yet."""

    window: Window
    node: Node
    text: str

    @property
    def reader(self) -> str:
        return "Claude Code" if self.node.name.lower() == "message input" else "the chat"

    @property
    def question(self) -> str:
        return SEND_THIS if self.reader == "Claude Code" else f"Send this to {self.reader}?"

    @property
    def in_full(self) -> str:
        return read_in_full(self.reader, self.text)

    def check(self) -> None:
        if _lines(uia.current_text(self.node)).strip() != self.text:
            raise uia.Gone("The text changed after the user allowed it. Nothing was sent.")

    def ask(self, action: Action) -> Action:
        return replace(
            action,
            summary=f"Send this to {self.reader} in {self.window.app}",
            detail=visible(self.text),
            always_ask=True,
            confirms=True,
            spoken=self.question,
            in_full=self.in_full,
            phrase=SEND,
            prompt=self.text,
        )


def _is_prompt(window: Window, node: Node) -> bool:
    fits = node.kind in ("field", "combobox") and _PROMPT.search(node.name)
    return _stem(window) in _EDITORS and bool(fits)


def _unsent(session: DesktopSession, window: Window) -> _Prompt | None:
    found = []
    for node in session.look(window):
        if not _is_prompt(window, node) or node.offscreen or node.password:
            continue
        if text := _lines(uia.current_text(node)).strip():
            found.append(_Prompt(window, node, text))
    if len(found) > 1:
        raise uia.Gone(
            "Several prompts in this window contain text, so it is not clear which one would be "
            "sent. Nothing was done. Ask the user to empty the others."
        )
    return found[0] if found else None


def _sends_with_key(session: DesktopSession, window: Window, keys: list[str]) -> _Prompt | None:
    """The prompt that a key would send. If the window is not in front, nobody knows yet where the
    key goes, so a prompt with a text counts."""
    if _stem(window) not in _EDITORS or keys[-1] not in ("enter", "space") or "shift" in keys:
        return None
    focused = uia.focused_name() if win32.is_in_front(window) else ""
    on_button = bool(_SEND.search(focused))
    if (keys[-1] == "space" or (focused and not _PROMPT.search(focused))) and not on_button:
        return None
    return _unsent(session, window)


def _sends_at(session: DesktopSession, window: Window, x: int, y: int) -> _Prompt | None:
    if _stem(window) not in _EDITORS:
        return None
    buttons = [node for node in session.look(window) if _SEND.search(node.name)]
    if any(uia.covers(node, x, y) for node in buttons if not node.offscreen):
        return _unsent(session, window)
    return None


async def on_worker[T](work: Callable[..., T], *arguments: Any) -> T:
    try:
        return await uia.on_worker(work, *arguments)
    except (uia.Gone, win32.InputRefused) as exc:
        raise ToolError(str(exc)) from exc


async def click(context: Context, given: Click) -> Action:
    session = context.desktop
    window, node = find_control(session, given.control)
    _check_label(session, given, window, node)
    if _pays(node.name) and node.kind not in _CONTENTS:
        raise ToolError(_LEAVES_PAYING)
    asks = given.double or await uia.on_worker(_has_consequences, window, node)
    prompt = None
    if _stem(window) in _EDITORS and _SEND.search(node.name):
        prompt = await on_worker(_unsent, session, window)

    def work() -> str:
        def act() -> None:
            now = _ready(session, window, given.control, node)
            if prompt:
                prompt.check()
            _press(session, window, now, given.double)

        changes, new = session.act(window, act, given.control, harmless=not asks)
        if asks:
            session.typed.pop(window.exe, None)
        return _report(context, f"Clicked {_named(node)}.", changes, new)

    where = window.app
    if opener := session.menus[given.control]:
        where = f"the menu of “{shorten(session.nodes[opener][1].name, 80)}” in {where}"
    notes = _notes(session, window)
    if near := session.near[given.control]:
        notes += (f"There are several with this name. This one comes after “{visible(near)}”.",)
    action = Action(
        f"{'Double-click' if given.double else 'Click'} {_named(node)} in {where}",
        in_program(session, work),
        _typed_before(session, window) if asks else "",
        notes,
        app=access(window),
        always_ask=asks,
        deletes=_deletes(session, window, node),
        important=_is_important(session, window, node),
        area=lambda: uia.area(node),
        interrupt=session.stop.set,
        place=_place(window, asks),
    )
    return prompt.ask(action) if prompt else action


def _has_consequences(window: Window, node: Node) -> bool:
    if _stem(window) in _ALWAYS_HARMLESS:
        return False
    words = _label_words(node)
    if not node.name or _stem(window) in _SETTINGS or CONSEQUENCES.search(words):
        return True
    if _stem(window) == "explorer" and node.kind in _NOT_IN_FOLDERS:
        return True
    # The Open button of a file dialog: the file can be anywhere, not only in approved folders.
    if "button" in node.kind and node.name.lower().startswith("open"):
        return True
    return node.kind not in _CONTENTS and not is_english(node.name)


def _asks_about_deleting(session: DesktopSession, window: Window) -> bool:
    return any(DELETES.search(text) for text in session.texts.get(window.handle, ()))


def _deletes(session: DesktopSession, window: Window, node: Node) -> bool:
    """Whether a click deletes something, or may do it."""
    stem = _stem(window)
    if stem in _ALWAYS_HARMLESS or node.kind in _CONTENTS:
        return False
    words = _label_words(node)
    if DELETES.search(words):
        return True
    if stem == "explorer" and (not words.strip() or words.strip().lower().startswith("format")):
        return True
    # "Yes" in the question whether something should be deleted.
    if not _asks_about_deleting(session, window) or REFUSES.search(words):
        return False
    return win32.is_dialog(window) or bool(CONFIRMS.search(words))


def _is_important(session: DesktopSession, window: Window, node: Node) -> bool:
    """Whether a click reaches other people, installs, gives a permission or cannot be undone."""
    stem = _stem(window)
    if stem in _ALWAYS_HARMLESS or node.kind in _CONTENTS:
        return False
    if stem in _SETTINGS - {"systemsettings"}:  # tools for administrators
        return True
    if stem in _EDITORS | _ASSISTANTS and _PERMITS.search(node.name):
        return True
    words = _label_words(node)
    if IMPORTANT.search(words):
        return True
    if REFUSES.search(words) or not CONFIRMS.search(words):
        return False
    return any(IMPORTANT.search(text) for text in session.texts.get(window.handle, ()))


def _pays(name: str) -> bool:
    found = PAYS.search(_split_words(name))
    return bool(found) and found.group().lower() != "transfer"  # mostly of files


def _split_words(name: str) -> str:
    """Delete_all, DeleteAll and "Delete\xa0all" are all the same to people."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|[\W\d_]+", " ", name)


def _label_words(node: Node) -> str:
    return _split_words(node.name)


def scroll(context: Context, given: Scroll) -> Action:
    session = context.desktop
    window, node = find_control(session, given.control)
    if not node.scrollable and not node.cut:
        raise ToolError(f"{_named(node)} cannot be scrolled.")
    where = "up" if given.up else "down"

    def work() -> str:
        moved = False

        def act() -> None:
            nonlocal moved
            _ready(session, window, given.control, node)
            session.check_stop()
            moved = uia.scroll(node, given.up)

        changes, new = session.act(window, act)
        if not changes and not new and not moved:
            return f"Nothing moved. This is probably the {'beginning' if given.up else 'end'}."
        return _report(context, f"Scrolled {where}.", changes, new)

    def read_on() -> str:
        """A window only shows a part of a long text, and does not tell which. So read the text."""
        _ready(session, window, given.control, node)
        text, size = uia.current_text(node), max(uia.MAX_TEXT, context.max_chars // 2)
        begin, end = session.parts.get(given.control, (0, uia.MAX_TEXT))
        if begin <= 0 if given.up else end >= len(text):
            return f"This is the {'beginning' if given.up else 'end'} of the text."
        begin, end = (max(begin - size, 0), begin) if given.up else (end, end + size)
        end = min(end, len(text))
        session.parts[given.control] = (begin, end)
        more = "More follows." if end < len(text) else "This is the end of the text."
        return f"Characters {begin + 1} to {end} of {len(text)}. {more}\n{text[begin:end]}"

    return Action(
        f"Read on in {window.app}" if node.cut else f"Scroll {where} in {window.app}",
        in_program(session, read_on if node.cut else work),
        area=lambda: win32.area(window.handle),
        notes=_notes(session, window),
        app=access(window),
        interrupt=session.stop.set,
    )


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def settled_text(session: DesktopSession, node: Node, matches: Callable[[str], bool]) -> str | None:
    """A slow program works through typed keys for a while. Waits until the text stays the same.
    None if it cannot be read."""
    now, since = None, time.monotonic()
    end = since + TYPING_CHECK_SECONDS  # a text that also changes by itself never stays the same
    while True:
        try:
            latest = _lines(uia.current_text(node))
        except uia.Gone:
            return None
        if latest != now:
            now, since = latest, time.monotonic()
        over = time.monotonic() > min(since + 1.5, end) or session.stop.is_set()
        if over or matches(latest):
            return latest
        time.sleep(0.2)


def _typeable(node: Node, text: str) -> None:
    """Refuses what would act as something else than text in this field."""
    if node.password:
        raise ToolError("This is a password field. The user has to fill it in.")
    if node.name.lower().startswith("terminal"):  # inside a code editor
        raise ToolError(_NO_TERMINALS)
    if node.kind not in uia.EDITABLE or node.read_only:
        hint = " Use click." if node.clickable else ""
        raise ToolError(f"{_named(node)} is not a field that can be typed into.{hint}")
    if any(unicodedata.category(char) == "Cc" and char not in "\n\t" for char in text):
        raise ToolError("The text contains control characters, which act as keys. Leave them out.")
    if "\t" in text and node.kind != "document":
        raise ToolError("A tab would jump to the next field. Type into each field separately.")


def type_text(context: Context, given: TypeText) -> Action:
    session = context.desktop
    window, node = find_control(session, given.control)
    text = _lines(given.text)
    _typeable(node, text)
    if "\n" in text.strip("\n") and _is_prompt(window, node):
        raise ToolError("A line break could send this too early. Write it without line breaks.")
    if _is_prompt(window, node):
        text = text.strip("\n")
        if given.append and node.value and not node.value[-1].isspace() and text[:1].isalnum():
            text = f" {text}"  # a new sentence, not the rest of a word
    # Line breaks can act as Enter, tabs can leave the field, and replacing text can lose it.
    replaces = bool(node.value and not given.append and (len(node.value) > 60 or node.cut))
    asks = "\n" in text or "\t" in text or replaces or _stem(window) in _SETTINGS
    sends = "\n" in text.strip("\n") and bool(_PROMPT.search(node.name))
    chat = _stem(window) in _EDITORS | _ASSISTANTS and bool(_PROMPT.search(node.name))

    def work() -> str | Output:
        old = ""

        def matches(now: str) -> bool:
            if given.append:  # it may have been there before
                return now.count(text) > old.count(text)
            return now.strip() == text.strip()

        def act() -> None:
            nonlocal old
            _ready(session, window, given.control, node)
            found = uia.current_text(node)
            old = _lines(found)
            if not uia.is_unchanged(node, found):
                raise uia.Gone("The text in this field changed. Read the window again.")
            session.check_stop()
            if not given.append and uia.set_value(node, text):
                now = _lines(uia.current_text(node))
                if now != old or matches(now):
                    return  # otherwise the field accepted the value and ignored it
            win32.bring_forward(window)
            uia.focus(node)
            session.check_stop()
            win32.press(window, ["ctrl", "end" if given.append else "a"])
            win32.type_text(window, text, session.stop.is_set)

        session.typed.setdefault(window.exe, []).append(text)
        session.typed_in[window.exe] = node.name
        changes, new = session.act(window, act)
        now = settled_text(session, node, matches)
        end, shown = ("end", (now or "")[-300:]) if given.append else ("start", (now or "")[:300])
        if now is None:
            done = "Typed the text, but the field could not be read back."
        elif len(now) >= uia.LONGEST_TEXT:
            done = "Typed the text. This document is too long to check that it arrived."
        elif matches(now):
            done = "Typed the text, and the field contains it."
        elif now == old:
            done = f"The field did not take the text. The {end} of its text is still: “{shown}”."
        else:
            done = (
                "The text of the field changed, but not to exactly this. The program may have "
                f"corrected it. The {end} is now: “{shown}”. Do not type it again."
            )
        sure = now is not None and matches(now)
        if chat and sure and not sends:
            return Output(_report(context, done + rule("typed"), changes, new, sure), said="typed")
        return _report(context, done, changes, new, sure)

    detail = visible(text)
    if node.value:
        verb = "Added to" if given.append else "Replaces"
        part = " (only its beginning is shown)" if node.cut else ""
        detail += f"\n\n{verb} this text{part}:\n{visible(node.value)}"
    if asks and (typed := _typed_before(session, window)):
        detail += f"\n\n{typed}"
    return Action(
        f"Type into {_named(node)} in {window.app}",
        in_program(session, work),
        detail,
        _notes(session, window),
        area=lambda: uia.area(node),
        app=access(window),
        always_ask=asks,
        important=sends,
        interrupt=session.stop.set,
        place=_place(window, asks),
        prompt=text if chat else "",
    )


async def _key_deletes(session: DesktopSession, window: Window, keys: list[str]) -> bool:
    """Whether a key deletes something, or may do it."""
    key, folders = keys[-1], _stem(window) == "explorer"
    if key == "delete" or (folders and keys == ["ctrl", "d"]):
        return True
    if win32.is_dialog(window) and window.handle not in session.texts and key in _CONFIRM_KEYS:
        raise ToolError("Read this dialog with read_window first, to know what the key confirms.")
    if win32.is_dialog(window) and key in _CONFIRM_KEYS and _asks_about_deleting(session, window):
        return True
    if folders and win32.popups(window) and (key in _CONFIRM_KEYS or len(key) == 1):
        return True  # an open menu, and nobody knows which entry this chooses
    if folders and key == "enter" and any(map(may_delete, session.typed.get(window.exe, ()))):
        return True  # the address field of a folder also runs commands
    if key in ("enter", "space") and win32.is_in_front(window):
        return bool(DELETES.search(await uia.on_worker(uia.focused_name)))
    return False


async def _what_enter_does(session: DesktopSession, window: Window) -> tuple[bool, bool]:
    """Whether Enter only looks something up, and whether it may send what was typed, or allow
    something. Where the keys go is only known for sure while the window is in front."""
    front = win32.is_in_front(window)
    focused = await uia.on_worker(uia.focused_name) if front else ""
    if _pays(focused):
        raise ToolError(_LEAVES_PAYING)
    where = focused or session.typed_in.get(window.exe, "")
    texts = session.typed.get(window.exe, [])
    typed = bool(texts) or bool(_PROMPT.search(focused))  # the user may have written it
    if _LOOKS_UP.search(where) and not _PROMPT.search(where):
        if _stem(window) == "explorer":  # there the address field also runs commands
            return False, any(map(why_important, texts))
        return True, False
    if IMPORTANT.search(_split_words(focused)):
        return False, True
    if _stem(window) in _EDITORS | _ASSISTANTS:
        return False, typed or not front or bool(_PERMITS.search(focused))
    return False, typed


async def press_keys(context: Context, given: PressKeys) -> Action:
    session = context.desktop
    window = _find_window(session, given.window)
    if waiting := _waiting(session, window):
        raise ToolError(waiting)
    aliases = {"return": "enter", "esc": "escape", "del": "delete", "control": "ctrl"}
    parts = [aliases.get(p, p) for p in given.keys.lower().replace(" ", "").split("+") if p]
    order = [m for m in ("ctrl", "alt", "shift") if m in parts]
    keys = [*order, *(p for p in parts if p not in order)]
    if len(keys) != len(order) + 1 or any(key not in win32.KEYS for key in keys):
        raise ToolError(
            f"{given.keys} is not one key or shortcut. Examples: enter, ctrl+s, f5. To write text, "
            "use type_text with the number of a field."
        )
    if tuple(keys) in _FORBIDDEN_KEYS:
        raise ToolError("Shortcuts that leave the program are not allowed.")
    combination = "+".join(keys)
    asks = combination not in _HARMLESS_KEYS or _stem(window) in _SETTINGS
    if _stem(window) == "explorer" and combination not in ("escape", "ctrl+c"):
        # On an old settings page, arrow keys change the selected option.
        asks = asks or not session.shows_only_files(window)
    deletes = await _key_deletes(session, window, keys)
    prompt = await on_worker(_sends_with_key, session, window, keys)
    important = False
    if keys[-1] in ("enter", "space") and "shift" not in keys and not (deletes or prompt):
        looks_up, important = await _what_enter_does(session, window)
        if keys == ["enter"] and looks_up:
            asks = False
    elif _stem(window) in _EDITORS | _ASSISTANTS and len(combination) == 1:
        important = True  # a number or letter answers a question of Claude Code

    def work() -> str:
        def act() -> None:
            win32.bring_forward(window)
            if prompt:
                if keys[-1] == "enter":
                    uia.focus(prompt.node)
                prompt.check()
            elif _sends_with_key(session, window, keys):  # known only now that it is in front
                raise uia.Gone("This would send the prompt. Nothing was pressed. Use enter.")
            session.check_stop()
            win32.press(window, keys)

        changes, new = session.act(window, act)
        if asks:
            session.typed.pop(window.exe, None)
        return _report(context, f"Pressed {combination}.", changes, new)

    action = Action(
        f"Press {combination} in {window.app}",
        in_program(session, work),
        _typed_before(session, window) if asks else "",
        _notes(session, window),
        app=access(window),
        always_ask=asks,
        interrupt=session.stop.set,
        deletes=deletes,
        important=important,
        area=lambda: win32.area(window.handle),
        place=_place(window, asks),  # the name of a program can mean another window by now
    )
    return prompt.ask(action) if prompt else action


def as_png(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def look_at_window(context: Context, given: LookAtWindow) -> Action:
    session = context.desktop
    window = _find_window(session, given.window)

    def work() -> Output:
        win32.restore(window)
        image, _ = win32.picture(window)
        scale = max(1.0, max(image.size) / PICTURE_PIXELS)
        image = image.resize((round(image.width / scale), round(image.height / scale)))
        session.pictures[window.handle] = scale
        size = f"{image.width} x {image.height} pixels"
        return Output(f"A picture of {window.app}, {size}.", as_png(image))

    return Action(
        f"Take a picture of {window.app}",
        in_program(session, work),
        area=lambda: win32.area(window.handle),
        notes=_notes(session, window),
        app=access(window),
    )


def _looks_alike(before: Image.Image, now: Image.Image) -> bool:
    """Whether a place still shows the same. A blinking cursor is fine, another word is not."""
    different = ImageChops.difference(before, now).point(lambda value: value > 40 and 255)
    return different.histogram()[255] < 40


async def click_at(context: Context, given: ClickAt) -> Action:
    session = context.desktop
    window = _find_window(session, given.window)
    if waiting := _waiting(session, window):
        raise ToolError(waiting)
    scale = session.pictures.get(window.handle)
    if scale is None:
        raise ToolError("Use read_window with picture first, and give a position from it.")
    x, y = round(given.x * scale), round(given.y * scale)
    if _pays(given.label):
        raise ToolError(_LEAVES_PAYING)

    def surroundings() -> tuple[bytes, Image.Image, _Prompt | None]:
        image, (left, top) = win32.picture(window)
        if not (x < image.width and y < image.height):
            raise uia.Gone("This position is outside the window.")
        spot = image.crop((x - 30, y - 20, x + 30, y + 20)).convert("L")
        draw = ImageDraw.Draw(image)
        draw.ellipse((x - 14, y - 14, x + 14, y + 14), outline="red", width=3)
        around = (max(x - 200, 0), max(y - 120, 0), min(x + 200, image.width),
                  min(y + 120, image.height))  # fmt: skip
        return as_png(image.crop(around)), spot, _sends_at(session, window, left + x, top + y)

    def there() -> tuple[int, int, int, int]:
        _, (left, top) = win32.picture(window)
        return left + x - 12, top + y - 12, left + x + 12, top + y + 12

    def work() -> str:
        def act() -> None:
            win32.bring_forward(window)
            _, (left, top) = win32.picture(window)
            if prompt:
                prompt.check()
            session.check_stop()
            win32.click_point(window, left + x, top + y)

        changes, new = session.act(window, act)
        session.typed.pop(window.exe, None)
        return _report(context, "Clicked there.", changes, new)

    try:
        preview, spot, prompt = await uia.on_worker(surroundings)
    except (uia.Gone, win32.InputRefused) as exc:
        raise ToolError(str(exc)) from exc
    action = Action(
        f"Click at {given.x}, {given.y} in {window.app}",
        in_program(session, work),
        _typed_before(session, window),
        _notes(session, window),
        app=access(window),
        always_ask=True,  # nobody can tell what is there except by looking
        # The model says what it sees. In folders and dialogs that is not enough.
        deletes=_stem(window) == "explorer"
        or win32.is_dialog(window)
        or bool(DELETES.search(given.label) or re.search(r"\bbin\b", given.label, re.I)),
        important=bool(IMPORTANT.search(_split_words(given.label)))
        or (_stem(window) in _EDITORS | _ASSISTANTS and bool(_PERMITS.search(given.label))),
        place=_place(window, asks=True),
        interrupt=session.stop.set,
        image=preview,
        area=there,
        still_valid=lambda approved: _looks_alike(approved.spot, spot),
        spot=spot,
    )
    return prompt.ask(action) if prompt else action


APP_TOOLS = [
    Tool("list_windows", "List the programs that are open.", ListWindows, "none", list_windows),
    Tool("read_window", "Read the controls and texts of a program's window.", ReadWindow, "app",
         read_window),
    Tool("click", "Click a control of a program.", Click, "app", click),
    Tool("scroll", "Scroll a list or page of a program to see more.", Scroll, "app", scroll),
    Tool("type_text", "Type into a text field of a program.", TypeText, "app", type_text),
    Tool("press_keys", "Press a key or shortcut in a program.", PressKeys, "app", press_keys),
]  # fmt: skip
# Need a model that can see pictures, which the local text model cannot.
PICTURE_TOOLS = [
    Tool("look_at_window", "See a picture of a window, for images, colours and layout. Text and "
         "its place are in read_window with picture, which is quicker and sends no picture.",
         LookAtWindow, "app", look_at_window),
    Tool("click_at", "Click a position from the last picture or its text. Use it only if click "
         "cannot work.", ClickAt, "app", click_at),
]  # fmt: skip
