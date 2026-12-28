"""ChatGPT through Codex: what is started, what is refused, and how it ends."""

import asyncio
import json
from pathlib import Path

import psutil
import pytest
from fake_codex import ANSWER, DONE, FakeCodex, chatgpt_settings, delta, event, limits

from app.cloud.cli import CloudBlocked
from app.providers.base import ChatMessage, ChatRequest, Completed, ProviderError, TextDelta


class Access:
    url, token, busy = "http://127.0.0.1:1/mcp", "tool-token", False


REQUEST = ChatRequest(
    "gpt-6-luna", [ChatMessage("system", "Rules"), ChatMessage("user", "Hi")], tool_access=Access()
)


async def ask(codex, request=REQUEST):
    return [item async for item in codex.stream_chat(request)]


def words(events):
    return "".join(e.text for e in events if isinstance(e, TextDelta))


def _described(file):
    return json.loads(file.read_text("utf-8"))["models"][0]


async def test_answers_with_only_our_tools_and_instructions(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-bills-money")
    monkeypatch.setenv("PAI_TOKEN", "backend-token")
    codex = FakeCodex(tmp_path / "codex", servers=["other", "with.dot"])
    events = await ask(codex)
    assert words(events) == "Hello"
    assert events[-1] == Completed("end_turn", 7, 2, model="gpt-6-luna")
    assert codex.allowance == {"thirty_day": {"used_percent": 3, "resets_at": 9}}

    thread = codex.sent("thread/start")
    assert thread["baseInstructions"] == "Rules"
    assert (thread["ephemeral"], thread["sandbox"]) == (True, "read-only")
    servers = thread["config"]["mcp_servers"]
    assert servers["other"] == servers["with.dot"] == {"enabled": False}
    assert servers["pc"]["url"] == Access.url
    assert codex.sent("turn/start")["input"] == [{"type": "text", "text": "Hi"}]

    call = codex.call
    assert "tool-token" not in json.dumps(call["arguments"]) + json.dumps(thread)
    assert call["environment"][servers["pc"]["bearer_token_env_var"]] == "tool-token"
    assert not {"OPENAI_API_KEY", "PAI_TOKEN"} & set(call["environment"])
    off = {b for a, b in zip(call["arguments"], call["arguments"][1:], strict=False)
           if a == "--disable"}  # fmt: skip
    assert {"shell_tool", "unified_exec", "apps", "plugins", "hooks", "computer_use"} <= off
    catalog = next(a for a in call["arguments"] if a.startswith("model_catalog_json="))
    model = _described(Path(json.loads(catalog.partition("=")[2])))
    assert model["apply_patch_tool_type"] is model["tool_mode"] is None
    assert (model["shell_type"], model["experimental_supported_tools"]) == ("disabled", [])


async def test_two_messages_of_one_turn_are_separate_paragraphs(tmp_path):
    codex = FakeCodex(tmp_path / "codex", [delta("One"), delta("Two", "m2"), DONE])
    assert words(await ask(codex)) == "One\n\nTwo"


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        ({"account": {"type": "apiKey"}}, "not signed in with ChatGPT"),
        ({"account": None}, "not signed in with ChatGPT"),
        ({"events": [event("item/started", item={"type": "commandExecution"})]}, "did not offer"),
        ({"events": [event("item/started", item={"type": "fileChange"})]}, "did not offer"),
        ({"events": [event("item/started", item={"type": "mcpToolCall", "server": "x"})]},
         "did not offer"),
        ({"events": [event("mcpServer/startupStatus/updated", name="x", status="starting")]},
         "should not have"),
        ({"events": [event("mcpServer/startupStatus/updated", name="pc", status="failed")]},
         "could not connect"),
        ({"events": [event("turn/completed", turn={"status": "failed", "error": {
            "message": "You've hit your usage limit."}})]}, "usage limit"),
        ({"events": [limits(100, credits={"hasCredits": True}), *ANSWER]}, "extra money"),
    ],
)  # fmt: skip
async def test_stops_instead_of_going_on(tmp_path, options, problem):
    codex = FakeCodex(tmp_path / "codex", **options, hang=True)
    with pytest.raises(ProviderError, match=problem):
        await ask(codex)
    assert not [p for p in psutil.Process().children() if "fake_codex" in " ".join(p.cmdline())]


async def test_asks_for_nothing_once_it_would_cost_money(tmp_path):
    window = {"usedPercent": 100, "windowDurationMins": 43200}
    codex = FakeCodex(
        tmp_path / "codex", limits={"primary": window, "credits": {"hasCredits": True}}
    )
    for _ in range(2):  # looked up again, because the limit may have been reset meanwhile
        with pytest.raises(ProviderError, match="extra money"):
            await ask(codex)
        assert "turn/start" not in [m.get("method") for m in codex.call["received"]]


async def test_a_report_may_leave_out_what_has_not_changed(tmp_path):
    first = {"primary": {"usedPercent": 99, "windowDurationMins": 43200},
             "credits": {"hasCredits": True}}  # fmt: skip
    codex = FakeCodex(tmp_path / "codex", [limits(100, credits=None), *ANSWER], limits=first)
    with pytest.raises(ProviderError, match="extra money"):
        await ask(codex)


async def test_the_use_of_the_plan_is_only_looked_up_now_and_then(tmp_path):
    codex = FakeCodex(tmp_path / "codex")
    await ask(codex)
    assert "account/rateLimits/read" in [m.get("method") for m in codex.call["received"]]
    await ask(codex)
    assert "account/rateLimits/read" not in [m.get("method") for m in codex.call["received"]]


async def test_an_unfinished_description_of_the_model_is_not_used(tmp_path, monkeypatch):
    codex = FakeCodex(tmp_path / "codex")
    write = Path.write_text

    def full_disk(self, text, **options):
        write(self, text[:10], **options)
        raise OSError("No space left")

    monkeypatch.setattr(Path, "write_text", full_disk)
    with pytest.raises(OSError, match="No space"):
        await ask(codex)
    monkeypatch.undo()
    assert words(await ask(codex)) == "Hello"
    assert _described(next((codex.folder / "work").glob("gpt-6-luna-*.json")))


def test_says_which_own_instructions_codex_adds(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    codex = FakeCodex(tmp_path / "codex")
    (tmp_path / "AGENTS.md").touch()
    assert not any("AGENTS" in item for item in codex.status()["also_sent"])
    (tmp_path / "AGENTS.override.md").write_text("Be brief", "utf-8")
    assert any("AGENTS.override.md" in item for item in codex.status()["also_sent"])


async def test_requests_from_codex_are_refused(tmp_path):
    question = {"id": 77, "method": "item/commandExecution/requestApproval", "params": {}}
    codex = FakeCodex(tmp_path / "codex", [question, *ANSWER])
    assert words(await ask(codex)) == "Hello"
    answer = next(m for m in codex.call["received"] if m.get("id") == 77)
    assert "result" not in answer
    assert answer["error"]


async def test_turning_it_off_ends_a_running_answer(tmp_path):
    codex = FakeCodex(tmp_path / "codex", [delta("Hel")], hang=True)
    answer = codex.stream_chat(REQUEST)
    assert (await anext(answer)).text == "Hel"
    waiting = asyncio.create_task(anext(answer))
    await asyncio.sleep(0)
    codex.current = chatgpt_settings("local")
    await codex.stop()
    with pytest.raises(ProviderError, match="turned off"):
        await waiting


async def test_turning_it_off_while_it_starts_gives_the_reason(tmp_path):
    codex = FakeCodex(tmp_path / "codex")
    spawn = codex._spawn

    async def ends_early(*arguments, **variables):
        process = await spawn(*arguments, **variables)
        if "app-server" in arguments:
            asyncio.get_running_loop().call_soon(asyncio.ensure_future, codex.stop())
        return process

    codex._spawn = ends_early
    with pytest.raises(ProviderError, match="turned off"):
        await ask(codex)


async def test_blocked_unless_turned_on(tmp_path):
    codex = FakeCodex(tmp_path / "codex")
    for blocked in (chatgpt_settings("local"), chatgpt_settings(enabled=False)):
        codex.current = blocked
        with pytest.raises(CloudBlocked):
            await ask(codex)
    assert not (codex.folder / "call.json").exists()


def test_the_users_own_codex_instructions_are_announced(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    codex = FakeCodex(tmp_path / "codex")
    (tmp_path / "AGENTS.md").write_text("")
    assert not any("AGENTS" in item for item in codex.also_sent)
    (tmp_path / "AGENTS.md").write_text("Talk like a pirate")
    assert any("AGENTS" in item for item in codex.also_sent)
