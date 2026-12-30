"""Understanding what is meant: which model thinks, where one is, and what a second ear heard."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from fake_claude import FakeClaude, confirm_all, make_chat
from fake_ollama import FakeOllama

from app.chat import ApprovalRequired, _as_spoken
from app.place import told, without_numbers
from app.thought import needs_thought
from app.voice.topic import names

WINDOW = "Window [66] “Luna overlay – Claude”\n[3] Button “Send”"
TAB = "Tab 7, “Artifacts” on claude.ai"


@pytest.fixture
def chat(tmp_path):
    claude = FakeClaude(tmp_path / "claude")
    claude.current.cloud.model = "sonnet"
    service = make_chat(tmp_path, FakeOllama(), claude)
    service.claude = claude
    return service


async def say(chat, text, conversation=None):
    events = [e async for e in chat.reply(chat.plan(conversation, text, None, None))]
    return events[0]["conversation_id"]


def did(chat, conversation, tool, result, minutes=0, **arguments):
    when = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    with chat._db.transaction() as conn:
        conn.execute(
            "INSERT INTO actions (id, conversation_id, created_at, tool, arguments, summary, state,"
            " result) VALUES (hex(randomblob(8)), ?, ?, ?, ?, '', 'done', ?)",
            (conversation, when, tool, json.dumps(arguments), result),
        )


@pytest.mark.parametrize("text", [
    "That's not what I said", "No, not that one", "Check if there is an option for it",
    "Go back, I want to see all prototypes", "Why did you close it?", "Plan the login page",
    "Open Steam and then start the game",
    "I want the whole thing to be on the left side of the screen so that it does not hide the text "
    "that I am writing there",
])  # fmt: skip
def test_requests_that_need_thought(text):
    assert needs_thought(text)


@pytest.mark.parametrize("text", [
    "Yes", "Send it", "What time is it?", "Open Steam", "Turn it up", "Thanks, that's all",
    "What is the Claude usage now?", "Pause the video",
])  # fmt: skip
def test_requests_that_do_not(text):
    assert not needs_thought(text)
    assert needs_thought(text, unfinished=True)


def test_after_a_question_back_she_thinks_harder():
    assert needs_thought("The left one", ["Did you mean the window or the panel?"])
    assert not needs_thought("The left one", ["Did you mean this?", "It is open."])


def test_only_harder_requests_go_to_opus(chat):
    def model(text):
        return chat.plan(None, text, None, None).request.model

    assert (model("Open Steam"), model("Check if it has a dark mode")) == ("sonnet", "opus")
    chat.claude.current.cloud.opus_for_hard = False
    assert model("Check if it has a dark mode") == "sonnet"


def test_what_the_second_ear_heard_is_for_the_model_only(chat):
    plan = chat.plan(None, "Open Brigantine", None, None, spoken="Open Brilliant”\nIdiots")
    sent = plan.request.messages[-1].content
    assert sent.startswith("Open Brigantine\n") and "“Open Brilliant" in sent
    assert "\nIdiots" not in sent  # it stays one line
    assert plan.text == "Open Brigantine"
    alone = chat.plan(None, "Open it", None, None, spoken="").request.messages[-1].content
    assert "misheard" in alone and "Another" not in alone
    typed = chat.plan(None, "Open it", None, None).request.messages[-1].content
    assert typed.startswith("Open it\n\n[Added by the app") and "misheard" not in typed


def test_a_password_that_only_the_second_ear_heard_is_noticed(chat):
    confirm_all(chat.claude.current)
    with pytest.raises(ApprovalRequired) as caught:
        chat.plan(None, "Note this", None, None, spoken="password: hunter2")
    assert any("password" in reason for reason in caught.value.preview["reasons"])


async def test_she_knows_where_you_were_and_forgets_old_numbers(chat):
    conversation = await say(chat, "Hi")
    did(chat, conversation, "read_page", TAB, minutes=12)
    did(chat, conversation, "read_window", WINDOW)
    messages = chat.plan(conversation, "Go back", None, None).request.messages
    place = messages[-1].content.split("Where you two were working")[1]
    assert place.index("Luna overlay") < place.index("Artifacts")
    assert "just now" in place and "12 minutes ago" in place
    assert (
        "Where you two" not in chat.plan(None, "Go back", None, None).request.messages[-1].content
    )


def test_places_are_the_newest_three_and_not_from_yesterday():
    def row(result, minutes, tool="read_window", state="done"):
        when = datetime.now(UTC) - timedelta(minutes=minutes)
        return {"tool": tool, "arguments": '{"project": "ai_ass"}', "result": result,
                "state": state, "created_at": when.isoformat()}  # fmt: skip

    rows = [row(f"Window [{n}] “W{n}”", n * 10, state="failed" if n == 1 else "done")
            for n in range(1, 6)]  # fmt: skip
    assert [f"“W{n}”" in told(rows) for n in range(1, 6)] == [False, True, True, True, False]
    assert told([row(WINDOW, 300)]) == told([]) == ""
    assert "project ai_ass" in told([row("Sent.", 1, tool="tell_claude_code")])


def test_numbers_of_windows_go_and_those_of_tabs_stay():
    assert without_numbers("read_window", WINDOW) == "Window “Luna overlay – Claude”\nButton “Send”"
    assert without_numbers("read_file", "a [3] b") == "a [3] b"
    assert without_numbers("read_page", TAB) == TAB


def test_names_from_her_answers_are_expected():
    answers = [
        "Sure, I opened “Brilliant Idiots” in Brave. Want me to ask Claude Design's chat?",
        "The voices are Bella and Heart, I'm using Bella. `Secret Code` is on Monday.",
    ]
    found = names(answers)
    assert found[:3] == ["Brilliant Idiots", "Brave", "Claude Design"]
    assert {"Bella", "Heart"} <= set(found)
    assert not {"I'm", "Secret Code", "Monday", "Sure", "Want"} & set(found)


def test_the_names_in_a_list_are_found_with_their_first_word():
    mails = "Three:\n* **Priya Sharma**: the invoice\n- Ananya: photos\n2. Ravi Kumar wrote"
    assert names([mails]) == ["Priya Sharma", "Ananya", "Ravi Kumar"]
    assert names(["What I can do:\n- Open the door\n- Close it\n- Nothing"]) == []


def test_a_name_at_the_start_of_a_sentence_is_whole():
    said = "Priya Sharma wrote to you. Ananya's slides are late. The door is open. I'm sorry."
    assert names([said]) == ["Priya Sharma", "Ananya"]
    assert names(["I clicked “Save”, then “Open”, in “Obsidian”."]) == ["Obsidian"]
    said = "I moved the meeting with Priya Sharma to Friday. Priya will join by phone."
    assert set(names([said])) >= {"Priya Sharma", "Priya"}  # the surname stays


async def test_wrong_guesses_teach_no_names(chat):
    conversation = await say(chat, "Tell me about Vela")
    await say(chat, "That's not what I said", conversation)
    assert chat.lately() == ["Hello"]  # only the answer to the correction


async def test_only_her_answers_of_the_last_hour_are_looked_at(chat):
    await say(chat, "Hi")
    assert chat.lately() == ["Hello"]
    with chat._db.transaction() as conn:
        conn.execute("UPDATE messages SET created_at = '2026-01-01T00:00:00+00:00'")
    assert chat.lately() == []


def test_she_is_told_when_the_sound_was_poor():
    poor = "hardly agree"
    assert poor in _as_spoken("nah, kamu bisa jadi", "So they started pass")
    assert poor not in _as_spoken("Open War Thunder please", "open wart under please")
    assert poor not in _as_spoken("Yes sure", "Guess who") and poor not in _as_spoken(
        "Open Steam", ""
    )
