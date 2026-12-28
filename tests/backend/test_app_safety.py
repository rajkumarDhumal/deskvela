"""Situations that are hard to produce with a real window: a made-up program that changes at the
worst moment. Each test repeats something that a review found."""

import asyncio
import os
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import psutil
import pytest
from PIL import Image
from test_apps import Desk, desk_number

from app.desktop import session as desktop
from app.desktop import uia, win32
from app.tools import apps, runner

MENU = 900  # the handle of an open menu


class Program:
    """Shows what is in `parts` and `menu`: (kind, name, what a click does, more)."""

    def __init__(self, title="Contacts", app="Contacts", handle=1):
        self.window = win32.Window(handle, title, handle, f"c:\\{app.lower()}.exe", app)
        self.parts, self.menu, self.log, self.keyed = [], [], [], False

    def show(self, title):
        self.window = replace(self.window, title=title)

    def nodes(self, parts, offset=0):
        for index, (kind, name, click, *more) in enumerate(parts):
            node = uia.Node(
                click, (offset, index) if self.keyed else (), kind, name, True, False, False, "",
                kind != "document", "", kind in uia.CLICKABLE,
            )  # fmt: skip
            yield replace(node, **more[0]) if more else node


@pytest.fixture
def program(monkeypatch):
    made = Program()
    made.others = []
    everything = lambda: [made.window, *made.others]  # noqa: E731

    def confirm(node):
        if (node.kind, node.name) not in [(p[0], p[1]) for p in made.parts + made.menu]:
            raise uia.Gone("This control changed")

    def activate(node):
        made.menu = []  # a click closes any menu, and may open another
        node.element()
        return True

    for name, value in {
        "windows": everything,
        "current": lambda w: next((n for n in everything() if n.handle == w.handle), None),
        "popups": lambda w: [MENU] if made.menu else [],
        "area": lambda h: (0, 0, 1, 1),
        "window_class": lambda w: "X",
        "is_minimized": lambda w: False,
        "is_dialog": lambda w: False,
        "is_in_front": lambda w: False,
        "blocked_by": lambda w: None,
        "restore": lambda w, how=4: None,
        "bring_forward": lambda w: None,
    }.items():
        monkeypatch.setattr(win32, name, value)
    made.focused = ""
    for name, value in {
        "focused_name": lambda: made.focused,
        "read": lambda h: list(made.nodes(*((made.menu, 1) if h == MENU else (made.parts, 0)))),
        "confirm": confirm,
        "activate": activate,
        "current_text": lambda node: node.element,
    }.items():
        monkeypatch.setattr(uia, name, value)
    monkeypatch.setattr(desktop, "SETTLE_SECONDS", 0.6)
    return made


@pytest.fixture
def desk(tmp_path, program):
    return Desk(tmp_path)


async def read(desk):
    return (await desk.use("read_window", window="Contacts")).text


async def click(desk, text, label):
    return await desk.use("click", label=label, control=desk_number(text, label))


def during_question(desk, change):
    ask = desk._emit

    def emit(action):
        if action["state"] == "waiting":
            change()
        ask(action)

    desk.session._emit = emit


def person(program, name):
    def open_menu():
        program.menu = [
            ("menu item", "Delete contact", lambda: program.log.append(f"deleted {name}"))
        ]

    return ("button", f"More about {name}", open_menu)


@pytest.mark.parametrize("keyed", [False, True])
async def test_the_right_menu_is_opened_again(desk, program, keyed):
    program.keyed = keyed
    program.parts = [person(program, "Alice"), person(program, "Bob")]
    text = await read(desk)
    alice = await click(desk, text, "More about Alice")
    bob = await click(desk, text, "More about Bob")
    first, second = (desk_number(r.text, "Delete contact") for r in (alice, bob))
    assert first != second
    refused = await desk.use("click", label="Delete contact", control=first)
    assert "Another menu was opened" in refused.text
    during_question(desk, lambda: setattr(program, "menu", []))
    result = await desk.use("click", label="Delete contact", control=second)
    assert "in the menu of “More about Bob”" in desk.asked[0]["summary"]
    assert program.log == ["deleted Bob"], result.text


async def test_everyday_only_steps_with_consequences_ask(tmp_path, program):
    desk = Desk(tmp_path, cloud=True)
    program.show("Ann's salary")
    program.parts = [("button", "Next", lambda: program.log.append("next")),
                     ("button", "Delete", lambda: program.log.append("deleted"))]  # fmt: skip
    listed = await desk.use("list_windows")
    assert "Contacts" in listed.text and "Ann" not in listed.text
    text = await read(desk)
    assert "Ann" in text and desk.asked == []
    assert "Ann" in (await desk.use("list_windows")).text  # it knows the title by now
    desk.answer = "decline"
    assert (await click(desk, text, "Next")).ok and desk.asked == []
    text = await read(desk)
    assert not (await click(desk, text, "Delete")).ok and len(desk.asked) == 1
    assert program.log == ["next"]


async def test_payments_are_never_made(tmp_path, program, monkeypatch):
    desk = Desk(tmp_path, cloud=True)
    monkeypatch.setattr(win32, "press", lambda window, keys: program.log.append(keys))
    monkeypatch.setattr(win32, "is_in_front", lambda window: True)
    monkeypatch.setattr(win32, "picture", lambda w: (Image.new("RGB", (400, 300)), (0, 0)))
    program.focused = "Pay now"
    for level in ("everyday", "full"):
        desk.settings.tools.level = level
        program.parts = [("button", "Buy now", lambda: program.log.append("bought"))]
        refused = await click(desk, await read(desk), "Buy now")
        assert "for the user" in refused.text
        key = await desk.use("press_keys", window="Contacts", keys="enter")
        assert "for the user" in key.text
        await desk.use("look_at_window", window="Contacts")
        picture = await desk.use("click_at", window="Contacts", x=5, y=6, label="Place order")
        assert "for the user" in picture.text
        assert desk.asked == [] and program.log == []


async def test_enter_after_typing_may_send_but_not_in_a_search(tmp_path, program, monkeypatch):
    pressed = []
    monkeypatch.setattr(win32, "press", lambda window, keys: pressed.append(keys))
    monkeypatch.setattr(win32, "is_in_front", lambda window: True)
    desk = Desk(tmp_path, cloud=True)
    desk.answer = "decline"
    typed = desk.session._desktop.typed
    for level in ("everyday", "full"):
        desk.settings.tools.level = level
        desk.session._declined.clear()
        typed[program.window.exe] = ["hello"]
        program.focused = "Search"
        assert (await desk.use("press_keys", window="Contacts", keys="enter")).ok
        assert desk.asked == []
        typed[program.window.exe] = ["hello"]
        program.focused = "Type a message"
        assert not (await desk.use("press_keys", window="Contacts", keys="enter")).ok
        assert len(desk.asked) == 1


@pytest.mark.parametrize(
    ("kind", "name", "dialog", "asks"),
    [
        ("button", "Send", "", True), ("button", "Next", "", False), ("button", "", "", False),
        ("button", "Install", "", True), ("button", "Allow", "", True),
        ("button", "OK", "This will restart the computer.", True),
        ("menu item", "Delete", "", True), ("button", "DeleteAll", "", True),
        ("button", "Empty Recycle Bin", "", True), ("button", "Löschen", "", True),
        ("button", "Move to trash", "", True), ("list item", "Deleted items", "", False),
        ("button", "Yes", "Save your changes?", False),
        ("button", "Yes", "Are you sure you want to delete 3 files?", True),
        ("button", "No", "Are you sure you want to delete 3 files?", False),
    ],
)  # fmt: skip
async def test_with_full_only_important_steps_ask(tmp_path, program, kind, name, dialog, asks):
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    desk.answer = "decline"
    program.parts = [("text", dialog, None)] if dialog else []
    program.parts += [(kind, name, lambda: program.log.append("done"))]
    text = await read(desk)
    number = desk_number(text, name) if name else int(text.splitlines()[-1][1:].split("]")[0])
    await desk.use("click", label=name, control=number)
    assert (len(desk.asked), program.log) == ((1, []) if asks else (0, ["done"]))


async def test_the_delete_key_asks_and_others_do_not(tmp_path, program, monkeypatch):
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    desk.answer = "decline"
    pressed = []
    monkeypatch.setattr(win32, "press", lambda window, keys: pressed.append("+".join(keys)))
    for keys in ("delete", "shift+delete", "ctrl+s", "enter"):
        await desk.use("press_keys", window="Contacts", keys=keys)
        assert len(desk.asked) == ("delete" in keys), keys
    assert pressed == ["ctrl+s", "enter"]
    monkeypatch.setattr(win32, "is_in_front", lambda window: True)
    program.focused = "Delete"
    await desk.use("press_keys", window="Contacts", keys="enter")
    assert len(desk.asked) == 1
    monkeypatch.setattr(win32, "is_dialog", lambda window: True)
    desk.session._desktop.texts.clear()
    desk.session._declined.clear()
    refused = await desk.use("press_keys", window="Contacts", keys="space")
    assert "Read this dialog" in refused.text and desk.asked == []


async def test_keys_in_folders_that_may_delete(tmp_path, program, monkeypatch):
    program.window = replace(program.window, exe="c:\\explorer.exe", app="Explorer")
    monkeypatch.setattr(win32, "press", lambda window, keys: program.log.append(keys))
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    desk.answer = "decline"
    await desk.use("press_keys", window="Explorer", keys="enter")
    assert desk.asked == [] and program.log == [["enter"]]
    desk.session._desktop.typed["c:\\explorer.exe"] = ["cmd /c del a.txt"]
    await desk.use("press_keys", window="Explorer", keys="enter")
    assert len(desk.asked) == 1
    desk.session._declined.clear()
    desk.session._desktop.typed_in["c:\\explorer.exe"] = "Address and search bar"
    desk.session._desktop.typed["c:\\explorer.exe"] = ["shutdown /s"]
    await desk.use("press_keys", window="Explorer", keys="enter")
    assert len(desk.asked) == 1
    desk.session._desktop.typed_in.clear()
    desk.session._desktop.typed.clear()
    program.menu = [("menu item", "Delete", None)]
    for keys in ("enter", "d"):
        desk.session._declined.clear()
        await desk.use("press_keys", window="Explorer", keys=keys)
        assert len(desk.asked) == 1, keys


async def test_a_click_in_a_picture_asks_if_it_deletes(tmp_path, program, monkeypatch):
    monkeypatch.setattr(win32, "picture", lambda w: (Image.new("RGB", (400, 300)), (0, 0)))
    monkeypatch.setattr(win32, "click_point", lambda *given: program.log.append("clicked"))
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    desk.answer = "decline"
    await desk.use("look_at_window", window="Contacts")
    for label, asks in (("trash icon", 1), ("Recycle bin", 1), ("Save button", 0)):
        await desk.use("click_at", window="Contacts", x=50, y=60, label=label)
        assert len(desk.asked) == asks, label
    assert program.log == ["clicked"]


@pytest.mark.parametrize("switch", ["tools", "cloud"])
async def test_the_user_can_have_questions_before_reading(tmp_path, program, switch):
    desk = Desk(tmp_path, cloud=True, strict=switch == "tools")
    if switch == "cloud":
        desk.settings.cloud.confirm = "always"
    desk.answer = "decline"
    assert not (await desk.use("read_window", window="Contacts")).ok
    assert any("sent to Claude" in note for note in desk.asked[0]["notes"])
    assert "Contacts" in (await desk.use("list_windows")).text and desk.asked == []


async def test_a_password_in_a_window_asks_before_it_is_sent(tmp_path, program):
    """Only if the user confirms every message."""
    desk = Desk(tmp_path, cloud=True, strict=True)
    desk.session._desktop.allowed.add(program.window.exe)
    program.parts = [("text", "password: hunter2", None)]
    desk.answer = "decline"
    assert "hunter2" not in await read(desk)
    assert "password or key" in desk.asked[0]["notes"][0]


async def test_an_approved_button_is_never_pressed_again_to_find_a_menu(desk, program):
    inbox = ["Inbox 3"]

    def delete():
        program.log.append("deleted")
        rename("Inbox 2")

    def rename(name):
        program.parts = [("button", "Delete", delete), ("menu item", name, lambda: None)]

    rename(inbox[0])
    result = await click(desk, await read(desk), "Delete")
    number = desk_number(result.text, "Inbox 2")
    rename("Inbox 3")
    assert not (await desk.use("click", label="Inbox 2", control=number)).ok
    assert program.log == ["deleted"]


async def test_numbers_of_equal_buttons_do_not_move_on_to_the_next_one(desk, program):
    people = ["Alice", "Bob", "Carol"]

    def show():
        program.parts = [
            part
            for name in people
            for part in (
                ("text", name, None),
                ("button", "Delete", lambda name=name: program.log.append(name)),
            )
        ]

    show()
    text = await read(desk)
    numbers = [int(x[1 : x.index("]")]) for x in text.splitlines() if '"Delete"' in x]
    people.remove("Alice")
    show()
    result = await desk.use("click", label="Delete", control=numbers[1])
    assert "may mean something else" in result.text
    assert program.log == []
    assert any("comes after “Bob”" in note for note in desk.asked[0]["notes"])


async def test_the_question_names_the_document_of_now(desk, program):
    program.parts = [("button", "Delete", lambda: program.log.append(program.window.title))]
    text = await read(desk)
    program.show("Family photos")
    desk.answer = "decline"
    await click(desk, text, "Delete")
    assert "Window: “Family photos”" in desk.asked[0]["notes"]
    assert "Family photos" in await read(desk)


@pytest.mark.parametrize(("title", "happens"), [("Family photos", 0), ("*Contacts (4)", 1)])
async def test_another_document_during_the_question_stops_the_step(desk, program, title, happens):
    program.parts = [("button", "Delete", lambda: program.log.append("x"))]
    text = await read(desk)
    during_question(desk, lambda: program.show(title))
    await click(desk, text, "Delete")
    assert len(program.log) == happens


async def test_stop_while_the_control_is_looked_up(desk, program, monkeypatch):
    program.parts = [("button", "Next", lambda: program.log.append("clicked"))]
    text = await read(desk)
    monkeypatch.setattr(uia, "confirm", lambda node: desk.session._desktop.stop.set())
    assert (await click(desk, text, "Next")).text == "Stopped. Nothing was done."
    assert program.log == []


async def test_a_label_that_does_not_fit_prevents_the_click(desk, program):
    program.parts = [(k, n, lambda n=n: program.log.append(n)) for k, n in
                     (("button", "Seven"), ("button", "Nine"), ("button", "+"))]  # fmt: skip
    text = await read(desk)
    seven, nine = desk_number(text, "Seven"), desk_number(text, "Nine")
    result = await desk.use("click", label="Seven", control=nine)
    assert f"[{seven}] is “Seven”" in result.text
    assert program.log == []
    for label, name in (("button “Seven”", "Seven"), ("+", "+")):
        assert (await desk.use("click", label=label, control=desk_number(text, name))).ok
    assert program.log == ["Seven", "+"]


async def test_long_texts_are_searched_read_on_and_added_to(desk, program, monkeypatch):
    content = ["".join(f"line {n}\n" for n in range(1000)) + "shopping: bread"]
    start = {"value": content[0][: uia.MAX_TEXT], "cut": True, "read_only": False}
    program.parts = [("document", "Page", content[0], start)]

    def type_text(window, text, stopped):
        content[0] += text

    monkeypatch.setattr(uia, "current_text", lambda node: content[0])
    monkeypatch.setattr(uia, "focus", lambda node: None)
    monkeypatch.setattr(win32, "press", lambda window, keys: None)
    monkeypatch.setattr(win32, "type_text", type_text)
    found = (await desk.use("read_window", window="Contacts", contains="shopping")).text
    assert "shopping: bread" in found
    page = desk_number(found, "Page")
    read_on = [(await desk.use("scroll", control=page)).text for _ in range(4)]
    assert content[0][uia.MAX_TEXT : uia.MAX_TEXT + 2000] in read_on[0]
    assert "This is the end of the text." in read_on[-1]
    assert "shopping" in "".join(read_on)
    result = await desk.use("type_text", control=page, text=" and milk", append=True)
    assert "the field contains it" in result.text


async def test_a_part_that_cannot_be_read_for_a_moment_is_not_an_answer(desk, program, monkeypatch):
    program.parts = [("button", "Next", lambda: setattr(program, "busy", 2))]
    program.busy, real = 0, uia.read
    text = await read(desk)

    def fail(handle):
        if program.busy:
            program.busy -= 1
            program.parts = [("text", "Page 2", None)]
            raise uia.Gone("busy")
        return real(handle)

    monkeypatch.setattr(uia, "read", fail)
    assert 'text "Page 2"' in (await click(desk, text, "Next")).text


async def test_a_job_behind_a_stuck_one_gets_a_new_thread(monkeypatch):
    monkeypatch.setattr(uia, "STUCK_SECONDS", 0.5)
    stuck = asyncio.create_task(uia.on_worker(time.sleep, 4))
    await asyncio.sleep(0.2)
    stuck.cancel()
    await asyncio.sleep(0)
    assert await asyncio.wait_for(uia.on_worker(lambda: "works"), 3) == "works"


async def test_stop_gives_up_on_the_list_of_windows_too(desk, monkeypatch):
    monkeypatch.setattr(runner, "GIVE_UP_SECONDS", 0.3)
    monkeypatch.setattr(win32, "windows", lambda: time.sleep(4) or [])
    task = desk.session.start("list_windows", {})
    await asyncio.sleep(0.3)
    started = time.monotonic()
    await desk.session.close()
    assert time.monotonic() - started < 2
    assert task.cancelled()


@pytest.mark.parametrize(
    ("kind", "name", "asks"),
    [("button", n, True) for n in ("Logout", "Sign-out", "Sign\xa0out", "Delete_all", "DeleteAll",
                                   "Clear chat", "Reboot now", "Cancel subscription", "Resend")]
    + [("custom", "Senden", True), ("image", "Senden", True), ("list item", "Senden", False),
       ("button", "Cancel", False), ("button", "Close", False)],
)  # fmt: skip
async def test_other_spellings_and_kinds_that_ask(kind, name, asks):
    window = win32.Window(1, "t", 1, "c:\\x.exe", "x")
    node = uia.Node(None, (), kind, name, True, False, False, "", True, "", True)
    assert await uia.on_worker(apps._has_consequences, window, node) == asks


async def test_arrow_keys_on_an_old_settings_page_ask(desk, program):
    program.window = replace(program.window, exe="c:\\explorer.exe")
    desk.answer = None
    for kind, choices in (("list item", 0), ("radio button", 1)):
        program.parts = [(kind, "Balanced", None)]
        await read(desk)
        await desk.use("press_keys", window="Contacts", keys="down")
        assert len(desk.asked) == choices, kind


class _Element:
    """A part of a window as Windows describes it, without anything but its place in the tree."""

    def __init__(self, name, offscreen=False, children=()):
        self.name, self.CachedIsOffscreen, self.children = name, offscreen, children

    def GetCachedChildren(self):  # noqa: N802
        return self if self.children else None

    @property
    def Length(self):  # noqa: N802
        return len(self.children)

    def GetElement(self, index):  # noqa: N802
        return self.children[index]


def test_the_field_after_a_long_chat_is_found(monkeypatch):
    chat = _Element("chat", children=[_Element(f"old {i}", True) for i in range(50)])
    root = _Element("window", children=[chat, _Element("Message input")])
    automation = SimpleNamespace(
        CreateCacheRequest=lambda: SimpleNamespace(AddProperty=lambda _: None),
        ControlViewCondition=None,
        ElementFromHandleBuildCache=lambda handle, request: root,
    )
    monkeypatch.setattr(uia, "_automation", automation)
    monkeypatch.setattr(uia, "_uia", MagicMock())
    monkeypatch.setattr(uia, "MAX_NODES", 10)
    monkeypatch.setattr(
        uia,
        "_node",
        lambda e, _: SimpleNamespace(kind="text", name=e.name, away=e.CachedIsOffscreen),
    )
    nodes = uia._read(1)
    assert nodes[-1].name == "Message input"
    assert sum(node.away for node in nodes) == 10


async def test_a_search_also_names_the_fields_to_type_in(desk, program):
    program.parts = [("field", "Message", "", {"read_only": False}), ("text", "Old words", "")]
    text = (await desk.use("read_window", window="Contacts", contains="nothing")).text
    assert "Fields to type in: [" in text and '"Message"' in text


# The user wants to allow what goes to Claude Code, in every setting ------------------------------


@pytest.fixture
def editor(tmp_path, program, monkeypatch):
    """VS Code with a text in the prompt of Claude Code, and a made-up keyboard."""
    program.window = win32.Window(1, "ai_ass", 1, "c:\\code.exe", "Visual Studio Code")
    prompt = ("field", "Message input", "fix the login page", {"read_only": False})
    program.parts = [prompt, ("button", "Send message", lambda: program.log.append("clicked"))]
    monkeypatch.setattr(uia, "focus", lambda node: program.log.append(f"focus {node.name}"))
    monkeypatch.setattr(win32, "press", lambda w, keys: program.log.append("+".join(keys)))
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    return desk


async def test_the_answer_must_not_repeat_what_was_typed_or_sent(editor, program, monkeypatch):
    monkeypatch.setattr(uia, "is_unchanged", lambda node, text: True)

    def set_value(node, text):
        program.parts[0] = ("field", "Message input", text, {"read_only": False})
        monkeypatch.setattr(uia, "current_text", lambda node: text)
        return True

    monkeypatch.setattr(uia, "set_value", set_value)
    told = []
    emit = editor.session._emit
    editor.session._emit = lambda event: (told.append(event), emit(event))
    text = (await editor.use("read_window", window="code")).text
    number = desk_number(text, "Message input")
    result = await editor.use("type_text", control=number, text="make it blue")
    assert result.ok and "Answer only “Typed.”" in result.text, result.text
    assert told[-1]["prompt"] == {"text": "make it blue", "said": "typed"}
    assert (await editor.use("press_keys", window="code", keys="enter")).ok
    # Whether it went out is seen only on the screen, so nothing is claimed.
    assert told[-1]["prompt"] == {"text": "make it blue", "said": ""}


@pytest.mark.parametrize("in_front", [False, True])
async def test_enter_sends_a_prompt_only_after_a_question(editor, program, monkeypatch, in_front):
    monkeypatch.setattr(win32, "is_in_front", lambda w: in_front)
    program.focused = "Message input"
    assert (await editor.use("press_keys", window="code", keys="enter")).ok
    asked = editor.asked[0]
    # The text is only read if the user asks for it.
    assert asked["aloud"] == "Send this?"
    assert "Send this to Claude Code: fix the login page." in asked["in_full"]
    assert asked["detail"] == "fix the login page" and asked["choices"] == ["allow", "decline"]
    assert program.log == ["focus Message input", "enter"]


async def test_no_keeps_a_prompt_from_being_sent(editor, program):
    editor.answer = "decline"
    for keys in ("enter", "ctrl+enter"):
        assert not (await editor.use("press_keys", window="code", keys=keys)).ok
        assert len(editor.asked) == 1
    text = (await editor.use("read_window", window="code")).text
    number = desk_number(text, "Send message")
    await editor.use("click", label="Send message", control=number)
    assert len(editor.asked) == 1 and program.log == []


async def test_the_send_button_in_a_picture_is_a_question_too(editor, program, monkeypatch):
    monkeypatch.setattr(win32, "picture", lambda w: (Image.new("RGB", (400, 300)), (0, 0)))
    monkeypatch.setattr(uia, "covers", lambda node, x, y: x < 100)
    monkeypatch.setattr(win32, "click_point", lambda *given: program.log.append("point"))
    editor.answer = "decline"
    await editor.use("look_at_window", window="code")
    await editor.use("click_at", window="code", x=50, y=60, label="arrow")
    assert len(editor.asked) == 1 and program.log == []
    await editor.use("click_at", window="code", x=200, y=60, label="arrow")
    assert editor.asked == [] and program.log == ["point"]


async def test_a_prompt_that_changes_after_the_yes_is_not_sent(editor, program, monkeypatch):
    def change():
        program.parts[0] = ("field", "Message input", "delete everything", {"read_only": False})

    during_question(editor, change)
    assert not (await editor.use("press_keys", window="code", keys="enter")).ok
    during_question(editor, lambda: None)
    monkeypatch.setattr(uia, "focus", lambda node: change())
    program.parts[0] = ("field", "Message input", "again", {"read_only": False})
    monkeypatch.setattr(uia, "current_text", lambda node: program.parts[0][2])
    assert not (await editor.use("press_keys", window="code", keys="enter")).ok
    assert "enter" not in program.log


async def test_other_keys_in_an_editor_do_not_ask(editor, program, monkeypatch):
    monkeypatch.setattr(win32, "is_in_front", lambda w: True)
    program.focused = "main.py, Editor Group 1"
    for keys in ("enter", "space", "ctrl+s"):
        assert (await editor.use("press_keys", window="code", keys=keys)).ok
        assert editor.asked == [], keys
    program.focused = "Message input"
    assert (await editor.use("press_keys", window="code", keys="shift+enter")).ok
    assert editor.asked == []
    program.focused = "Send message"
    await editor.use("press_keys", window="code", keys="space")
    assert len(editor.asked) == 1


async def test_a_line_break_cannot_send_a_prompt(editor):
    number = desk_number(await _code(editor), "Message input")
    result = await editor.use("type_text", control=number, text="one\ntwo")
    assert not result.ok and "line break" in result.text


async def test_text_added_to_a_prompt_does_not_run_into_it(editor, program, monkeypatch):
    content = ["fix the login page"]
    program.parts[0][3]["value"] = content[0]
    monkeypatch.setattr(uia, "current_text", lambda node: content[0])

    def type_text(window, text, stopped):
        content[0] += text

    monkeypatch.setattr(win32, "type_text", type_text)
    number = desk_number(await _code(editor), "Message input")
    result = await editor.use("type_text", control=number, text="Then test it", append=True)
    assert "the field contains it" in result.text
    assert content == ["fix the login page Then test it"]


async def _code(desk):
    return (await desk.use("read_window", window="code")).text


def test_a_command_and_a_long_prompt_can_be_heard(program):
    node = next(program.nodes([("field", "Message input", "")]))
    assert "slash logout." in apps._Prompt(program.window, node, "/logout").in_full
    aloud = apps._Prompt(program.window, node, "word " * 1000).in_full
    assert "only the beginning" in aloud and len(aloud) < 3200


async def test_the_interface_is_told_where_a_click_happens(program, monkeypatch, tmp_path):
    monkeypatch.setattr(uia, "area", lambda node: (10, 20, 90, 60))
    seen = []
    program.parts = [("button", "Send", lambda: None)]
    desk = Desk(tmp_path, strict=False)
    emit = desk.session._emit
    monkeypatch.setattr(desk.session, "_emit", lambda a: (seen.append(a), emit(a)))
    read = await desk.use("read_window", window="Contacts")
    await click(desk, read.text, "Send")
    clicks = [a for a in seen if a["tool"] == "click" and a["state"] != "waiting"]
    # First the step appears, then she goes there, and only then it happens.
    assert [(a["state"], a.get("area")) for a in clicks] == [
        ("running", None), ("running", (10, 20, 90, 60)), ("done", (10, 20, 90, 60)),
    ]  # fmt: skip


async def test_a_place_that_cannot_be_found_stops_nothing(program, monkeypatch, tmp_path):
    def broken(node):
        raise OSError

    monkeypatch.setattr(uia, "area", broken)
    clicked = []
    program.parts = [("button", "Send", lambda: clicked.append(1))]
    desk = Desk(tmp_path, strict=False)
    read = await desk.use("read_window", window="Contacts")
    await click(desk, read.text, "Send")
    assert clicked == [1]


async def test_a_question_of_windows_is_left_to_the_user(tmp_path, program):
    """Its window belongs to Windows, so its program is unknown."""
    program.window = win32.Window(1, "Benutzerkontensteuerung", 1, "", win32.PERMISSION)
    desk = Desk(tmp_path, strict=False)
    text = (await desk.use("list_windows")).text
    assert "Windows asking for permission (cannot be operated)" in text
    result = await desk.use("read_window", window="Windows asking for permission")
    assert not result.ok and "Only the user can answer" in result.text


def test_programs_are_found_by_file_name_without_asking_them():
    exe = psutil.Process().name().lower()
    assert os.getpid() in win32._processes(exe)
    assert win32._processes("there is no such program.exe") == set()
