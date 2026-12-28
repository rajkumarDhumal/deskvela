"""Windows UI Automation: the buttons, fields and texts that programs describe to screen readers.

COM objects belong to the thread that made them, so everything here runs on one worker thread, and
comtypes is imported there for the first time."""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from app.desktop import win32

MAX_NODES = 4000  # of what can be seen, and as many again of what is scrolled out of view
MAX_TEXT = 1500
LONGEST_TEXT = 200_000
ANSWER_TIMEOUT_MS = 8000
STUCK_SECONDS = 15

TYPES = {
    0: "button", 1: "calendar", 2: "checkbox", 3: "combobox", 4: "field", 5: "link", 6: "image",
    7: "list item", 8: "list", 9: "menu", 10: "menu bar", 11: "menu item", 12: "progress",
    13: "radio button", 14: "scroll bar", 15: "slider", 16: "spinner", 17: "status bar",
    18: "tabs", 19: "tab", 20: "text", 21: "toolbar", 22: "tooltip", 23: "tree", 24: "tree item",
    25: "custom", 26: "group", 27: "thumb", 28: "grid", 29: "row", 30: "document",
    31: "split button", 32: "window", 33: "pane", 34: "header", 35: "header item", 36: "table",
    37: "title bar", 38: "separator",
}  # fmt: skip
CLICKABLE = {"button", "checkbox", "combobox", "link", "list item", "menu item", "radio button",
             "tab", "tree item", "split button", "row", "header item"}  # fmt: skip
EDITABLE = {"field", "document", "combobox", "spinner"}


class Gone(Exception):
    """The program does not answer, or the control is no longer there."""


@dataclass(frozen=True)
class Node:
    element: Any
    key: tuple[int, ...]  # stays the same while the control exists; empty if it has none
    kind: str
    name: str
    enabled: bool
    offscreen: bool
    password: bool
    value: str
    read_only: bool
    state: str  # checked, selected, open or empty
    clickable: bool
    cut: bool = False  # the value is only the beginning of a longer text
    scrollable: bool = False
    list_of: str = ""  # for the arrow that opens a list: the name of the field it belongs to
    popup: bool = False  # a part of an open menu or list


class _Worker:
    """Runs one job after the other. The thread is a daemon, so that a program that never answers
    cannot keep this app from closing."""

    def __init__(self) -> None:
        self._jobs: queue.SimpleQueue[tuple[Future, Callable, tuple]] = queue.SimpleQueue()
        self.left_at: float | None = None  # when the caller stopped waiting for the current job
        threading.Thread(target=self._run, name="desktop", daemon=True).start()

    def submit(self, work: Callable, *arguments: Any) -> Future:
        future: Future = Future()
        self._jobs.put((future, work, arguments))
        return future

    def _run(self) -> None:
        started = False
        while True:
            future, work, arguments = self._jobs.get()
            if not future.set_running_or_notify_cancel():
                continue
            try:
                if not started:
                    _start()
                    started = True
                result = work(*arguments)
            except BaseException as exc:
                future.set_exception(exc)
            else:
                future.set_result(result)
            self.left_at = None


_worker: _Worker | None = None
_uia: Any = None  # the generated module
_automation: Any = None


def _start() -> None:
    global _uia, _automation
    win32.use_real_pixels()
    sys.coinit_flags = 0  # multithreaded; read by comtypes when it is imported
    import comtypes.client

    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)  # for a second worker
    comtypes.client.GetModule("UIAutomationCore.dll")
    import comtypes.gen.UIAutomationClient as module

    _uia = module
    _automation = comtypes.client.CreateObject(
        module.CUIAutomation8, interface=module.IUIAutomation2
    )
    # A program that hangs must not hang this app.
    _automation.ConnectionTimeout = ANSWER_TIMEOUT_MS
    _automation.TransactionTimeout = ANSWER_TIMEOUT_MS


async def on_worker[T](work: Callable[..., T], *arguments: Any) -> T:
    global _worker
    worker = _worker = _worker or _Worker()
    future = worker.submit(work, *arguments)
    waiting = asyncio.wrap_future(future)
    try:
        if left_at := worker.left_at:  # somebody gave up on the job before, which may be stuck
            patience = left_at + STUCK_SECONDS - time.monotonic()
            await asyncio.wait({waiting}, timeout=max(patience, 0))
            if future.cancel():  # it did not even start
                if _worker is worker:
                    _worker = _Worker()
                worker = _worker = _worker or _Worker()
                future = worker.submit(work, *arguments)
                waiting = asyncio.wrap_future(future)
        return await waiting
    except asyncio.CancelledError:
        waiting.cancel()
        if future.running():
            worker.left_at = time.monotonic()
        raise


def replace_worker() -> None:
    """For a job that does not come back. The next one gets a new thread."""
    global _worker
    _worker = None


def checked[T](work: Callable[[], T]) -> T:
    import comtypes

    try:
        return work()
    except (comtypes.COMError, OSError, ValueError) as exc:  # ValueError: a NULL pointer
        raise Gone("The program did not answer, or this part of it is gone.") from exc


# Reading ------------------------------------------------------------------------------------


def read(handle: int) -> list[Node]:
    """Everything in a window, fetched with one call because each call to a program is slow."""
    return checked(lambda: _read(handle))


def _read(handle: int) -> list[Node]:
    u = _uia
    request = _automation.CreateCacheRequest()
    request.TreeScope = u.TreeScope_Subtree
    request.TreeFilter = _automation.ControlViewCondition
    for name in ("RuntimeId", "ControlType", "Name", "IsEnabled", "IsOffscreen", "IsPassword",
                 "ValueValue", "ValueIsReadOnly", "IsValuePatternAvailable",
                 "IsInvokePatternAvailable", "IsTextPatternAvailable", "ToggleToggleState",
                 "IsTogglePatternAvailable", "SelectionItemIsSelected",
                 "IsSelectionItemPatternAvailable", "ExpandCollapseExpandCollapseState",
                 "IsExpandCollapsePatternAvailable", "IsScrollPatternAvailable",
                 "ScrollVerticallyScrollable"):  # fmt: skip
        request.AddProperty(getattr(u, f"UIA_{name}PropertyId"))
    root = _automation.ElementFromHandleBuildCache(handle, request)
    nodes: list[Node] = []
    stack = [(root, "")]
    seen = hidden = 0
    while stack and seen < MAX_NODES:
        element, list_of = stack.pop()
        name = ""
        # A long chat has thousands of parts out of view, and the field to type in comes after them.
        # So they have a limit of their own, and what can be seen is still found behind them.
        away = bool(element.CachedIsOffscreen)
        if not away or hidden < MAX_NODES:
            node = _node(element, list_of)
            nodes.append(node)
            seen, hidden = seen + (not away), hidden + away
            name = node.name if node.kind == "combobox" else ""
        children = element.GetCachedChildren()
        if children:
            stack += [(children.GetElement(i), name) for i in reversed(range(children.Length))]
    return nodes


def _node(element: Any, list_of: str) -> Node:
    def get(name: str) -> Any:
        return element.GetCachedPropertyValue(getattr(_uia, f"UIA_{name}PropertyId"))

    kind = TYPES.get(element.CachedControlType - 50000, "custom")
    password = bool(element.CachedIsPassword)
    value, read_only = "", True
    if get("IsValuePatternAvailable"):
        value, read_only = str(get("ValueValue") or ""), bool(get("ValueIsReadOnly"))
    elif kind in EDITABLE and get("IsTextPatternAvailable") and not password:
        # Windows counts some characters, such as emojis, twice.
        value, read_only = _document_text(element, 2 * MAX_TEXT + 1), _is_fixed(element)
    state = ""
    if get("IsTogglePatternAvailable"):
        state = {0: "off", 1: "on"}.get(get("ToggleToggleState"), "partly on")
    elif get("IsSelectionItemPatternAvailable") and get("SelectionItemIsSelected"):
        state = "selected"
    elif get("IsExpandCollapsePatternAvailable") and get("ExpandCollapseExpandCollapseState") == 1:
        state = "open"
    return Node(
        element=element,
        key=tuple(get("RuntimeId") or ()),
        kind=kind,
        name=(element.CachedName or "").strip(),
        enabled=bool(element.CachedIsEnabled),
        offscreen=bool(element.CachedIsOffscreen),
        password=password,
        value="" if password else value[:MAX_TEXT],
        cut=len(value) > MAX_TEXT and not password,
        scrollable=bool(get("IsScrollPatternAvailable") and get("ScrollVerticallyScrollable")),
        read_only=read_only,
        state=state,
        clickable=kind in CLICKABLE or bool(get("IsInvokePatternAvailable")),
        list_of=list_of if kind == "button" else "",
    )


def _is_fixed(element: Any) -> bool:
    """Whether a text without a value can only be read."""
    pattern = _pattern(element, "Text")
    attribute = _uia.UIA_IsReadOnlyAttributeId
    return pattern.DocumentRange.GetAttributeValue(attribute) is True if pattern else True


def _document_text(element: Any, limit: int) -> str:
    pattern = _pattern(element, "Text")
    return pattern.DocumentRange.GetText(limit) if pattern else ""


def _pattern(element: Any, name: str) -> Any:
    pointer = element.GetCurrentPattern(getattr(_uia, f"UIA_{name}PatternId"))
    return pointer.QueryInterface(getattr(_uia, f"IUIAutomation{name}Pattern")) if pointer else None


# Acting --------------------------------------------------------------------------------------


def confirm(node: Node) -> None:
    """Fails unless the control is still what it was when the model and the user saw it."""

    def check() -> bool:
        element = node.element
        return (element.CurrentName or "").strip() == node.name and TYPES.get(
            element.CurrentControlType - 50000, "custom"
        ) == node.kind

    if not checked(check):
        raise Gone("This control changed since the window was read. Read the window again.")
    if not checked(lambda: node.element.CurrentIsEnabled):
        raise Gone(f"“{node.name}” is disabled at the moment.")


def _host(element: Any) -> int:
    """The handle of the nearest real window around a control."""
    handles = (parent.CurrentNativeWindowHandle for parent in _with_parents(element))
    return next(filter(None, handles), 0)


def activate(node: Node) -> bool:
    """Uses the control through its own interface, without moving the mouse or needing the window
    in front. Returns False if it has none, so that the mouse has to be used."""
    import comtypes

    if (handle := checked(lambda: node.element.CurrentNativeWindowHandle)) and (
        win32.press_classic_button(handle)
    ):
        return True
    if checked(lambda: win32.is_windows_forms(_host(node.element))):
        return False  # these answer only after a dialog they opened is closed, so use the mouse
    steps = {
        "Invoke": lambda p: p.Invoke(),
        "Toggle": lambda p: p.Toggle(),
        "SelectionItem": lambda p: p.Select(),
        "ExpandCollapse": lambda p: p.Collapse() if node.state == "open" else p.Expand(),
    }
    order = list(steps)
    if node.kind in ("list item", "tree item", "row", "tab", "radio button"):
        order.insert(0, order.pop(2))  # select it; invoking a file would open or run it
        order.remove("Invoke")
    for name in order:
        pattern = checked(lambda name=name: _pattern(node.element, name))
        if pattern:
            try:
                steps[name](pattern)
            except comtypes.COMError:
                # Typical when the click opens a dialog: the program answers only once it closes.
                # Whether anything happened is decided by reading the windows again.
                return True
            return True
    return False


def set_value(node: Node, text: str) -> bool:
    pattern = checked(lambda: _pattern(node.element, "Value"))
    if not pattern or node.read_only:
        return False
    checked(lambda: pattern.SetValue(text))
    return True


def current_text(node: Node) -> str:
    def get() -> str:
        pattern = _pattern(node.element, "Value")
        return (
            (pattern.CurrentValue or "") if pattern else _document_text(node.element, LONGEST_TEXT)
        )

    return "" if node.password else checked(get)


def is_unchanged(node: Node, text: str) -> bool:
    """Whether a field still contains what was read."""
    return text.startswith(node.value) if node.cut else text == node.value


def focus(node: Node) -> None:
    """Gives a field the keyboard, and makes sure that no other one has it."""

    def give() -> bool:
        node.element.SetFocus()
        time.sleep(0.1)
        there, same = _automation.GetFocusedElement(), _automation.CompareElements
        if any(same(node.element, element) for element in _with_parents(there)):
            return True
        kind = TYPES.get(there.CurrentControlType - 50000) if there else None
        return kind in EDITABLE and any(  # the list field around a text field, for example
            same(there, element) for element in _with_parents(node.element)
        )

    if not checked(give):
        raise Gone(f"“{node.name}” did not take the keyboard focus. Nothing was typed.")


def focused_name() -> str:
    """The name of what the next key goes to, or nothing."""
    try:
        return checked(lambda: _automation.GetFocusedElement().CurrentName) or ""
    except Gone:
        return ""


def scroll(node: Node, up: bool) -> bool:
    """Returns whether it moved."""
    pattern = checked(lambda: _pattern(node.element, "Scroll"))
    if not pattern:
        raise Gone("This cannot be scrolled any more.")
    before = checked(lambda: pattern.CurrentVerticalScrollPercent)
    checked(lambda: pattern.Scroll(2, 0 if up else 3))  # not sideways, one page up or down
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        time.sleep(0.05)
        if checked(lambda: pattern.CurrentVerticalScrollPercent) != before:
            return True
    return False


def bring_into_view(node: Node) -> None:
    pattern = checked(lambda: _pattern(node.element, "ScrollItem"))
    if pattern:
        checked(pattern.ScrollIntoView)
        time.sleep(0.2)


def _with_parents(element: Any) -> Iterator[Any]:
    for _ in range(12):
        if not element:
            return
        yield element
        element = _automation.ControlViewWalker.GetParentElement(element)


def is_at(node: Node, x: int, y: int) -> bool:
    """Whether a click there would reach this control, and not something on top of it."""

    def look() -> bool:
        there = _automation.ElementFromPoint(wintypes.POINT(x, y))
        same = _automation.CompareElements
        if any(same(node.element, element) for element in _with_parents(there)):
            return True  # the control, or a part of it such as its label
        # Some programs only name the list or menu around the control. What covers it would not be
        # one of its parents. Old menus are not among the parents either, so compare the places.
        if any(same(there, element) for element in _with_parents(node.element)):
            return True
        if node.kind != "menu item" or TYPES.get(there.CurrentControlType - 50000) != "menu":
            return False
        menu, item = there.CurrentBoundingRectangle, node.element.CurrentBoundingRectangle
        return (
            menu.left <= item.left < item.right <= menu.right
            and menu.top <= item.top < item.bottom <= menu.bottom
        )

    return checked(look)


def name_at(x: int, y: int) -> str:
    """The kind and the name of the control at a point of the screen, or nothing."""

    def look() -> str:
        found = _automation.ElementFromPoint(wintypes.POINT(x, y))
        if found.CurrentIsPassword:
            return ""
        name = " ".join((found.CurrentName or "").split())
        return f"{found.CurrentLocalizedControlType} “{name[:80]}”" if name else ""

    try:
        return checked(look)
    except Gone:
        return ""


def button_at(x: int, y: int, fields: bool = False) -> str:
    """Like name_at, but only for what is there to be clicked: never a text or a page, and the
    names of fields only if asked for, never what is in them."""

    def look() -> str:
        found = _automation.ElementFromPoint(wintypes.POINT(x, y))
        kind = TYPES.get(found.CurrentControlType - 50000, "")
        wanted = CLICKABLE - {"combobox"} | ({"field"} if fields else set())
        if kind not in wanted or found.CurrentIsPassword:
            return ""
        name = " ".join((found.CurrentName or "").split())
        return f"{kind} “{name[:80]}”" if name else ""

    try:
        return checked(look)
    except Gone:
        return ""


def selected_text(limit: int) -> tuple[int, str]:
    """The program that has the keyboard, and the text that is selected in it."""

    def look() -> tuple[int, str]:
        found = _automation.GetFocusedElement()
        if found.CurrentIsPassword:
            return 0, ""
        text = _pattern(found, "Text")
        ranges = text.GetSelection() if text else None
        if not ranges or not ranges.Length:
            return 0, ""
        return found.CurrentProcessId, ranges.GetElement(0).GetText(limit + 1).strip()

    try:
        return checked(look)
    except Gone:
        return 0, ""


def is_inside(node: Node, areas: list[tuple[int, int, int, int]]) -> bool:
    if not areas:
        return False
    try:
        rect = checked(lambda: node.element.CurrentBoundingRectangle)
    except Gone:
        return False
    return rect.right > rect.left and any(
        left <= rect.left and top <= rect.top and rect.right <= right and rect.bottom <= bottom
        for left, top, right, bottom in areas
    )


def area(node: Node) -> tuple[int, int, int, int] | None:
    """Where a control is on the screen, or None if it cannot be seen."""
    try:
        rect = checked(lambda: node.element.CurrentBoundingRectangle)
    except Gone:
        return None
    seen = rect.right > rect.left and rect.bottom > rect.top
    return (rect.left, rect.top, rect.right, rect.bottom) if seen else None


def find_area(handle: int, name: str) -> tuple[int, int, int, int] | None:
    """Where the control with this name is in a window. The program looks for it itself, which is
    much quicker than reading everything."""

    def look() -> tuple[int, int, int, int] | None:
        by_name = _automation.CreatePropertyCondition(_uia.UIA_NamePropertyId, name)
        root = _automation.ElementFromHandle(handle)
        found = root.FindFirst(_uia.TreeScope_Descendants, by_name)
        if not found:
            return None
        rect = found.CurrentBoundingRectangle
        seen = rect.right > rect.left and rect.bottom > rect.top
        return (rect.left, rect.top, rect.right, rect.bottom) if seen else None

    return checked(look)


def covers(node: Node, x: int, y: int) -> bool:
    try:
        rect = checked(lambda: node.element.CurrentBoundingRectangle)
    except Gone:
        return False
    return rect.left <= x < rect.right and rect.top <= y < rect.bottom


def center(node: Node) -> tuple[int, int]:
    rect = checked(lambda: node.element.CurrentBoundingRectangle)
    if rect.right <= rect.left or rect.bottom <= rect.top:
        raise Gone(f"“{node.name}” is not visible.")
    return (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
