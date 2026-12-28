"""Approval, privacy and bookkeeping for chats that may leave the laptop."""

import pytest
from fake_claude import INIT, FakeClaude, confirm_all, make_chat, settings, text
from fake_ollama import FakeOllama

from app.chat import ApprovalRequired
from app.cloud.cli import CloudBlocked

HARD = "Please debug this race condition in my scheduler"


@pytest.fixture
def setup(tmp_path):
    claude = FakeClaude(tmp_path / "claude")
    ollama = FakeOllama()
    chat = make_chat(tmp_path, ollama, claude)
    return chat, claude, ollama


async def say(chat, message, conversation=None, target=None, approval=None):
    plan = chat.plan(conversation, message, target, approval)
    return [event async for event in chat.reply(plan)]


def preview(chat, *arguments):
    with pytest.raises(ApprovalRequired) as caught:
        chat.plan(*arguments)
    return caught.value.preview


async def test_claude_mode_sends_new_text_without_asking_and_records_it(setup):
    chat, claude, ollama = setup
    events = await say(chat, "Hi")
    assert [e["type"] for e in events] == ["start", "text", "text", "done"]
    assert events[0]["provider"] == "claude-cli"
    question, answer = chat.messages(events[0]["conversation_id"])
    assert (answer["provider"], answer["model"]) == ("claude-cli", "claude-test-1")
    assert question["sent_to_cloud"] == answer["sent_to_cloud"] == 1
    assert chat.usage() == {"claude-cli": {
        "provider": "claude-cli", "replies": 1, "input_tokens": 7, "output_tokens": 2,
        "api_equivalent_usd": 0.01,
    }}  # fmt: skip
    await say(chat, "More", events[0]["conversation_id"])  # everything in it was sent before
    assert "Hello" in claude.calls[1]["stdin"]
    assert ollama.requests == []


def test_she_knows_what_she_is(setup):
    chat = setup[0]
    chat._settings().voice.name = "Mia"
    told = chat._system("ChatGPT").text
    assert "You are Mia, and this app is you" in told and "{name}" not in told
    assert "this app is you" not in chat._system(None).text


async def test_local_history_needs_approval_and_only_for_the_exact_content(setup):
    chat, claude, _ = setup
    confirm_all(claude.current)
    conversation = (await say(chat, "My diary", target="local"))[0]["conversation_id"]
    shown = preview(chat, conversation, "Hi", None, None)
    assert "2 earlier messages" in shown["reasons"][0]
    *earlier, newest = [m["content"] for m in shown["messages"][1:]]
    assert earlier == ["My diary", "Hello"]
    assert newest.startswith("Hi\n\n[Added by the app, not said by the user. It is ")
    assert any("email" in item for item in shown["also_sent"])
    assert claude.calls == []
    assert len(chat.messages(conversation)) == 2  # the refused message was not stored

    preview(chat, conversation, "Something else", None, shown["approval"])
    claude.current.cloud.model = "haiku"
    preview(chat, conversation, "Hi", None, shown["approval"])
    claude.current.cloud.model = "opus"
    await say(chat, "Hi", conversation, approval=shown["approval"])
    assert "My diary" in claude.calls[0]["stdin"]
    assert all(m["sent_to_cloud"] for m in chat.messages(conversation))


def test_other_reasons_to_ask(setup):
    chat, claude, _ = setup
    chat.plan(None, "password: hunter2", None, None)
    confirm_all(claude.current)
    assert "password" in preview(chat, None, "password: hunter2", None, None)["reasons"][0]
    claude.current = settings("cloud", confirm="always")
    assert "every message" in preview(chat, None, "Hi", None, None)["reasons"][0]
    claude.current = settings("auto")
    assert "Automatic" in preview(chat, None, HARD, None, None)["reasons"][0]


async def test_local_only_wins_over_a_choice_and_an_approval(setup):
    chat, claude, _ = setup
    confirm_all(claude.current)
    approval = preview(chat, None, "password: hunter2", None, None)["approval"]
    claude.current = settings("local")
    with pytest.raises(CloudBlocked):
        chat.plan(None, "password: hunter2", "cloud", approval)
    events = await say(chat, "Hi")
    assert events[0]["provider"] == "local"
    assert not any(m["sent_to_cloud"] for m in chat.messages(events[0]["conversation_id"]))
    assert claude.calls == []


async def test_a_failed_send_still_counts_as_sent(tmp_path):
    claude = FakeClaude(tmp_path / "claude", [INIT, text("Hel")])
    chat = make_chat(tmp_path, FakeOllama(), claude)
    events = await say(chat, "Hi")
    assert events[-1]["type"] == "error"
    saved = chat.messages(events[0]["conversation_id"])
    assert [(m["status"], m["sent_to_cloud"]) for m in saved] == [("complete", 1), ("failed", 1)]


def test_changing_the_assistant_works_like_in_the_interface(client, auth):
    tools = client.app.state.tools
    changes = {"routing": {"mode": "cloud"}, "cloud": {"model": "sonnet", "effort": "high"}}
    client.portal.call(tools.change_settings, changes)
    saved = client.get("/settings", headers=auth).json()
    assert saved["routing"]["mode"] == "cloud" and saved["cloud"]["effort"] == "high"
    assert client.get("/cloud", headers=auth).json()["claude"]["model"] == "sonnet"


def test_api_blocks_by_default_and_asks_before_storing(client, auth, monkeypatch):
    blocked = client.post("/chat", headers=auth, json={"text": "Hi", "target": "cloud"})
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "blocked"
    changes = {"routing": {"mode": "cloud"}, "cloud": {"enabled": True, "confirm": "always"}}
    client.patch("/settings", headers=auth, json=changes)
    asked = client.post("/chat", headers=auth, json={"text": "Hi", "approval": "é"})
    assert asked.status_code == 409
    assert asked.json()["detail"]["code"] == "approval_required"
    assert client.get("/conversations", headers=auth).json() == []
    status = client.get("/cloud", headers=auth).json()
    assert (status["claude"]["mode"], status["claude"]["enabled"]) == ("cloud", True)
    assert status["this_month"] == {}
