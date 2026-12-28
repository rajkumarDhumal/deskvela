import json

import pytest
from fake_claude import FakeClaude, make_chat
from fake_ollama import FakeOllama

from app.chat import fit, select_context
from app.config import Settings
from app.providers.base import ChatMessage


def service(tmp_path, fake):
    claude = FakeClaude(tmp_path / "claude", current=Settings(local=fake.settings))
    return make_chat(tmp_path, fake, claude)


def ask(chat, text, conversation=None):
    return chat.reply(chat.plan(conversation, text, None, None))


async def test_reply_is_streamed_saved_and_sent_with_history(tmp_path):
    fake = FakeOllama()
    chat = service(tmp_path, fake)
    events = [e async for e in ask(chat, "First question")]
    assert [e["type"] for e in events] == ["start", "text", "text", "done"]
    conversation = events[0]["conversation_id"]
    _ = [e async for e in ask(chat, "Second", conversation)]
    sent = fake.requests[-1][1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert sent[2]["content"] == "Hello"
    assert chat.conversations()[0]["title"] == "First question"
    assert [m["status"] for m in chat.messages(conversation)] == ["complete"] * 4


async def test_stopping_early_keeps_the_partial_reply_and_frees_the_service(tmp_path):
    chat = service(tmp_path, FakeOllama(hang=True))
    reply = ask(chat, "Hi")
    start = await anext(reply)
    await anext(reply)
    assert chat.busy
    await reply.aclose()
    assert not chat.busy
    last = chat.messages(start["conversation_id"])[-1]
    assert (last["content"], last["status"]) == ("Hel", "cancelled")


async def test_failure_is_reported_and_saved_as_failed(tmp_path):
    chat = service(tmp_path, FakeOllama(tail={"error": "boom"}))
    events = [e async for e in ask(chat, "Hi")]
    assert events[-1]["type"] == "error"
    assert "boom" in events[-1]["message"]
    assert chat.messages(events[0]["conversation_id"])[-1]["status"] == "failed"


async def test_deleting_during_a_reply_does_not_bring_it_back(tmp_path):
    chat = service(tmp_path, FakeOllama())
    reply = ask(chat, "Hi")
    conversation = (await anext(reply))["conversation_id"]
    chat.delete(conversation)
    _ = [e async for e in reply]
    assert chat.conversations() == []
    assert chat.messages(conversation) == []


def test_context_keeps_the_newest_messages_and_starts_with_the_user():
    history = [
        ChatMessage("user" if i % 2 == 0 else "assistant", f"{i} " + "x" * 600) for i in range(20)
    ] + [ChatMessage("user", "latest")]
    chosen = select_context("system", history, 2048)
    assert chosen[0].role == "system"
    assert chosen[1].role == "user"
    assert chosen[-1].content == "latest"
    assert 3 < len(chosen) < 12


def test_a_long_tool_loop_drops_old_talk_first_and_keeps_the_question():
    talk = [ChatMessage("user", "old " * 200), ChatMessage("assistant", "old " * 200)]
    results = [ChatMessage("tool", f"{i}" * 900, tool_name="read_file") for i in range(4)]
    messages = [ChatMessage("system", "s"), *talk, ChatMessage("user", "question"), *results]
    fitted = fit(messages, 3, 1000)
    assert [m.role for m in fitted] == ["system", "user", "tool", "tool", "tool", "tool"]
    assert fitted[1].content == "question"
    assert "Removed" in fitted[2].content
    assert fitted[-1] == results[-1]
    assert fit(messages, 3, 99999) == messages


def test_a_single_huge_message_is_still_sent():
    assert len(select_context("s", [ChatMessage("user", "x" * 99999)], 1024)) == 2


@pytest.mark.parametrize(
    ("body", "code"),
    [({"text": "  "}, 422), ({"text": ""}, 422), ({"text": "a", "conversation_id": "nope"}, 404)],
)
def test_bad_chat_requests(client, auth, body, code):
    assert client.post("/chat", headers=auth, json=body).status_code == code


def test_chat_with_loading_turned_off_explains_itself(client, auth):
    client.patch("/settings", headers=auth, json={"local": {"allow_loading": False}})
    response = client.post("/chat", headers=auth, json={"text": "Hi"})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["type"] == "error"
    assert "turned off" in events[-1]["message"]
    assert client.post("/local/load", headers=auth, json={}).json()["detail"]["code"] == "blocked"
    listed = client.get("/conversations", headers=auth).json()
    assert client.delete(f"/conversations/{listed[0]['id']}", headers=auth).status_code == 204


def test_default_settings_file_matches_the_code_defaults(client, auth):
    assert client.get("/settings", headers=auth).json() == Settings().model_dump(mode="json")
