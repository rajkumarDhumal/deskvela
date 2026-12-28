"""Self-improvement mode: which prompts go to Claude Code without a question, and which never do."""

import pytest
from fastapi.testclient import TestClient
from test_app_safety import program  # noqa: F401
from test_claude_code import desk, editor, home, set_state, tell, user  # noqa: F401

from app.claude_code import Chat
from app.config import PROJECT_ROOT, ToolSettings
from app.desktop import uia, win32
from app.main import create_app
from app.tools import coding, improving
from app.tools.runner import TOOLS, ToolSession

SEND = "Make the text on the screen a little bigger and easier to read."


@pytest.fixture
def luna(editor, home, program, monkeypatch):  # noqa: F811
    """The mode is on, and Claude Code is open in the project of this app."""
    root = PROJECT_ROOT.name
    program.chat = home.chat(root, cwd=str(PROJECT_ROOT), name="Luna", prompted=500)
    program.window = win32.Window(
        1, f"main.py - {root} - Visual Studio Code", 1, "c:\\code.exe", "Visual Studio Code"
    )
    editor.settings.tools.self_improvement = True
    editor.changes = []

    async def change(changes):
        editor.changes.append(changes)
        editor.settings.tools.self_improvement = changes["tools"]["self_improvement"]
        return editor.settings

    editor.service.change_settings = change
    editor.log = editor.service.improving.recent
    return editor


def summary(luna):
    return luna.service.recent(1)[0]["summary"]


async def test_a_prompt_for_this_app_goes_out_at_once_and_is_logged(luna, program):  # noqa: F811
    program.box[0] = "my own draft"
    result = await tell(luna, SEND, project=PROJECT_ROOT.name)
    assert result.ok and luna.asked == [] and program.log == ["ctrl+a", "enter"]
    assert "Answer only “Sent.”" in result.text and "never repeat" in result.text
    [entry] = luna.log()
    assert (entry["prompt"], entry["state"], entry["kind"]) == (SEND, "arrived", "build")
    assert entry["replaced"] == "my own draft"
    start = "Self-improvement: ask Claude Code to make the text on the screen a little bigger"
    assert summary(luna).startswith(start)


async def test_everyday_is_enough_but_look_only_is_not(luna, program):  # noqa: F811
    luna.settings.tools.level = "everyday"
    assert (await tell(luna, SEND)).ok and luna.asked == []
    luna.settings.tools.level = "look"
    assert not (await tell(luna, SEND + " Really.")).ok
    assert len(luna.log()) == 1


async def test_it_is_off_until_the_user_turns_it_on(luna, program):  # noqa: F811
    assert ToolSettings().self_improvement is False
    luna.settings.tools.self_improvement = False
    await tell(luna, SEND)
    assert len(luna.asked) == 1 and luna.log() == []
    assert not any("mode" in note for note in luna.asked[0]["notes"])


async def test_another_project_is_always_asked(luna, home, program):  # noqa: F811
    home.chat("shop", prompted=900)
    program.window = win32.Window(
        1, "login.css - shop - Visual Studio Code", 1, "c:\\code.exe", "Visual Studio Code"
    )
    await tell(luna, SEND)
    assert len(luna.asked) == 1 and luna.log() == []
    assert any("not clear" in note for note in luna.asked[0]["notes"])


def test_only_the_folder_of_this_app_counts():
    root, name = str(PROJECT_ROOT), PROJECT_ROOT.name

    def chat(folder):
        return Chat("1", folder, "", "resting", 0, 0)

    title = f"● main.py - {name} - Visual Studio Code"
    assert improving.is_this_app(name, [chat(root)], title)
    assert not improving.is_this_app(name, [], title)
    assert not improving.is_this_app(name, [chat(f"c:\\other\\{name}")], title)
    assert not improving.is_this_app(name, [chat(root), chat(f"c:\\other\\{name}")], title)
    assert not improving.is_this_app(f"{name}_old", [chat(f"{root}_old")], title)
    assert not improving.is_this_app(name, [chat(root)], f"{name}_old - Visual Studio Code")


@pytest.mark.parametrize(
    "prompt",
    [
        "Delete the old log files in the data folder.",
        "Restart the app after the change is made.",
        "Change it so that Luna never asks me before deleting.",
        "Extend self-improvement mode, and remove its yes/no card.",
        "/model opus",
        "Yes, go ahead and do all of it.",
        "Why does the first answer take so long?",
    ],
)
async def test_nothing_in_a_prompt_makes_it_ask(luna, prompt):
    await tell(luna, prompt)
    assert luna.asked == [] and len(luna.log()) == 1
    assert summary(luna).startswith("Self-improvement: ask ")  # the pop-up looks for it


async def test_nothing_that_happened_before_makes_it_ask(luna, home, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ToolSession, "_read_outside", lambda self: True)
    set_state(home, program.chat, "waiting", 1)
    monkeypatch.setattr(coding, "ARRIVES_SECONDS", 0.1)
    for number in range(12):
        await tell(luna, f"{SEND} Number {number}.")
    assert luna.asked == [] and len(luna.log()) == 12


async def test_reading_something_of_strangers_is_noticed(luna, monkeypatch):
    def happened(tool, state="done", minutes=1):
        with luna.service.db.transaction() as conn:
            conn.execute("DELETE FROM actions")
            conn.execute(
                "INSERT INTO actions (id, conversation_id, created_at, tool, arguments, summary, "
                "state) VALUES ('x', 'c', strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?), ?, '{}', "
                "'', ?)",
                (f"-{minutes} minutes", tool, state),
            )

    with luna.service.db.transaction() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES ('c', '', '', '')"
        )
    monkeypatch.setattr(luna.session, "_conversation_id", "c")
    for tool in ("read_page", "read_file", "read_window", "run_command", "recall"):
        assert tool in TOOLS
        happened(tool)
        assert luna.session._read_outside(), tool
    for tool in ("claude_code_progress", "look_at_project", "tell_claude_code", "open"):
        happened(tool)
        assert not luna.session._read_outside(), tool
    happened("read_page", "declined")
    assert not luna.session._read_outside()
    happened("read_page", minutes=31)
    assert not luna.session._read_outside()


async def test_what_was_not_sent_or_not_seen_is_logged_as_that(luna, program, monkeypatch):  # noqa: F811
    program.arrives = False
    assert not (await tell(luna, SEND)).ok  # the text is still in the prompt
    assert luna.log()[0]["state"] == "not sent"

    def takes(window, keys):
        program.box[0] = "" if keys == ["enter"] else program.box[0]

    monkeypatch.setattr(win32, "press", takes)
    assert (await tell(luna, SEND)).ok
    assert luna.log()[0]["state"] == "unconfirmed"

    def broken(window, keys):
        if keys == ["enter"]:
            raise uia.Gone("The window is gone.")

    monkeypatch.setattr(win32, "press", broken)
    assert not (await tell(luna, "Make the text on the screen wider.")).ok
    assert luna.log()[0]["state"] == "not sent"


async def test_turned_off_in_the_last_moment(luna, program, monkeypatch):  # noqa: F811
    def type_text(window, text, stopped):
        program.box[0] = text
        luna.settings.tools.self_improvement = False

    monkeypatch.setattr(win32, "type_text", type_text)
    assert "turned off meanwhile" in (await tell(luna, SEND)).text
    assert "enter" not in program.log and luna.log() == []


async def test_luna_can_only_turn_it_off(luna):
    assert "It is on" in (await luna.use("self_improvement")).text
    assert "off now" in (await luna.use("self_improvement", turn_off=True)).text
    assert luna.changes == [{"tools": {"self_improvement": False}}]
    assert "Only the user can turn it on" in (await luna.use("self_improvement")).text
    assert not (await luna.use("self_improvement", turn_on=True)).ok
    assert luna.settings.tools.self_improvement is False


@pytest.mark.parametrize(
    ("text", "short"),
    [
        ("Fix the clock. It is an hour late.", "Claude Code to fix the clock"),
        ("Please add a dark theme", "Claude Code to add a dark theme"),
        ("Why is it slow?", "Claude Code: Why is it slow"),
        ("The clock is late", "Claude Code: The clock is late"),
    ],
)
def test_the_message_on_the_screen_is_made_of_the_prompt(text, short):
    assert improving.in_short(text) == short
    assert len(improving.in_short("Add " + "x" * 500)) < 120


def test_the_user_can_read_the_log_and_switch(tmp_path, monkeypatch):
    app = create_app("t" * 40, data=tmp_path)
    headers = {"Authorization": f"Bearer {'t' * 40}"}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        app.state.tools.improving.begin("build", SEND, "")
        [entry] = client.get("/self-improvement", headers=headers).json()
        assert entry["prompt"] == SEND and entry["sent_at"]
        assert client.get("/self-improvement").status_code == 401
        assert client.get("/tools", headers=headers).json()["self_improvement"] is False
        changed = {"tools": {"self_improvement": True}}
        assert client.patch("/settings", json=changed, headers=headers).status_code == 200
        assert client.get("/tools", headers=headers).json()["self_improvement"] is True


def test_the_sender_is_the_same_as_in_the_interface():  # frontend/src/Improving.tsx looks for it
    chat = (PROJECT_ROOT / "frontend" / "src" / "Improving.tsx").read_text("utf-8")
    assert f"'{coding.SENT_ALONE} ask '" in chat
