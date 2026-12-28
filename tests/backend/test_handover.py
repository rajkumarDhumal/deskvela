"""ChatGPT answers and hands hard tasks to Claude: approvals, bookkeeping and stopping."""

import asyncio

import psutil
import pytest
from fake_claude import INIT, RESULT, FakeClaude, confirm_all, make_chat, text
from fake_codex import FakeCodex, chatgpt_settings
from fake_ollama import FakeOllama

from app.chat import ApprovalRequired
from app.providers.base import Completed, TextDelta
from app.tools import ToolSession

URL = "http://127.0.0.1:1/mcp"


class ScriptedChatGpt(FakeCodex):
    """Runs `script(tools)` as ChatGPT: strings are its text, tuples are tool calls."""

    script = ()

    async def stream_chat(self, request):
        self.check_allowed()
        self.request, self.results = request, []
        for step in self.script:
            if isinstance(step, str):
                yield TextDelta(step)
            else:
                self.results.append(await request.tool_access.start(*step))
        yield Completed("end_turn", 5, 1, model=request.model)


def hand_over(model="opus", task="Find the cause"):
    return ("ask_claude", {"model": model, "task": task})


class Setup:
    def __init__(self, folder, script, **claude):
        self.claude = FakeClaude(folder / "claude", current=chatgpt_settings(), **claude)
        self.chatgpt = ScriptedChatGpt(folder / "codex")
        self.chatgpt._settings = lambda: self.claude.current
        self.chatgpt.script = script
        self.chat = make_chat(folder, FakeOllama(), self.claude, URL, self.chatgpt)

    async def say(self, message, conversation=None, answer=None, approval=None, target=None):
        events = []
        plan = self.chat.plan(conversation, message, target, approval)
        async for item in self.chat.reply(plan):
            events.append(item)
            if item["type"] == "action" and item["action"]["state"] == "waiting":
                self.chat._tools.decide(item["action"]["id"], answer)
        return events


async def test_claude_answers_in_a_message_of_its_own(tmp_path):
    s = Setup(tmp_path, ["Let me see.", hand_over(), "Anything else?"])
    events = await s.say("Why does it deadlock?")
    kinds = [(e["type"], e.get("provider") or e.get("text") or e.get("model")) for e in events
             if e["type"] not in ("action", "thinking")]  # fmt: skip
    assert kinds == [
        ("start", "chatgpt-codex"), ("text", "Let me see."), ("author", "claude-cli"),
        ("text", "Hel"), ("text", "lo"), ("model", "claude-test-1"), ("author", "chatgpt-codex"),
        ("text", "Anything else?"), ("done", "gpt-6-luna"),
    ]  # fmt: skip
    assert not [e for e in events if e["type"] == "action" and e["action"]["state"] == "waiting"]

    call = s.claude.calls[0]
    assert "claude-opus-5-6" in call["arguments"]
    assert "Why does it deadlock?" in call["stdin"]
    assert "Find the cause" in call["stdin"]
    assert "ChatGPT runs this conversation" in call["system"]
    assert "ask_claude" not in call["system"]
    assert "Hello" in s.chatgpt.results[0].text

    rows = s.chat.messages(events[0]["conversation_id"])
    seen = [(m["content"], m["provider"], m["sent_to_cloud"], m["sent_to_openai"]) for m in rows]
    assert seen == [
        ("Why does it deadlock?", None, 1, 1), ("Let me see.", "chatgpt-codex", 0, 1),
        ("Hello", "claude-cli", 1, 1), ("Anything else?", "chatgpt-codex", 0, 1),
    ]  # fmt: skip
    action = rows[0]["actions"][0]
    assert (action["summary"], action["state"]) == ("Ask Claude Opus", "done")
    assert (action["sent_to_cloud"], action["sent_to_openai"]) == (1, 1)
    assert "Hello" not in action["result"]  # the answer is not stored and sent twice
    assert {p: u["replies"] for p, u in s.chat.usage().items()} == {
        "claude-cli": 1, "chatgpt-codex": 1,
    }  # fmt: skip


async def test_each_company_has_its_own_record_of_what_it_received(tmp_path):
    s = Setup(tmp_path, ["I am ChatGPT."])
    conversation = (await s.say("Hi"))[0]["conversation_id"]
    await s.say("More", conversation)  # ChatGPT knows all of it already
    s.chat.plan(conversation, "And you?", "cloud", None)  # by default this needs no question
    confirm_all(s.claude.current)
    with pytest.raises(ApprovalRequired) as caught:
        s.chat.plan(conversation, "And you?", "cloud", None)
    shown = caught.value.preview
    assert (shown["service"], shown["target"]) == ("Claude", "cloud")
    assert "4 earlier messages have never been sent to Claude" in shown["reasons"][0]

    local = (await s.say("My diary", target="local"))[0]["conversation_id"]
    with pytest.raises(ApprovalRequired) as caught:
        s.chat.plan(local, "Hi", None, None)
    shown = caught.value.preview
    assert (shown["service"], shown["passes_on"]) == ("ChatGPT", True)
    assert any("ChatGPT account" in item for item in shown["also_sent"])


@pytest.mark.parametrize("answer", ["allow", "decline"])
async def test_a_secret_is_only_passed_on_after_a_question(tmp_path, answer):
    s = Setup(tmp_path, [hand_over(task="Log in with password: hunter2")])
    confirm_all(s.claude.current)
    events = await s.say("Log in for me", answer=answer)
    asked = [e["action"] for e in events
             if e["type"] == "action" and e["action"]["state"] == "waiting"]  # fmt: skip
    assert len(asked) == 1
    assert "hunter2" in asked[0]["detail"]
    assert "This is sent to Claude." in asked[0]["notes"]
    assert len(s.claude.calls) == (1 if answer == "allow" else 0)
    question = s.chat.messages(events[0]["conversation_id"])[0]
    assert question["sent_to_cloud"] == (1 if answer == "allow" else 0)


@pytest.mark.parametrize("service", ["cloud", "chatgpt"])
async def test_confirming_every_message_includes_handovers(tmp_path, service):
    s = Setup(tmp_path, [hand_over()])
    getattr(s.claude.current, service).confirm = "always"
    digest = s.chat.plan(None, "Hard one", None, None).digest if service == "cloud" else None
    if service == "chatgpt":
        with pytest.raises(ApprovalRequired) as caught:
            s.chat.plan(None, "Hard one", None, None)
        digest = caught.value.preview["approval"]
    events = await s.say("Hard one", answer="decline", approval=digest)
    assert s.claude.calls == []
    history = s.chat._history(events[0]["conversation_id"])
    assert "The user declined this" in history[-1].message.content  # later turns know why


async def test_a_refused_answer_of_claude_does_not_reach_chatgpt_later(tmp_path):
    lines = [INIT, text("I found it. password: hunter2"), RESULT]
    s = Setup(tmp_path, [hand_over()], lines=lines)
    confirm_all(s.claude.current)
    events = await s.say("Hard one", answer="decline")
    assert "hunter2" not in s.chatgpt.results[0].text
    conversation = events[0]["conversation_id"]
    answer = s.chat.messages(conversation)[1]
    assert (answer["sent_to_cloud"], answer["sent_to_openai"]) == (1, 0)
    with pytest.raises(ApprovalRequired) as caught:
        s.chat.plan(conversation, "And now?", None, None)
    assert "password" in " ".join(caught.value.preview["reasons"])


async def test_a_password_that_chatgpt_saw_makes_the_handover_ask(tmp_path):
    folder = tmp_path / "Work"
    folder.mkdir()
    (folder / "login.txt").write_text("password: hunter2", "utf-8")
    s = Setup(tmp_path, [("read_file", {"path": "Work/login.txt"}),
                         hand_over(task="Log in. The password is hunter2")])  # fmt: skip
    confirm_all(s.claude.current)
    s.claude.current.tools.folders = [str(folder)]
    events = await s.say("Log in for me", answer="allow")
    asked = [e["action"] for e in events
             if e["type"] == "action" and e["action"]["state"] == "waiting"]  # fmt: skip
    assert [a["summary"].split()[0] for a in asked] == ["Read", "Send", "Ask"]
    assert "It is sent to ChatGPT, which can pass it on to Claude." in asked[1]["notes"]
    assert any("password or key" in note for note in asked[2]["notes"])


async def test_questions_of_claude_say_that_chatgpt_gets_its_answer(tmp_path):
    s = Setup(tmp_path, [])
    asked = asyncio.Queue()
    session = ToolSession(
        s.chat._tools, conversation_id="", question_id="", reader="Claude", max_chars=1000,
        emit=asked.put_nowait, answers_to="ChatGPT",
    )  # fmt: skip
    folder = tmp_path / "Work"
    folder.mkdir()
    s.claude.current.tools.folders = [str(folder)]
    confirm_all(s.claude.current)
    session.start("list_folder", {"path": ""})
    question = await asyncio.wait_for(asked.get(), 5)
    note = "What it finds is sent to Claude, whose answer also goes to ChatGPT."
    assert question["notes"] == [note]
    await session.close()


async def test_nothing_is_noted_as_sent_if_claude_cannot_start(tmp_path):
    s = Setup(tmp_path, [hand_over()])
    s.claude.find = lambda: None
    events = await s.say("Hard one")
    assert "not installed" in s.chatgpt.results[0].text
    question = s.chat.messages(events[0]["conversation_id"])[0]
    assert question["sent_to_cloud"] == question["actions"][0]["sent_to_cloud"] == 0
    assert "author" not in [e["type"] for e in events]


async def test_turning_handovers_off_ends_the_running_one(tmp_path):
    s = Setup(tmp_path, [hand_over(), "My own attempt."], lines=[INIT, text("Hel")], hang=True)
    events = []
    async for item in s.chat.reply(s.chat.plan(None, "Hard one", None, None)):
        events.append(item)
        if item.get("text") == "Hel":
            s.claude.current.chatgpt.delegate = False
            await s.chat.stop_handover()
    assert not s.chatgpt.results[0].ok
    assert events[-1]["type"] == "done"
    assert not [p for p in psutil.Process().children() if "fake_claude" in " ".join(p.cmdline())]


async def test_changing_settings_only_answers_questions_about_what_is_off(tmp_path):
    s = Setup(tmp_path, [hand_over(task="password: hunter2")])
    confirm_all(s.claude.current)
    s.claude.current.tools.enabled = False  # handovers work without access to the laptop
    async for item in s.chat.reply(s.chat.plan(None, "Hard one", None, None)):
        if item["type"] == "action" and item["action"]["state"] == "waiting":
            s.chat._tools.decline_unavailable()
            assert not s.chat._tools.waiting[item["action"]["id"]].answer.done()
            s.claude.current.chatgpt.delegate = False
            s.chat._tools.decline_unavailable()
    assert s.claude.calls == []


async def test_chatgpt_learns_that_claude_failed(tmp_path):
    limit = {"type": "result", "is_error": True, "result": "limit reached"}
    s = Setup(tmp_path, [hand_over(), "My own attempt."], lines=[INIT, text("Hel"), limit])
    events = await s.say("Hard one")
    assert "limit reached" in s.chatgpt.results[0].text
    assert not s.chatgpt.results[0].ok
    rows = s.chat.messages(events[0]["conversation_id"])
    assert [(m["content"], m["status"]) for m in rows[1:]] == [
        ("Hel", "failed"), ("My own attempt.", "complete"),
    ]  # fmt: skip
    assert [e["previous_status"] for e in events if e["type"] == "author"] == ["complete", "failed"]
    assert rows[1]["sent_to_openai"] == 0


async def test_stop_ends_claude_too_and_keeps_its_text(tmp_path):
    s = Setup(tmp_path, [hand_over()], lines=[INIT, text("Hel")], hang=True)
    reply = s.chat.reply(s.chat.plan(None, "Hard one", None, None))
    async for item in reply:
        if item["type"] == "start":
            conversation = item["conversation_id"]
        if item["type"] == "text":
            break
    await asyncio.wait_for(reply.aclose(), 10)
    assert not [p for p in psutil.Process().children() if "fake_claude" in " ".join(p.cmdline())]
    question, answer = s.chat.messages(conversation)
    assert (answer["content"], answer["status"]) == ("Hel", "cancelled")
    assert question["actions"][0]["state"] == "stopped"

    confirm_all(s.claude.current)
    with pytest.raises(ApprovalRequired) as caught:  # ChatGPT does not know what Claude wrote
        s.chat.plan(conversation, "Go on", None, None)
    s.chat.plan(conversation, "Go on", "chatgpt", caught.value.preview["approval"])


async def test_a_new_message_does_not_begin_with_empty_lines(tmp_path):
    s = Setup(tmp_path, ["Let me see.", hand_over(), "\n\n", "\n  Anything else?"])
    events = await s.say("Hard one")
    assert s.chat.messages(events[0]["conversation_id"])[-1]["content"] == "  Anything else?"


async def test_handovers_are_limited(tmp_path):
    s = Setup(tmp_path, [hand_over(task=f"Part {n}, password: x") for n in range(5)])
    confirm_all(s.claude.current)
    events = await s.say("Hard one", answer="allow")
    asked = [e for e in events if e["type"] == "action" and e["action"]["state"] == "waiting"]
    assert len(asked) == 3
    assert [r.ok for r in s.chatgpt.results] == [True, True, True, False, False]
    assert len(s.claude.calls) == 3


async def test_the_tool_is_only_offered_when_both_are_on(tmp_path):
    s = Setup(tmp_path, ["Hi"])
    names = lambda plan: [t.name for t in plan.tools]  # noqa: E731
    plan = s.chat.plan(None, "Hi", None, None)
    assert "ask_claude" in names(plan)
    assert "Decide by how hard the task is" in plan.request.messages[0].content
    assert "It is " in plan.request.messages[-1].content
    assert "ask_claude" not in names(s.chat.plan(None, "Hi", "cloud", None))
    assert "ask_claude" not in names(s.chat.plan(None, "Hi", "local", None))
    s.claude.current.tools.enabled = False  # no access to the laptop, but handovers still work
    plan = s.chat.plan(None, "Hi", None, None)
    talking = ["remember", "recall", "forget_memory", "remind_me", "change_reminder"]
    talking += ["day_overview", "weekly_check", "conversation_style", "custom_instructions"]
    talking += ["microphone", "speech_corrections", "learn_from_mistake"]
    talking += ["speaking_up", "held_back"]
    assert s.chat._tools.usable("ChatGPT") == {*talking, "ask_claude"}
    direct = ["remember", "recall", "remind_me", "microphone", "learn_from_mistake", "ask_claude"]
    assert names(plan) == [*direct, "ability"]
    assert "cannot open files" in plan.request.messages[0].content
    s.claude.current.cloud.enabled = False
    assert names(s.chat.plan(None, "Hi", None, None)) == [*direct[:-1], "ability"]
    s.claude.current.cloud.enabled = True
    s.claude.current.chatgpt.delegate = False
    assert names(s.chat.plan(None, "Hi", None, None)) == [*direct[:-1], "ability"]


async def test_questions_say_who_reads_the_answer(tmp_path):
    s = Setup(tmp_path, [("list_folder", {"path": ""})])
    folder = tmp_path / "Work"
    folder.mkdir()
    s.claude.current.tools.folders = [str(folder)]
    confirm_all(s.claude.current)
    events = await s.say("What is in Work?", answer="allow")
    asked = next(e["action"] for e in events
                 if e["type"] == "action" and e["action"]["state"] == "waiting")  # fmt: skip
    assert "What it finds is sent to ChatGPT, which can pass it on to Claude." in asked["notes"]
    logged = s.chat._tools.recent(1)[0]
    assert (logged["sent_to_openai"], logged["sent_to_cloud"]) == (1, 0)
