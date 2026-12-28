"""What one reply knows about the windows it works with. Models refer to windows and controls by
number, and only to those they have been shown."""

from __future__ import annotations

import contextlib
import itertools
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from app.desktop import uia, win32
from app.desktop.events import Changes
from app.desktop.uia import Node
from app.desktop.win32 import Window

log = logging.getLogger(__name__)
SETTLE_SECONDS = 2.5
MENU_SECONDS = 1.5
LOOK_SECONDS = 0.4  # at the latest, while waiting for what a step changes
BUSY_SECONDS = 0.2  # while the window could not be read yet
QUIET_SECONDS = 0.15  # changes come in groups, so read after them
WAKE_SECONDS = 2.5  # programs built on Chromium describe their window only once somebody asks
FEW = 6  # lines. A large window with less than this is not described properly
_numbers = itertools.count(1)  # never reused, so an old number cannot mean something new


@dataclass
class View:
    """What a window shows: one line per control or text that means something."""

    lines: list[str] = field(default_factory=list)
    hidden: int = 0  # controls that are scrolled out of view
    complete: bool = True
    fields: list[str] = field(default_factory=list)  # where something can be typed now


@dataclass(frozen=True)
class _Step:
    """What is being done while menu items appear, to know how their menu was opened."""

    opener: int  # the clicked control, or 0 if clicking it again is not harmless
    anew: bool  # a click outside of any open menu, so what is open now was opened by it
    before: frozenset[tuple]  # menu items that were there already


class DesktopSession:
    def __init__(self) -> None:
        self.allowed: set[str] = set()  # programs the user approved for this reply
        self.seen: set[str] = set()  # programs the model has looked at in this reply
        self.windows: dict[int, Window] = {}
        self.nodes: dict[int, tuple[Window, Node]] = {}
        self.pictures: dict[int, float] = {}  # window handle -> how much its picture was shrunk
        # The last picture of a whole screen: its corner, how much it was shrunk, and its size.
        self.screen: tuple[int, int, float, tuple[int, int]] | None = None
        self.last: dict[str, Window] = {}  # program -> the window used last
        self.texts: dict[int, list[str]] = {}  # window handle -> its texts when it was last read
        self.typed: dict[str, list[str]] = {}  # program -> typed since the last approved step
        self.typed_in: dict[str, str] = {}  # program -> name of the field that got the last text
        self.menus: dict[int, int] = {}  # menu item -> the control that opens its menu
        self.near: dict[int, str] = {}  # one of several controls with the same name -> what is near
        self.parts: dict[int, tuple[int, int]] = {}  # field with a long text -> part read last
        self.unsent: tuple[int, str] | None = None  # a prompt the user agreed to, and its window
        self.full = False  # the access level that also allows the Claude app
        self.stop = threading.Event()  # set when the user stops the reply
        self._ids: dict[tuple, int] = {}
        self._keys: dict[int, tuple] = {}  # the other way round
        self._passwords: set[tuple] = set()
        self._secret: dict[int, list[Node]] = {}  # by window, also what was not listed
        self._openers: dict[tuple, int] = {}  # menu item -> what opened the menu it is in now
        self._listed: dict[int, set[int]] = {}  # window handle -> controls when it was last read
        self._step: _Step | None = None

    def shows(self, window: Window) -> bool:
        """Whether the model may be told the title of a window. Titles often hold private names."""
        return window.exe in self.allowed or window.exe in self.seen

    def check_stop(self) -> None:
        if self.stop.is_set():
            raise win32.InputRefused("Stopped. Nothing was done.")

    def id_of(self, window: Window) -> int:
        number = self._ids.setdefault((window.handle, window.pid), 0) or next(_numbers)
        self._ids[(window.handle, window.pid)] = number
        self.windows[number] = window
        return number

    # Reading. Runs on the worker thread. -------------------------------------------------------

    @staticmethod
    def _read(window: Window) -> list[Node]:
        nodes = uia.read(window.handle)
        seen = {node.key for node in nodes if node.key}
        popups = win32.popups(window)
        for popup in popups:
            with contextlib.suppress(uia.Gone):  # menus close at any time
                nodes += [
                    replace(node, popup=True) for node in uia.read(popup) if node.key not in seen
                ]
        # Some programs call an entry of an open menu out of view if it lies outside the window.
        areas = [win32.area(popup) for popup in popups]
        return [
            replace(node, offscreen=False)
            if node.kind == "menu item" and node.offscreen and uia.is_inside(node, areas)
            else node
            for node in nodes
        ]

    def look(self, window: Window) -> list[Node]:
        """The parts of a window, without showing them to the model."""
        return self._read(window)

    def outline(self, window: Window, contains: str = "") -> View:
        """With `contains`, only the lines with that text, also from parts that are out of view."""
        nodes = self._read(window)
        view = View(complete=len(nodes) < uia.MAX_NODES)
        fields = {node.name for node in nodes if node.kind == "field" and node.name}
        alike = Counter((node.kind, node.name) for node in nodes)
        count: Counter[tuple] = Counter()
        previous, near, wanted, texts = "", "", contains.lower(), []
        self._listed[window.handle] = set()
        secret = self._secret[window.handle] = []
        for node in nodes:
            same = alike[(node.kind, node.name)]
            count[(node.kind, node.name)] += 1
            identity: tuple = node.key
            if not identity:
                # Without an identity of its own, a control is told apart by what and where it is.
                # If one of several disappears, the others get new numbers.
                place = (count[(node.kind, node.name)], same, near if same > 1 else "")
                identity = (node.kind, node.name, *place)
            if same == 1 and node.name:
                near = node.name
            # Some programs make a new field when they show a password, so its name counts too.
            marks = {(window.pid, identity), (window.pid, node.kind, node.name or identity)}
            if node.password:
                self._passwords |= marks
            elif marks & self._passwords:
                # It was a password a moment ago. Making it visible does not make it public.
                node = replace(node, password=True, value="", cut=False)
            if node.password:
                secret.append(node)
            if not self._matters(node) or (node.kind == "text" and node.name == previous):
                continue
            if node.kind == "combobox" and node.name in fields and not node.value:
                continue  # only the frame around that field
            if node.offscreen:
                view.hidden += 1
                if not wanted:
                    continue
            previous = node.name
            if node.kind == "text" and not node.offscreen:
                texts.append(node.name)
            line = self._line(window, node, identity, near if same > 1 else "", wanted)
            if wanted in line.lower():
                view.lines.append(line)
            typable = node.kind in ("field", "document", "combobox") and not node.read_only
            if typable and node.enabled and not node.offscreen:
                view.fields.append(line if len(line) <= 200 else f"{line[:200]}…")
        self.texts[window.handle] = texts
        return view

    def is_poor(self, window: Window, view: View) -> bool:
        """Whether a large window describes nearly nothing of what it shows."""
        left, top, right, bottom = win32.area(window.handle)
        return len(view.lines) + view.hidden < FEW and (right - left) * (bottom - top) > 250_000

    def outline_awake(self, window: Window, contains: str = "") -> View:
        """Like outline, but gives a program time that has just begun to describe its window."""
        with Changes(window.pid) as changes:
            view = self.outline(window, contains)
            if contains or win32.window_class(window) != "Chrome_WidgetWin_1":
                return view
            end = time.monotonic() + WAKE_SECONDS
            while self.is_poor(window, view) and not self.stop.is_set():
                if (left := end - time.monotonic()) <= 0:
                    break
                changes.wait(min(LOOK_SECONDS, left), QUIET_SECONDS)
                view = self.outline(window, contains)
        return view

    def secret_areas(self, window: Window) -> list[tuple[int, int, int, int]]:
        """Where passwords are in a window that was just read, on the screen."""
        return [area for node in self._secret.get(window.handle, ()) if (area := uia.area(node))]

    @staticmethod
    def _matters(node: Node) -> bool:
        if node.kind in ("title bar", "scroll bar", "thumb", "window", "menu bar"):
            return False
        if node.kind in uia.EDITABLE or node.clickable or node.scrollable:
            return True
        return bool(node.name) and node.kind in ("text", "status bar", "progress", "slider")

    @staticmethod
    def _part_with(node: Node, wanted: str) -> str:
        """What surrounds the wanted text in a long text."""
        text = uia.current_text(node)
        at = text.lower().find(wanted)
        half = uia.MAX_TEXT // 2
        return node.value if at < 0 else text[max(at - half, 0) : at + half]

    def _line(
        self, window: Window, node: Node, identity: tuple, near: str = "", wanted: str = ""
    ) -> str:
        name = " ".join(node.name.split())
        name = name if len(name) <= 500 else f"{name[:500]}…"
        away = " (out of view)" if node.offscreen else ""
        if node.kind == "text":
            return f'text "{name}"{away}'
        # A control that now has another name gets another number. The old number keeps meaning what
        # the model was shown, and is refused if it is used.
        # So does the same entry in the menu of something else.
        key = (window.handle, identity, node.kind, node.name)
        opener = self._opener_of(key, node) if node.kind == "menu item" else 0
        number = self._ids.get((*key, opener)) or next(_numbers)
        self._ids[(*key, opener)] = number
        self._keys[number] = key
        self._listed[window.handle].add(number)
        self.nodes[number] = (window, node)
        self.menus[number] = opener
        self.near[number] = near
        parts = [f'[{number}] {node.kind} "{name}"']
        if node.list_of:
            parts.append(f'(only shows the list of "{node.list_of}")')
        if node.password:
            parts.append("(password, hidden)")
        elif node.value and node.value != node.name:
            value = self._part_with(node, wanted) if node.cut and wanted else node.value
            parts.append(f'contains "{value}"')
            if node.cut:
                parts.append(
                    "(only a part of a longer text: scroll reads on, contains searches it)"
                )
        if node.state:
            parts.append(f"({node.state})")
        if node.scrollable and not node.cut:
            parts.append("(can be scrolled)")
        if not node.enabled:
            parts.append("(disabled)")
        return " ".join(parts) + away

    def _opener_of(self, key: tuple, node: Node) -> int:
        """What has to be clicked to open the menu again that this item is in. 0 if unknown."""
        step = self._step
        if step and key != self._keys.get(step.opener):
            opened_now = step.anew and (node.popup or key in self._openers)
            if opened_now or key not in step.before:
                self._openers[key] = step.opener
        return self._openers.get(key, 0)

    def is_current(self, number: int) -> bool:
        """Whether a number still means the same. Not certain for controls without an identity of
        their own, and for the same entry in the menus of different things."""
        window, node = self.nodes[number]
        key = self._keys[number]
        if node.kind == "menu item" and self._openers.get(key, 0) != self.menus[number]:
            return False
        listed = self._listed.get(window.handle, set())
        if node.key or number in listed:
            return True
        *_, same, _ = key[1]
        return same == 1 and all(self._keys[other][2:] != key[2:] for other in listed)

    def is_listed(self, number: int) -> bool:
        return number in self._listed.get(self.nodes[number][0].handle, ())

    def shows_only_files(self, window: Window) -> bool:
        """False if the window has options, or if nobody looked."""
        kinds = {self.nodes[number][1].kind for number in self._listed.get(window.handle, ())}
        return bool(kinds) and not kinds & {"radio button", "slider", "spinner"}

    def visible(self, window: Window, node: Node) -> Node | None:
        """The same control as it is now, or None if it cannot be seen at the moment."""
        same = [
            now
            for now in self._read(window)
            if (now.kind, now.name) == (node.kind, node.name) and not now.offscreen
        ]
        if len(same) > 1 and node.key:
            same = [now for now in same if now.key == node.key]
        return same[0] if len(same) == 1 else None

    # Acting ------------------------------------------------------------------------------------

    def act(
        self, window: Window, action: Callable[[], None], clicked: int = 0, harmless: bool = False
    ) -> tuple[list[str], list[Window]]:
        """Does something and reports what visibly changed: lines of the window, new windows.
        With the number of what is clicked, and whether it may be clicked again without asking."""
        self.check_stop()
        win32.restore(window)
        before = self._safe_outline(window)
        if before is None:
            raise uia.Gone(f"{window.app} does not answer at the moment. Nothing was done.")
        known = {w.handle for w in win32.windows()}
        in_menu = clicked and (self.nodes[clicked][1].popup or self._keys[clicked] in self._openers)
        self.check_stop()  # reading can take seconds, and the user may have changed their mind
        with Changes(window.pid) as changes:
            action()
            # As last read, which is during the action if a menu had to be opened again.
            there = frozenset(self._keys[number] for number in self._listed[window.handle])
            self._step = _Step(clicked if harmless else 0, bool(clicked and not in_menu), there)
            try:
                return self._observe(window, before, known, changes)
            except Exception:  # what was done must not be reported as a failure
                log.exception("The result of a step could not be read")
                return ["It was done, but the result could not be read."], []
            finally:
                self._step = None

    def _observe(
        self, window: Window, before: list[str], known: set[int], changes: Changes
    ) -> tuple[list[str], list[Window]]:
        after, end = None, time.monotonic() + SETTLE_SECONDS
        while (left := end - time.monotonic()) > 0 and not self.stop.is_set():
            pause = LOOK_SECONDS if after is not None else BUSY_SECONDS
            told = changes.wait(min(pause, left), QUIET_SECONDS)
            if not told and changes.listens and after is not None and left > LOOK_SECONDS:
                if after != before:
                    break  # it changed, and nothing has happened since
                continue  # reading it again would only cost time
            now = self._safe_outline(window)
            if now is not None and now == after and now != before:
                break  # it changed and then stayed the same
            after = now
        new = [w for w in win32.windows() if w.handle not in known]
        current = win32.current(window)
        if current is None:
            return ["The window closed."], new
        if after is None:
            stopped = "Stopped before the result could be seen."
            busy = "The window does not answer at the moment. It may be busy."
            return [stopped if self.stop.is_set() else busy], new
        lines = difference(before, after, bool(new))
        if current.title != window.title:  # it now shows another folder or document, for example
            lines = [f'+ title "{current.title}"', f'- title "{window.title}"', *lines]
        return lines, new

    def _safe_outline(self, window: Window) -> list[str] | None:
        try:
            return self.outline(window).lines
        except uia.Gone:
            return None


def difference(before: list[str], after: list[str], dialog: bool = False) -> list[str]:
    """What is new, then what is gone, each in the order of the window."""

    def only_in(lines: list[str], others: list[str]) -> list[str]:
        left = Counter(lines) - Counter(others)
        found = []
        for line in lines:
            if left[line] > 0:
                left[line] -= 1
                found.append(line)
        return found

    new, gone = only_in(after, before), only_in(before, after)
    if dialog:  # it disables the whole window behind it, which is not worth reporting
        off = " (disabled)"
        blocked = {line.removesuffix(off) for line in new if line.endswith(off)} & set(gone)
        new = [line for line in new if line.removesuffix(off) not in blocked]
        gone = [line for line in gone if line not in blocked]
    return [f"+ {line}" for line in new] + [f"- {line}" for line in gone]
