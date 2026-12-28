"""Operating a real window. Nothing here needs the keyboard focus, so it does not disturb whoever
is using the computer. Real typing and mouse clicks are covered by tests/shell/lifecycle.mjs."""

import asyncio
import os
import subprocess
import time
from pathlib import Path

import psutil
import pytest
from fake_claude import confirm_all, settings
from PIL import Image

from app.config import PROJECT_ROOT
from app.db import Database
from app.desktop import uia, win32
from app.desktop.language import is_english
from app.desktop.session import DesktopSession, difference
from app.tools import ToolService, ToolSession, apps
from app.tools.registry import Context

REAL_HOME = os.environ["USERPROFILE"]  # each test gets a made-up one, which confuses file dialogs
SOURCE = PROJECT_ROOT / "tests" / "fixtures" / "TestWindow.cs"


@pytest.fixture(scope="session")
def program(tmp_path_factory):
    target = tmp_path_factory.mktemp("window") / "PracticeWindow.exe"
    compiler = Path(os.environ["SYSTEMROOT"], r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    subprocess.run(
        [compiler, "/nologo", "/target:winexe", f"/out:{target}", SOURCE], check=True, timeout=60
    )
    return target


@pytest.fixture
def practice(program, tmp_path):
    log = tmp_path / "log.txt"
    log.touch()
    process = subprocess.Popen([program, log], env={**os.environ, "USERPROFILE": REAL_HOME})
    end = time.monotonic() + 10
    while not any(w.pid == process.pid for w in win32.windows()):
        assert time.monotonic() < end, "the practice window did not appear"
        time.sleep(0.05)
    yield log
    process.kill()
    process.wait(5)


class Desk:
    """Uses the tools like a model does, and answers like a user who allows everything."""

    def __init__(self, tmp_path, cloud=False, strict=False):
        self.settings = settings("cloud")
        if strict:
            confirm_all(self.settings)
        self.service = ToolService(Database(tmp_path / "a.db"), lambda: self.settings)
        self.asked = []
        self.answer = None  # None: whatever allows it
        self.session = ToolSession(
            self.service, conversation_id="", question_id="",
            reader="Claude" if cloud else None, max_chars=6000, emit=self._emit,
        )  # fmt: skip

    def _emit(self, action):
        if action["state"] == "waiting":
            self.asked.append(action)
            answer = self.answer or action["choices"][0]
            asyncio.get_running_loop().call_soon(self.service.decide, action["id"], answer)

    async def use(self, tool, **arguments):
        self.asked.clear()
        if tool == "click" and "label" not in arguments:
            _, node = self.session._desktop.nodes.get(arguments["control"], (None, None))
            arguments["label"] = node.name if node else "x"
        return await self.session.call(tool, arguments)

    async def read(self):
        return (await self.use("read_window", window="Practice Window")).text

    async def number(self, name):
        return desk_number(await self.read(), name)


def desk_number(text, name):
    lines = (line.removeprefix("+ ") for line in text.splitlines())
    line = next(line for line in lines if line[:1] == "[" and f'"{name}"' in line)
    return int(line[1 : line.index("]")])


@pytest.fixture
def desk(tmp_path, practice):
    return Desk(tmp_path, strict=True)


async def test_a_program_is_asked_for_once_and_then_read(desk):
    text = await desk.read()
    assert desk.asked[0]["choices"] == ["allow_app", "decline"]
    assert "until this reply ends" in desk.asked[0]["notes"][0]
    assert '] button "Greet"' in text
    assert 'field "Notes" contains "keep me"' in text
    assert "hunter2" not in text
    assert "(password, hidden)" in text
    await desk.read()
    assert desk.asked == []


async def test_reading_is_free_unless_the_user_wants_questions(tmp_path, practice):
    desk = Desk(tmp_path, cloud=True, strict=False)
    await desk.read()
    assert desk.asked == []
    assert "Practice Window: Practice Window" in (await desk.use("list_windows")).text
    assert (await desk.use("look_at_window", window="Practice Window")).image
    assert desk.asked == []
    await desk.use("click", control=await desk.number("Greet"))
    assert desk.asked == []
    await desk.use("click", control=await desk.number("Send"))
    assert desk.asked[0]["choices"] == ["allow", "decline"]


async def test_a_declined_program_stays_closed(desk):
    desk.answer = "decline"
    assert "Practice" not in (await desk.use("read_window", window="Practice Window")).text
    assert desk.session._desktop.allowed == set()


async def test_typing_and_clicking_report_what_really_changed(desk, practice):
    field = await desk.number("Name")
    result = await desk.use("type_text", control=field, text="Raj é😀")
    assert "the field contains it" in result.text
    assert desk.asked == []
    result = await desk.use("click", control=await desk.number("Greet"))
    assert '+ text "Hello Raj é😀"' in result.text
    assert '- text "Idle"' in result.text
    again = await desk.use("click", control=await desk.number("Greet"))
    assert "Nothing visible changed" in again.text
    assert practice.read_text("utf-8").count("Hello") == 2


async def test_steps_with_consequences_are_always_asked(desk, practice):
    send = await desk.number("Send")
    desk.answer = "decline"
    await desk.use("click", control=send)
    assert desk.asked[0]["choices"] == ["allow", "decline"]
    assert "Sent" not in practice.read_text()
    desk.answer = None
    notes = await desk.number("Notes")
    long = "A text that took a while to write. " * 3
    await desk.use("type_text", control=notes, text=long)
    assert desk.asked == []  # it replaced two words
    await desk.use("type_text", control=notes, text="new")
    assert f"Replaces this text:\n{long.strip()}" in desk.asked[0]["detail"]


async def test_a_dialog_is_noticed_and_its_answer_is_asked(desk):
    greet = await desk.number("Greet")
    result = await desk.use("click", control=await desk.number("Ask me"))
    assert "A new window opened" in result.text
    number = result.text.split("A new window opened: [")[1].split("]")[0]
    text = (await desk.use("read_window", window=number)).text
    assert "Delete everything?" in text
    ok = next(line for line in text.splitlines() if 'button "OK"' in line)
    blocked = await desk.use("click", control=greet)
    assert f"waits until the dialog [{number}] “Question” is answered" in blocked.text
    desk.answer = "decline"
    await desk.use("click", control=int(ok[1 : ok.index("]")]))
    assert len(desk.asked) == 1


async def test_passwords_and_unknown_numbers_are_refused(desk):
    number = await desk.number("Password")
    assert "password field" in (await desk.use("type_text", control=number, text="x")).text
    assert "no control 999999" in (await desk.use("click", control=999999)).text
    greet = await desk.number("Greet")
    other = ToolSession(
        desk.service, conversation_id="", question_id="", reader=None, max_chars=500,
        emit=lambda _: None,
    )  # fmt: skip
    assert "no control" in (await other.call("click", {"label": "Greet", "control": greet})).text


async def test_a_control_that_changed_is_not_clicked(desk, practice):
    number = await desk.number("Greet")
    window, node = desk.session._desktop.nodes[number]
    fake = type(node)(**{**node.__dict__, "name": "Something harmless"})
    desk.session._desktop.nodes[number] = (window, fake)
    assert "changed since" in (await desk.use("click", control=number)).text
    assert "Hello" not in practice.read_text()


async def test_every_control_has_its_own_number(desk):
    """Some controls, such as this menu, have no identity in Windows."""
    lines = (await desk.read()).splitlines()
    numbers = [line[1 : line.index("]")] for line in lines if line.startswith("[")]
    assert len(numbers) == len(set(numbers)) >= 9
    assert await desk.number("File") == await desk.number("File")


async def test_titles_are_only_shown_for_allowed_programs(desk):
    before = (await desk.use("list_windows")).text
    line = next(line for line in before.splitlines() if "Practice Window" in line)
    assert ": Practice Window" not in line
    await desk.read()
    assert "Practice Window: Practice Window" in (await desk.use("list_windows")).text


async def test_a_picture_is_confirmed_before_claude_gets_it(tmp_path, practice):
    desk = Desk(tmp_path, cloud=True, strict=True)
    result = await desk.use("look_at_window", window="Practice Window")
    assert result.image.startswith(b"\x89PNG")
    assert [bool(a["image"]) for a in desk.asked] == [False, True]
    desk.answer = "decline"
    assert (await desk.use("look_at_window", window="Practice Window")).image is None
    local = await Desk(tmp_path / "b").use("look_at_window", window="Practice Window")
    assert "no tool called" in local.text


async def test_a_window_that_changes_during_the_question_is_not_clicked(
    tmp_path, practice, monkeypatch
):
    desk = Desk(tmp_path, cloud=True)
    await desk.use("look_at_window", window="Practice Window")
    real, ask = win32.picture, desk._emit

    def emit(action):
        if action["state"] == "waiting" and action["image"]:
            monkeypatch.setattr(win32, "picture", lambda w: (Image.new("RGB", (420, 340)), (0, 0)))
        ask(action)

    desk.session._emit = emit
    result = await desk.use("click_at", window="Practice Window", x=150, y=240, label="Drawn")
    assert result.text == "Something changed after the approval. Nothing was done."
    monkeypatch.setattr(win32, "picture", real)
    assert "Drawn clicked" not in practice.read_text()


async def test_programs_can_be_turned_off(desk):
    desk.settings.tools.apps = False
    assert "no tool called" in (await desk.use("list_windows")).text
    assert "click" not in [t.name for t in desk.service.specs("Claude")]


@pytest.mark.parametrize(
    ("exe", "allowed"),
    [("windowsterminal", False), ("powershell", False), ("brave", False), ("msedge", False),
     ("bitwarden", False), ("personal-ai-desktop", False), ("", False), ("mspaint", True)],
)  # fmt: skip
def test_programs_that_cannot_be_operated(exe, allowed):
    path = f"c:\\x\\{exe}.exe" if exe else ""
    assert (apps._obstacle(win32.Window(1, "t", 1, path, "x")) is None) == allowed


def test_the_window_that_asks_for_approval_is_never_listed():
    assert os.getpid() in win32.own_processes()
    assert os.getppid() in win32.own_processes()


def control(kind, name, **more):
    return uia.Node(None, (), kind, name, True, False, False, "", True, "", True, **more)


@pytest.mark.parametrize(
    ("name", "exe", "asks"),
    [("Seven", "calculatorapp", False), ("Next page", "x", False), ("Send", "x", True),
     ("Don’t save", "x", True), ("Move to Recycle Bin", "x", True), ("Yes", "x", True),
     ("", "x", True), ("Bluetooth", "systemsettings", True), ("Place order", "x", True),
     ("Resend code", "x", True), ("Checkout", "x", True), ("Border", "x", False),
     ("Open", "x", True), ("Reopen", "x", False), ("Show password", "x", True),
     ("Turn off BitLocker", "explorer", True), ("Show details", "x", False),
     ("Senden", "x", True), ("LÖSCHEN", "x", True), ("Weiter", "x", True), ("送信", "x", True)],
)  # fmt: skip
async def test_which_clicks_ask(name, exe, asks):
    window = win32.Window(1, "t", 1, f"c:\\{exe}.exe", "x")
    assert await uia.on_worker(apps._has_consequences, window, control("button", name)) == asks


async def test_shortcuts(desk):
    await desk.read()
    for bad in ("win+r", "alt+tab", "ctrl+shift+esc", "ctrl", "a+b", "nonsense"):
        assert not (await desk.use("press_keys", window="Practice Window", keys=bad)).ok
        assert desk.asked == []
    desk.answer = "decline"
    for risky in ("Return", "alt+f4", "ctrl+v", "del", "s"):
        await desk.use("press_keys", window="Practice Window", keys=risky)
        assert len(desk.asked) == 1, risky


# What an independent review of this code found ---------------------------------------------------


async def test_labels_in_other_languages_are_recognised():
    async def english(*labels):
        return [label for label in labels if await uia.on_worker(is_english, label)]

    known = ("Multiply", "Colour", "Color", "SAVE", "M+", "7", "Don’t show again", "Monday")
    assert await english(*known) == list(known)
    assert await english("Kaufen", "Supprimer", "Commander", "Ja", "Да", "हटाएं") == []


async def test_old_settings_pages_in_the_explorer_ask():
    explorer = win32.Window(1, "t", 1, "c:\\explorer.exe", "x")
    plan, file = control("radio button", "High performance"), control("list item", "Holiday")
    assert await uia.on_worker(apps._has_consequences, explorer, plan)
    assert not await uia.on_worker(apps._has_consequences, explorer, file)


@pytest.mark.parametrize("text", ["x\x16", "\x08" * 20, "a\x1bb", "Raj\t9999"])
async def test_text_that_would_press_other_keys_is_refused(desk, practice, text):
    notes = await desk.number("Notes")
    assert not (await desk.use("type_text", control=notes, text=text, append=True)).ok
    assert desk.asked == []


async def test_a_carriage_return_asks_like_enter(desk):
    notes = await desk.number("Notes")
    desk.answer = "decline"
    await desk.use("type_text", control=notes, text="hello\r", append=True)
    assert desk.asked[0]["detail"].startswith("hello\n")


async def test_the_next_question_shows_what_was_typed_before(desk):
    await desk.use("type_text", control=await desk.number("Name"), text="format the disk")
    assert desk.asked == []
    desk.answer = "decline"
    await desk.use("press_keys", window="Practice Window", keys="enter")
    assert "format the disk" in desk.asked[0]["detail"]
    assert "Window: “Practice Window”" in desk.asked[0]["notes"]


async def test_an_approved_key_does_not_go_to_another_window(program, tmp_path, practice):
    log = tmp_path / "second.txt"
    log.touch()
    desk = Desk(tmp_path)
    await desk.read()
    second = subprocess.Popen([program, log])  # noqa: ASYNC220
    while sum(w.title == "Practice Window" for w in win32.windows()) < 2:  # noqa: ASYNC110
        await asyncio.sleep(0.05)
    first = desk.session._desktop.last[str(program).lower()]
    ask = desk._emit

    def emit(action):  # the window closes while the question is open
        if action["state"] == "waiting":
            next(p for p in psutil.process_iter() if p.pid == first.pid).kill()
            time.sleep(0.3)
        ask(action)

    desk.session._emit = emit
    try:
        result = await desk.use("press_keys", window="Practice Window", keys="delete")
        assert result.text == "Something changed after the approval. Nothing was done."
        assert "key" not in log.read_text()
    finally:
        second.kill()


async def test_the_taskbar_is_not_a_part_of_a_folder_window():
    # Windows leaves it out of the list of windows at times, for example under a full screen.
    taskbar = win32.user32.FindWindowW("Shell_TrayWnd", None)
    for handle in win32._enumerate():
        if win32._pid(handle) == win32._pid(taskbar) and handle != taskbar:
            window = win32.Window(handle, "", win32._pid(handle), "explorer.exe", "")
            assert taskbar not in win32.popups(window)


async def test_stop_before_a_click_prevents_it(desk, practice, monkeypatch):
    greet = await desk.number("Greet")
    session, read = desk.session._desktop, DesktopSession._safe_outline

    def slow(self, window):
        lines = read(self, window)
        session.stop.set()  # the user presses Stop while the window is being read
        return lines

    monkeypatch.setattr(DesktopSession, "_safe_outline", slow)
    assert (await desk.use("click", control=greet)).text == "Stopped. Nothing was done."
    assert "Hello" not in practice.read_text()


async def test_a_program_that_hangs_does_not_hang_the_app(desk, practice):
    def patience(milliseconds):
        uia._automation.ConnectionTimeout = uia._automation.TransactionTimeout = milliseconds

    await uia.on_worker(patience, 700)
    try:
        await desk.use("click", control=await desk.number("Freeze"))
        assert "Frozen" in practice.read_text()
        for tool, extra in (("press_keys", {"keys": "escape"}), ("read_window", {})):
            started = time.monotonic()
            result = await desk.use(tool, window="Practice Window", **extra)
            assert not result.ok
            assert "not answer" in result.text
            assert time.monotonic() - started < 4
        window = desk.session._desktop.last[next(iter(desk.session._desktop.last))]
        with pytest.raises(win32.InputRefused, match="does not answer"):
            await uia.on_worker(win32.picture, window)
    finally:
        await uia.on_worker(patience, uia.ANSWER_TIMEOUT_MS)


async def test_a_stuck_thread_is_replaced():
    asyncio.get_running_loop().run_in_executor(None, time.sleep, 0)
    stuck = asyncio.ensure_future(uia.on_worker(time.sleep, 3))
    await asyncio.sleep(0.1)
    uia.replace_worker()
    assert await asyncio.wait_for(uia.on_worker(lambda: "works"), 2.5) == "works"
    await stuck


def test_comparing_large_windows_is_fast_and_ignores_what_a_dialog_disables():
    before = [f'[{n}] row "cell {n}"' for n in range(4000)]
    after = [f'[{n}] row "cell {n + 1}"' for n in range(4000)]
    started = time.monotonic()
    assert len(difference(before, after)) == 8000
    assert time.monotonic() - started < 1
    assert difference(before, [f"{line} (disabled)" for line in before], dialog=True) == []


async def test_a_new_window_is_reported_before_long_changes(desk):
    window = next(w for w in win32.windows() if w.title == "Practice Window")
    desk.session._desktop.allowed.add(window.exe)
    context = Context(
        desk.service.workspace(), 6000, desk.session._desktop, None, None, None, "", "", None
    )
    text = apps._report(context, "Clicked.", ["+ a long line"] * 3000, [window])
    assert text.index("A new window opened") < 20
    assert len(text) < 3500


async def test_typing_that_had_no_effect_is_not_called_a_success(desk, monkeypatch):
    notes = await desk.number("Notes")  # contains "keep me"
    monkeypatch.setattr(win32, "bring_forward", lambda window: None)
    monkeypatch.setattr(win32, "press", lambda window, keys: None)
    monkeypatch.setattr(win32, "type_text", lambda window, text, stopped: None)
    monkeypatch.setattr(uia, "focus", lambda node: None)
    result = await desk.use("type_text", control=notes, text="keep", append=True)
    assert "did not take the text" in result.text


async def test_parts_out_of_view_are_mentioned_found_and_reached(desk, practice):
    text = await desk.read()
    assert "are out of view" in text
    assert '"Entry 40"' not in text
    found = (await desk.use("read_window", window="Practice Window", contains="entry 40")).text
    assert '"Entry 40"' in found
    assert "(out of view)" in found
    nothing = (await desk.use("read_window", window="Practice Window", contains="zebra")).text
    assert "Nothing in it contains “zebra”" in nothing
    result = await desk.use("scroll", control=await desk.number("Entries"))
    assert '"Entry 9"' in result.text, result.text
    assert desk.asked == []


async def test_a_password_stays_hidden_after_it_was_made_visible(desk, practice):
    show = await desk.number("Show password")
    result = await desk.use("click", control=show)
    assert desk.asked[0]["choices"] == ["allow", "decline"]
    assert "Revealed" in practice.read_text()
    assert "hunter2" not in result.text + await desk.read()


def test_a_title_cannot_be_guessed_before_the_program_is_allowed(monkeypatch):
    session = DesktopSession()
    window = win32.Window(1, "Bank statement", 1, "c:\\x.exe", "Some Program")
    monkeypatch.setattr(win32, "windows", lambda: [window])
    assert apps._named_window(session, "bank") is None
    session.allowed.add(window.exe)
    assert apps._named_window(session, "bank") is window


async def test_a_refused_result_is_logged_as_not_shared(tmp_path, practice):
    desk = Desk(tmp_path, cloud=True, strict=True)
    await desk.read()
    desk.answer = "decline"
    await desk.use("look_at_window", window="Practice Window")
    entry = desk.service.recent(1)[0]
    assert (entry["withheld"], entry["state"]) == (1, "done")


# uv run pytest -m foreground ----------------------------------------------------------------------


@pytest.mark.foreground
async def test_real_typing_keys_and_mouse(tmp_path, practice):
    desk = Desk(tmp_path, cloud=True)
    notes = await desk.number("Notes")
    text = " and é😀 more"
    result = await desk.use("type_text", control=notes, text=text, append=True)
    assert "the field contains it" in result.text, result.text
    assert f"keep me{text}" in await desk.read()

    result = await desk.use("press_keys", window="Practice Window", keys="ctrl+f")
    assert result.ok, result.text
    assert "key F, Control" in practice.read_text("utf-8")

    refused = await desk.use("click_at", window="Practice Window", x=150, y=240, label="Drawn")
    assert "look_at_window first" in refused.text
    await desk.use("look_at_window", window="Practice Window")
    result = await desk.use("click_at", window="Practice Window", x=150, y=240, label="Drawn")
    assert desk.asked[0]["image"]
    assert "Drawn clicked" in result.text, result.text


def bring_front(pid):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        if window := next((w for w in win32.windows() if w.pid == pid), None):
            return win32.bring_forward(window)
        time.sleep(0.05)
    raise AssertionError("the other window did not appear")


@pytest.mark.foreground
async def test_a_menu_and_a_file_dialog(tmp_path, practice):
    (tmp_path / "plan.txt").write_text("x")
    desk = Desk(tmp_path)
    opened = await desk.use("click", control=await desk.number("File"))
    assert 'menu item "Choose file"' in opened.text, opened.text
    result = await desk.use("click", control=await desk.number("Choose file"))
    assert "Choose a file" in result.text, result.text
    text = (await desk.use("read_window", window="Choose a file")).text
    field = next(line for line in text.splitlines() if "File name:" in line and "] field" in line)
    result = await desk.use("type_text", control=int(field[1 : field.index("]")]), text="plan.txt")
    assert "the field contains it" in result.text, result.text
    assert 'combobox "File name:"' not in text  # its text field is listed instead
    assert 'button "Open" (only shows the list of "File name:")' in text
    button = next(line for line in text.splitlines() if 'split button "Open"' in line)
    result = await desk.use("click", control=int(button[1 : button.index("]")]))
    assert desk.asked[0]["choices"] == ["allow", "decline"]
    assert "Chose plan.txt" in await desk.read(), button + result.text


@pytest.mark.foreground
async def test_a_menu_is_opened_again_after_the_question(program, tmp_path, practice):
    desk = Desk(tmp_path)
    await desk.use("click", control=await desk.number("File"))
    delete = await desk.number("Delete all")
    log = tmp_path / "other.txt"
    log.touch()
    other = subprocess.Popen([program, log, "front"])  # noqa: ASYNC220
    ask = desk._emit

    def emit(action):  # answering the question brings another window forward, so the menu closes
        if action["state"] == "waiting":
            bring_front(other.pid)
        ask(action)

    desk.session._emit = emit
    try:
        result = await desk.use("click", control=delete)
        assert desk.asked[0]["choices"] == ["allow", "decline"]
        assert "Deleted all" in practice.read_text(), result.text
        assert log.read_text() == ""
    finally:
        other.kill()


@pytest.mark.foreground
async def test_long_text_in_a_slow_program_is_checked_correctly(tmp_path, practice):
    desk = Desk(tmp_path)
    notes = await desk.number("Notes")
    result = await desk.use("type_text", control=notes, text="word " * 400, append=True)
    assert "the field contains it" in result.text, result.text


@pytest.mark.foreground
async def test_typing_stops_when_another_window_comes_to_the_front(program, tmp_path, practice):
    desk = Desk(tmp_path)
    notes = await desk.number("Notes")
    task = desk.session.start("type_text", {"control": notes, "text": "x" * 3000, "append": True})
    await asyncio.sleep(1)
    other_log = tmp_path / "other.txt"
    other_log.touch()
    other = subprocess.Popen([program, other_log, "front"])  # noqa: ASYNC220
    try:
        await asyncio.to_thread(bring_front, other.pid)
        result = await task
        assert "Another window came to the front after" in result.text
        assert other_log.read_text().count("Packet") <= 4
    finally:
        other.kill()


@pytest.mark.foreground
async def test_stop_ends_typing(tmp_path, practice):
    desk = Desk(tmp_path)
    notes = await desk.number("Notes")
    desk.session.start("type_text", {"control": notes, "text": "x" * 5000, "append": True})
    await asyncio.sleep(1)
    await desk.session.close()
    result = desk.service.recent(1)[0]["result"]
    assert "Stopped after" in result
    await asyncio.sleep(1.5)  # the window works through what it already received
    sent = int(result.split("Stopped after ")[1].split()[0])
    assert 0 < practice.read_text().count("Packet") == sent < 5000
