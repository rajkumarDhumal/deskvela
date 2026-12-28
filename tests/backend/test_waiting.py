"""One Claude is started ahead and waits for the next message. It may only be used if everything
that was fixed at its start still fits, and it can do nothing while it waits."""

import asyncio
import json

import psutil
import pytest
from fake_claude import ANSWER, SIGNED_IN, FakeClaude

from app.auth import TOOL_PATH
from app.cloud import claude_cli
from app.providers.base import (
    ChatMessage,
    ChatRequest,
    Completed,
    ProviderError,
    TextDelta,
    ToolSpec,
)
from app.tools.runner import Reserved

TOOL = ToolSpec("add", "Adds", {"type": "object"})


class Access:
    url, token, busy = "http://127.0.0.1:1/tools", "of the reply", False

    def __init__(self, *specs):
        self._specs = specs or (TOOL,)

    def specs(self):
        return self._specs


class Door:
    def __init__(self):
        self.places = {}

    def reserve(self, specs):
        place = Reserved("http://127.0.0.1:1/tools", f"place {len(self.places)}", specs)
        self.places[place.token] = place
        return place

    def adopt(self, token, access):
        self.places[token] = access

    def release(self, token):
        self.places[token] = None


@pytest.fixture
async def claude(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_cli, "FREE_MEMORY", 0)
    init = {**ANSWER[0], "mcp_servers": [{"name": claude_cli.TOOL_SERVER, "status": "connected"}]}
    made = FakeClaude(tmp_path / "claude", [init, *ANSWER[1:]])
    made.door = Door()
    yield made
    await made.stop()


def request(text="Hi", system="Be kind", access=None, **more):
    messages = [ChatMessage("system", system), ChatMessage("user", text)]
    return ChatRequest("sonnet", messages, tool_access=access or Access(), **more)


def waited(call):
    """Whether the program that wrote this was started before the message."""
    return any(argument.endswith("waiting.md") for argument in call["arguments"])


async def ask(claude, *given, **more):
    events = [event async for event in claude.stream_chat(request(*given, **more))]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello"
    assert isinstance(events[-1], Completed)
    await asyncio.gather(*claude._chores)
    return claude.calls[-1]


async def test_the_second_message_goes_to_the_waiting_one(claude):
    first = await ask(claude, "One")
    waiting = claude._waiting
    assert waiting and "--input-format" not in first["arguments"]
    assert isinstance(claude.door.places[waiting.token], Reserved)
    access = Access()
    second = await ask(claude, "Two", access=access)
    assert waited(second) and not waited(first)
    assert json.loads(second["stdin"])["message"]["content"][0]["text"] == "Two"
    assert second["system"] == first["system"] == "Be kind"
    assert claude.door.places[waiting.token] is None  # nobody can use this place afterwards
    assert claude._waiting is not waiting  # and the next one waits already
    assert len(claude.calls) == 2


@pytest.mark.parametrize("change", [
    {"system": "Be short"},
    {"access": Access(TOOL, ToolSpec("take", "Takes", {}))},
    {"harder": True},
])  # fmt: skip
async def test_a_waiting_one_that_does_not_fit_is_not_used(claude, change):
    await ask(claude, "One")
    waiting = claude._waiting
    call = await ask(claude, "Two", **change)
    assert not waited(call)
    if change == {"harder": True}:
        assert call["arguments"][-1] == "high"
        assert claude._waiting is waiting  # it still fits the usual requests
    else:
        await asyncio.wait_for(waiting.process.wait(), 5)
        assert claude.door.places[waiting.token] is None


async def test_nothing_waits_after_it_was_turned_off(claude):
    await ask(claude, "One")
    waiting = claude._waiting
    await claude.stop()
    await asyncio.wait_for(waiting.process.wait(), 5)
    call = await ask(claude, "Two")
    assert not waited(call)
    claude.current.cloud.enabled = False
    with pytest.raises(ProviderError):
        await ask(claude, "Three")
    assert len(claude.calls) == 2


async def test_one_that_died_is_replaced_without_the_user_noticing(claude):
    await ask(claude, "One")
    waiting = claude._waiting
    waiting.process.kill()
    waiting.process.stdin.close()  # the end of it was not noticed yet
    assert not waited(await ask(claude, "Two"))


async def test_it_does_not_wait_for_ever_or_without_memory(claude, monkeypatch):
    monkeypatch.setattr(claude_cli, "WAIT_SECONDS", 0.2)
    await ask(claude, "One")
    waiting = claude._waiting
    await asyncio.wait_for(waiting.process.wait(), 5)
    assert claude._waiting is None
    claude.wake()  # the user begins to speak
    await asyncio.gather(*claude._chores)
    assert claude._waiting
    await claude._drop()
    monkeypatch.setattr(claude_cli, "FREE_MEMORY", psutil.virtual_memory().total * 2)
    claude.wake()
    await asyncio.gather(*claude._chores)
    assert claude._waiting is None


async def test_requests_without_tools_keep_nothing_waiting(claude):
    made = ChatRequest("haiku", request().messages)
    claude.folder.joinpath("scenario.json").write_text(
        json.dumps({"lines": ANSWER, "hang": False, "auth": SIGNED_IN}), "utf-8"
    )
    async for _ in claude.stream_chat(made):
        pass
    assert claude._waiting is None and not claude._chores


def test_a_reserved_place_shows_the_tools_and_can_use_none(client):
    tools = client.app.state.tools
    place = tools.reserve((TOOL,))

    def call(method):
        return client.post(
            TOOL_PATH, json={"id": 1, "method": method, "params": {"name": "add"}},
            headers={"Authorization": f"Bearer {place.token}"},
        )  # fmt: skip

    assert [t["name"] for t in call("tools/list").json()["result"]["tools"]] == ["add"]
    assert call("tools/call").json()["error"]["message"] == "No reply is running"
    tools.release(place.token)
    assert call("tools/list").status_code == 401
