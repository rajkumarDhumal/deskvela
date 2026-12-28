import asyncio
import time

import psutil
import pytest
from fake_claude import ANSWER, INIT, FakeClaude, limits, settings, text

from app.cloud.cli import CloudBlocked, render_conversation
from app.providers.base import ChatMessage, ChatRequest, Completed, ProviderError, TextDelta

ASK = ChatRequest("haiku", [ChatMessage("system", "Be kind é"), ChatMessage("user", "-p hi é")])


async def collect(claude, request=ASK):
    return [event async for event in claude.stream_chat(request)]


async def test_a_reply_is_streamed_with_usage_and_allowance(tmp_path):
    claude = FakeClaude(tmp_path, ["a notice, not JSON", *ANSWER])
    *parts, done = await collect(claude)
    assert parts == [TextDelta("Hel"), TextDelta("lo")]
    assert done == Completed("end_turn", 7, 2, model="claude-test-1", api_equivalent_usd=0.01)
    assert claude.allowance["five_hour"] == {"used_percent": 13, "resets_at": 1}
    assert claude.allowance["seven_day"]["used_percent"] == 2


@pytest.mark.parametrize(
    ("chosen", "asked"),
    [("sonnet", "claude-sonnet-5-6"), ("opus", "claude-opus-5-6"), ("haiku", "haiku")],
)
async def test_the_newest_version_of_a_model_is_asked(tmp_path, chosen, asked):
    claude = FakeClaude(tmp_path)
    await collect(claude, ChatRequest(chosen, ASK.messages))
    arguments = claude.calls[0]["arguments"]
    assert arguments[arguments.index("--model") + 1] == asked


async def test_only_the_expected_things_reach_the_program(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "would-bill-the-api")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("PAI_TOKEN", "launch-token")
    claude = FakeClaude(tmp_path)
    await collect(claude)
    [call] = claude.calls
    assert call["stdin"] == "-p hi é"
    assert call["system"] == "Be kind é"
    assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK", "PAI_TOKEN"} & set(
        call["environment"]
    )
    assert psutil.Process().username().split("\\")[-1].lower() not in call["folder"].lower()
    arguments = call["arguments"]
    assert arguments[arguments.index("--tools") + 1] == ""
    assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(arguments)
    assert not any("hi é" in argument for argument in arguments)  # visible to other programs


@pytest.mark.parametrize(("mode", "enabled"), [("local", True), ("cloud", False), ("auto", False)])
async def test_nothing_starts_while_the_cloud_is_blocked(tmp_path, mode, enabled):
    claude = FakeClaude(tmp_path, current=settings(mode, enabled))
    with pytest.raises(CloudBlocked):
        await collect(claude)
    assert claude.calls == []


@pytest.mark.parametrize("auth", [{"loggedIn": False}, {"loggedIn": True, "authMethod": "api_key"}])
async def test_only_a_subscription_sign_in_is_used(tmp_path, auth):
    claude = FakeClaude(tmp_path, auth=auth)
    with pytest.raises(ProviderError, match="/login"):
        await collect(claude)
    assert claude.calls == []


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ([INIT | {"tools": ["Bash"]}], "tools"),
        ([INIT | {"apiKeySource": "ANTHROPIC_API_KEY"}], "bill"),
        ([INIT, limits(isUsingOverage=True)], "extra money"),
        ([INIT, {"type": "result", "is_error": True, "result": "Usage limit"}], "Usage limit"),
        ([INIT, text("Hel")], "before finishing"),
    ],
)
async def test_problems_are_reported(tmp_path, lines, message):
    with pytest.raises(ProviderError, match=message):
        await collect(FakeClaude(tmp_path, lines))


async def test_a_result_without_streaming_is_still_shown(tmp_path):
    events = await collect(FakeClaude(tmp_path, [INIT, ANSWER[-1]]))
    assert events[0] == TextDelta("Hello")


async def test_abandoning_a_reply_ends_the_program(tmp_path):
    claude = FakeClaude(tmp_path, [INIT, text("Hel")], hang=True)
    reply = claude.stream_chat(ASK)
    assert await anext(reply) == TextDelta("Hel")
    await reply.aclose()
    assert not psutil.pid_exists(claude.calls[0]["pid"])


async def test_turning_the_cloud_off_ends_a_running_reply(tmp_path):
    claude = FakeClaude(tmp_path, [INIT, text("Hel")], hang=True)
    reply = claude.stream_chat(ASK)
    await anext(reply)
    started = time.monotonic()
    stopping = asyncio.create_task(claude.stop())
    with pytest.raises(ProviderError, match="turned off"):
        await anext(reply)
    await stopping
    assert time.monotonic() - started < 5


async def test_turning_the_cloud_off_while_starting_sends_nothing(tmp_path):
    claude = FakeClaude(tmp_path)
    spawn = claude._spawn

    async def slow_spawn(*arguments):
        process = await spawn(*arguments)
        if arguments[1] != "auth":
            await claude.stop()  # the process is not registered yet, so stop() cannot see it
        return process

    claude._spawn = slow_spawn
    with pytest.raises(ProviderError, match="before anything was sent"):
        await collect(claude)
    assert claude.calls == []


def test_earlier_turns_are_passed_as_data():
    turns = [
        ChatMessage("user", 'a "quote"'),
        ChatMessage("assistant", "b"),
        ChatMessage("user", "c"),
    ]
    rendered = render_conversation([ChatMessage("system", "rules"), *turns])
    assert "rules" not in rendered
    assert '"content": "a \\"quote\\""' in rendered
