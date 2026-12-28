"""Developer mode: the board beside the code, made from the files of Claude Code and the windows."""

import pytest
from test_claude_code import Home, answer, at, user

from app import claude_code, developer
from app.desktop import uia, win32
from app.desktop.win32 import Window
from app.tools import browser, developer_mode


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / ".claude")


def step(number, tool="Bash", **given):
    return {"type": "tool_use", "id": f"t{number}", "name": tool, "input": given}


def result(number):
    content = [{"type": "tool_result", "tool_use_id": f"t{number}", "content": "ok"}]
    return {"type": "user", "message": {"role": "user", "content": content}, "timestamp": at()}


def queued(text, did="enqueue"):
    return {"type": "queue-operation", "operation": did, "timestamp": at(), "content": text}


def test_the_board_of_a_chat_that_works(home):
    chat = home.chat(state="busy")
    home.write(
        chat,
        user("Fix the login page. It is slow."),
        answer("Done."),
        user("Now build the settings panel, please."),
        answer(step(1, description="Read the design"), end="tool_use"),
        result(1),
        answer(
            step(2, "Edit", file_path="c:/x/liquid.ts", old_string="a", new_string="a\nb"),
            end="tool_use",
        ),
        queued("<task-notification> something of its own"),
        queued("Add a dark theme"),
    )
    board = developer.board(home.path)
    assert board["topics"] == [
        {"name": "Fix the login page.", "state": "done"},
        {"name": "Now build the settings panel, please.", "state": "now"},
        {"name": "Add a dark theme", "state": "queued"},
    ]
    assert board["steps"] == [
        {"text": "Read the design", "state": "done"},
        {"text": "Edit liquid.ts", "state": "now"},
    ]
    assert board["call"] == "Edit liquid.ts → 2 added, 1 removed"
    # Claude Code gives no share of the work here, so none is made up.
    assert board["percent"] is None and board["answer"] is None


def test_a_finished_chat_shows_its_answer(home):
    chat = home.chat()
    home.write(chat, user("Explain the tide"), answer("It is a wave.\n\nMore."))
    board = developer.board(home.path)
    assert board["answer"]["text"] == "It is a wave.\n\nMore."
    assert board["topics"] == [{"name": "Explain the tide", "state": "done"}] and not board["call"]


@pytest.mark.parametrize("newer", [True, False])
def test_a_list_of_steps_gives_a_percentage(home, newer):
    chat = home.chat(state="busy")
    if newer:
        blocks = [step(i, "TaskCreate", subject=f"Part {i}") for i in range(1, 5)]
        blocks += [step(5, "TaskUpdate", taskId="1", status="completed")]
        blocks += [step(6, "TaskUpdate", taskId="2", status="in_progress")]
    else:
        states = ["completed", "in_progress", "pending", "pending"]
        todos = [{"content": f"Part {i}", "status": s} for i, s in enumerate(states, 1)]
        blocks = [step(1, "TodoWrite", todos=todos)]
    home.write(chat, user("Build it"), answer(*blocks, end="tool_use"))
    board = developer.board(home.path)
    assert board["percent"] == 25
    assert [s["state"] for s in board["steps"]] == ["done", "now", "queued", "queued"]


def test_it_says_when_claude_code_waits_for_the_user(home):
    chat = home.chat(state="busy")
    asked = step(1, "AskUserQuestion", questions=[{"question": "Red or blue?"}])
    home.write(chat, user("Paint it"), answer(asked, end="tool_use"))
    board = developer.board(home.path)
    assert board["state"] == "waiting" and board["asks"] == "Red or blue?"
    assert board["steps"][-1]["state"] == "you"


def test_prompts_leave_the_queue_again(home):
    made = home.chat(state="busy")
    home.write(
        made, queued("one"), queued(None), queued("two"), queued("one", "remove"),
        queued("a text that was not noted before", "remove"),
    )  # fmt: skip
    [chat] = claude_code.open_chats(home.path)
    assert claude_code.queue(chat, home.path) == ["two"]


def test_nothing_is_open(home):
    assert developer.board(home.path) is None


@pytest.fixture
def screen(monkeypatch):
    """VS Code over the whole screen, with the panel of Claude Code at the right."""
    code = Window(1, "ai_ass - Visual Studio Code", 5, "c:\\code.exe", "Visual Studio Code")
    shown = {"windows": [code], "areas": {1: (0, 0, 1920, 1080)}, "field": (1300, 900, 1900, 960)}
    monkeypatch.setattr(win32, "windows", lambda: shown["windows"])
    monkeypatch.setattr(win32, "area", lambda handle: shown["areas"][handle])
    monkeypatch.setattr(win32, "scale", lambda handle: 1.0)
    monkeypatch.setattr(win32, "is_minimized", lambda window: False)
    monkeypatch.setattr(developer.apps, "is_editor", lambda window: "code" in window.exe)
    shown["asked"] = 0

    async def on_worker(work, *given):
        shown["asked"] += 1
        return shown["field"]

    monkeypatch.setattr(uia, "on_worker", on_worker)
    return shown


async def test_the_column_is_between_the_code_and_the_chat(screen):
    place = developer.Place()
    found = await place.find("ai_ass")
    assert found == {"area": [832, 48, 1272, 970], "covered": False}
    await place.find("ai_ass")
    assert screen["asked"] == 1  # VS Code is only asked again when its window changed


async def test_a_window_over_the_column_hides_it(screen):
    screen["windows"].insert(0, Window(2, "Video", 6, "c:\\brave.exe", "Brave"))
    screen["areas"][2] = (0, 0, 1920, 1080)
    assert (await developer.Place().find("ai_ass"))["covered"] is True
    screen["areas"][2] = (0, 0, 500, 500)
    assert (await developer.Place().find("ai_ass"))["covered"] is False


async def test_without_the_panel_the_column_still_has_a_place(screen):
    screen["field"] = None
    area = (await developer.Place().find("ai_ass"))["area"]
    assert area[2] - area[0] == 440 and area[0] > 0 and area[2] < 1920
    screen["windows"].clear()
    assert await developer.Place().find("ai_ass") is None


async def test_a_reading_problem_never_stops_the_live_data(screen, monkeypatch):
    monkeypatch.setattr(developer, "board", lambda: [].x)
    assert (await developer.Developer().look())["work"] is None


def test_the_glimpse_of_a_page_marks_what_the_question_is_about():
    class Asked:
        asked = "How much memory does Kokoro need?"

    lines = [f"A line of the page about something, number {i}" for i in range(80)]
    lines[70] = "Kokoro needs about 350 MB of memory while it speaks."
    page = browser._glimpse(Asked, "Voices", "example.org", ["Menu", *lines])
    assert len(page["lines"]) == browser.GLIMPSE + 1
    assert [page["lines"][i] for i in page["marked"]] == [lines[70]]


def test_only_the_user_can_turn_it_on():
    from types import SimpleNamespace

    from app.tools.registry import ToolError

    given = developer_mode.DeveloperMode(turn="on")
    outside = True
    context = SimpleNamespace(
        change_settings=1, settings=1, earlier="", asked="Read this page",
        read_outside=lambda: outside,
    )  # fmt: skip
    with pytest.raises(ToolError, match="ask them"):
        developer_mode.developer_mode(context, given)
    # The second one is what speech recognition made of it on 27 December 2026.
    for said in ("Luna, turn on developer mode", "Turn on your phone.", "The welper mode", "Yes."):
        context.asked = said
        assert developer_mode.developer_mode(context, given).summary == "Turn Developer mode on"
    # The request may be in the message before, and words that mean nothing are fine as long as no
    # page or file could have brought up the wish.
    context.earlier, context.asked = "Turn off your phone.", "I said it already"
    assert developer_mode.developer_mode(context, developer_mode.DeveloperMode(turn="off"))
    context.earlier, context.asked, outside = "", "Tournament the elephant", False
    assert developer_mode.developer_mode(context, given)
