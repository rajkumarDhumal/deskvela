"""Claude Code in VS Code: reading how it is going, sending a prompt after a yes, and its news."""

import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psutil
import pytest
from test_app_safety import program  # noqa: F401
from test_apps import Desk

from app import claude_code
from app.claude_code import Watch
from app.desktop import uia, win32
from app.tools import coding


class Home:
    """The files that Claude Code keeps, made up."""

    def __init__(self, path):
        self.path = path
        (path / "sessions").mkdir(parents=True)

    def chat(self, project="shop", state="idle", name="Login", prompted=100, **more):
        made = more.pop("id", None) or str(uuid.uuid4())
        me = psutil.Process()
        given = {
            "pid": me.pid, "sessionId": made, "cwd": f"c:\\code\\{project}", "name": name,
            "startedAt": me.create_time() * 1000, "kind": "interactive", "status": state,
            "entrypoint": "claude-vscode", "statusUpdatedAt": time.time() * 1000,
            "promptedAt": prompted * 1000, **more,
        }  # fmt: skip
        (self.path / "sessions" / f"{made}.json").write_text(json.dumps(given), "utf-8")
        folder = self.path / "projects" / f"c--code-{project}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{made}.jsonl").touch()
        return made

    def write(self, chat, *events):
        [file] = (self.path / "projects").glob(f"*/{chat}.jsonl")
        with file.open("a", encoding="utf-8") as stream:
            for event in events:
                stream.write(json.dumps(event, separators=(",", ":")) + "\n")


def at():
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def user(text, **more):
    message = {"role": "user", "content": [{"type": "text", "text": text}]}
    return {"type": "user", "message": message, "origin": {"kind": "human"}, "timestamp": at(),
            **more}  # fmt: skip


def answer(*blocks, end="end_turn"):
    content = [{"type": "text", "text": b} if isinstance(b, str) else b for b in blocks]
    return {"type": "assistant", "message": {"content": content, "stop_reason": end},
            "timestamp": at()}  # fmt: skip


def uses(tool, id="t1", **given):
    return {"type": "tool_use", "id": id, "name": tool, "input": given}


@pytest.fixture
def home(tmp_path, monkeypatch):
    made = Home(tmp_path / "claude")
    for function in ("open_chats", "last_chat", "read", "arrived"):
        original = getattr(claude_code, function)
        defaults = (*original.__defaults__[:-1], made.path)
        monkeypatch.setattr(original, "__defaults__", defaults)
    return made


@pytest.fixture
def desk(tmp_path, home, program):  # noqa: F811
    made = Desk(tmp_path, cloud=True)
    made.settings.tools.level = "full"
    return made


async def test_the_last_prompts_and_what_came_of_them(desk, home):
    chat = home.chat(state="busy")
    home.write(
        chat,
        user("Build a login page"),
        answer("I planned it. Option 1 is simple, option 2 has Google."),
        user("<ide_selection>secret code</ide_selection>Take option 2"),
        answer("On it.", uses("Bash", description="Run the tests"), end="tool_use"),
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "tool output"}]}},
        user("Only a companion", isMeta=True),
        {"type": "user", "isCompactSummary": True, "message": {"content": "A summary"}},
        {"type": "attachment", "timestamp": at(), "attachment": {
            "type": "queued_command", "origin": {"kind": "human"},
            "prompt": [{"type": "text", "text": "And make it blue. api_key=abc123"}]}},
        answer(uses("TodoWrite", todos=[{"content": "Colours", "status": "in_progress"}]),
               uses("Edit", file_path="c:\\code\\shop\\login.css"), end="tool_use"),
    )  # fmt: skip
    text = (await desk.use("claude_code_progress")).text
    assert "Claude Code in the project shop, chat “Login”: working" in text
    assert "User: Build a login page\nClaude Code: I planned it. Option 1" in text
    assert "User: Take option 2\nClaude Code: On it." in text
    assert "Last prompt of the user: And make it blue." in text
    assert "1 steps since then. The newest: Edit login.css" in text
    assert "- Colours (in progress)" in text
    for hidden in ("secret code", "tool output", "companion", "A summary", "abc123"):
        assert hidden not in text
    assert desk.asked == []


async def test_a_question_and_a_plan_that_wait_for_the_user(desk, home):
    chat = home.chat(state="busy")
    home.write(chat, user("Plan it"), answer(uses("ExitPlanMode", plan="1. Colours"), end="x"))
    text = (await desk.use("claude_code_progress")).text
    assert "waiting for the user" in text
    assert "It wants to know from the user: Approve this plan?\n1. Colours" in text
    result = {"type": "tool_result", "tool_use_id": "t1", "content": "yes"}
    home.write(chat, {"type": "user", "message": {"content": [result]}})
    assert "working" in (await desk.use("claude_code_progress")).text


async def test_which_chat_is_meant(desk, home):
    home.write(home.chat("shop", prompted=5), user("Old"))
    home.write(home.chat("web-site", prompted=9, name=""), user("New"))
    home.chat("bot", entrypoint="sdk-cli", prompted=99)  # this app itself
    home.chat("gone", pid=4_000_000, prompted=98)
    (home.path / "sessions/broken.json").write_text("{", "utf-8")
    text = (await desk.use("claude_code_progress")).text
    assert "project web-site: finished" in text and "Other open chats: shop “Login”" in text
    assert "Last prompt of the user: Old" in (
        await desk.use("claude_code_progress", project="Shop")).text  # fmt: skip
    closed = (await desk.use("claude_code_progress", project="gone")).text
    assert "not open now" in closed
    missing = await desk.use("claude_code_progress", project="unicorn")
    assert not missing.ok and "Open are: shop, web-site" in missing.text


def test_a_huge_chat_is_read_from_its_end(home, monkeypatch):
    monkeypatch.setattr(claude_code, "FIRST_BYTES", 2000)
    chat = home.chat()
    for number in range(40):
        home.write(chat, user(f"Prompt {number} " + "x" * 300), answer(f"Answer {number}"))
    reading = claude_code.read(claude_code.open_chats()[0], 12)
    assert [t.prompt.split()[1] for t in reading.turns] == [str(n) for n in range(28, 40)]
    assert all(turn.answers for turn in reading.turns)


# Sending ------------------------------------------------------------------------------------------


@pytest.fixture
def editor(desk, home, program, monkeypatch):  # noqa: F811
    """VS Code with an empty prompt. What is typed there arrives in the chat after enter."""
    monkeypatch.setattr(coding, "ARRIVES_SECONDS", 0.6)
    program.window = win32.Window(
        1, "login.css - shop - Visual Studio Code", 1, "c:\\code.exe", "Visual Studio Code"
    )
    program.parts = [("field", "Message input", "", {"read_only": False})]
    program.chat, program.box, program.arrives = home.chat(), [""], True

    def press(window, keys):
        program.log.append("+".join(keys))
        if keys == ["enter"] and program.arrives:
            home.write(program.chat, user(program.box[0]))

    def type_text(window, text, stopped):
        program.box[0] = text

    monkeypatch.setattr(uia, "focus", lambda node: None)
    monkeypatch.setattr(uia, "confirm", lambda node: None)
    monkeypatch.setattr(uia, "current_text", lambda node: program.box[0])
    monkeypatch.setattr(win32, "press", press)
    monkeypatch.setattr(win32, "type_text", type_text)
    return desk


async def tell(desk, prompt="Add a login page", kind="build", **more):
    return await desk.use("tell_claude_code", prompt=prompt, kind=kind, **more)


@pytest.mark.parametrize(
    ("kind", "sent"),
    [
        ("build", "Add a login page"),
        (
            "plan",
            "Make a plan first and show it to me. Do not change anything yet. "
            "Add a login page",
        ),
        ("question", "Add a login page Only answer. Do not change anything."),
    ],
)  # fmt: skip
async def test_a_prompt_is_sent_after_a_yes(editor, program, kind, sent):  # noqa: F811
    result = await tell(editor, kind=kind)
    [asked] = editor.asked
    assert asked["aloud"] == "Send this?" and asked["detail"] == sent and not asked["notes"]
    assert result.ok and "It arrived in the chat “Login” of shop" in result.text
    assert program.log == ["ctrl+a", "enter"]
    assert editor.service.claude_code._expected == {program.chat}


async def test_no_sends_nothing(editor, program):  # noqa: F811
    editor.answer = "decline"
    assert not (await tell(editor)).ok
    assert program.log == [] and program.box == [""]


async def test_a_text_that_is_there_is_named_in_the_question(editor, program):  # noqa: F811
    program.box[0] = "my own draft"
    await tell(editor)
    assert any("my own draft" in note for note in editor.asked[0]["notes"])


def queue(text, sent=None):
    return {"type": "queue-operation", "operation": "enqueue", "timestamp": sent or at(),
            "sessionId": "x", "content": text}  # fmt: skip


async def test_a_prompt_that_waits_in_the_queue_has_arrived(editor, home, program, monkeypatch):  # noqa: F811
    """While Claude Code works, it notes a prompt only in its queue."""

    def press(window, keys):
        program.log.append("+".join(keys))
        if keys == ["enter"]:
            home.write(
                program.chat, queue(f"<ide_opened_file>a.py</ide_opened_file>{program.box[0]}")
            )
            home.write(program.chat, answer("Still at it."))

    monkeypatch.setattr(win32, "press", press)
    result = await tell(editor)
    assert result.ok and "It arrived in the chat “Login”" in result.text
    assert "still working, and reads this in between" in result.text


def test_only_the_same_text_since_then_has_arrived(home):
    chat, before = home.chat(), "2026-01-01T10:00:00Z"
    now = time.time()
    home.write(chat, queue("Add a login page", before), user("Add a logout page"))
    assert claude_code.arrived("Add a login page", now) is None
    # Taken out of the queue later, but with the time when it was sent; older lines may follow.
    home.write(chat, queue("Füge ein Login hinzu"), user("old", timestamp=before))
    assert claude_code.arrived("Füge ein Login hinzu", now)[1] is True
    home.write(chat, user("लॉगिन पेज"), user("old", timestamp=before))
    assert claude_code.arrived("लॉगिन पेज", now)[1] is False
    assert claude_code.arrived("लॉगआउट पेज", now) is None


async def test_what_was_not_noted_is_seen_in_the_prompt(editor, program, monkeypatch):  # noqa: F811
    program.arrives = False
    result = await tell(editor)  # enter did nothing
    assert not result.ok and "still in the prompt" in result.text

    def press(window, keys):
        program.box[0] = "" if keys == ["enter"] else program.box[0]

    monkeypatch.setattr(win32, "press", press)
    result = await tell(editor, "/model opus", kind="question")  # is never part of a chat
    assert result.ok and "It was sent" in result.text and "not found" not in result.text


async def test_a_text_that_is_shown_late_is_sent(editor, program, monkeypatch):  # noqa: F811
    shown = []

    def current(node):
        shown.append(1)
        return program.box[0] if len(shown) > 12 else program.box[0][:5]

    monkeypatch.setattr(uia, "current_text", current)
    result = await tell(editor)
    assert result.ok and "It arrived" in result.text


@pytest.mark.parametrize("level", ["everyday", "full"])
async def test_what_could_not_be_sent_is_not_asked_twice(editor, program, monkeypatch, level):  # noqa: F811
    editor.settings.tools.level = level
    monkeypatch.setattr(coding, "SHOWS_SECONDS", 0.1)
    typed = win32.type_text
    monkeypatch.setattr(win32, "type_text", lambda w, text, stopped: None)
    first = await tell(editor)
    assert not first.ok and "Not sent: the prompt shows 0 of 16" in first.text
    assert "Call tell_claude_code again" in first.text and len(editor.asked) == 1
    assert "enter" not in program.log
    await tell(editor, "Something else")
    assert len(editor.asked) == 1  # another text needs its own yes
    await tell(editor)
    assert len(editor.asked) == 1  # and that yes counts only for the newest one
    monkeypatch.setattr(win32, "type_text", typed)
    assert "It arrived" in (await tell(editor)).text and editor.asked == []
    await tell(editor)
    assert len(editor.asked) == 1  # sending it a second time is asked


async def test_lost_keys_are_typed_again(editor, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(coding, "SHOWS_SECONDS", 0.1)
    typed = []

    def type_text(window, text, stopped):
        typed.append(text)
        program.box[0] = text[:3] if len(typed) == 1 else text

    monkeypatch.setattr(win32, "type_text", type_text)
    result = await tell(editor)
    assert result.ok and len(typed) == 2 and len(editor.asked) == 1
    assert program.log == ["ctrl+a", "ctrl+a", "enter"]


async def test_what_somebody_else_wrote_meanwhile_stays(editor, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(coding, "SHOWS_SECONDS", 0.1)
    typed = []

    def type_text(window, text, stopped):
        typed.append(text)
        program.box[0] = "wait, I write this myself"

    monkeypatch.setattr(win32, "type_text", type_text)
    result = await tell(editor)
    assert not result.ok and len(typed) == 1 and "enter" not in program.log
    assert program.box[0] == "wait, I write this myself"


def test_which_text_is_only_a_part_of_the_prompt():
    text = "In Luna, make the face smaller and run the tests"
    for shown in ("", "In ", "sts", text[:20] + text[24:], "my draft"):
        assert coding._keys_were_lost(shown, text, "my  draft")
    for shown in ("no", text + " now", "make it blue"):
        assert not coding._keys_were_lost(shown, text, "my draft")


@pytest.mark.parametrize("covered", [False, True])
async def test_a_prompt_without_focus_is_clicked(editor, program, monkeypatch, covered):  # noqa: F811
    monkeypatch.setattr(coding, "FOCUS_SECONDS", 0.3)
    clicked = []

    def focus(node):
        if not clicked:
            raise uia.Gone("“Message input” did not take the keyboard focus. Nothing was typed.")

    monkeypatch.setattr(uia, "focus", focus)
    monkeypatch.setattr(uia, "center", lambda node: (30, 40))
    monkeypatch.setattr(uia, "is_at", lambda node, x, y: not covered)
    monkeypatch.setattr(win32, "click_point", lambda window, x, y: clicked.append((x, y)))
    result = await tell(editor)
    assert result.ok is not covered and clicked == ([] if covered else [(30, 40)])
    if covered:
        assert "Something covers the prompt" in result.text and program.log == []


async def test_a_draft_of_the_user_is_asked_again(editor, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(coding, "SHOWS_SECONDS", 0.1)
    monkeypatch.setattr(win32, "type_text", lambda w, text, stopped: None)
    await tell(editor)
    program.box[0] = "my own words"
    await tell(editor)
    assert any("my own words" in note for note in editor.asked[0]["notes"])


async def test_line_breaks_and_commands(editor, program):  # noqa: F811
    await tell(editor, "one\n\ntwo\tthree")
    assert program.box[0] == "one two three"
    await tell(editor, "/model opus", kind="question")
    assert program.box[0] == "/model opus"


async def test_what_has_to_be_there(editor, program, monkeypatch):  # noqa: F811
    field = program.parts[0]
    program.parts = [field, ("field", "Message input", "", {"read_only": False})]
    assert "Several Claude Code chats" in (await tell(editor)).text
    program.parts = [("text", "Hello", "")]
    assert "cannot be seen" in (await tell(editor)).text
    assert "unicorn is not open" in (await tell(editor, project="unicorn")).text
    program.window = win32.Window(1, "Contacts", 1, "c:\\contacts.exe", "Contacts")
    assert "VS Code is not open" in (await tell(editor)).text
    assert editor.asked == []


# News ---------------------------------------------------------------------------------------------


def set_state(home, chat, state, since):
    file = home.path / "sessions" / f"{chat}.json"
    given = json.loads(file.read_text("utf-8")) | {"status": state, "statusUpdatedAt": since * 1000}
    file.write_text(json.dumps(given), "utf-8")


def test_the_end_of_long_work_is_news_once(home):
    now, chat = time.time(), home.chat()
    watch = Watch(home.path)
    watch.look()
    assert watch.news is None  # it was finished before
    set_state(home, chat, "busy", now - 100)
    watch.look()
    set_state(home, chat, "idle", now - 1)
    watch.look()
    assert watch.news is None  # maybe only between two prompts
    set_state(home, chat, "idle", now - 10)
    watch.look()
    news = watch.news
    assert news["say"] == "Claude Code is finished in shop."
    watch.look()
    assert watch.news is news


def test_short_work_is_only_news_if_it_was_sent_from_here(home):
    now, chat = time.time(), home.chat()
    watch = Watch(home.path)
    for expected in (False, True):
        set_state(home, chat, "busy", now - 20)
        watch.look()
        if expected:
            watch.expect(chat)
        set_state(home, chat, "idle", now - 10)
        watch.look()
        assert bool(watch.news) == expected


def test_waiting_is_news_too(home):
    chat = home.chat()
    watch = Watch(home.path)
    set_state(home, chat, "busy", time.time() - 3)
    watch.look()
    home.write(chat, user("Do it"), answer(uses("AskUserQuestion", questions=[
        {"question": "Blue or green?"}]), end="tool_use"))  # fmt: skip
    watch.look()
    assert watch.news["say"] == "Claude Code is waiting for you in shop."
    assert Path(home.path).exists()


def test_news_lasts_only_while_it_is_true(home):
    now, chat = time.time(), home.chat()
    watch = Watch(home.path)
    set_state(home, chat, "busy", now - 100)
    watch.look()
    set_state(home, chat, "idle", now - 10)
    watch.look()
    assert list(watch.open) == [chat]
    set_state(home, chat, "busy", now)  # the user has written there
    watch.look()
    assert watch.news is None
    set_state(home, chat, "waiting", now)
    watch.look()
    assert watch.news["state"] == "waiting"
    set_state(home, chat, "idle", now - 5)  # answered, and it was a short one
    watch.look()
    assert watch.news is None
    (home.path / "sessions" / f"{chat}.json").unlink()
    watch.look()
    assert not watch.open
