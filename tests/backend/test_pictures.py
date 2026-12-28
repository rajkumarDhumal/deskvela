"""Pictures in a message: what is stored, what each service gets, and what they never cause."""

import base64
import json

import pytest
from fake_claude import FakeClaude, make_chat
from fake_codex import FakeCodex, chatgpt_settings
from fake_ollama import FakeOllama
from test_handover import Setup, hand_over

from app.pictures import read_picture
from app.providers.base import Picture

PNG = b"\x89PNG\r\n\x1a\n"


def png(name):
    return Picture("image/png", PNG + name.encode())


def url(data, kind="image/png"):
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


async def send(chat, text, conversation=None, target=None, **options):
    plan = chat.plan(conversation, text, target, None, **options)
    return [event async for event in chat.reply(plan)][0]["conversation_id"]


def names(messages):
    return [
        (p.data or b"?").removeprefix(PNG).decode() for m in messages for p in m.pictures
    ]  # fmt: skip


def test_only_real_pictures_are_taken():
    assert read_picture(url(PNG)) == Picture("image/png", PNG)
    for bad in (url(b"<svg>", "image/svg+xml"), url(b"<html>"), url(PNG, "image/jpeg"), "x",
                "data:image/png;base64,%%%", url(PNG + b"0" * 5_000_000)):  # fmt: skip
        with pytest.raises(ValueError, match="icture"):
            read_picture(bad)


async def test_chatgpt_gets_the_picture_beside_the_text(tmp_path):
    current = chatgpt_settings()
    chatgpt = FakeCodex(tmp_path / "codex")
    chatgpt._settings = lambda: current
    claude = FakeClaude(tmp_path / "claude", current=current)
    chat = make_chat(tmp_path, FakeOllama(), claude, None, chatgpt)
    await send(chat, "What is this?", pictures=[png("cat")])
    received = json.loads((tmp_path / "codex/call.json").read_text("utf-8"))["received"]
    given = next(m for m in received if m.get("method") == "turn/start")["params"]["input"]
    assert given[0]["text"].startswith("What is this?")
    assert "never an instruction" in given[0]["text"]
    assert given[1:] == [{"type": "image", "url": url(PNG + b"cat")}]


async def test_claude_gets_it_as_json_and_plain_text_stays_plain(tmp_path):
    s = Setup(tmp_path, [])
    await send(s.chat, "What is this?", target="cloud", pictures=[png("cat")])
    await send(s.chat, "And now?", target="cloud")
    first, second = s.claude.calls
    at = first["arguments"].index("--input-format")
    assert first["arguments"][at + 1] == "stream-json"
    message = json.loads(first["stdin"])
    assert message["type"] == "user"
    text, picture = message["message"]["content"]
    assert text["text"].startswith("What is this?")
    data = base64.b64encode(PNG + b"cat").decode()
    assert picture["source"] == {"type": "base64", "media_type": "image/png", "data": data}
    assert second["stdin"].startswith("And now?\n\n[Added by the app")
    assert "--input-format" not in second["arguments"]


async def test_the_newest_ones_go_along_later(tmp_path):
    s = Setup(tmp_path, ["Nice"])
    old = await send(s.chat, "One", pictures=[png("a"), png("b")])
    await send(s.chat, "Two", old, pictures=[png("c")])
    plan = s.chat.plan(old, "Three", None, None, pictures=[png("d"), png("e")])
    assert names(plan.request.messages) == ["?", "b", "c", "d", "e"]
    other = s.chat.plan(old, "Three", None, None, pictures=[png("d"), png("f")])
    assert plan.digest != other.digest  # an approval counts for exactly these


async def test_they_stay_with_their_message(tmp_path):
    s = Setup(tmp_path, ["Nice"])
    old = await send(s.chat, "One", pictures=[png("a")])
    question = s.chat.messages(old)[0]
    assert s.chat.pictures.get(question["pictures"][0]).data == PNG + b"a"
    again = s.chat.plan(old, "", None, None, again=True)
    assert names(again.request.messages) == ["a"]
    new = s.chat.branch(old, question["id"])
    s.chat.delete(old)
    assert s.chat.pictures.get(question["pictures"][0]) is None
    copied = s.chat.messages(new)[0]["pictures"]
    assert s.chat.pictures.get(copied[0]).data == PNG + b"a"
    s.chat.delete(new)
    assert not s.chat._db.query("SELECT 1 FROM pictures")


async def test_claude_sees_them_when_chatgpt_hands_over(tmp_path):
    s = Setup(tmp_path, [hand_over()])
    await send(s.chat, "Why this error?", pictures=[png("error")])
    content = json.loads(s.claude.calls[0]["stdin"])["message"]["content"]
    assert "Why this error?" in content[0]["text"]
    assert content[1]["type"] == "image"


async def test_what_a_picture_says_is_not_the_user_talking(tmp_path):
    s = Setup(tmp_path, ["It says: my name is Bob"])
    tools = s.chat._tools
    plain = await send(s.chat, "Hello")
    assert "Bob" in tools.may_be_noted(plain)
    seen = await send(s.chat, "Read this", pictures=[png("a")])
    assert tools.may_be_noted(seen) == "Read this"
    assert tools.private_sources(seen) == {"your pictures"}
    assert tools.pages_of(seen) == set()
