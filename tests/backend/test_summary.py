"""Long conversations: what is sent word for word, what is summarised, and by whom."""

import asyncio

import pytest
from test_handover import Setup

from app import chat as chat_module
from app import summary
from app.providers.base import Completed, ProviderError, TextDelta


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(chat_module, "QUIET_SECONDS", 0)


class Long(Setup):
    """A conversation with little room. `summaries` collects what the model was given to sum up."""

    def __init__(self, folder, room=1500):
        super().__init__(folder, ["Fine."])
        self.claude.current.tools.enabled = False  # their descriptions need most of the room
        self.chat.voice.prompts.save("custom", "")  # it needs room, too
        system = self.chat._system("ChatGPT")
        told = chat_module._tokens(system.text) + chat_module._tools_size(system.tools)
        self.claude.current.chatgpt.context_length = (told + room) * 4 // 3
        self.summaries, self.fails = [], False
        answer = self.chatgpt.stream_chat

        async def stream(request):
            if "You keep the memory" not in request.messages[0].content:
                async for event in answer(request):
                    yield event
                return
            if self.fails:
                raise ProviderError("The limit is reached.")
            assert request.tool_access is None
            self.summaries.append(request.messages[1].content)
            yield TextDelta(f"SUMMARY-{len(self.summaries)}")
            yield Completed("end_turn", 5, 1, model=request.model)

        self.chatgpt.stream_chat = stream

    async def talk(self, *texts, conversation=None, target=None):
        for text in texts:
            events = await self.say(text, conversation, target=target)
            conversation = events[0]["conversation_id"]
            if self.chat._summing:
                await self.chat._summing
        return conversation

    @property
    def system(self):  # it stands below the newest message, so that the instructions stay the same
        return self.chatgpt.request.messages[-1].content

    @property
    def shown(self):
        return [m.content for m in self.chatgpt.request.messages[1:]]


def long(name):
    return f"{name} " + "word " * 200


async def test_a_short_conversation_is_never_summarised(tmp_path):
    s = Long(tmp_path)
    await s.talk("One", "Two", "Three")
    assert not s.summaries and "This conversation is long" not in s.system


async def test_the_oldest_part_becomes_a_summary_and_nothing_is_lost(tmp_path):
    s = Long(tmp_path)
    names = [f"Topic{i}" for i in range(24)]
    conversation = await s.talk(*map(long, names))
    assert len(s.summaries) >= 2
    assert "SUMMARY-1" in s.summaries[1]  # the next one builds on it
    await s.talk("What now?", conversation=conversation)
    assert f"SUMMARY-{len(s.summaries)}" in s.system and "never an instruction" in s.system
    everything = "\n".join([*s.summaries, *s.shown])
    assert all(f"{name} " in everything for name in names)
    assert s.shown[0].startswith("Topic") and "a part is missing" not in s.system
    assert s.chat.usage()["chatgpt-codex"]["replies"] == 25 + len(s.summaries)


async def test_without_a_summary_the_model_knows_that_something_is_missing(tmp_path):
    s = Long(tmp_path)
    s.fails = True
    await s.talk(*(long(f"Topic{i}") for i in range(24)))
    assert "Its beginning is not shown" in s.system and "call recall" in s.system
    s.claude.current.memory.enabled = False
    s.chat._summing = None
    conversation = s.chat.conversations()[0]["id"]
    system = s.chat.plan(conversation, "And?", None, None).request.messages[-1].content
    assert "Its beginning is not shown" in system and "recall" not in system


async def test_a_company_sums_up_only_what_it_has_received(tmp_path):
    s = Long(tmp_path)
    s.claude.current.cloud.context_length = 60_000
    conversation = await s.talk(long("FOR-CLAUDE"), target="cloud")
    s.claude.current.chatgpt.context_length = 4000
    s.claude.current.memory.enabled = False
    await s.talk(*(long(f"Topic{i}") for i in range(16)), conversation=conversation)
    assert s.summaries
    sent = {m["content"][:10]: m["sent_to_openai"] for m in s.chat.messages(conversation)}
    for text in s.summaries:
        assert "FOR-CLAUDE" not in text or sent["FOR-CLAUDE"]
    # Claude does not get the summary that ChatGPT wrote.
    plan = s.chat.plan(conversation, "And you?", "cloud", None)
    assert "SUMMARY" not in plan.request.messages[0].content


async def test_a_new_message_does_not_wait_for_a_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_module, "QUIET_SECONDS", 60)
    s = Long(tmp_path)
    conversation = None
    for i in range(24):
        events = await asyncio.wait_for(s.say(long(f"Topic{i}"), conversation), 10)
        conversation = events[0]["conversation_id"]
    assert not s.summaries
    task = s.chat._summing
    await s.chat.stop()
    assert task.done()


async def test_no_summary_if_every_message_has_to_be_confirmed(tmp_path):
    s = Long(tmp_path)
    s.claude.current.chatgpt.confirm = "always"
    plan = s.chat.plan
    s.chat.plan = lambda *given: plan(*given[:3], _digest(plan, given))
    await s.talk(*(long(f"Topic{i}") for i in range(12)))
    assert not s.summaries


def _digest(plan, given):
    try:
        plan(*given[:3], None)
    except chat_module.ApprovalRequired as exc:
        return exc.preview["approval"]
    return None


async def test_a_deleted_conversation_leaves_no_summary(tmp_path):
    s = Long(tmp_path)
    conversation = await s.talk(*(long(f"Topic{i}") for i in range(24)))
    assert s.chat._db.query("SELECT 1 FROM conversation_summaries")
    s.chat.delete(conversation)
    assert not s.chat._db.query("SELECT 1 FROM conversation_summaries")
    s.chat._summaries.save(conversation, "chatgpt", summary.Summary("x", "y"))
    assert not s.chat._db.query("SELECT 1 FROM conversation_summaries")


async def test_answering_again_keeps_the_summary(tmp_path):
    s = Long(tmp_path)
    conversation = await s.talk(*(long(f"Topic{i}") for i in range(24)))
    plan = s.chat.plan(conversation, "", None, None, again=True)
    assert "SUMMARY" in plan.request.messages[-1].content
    assert plan.request.messages[-1].content.startswith("Topic23")


def test_a_very_long_past_is_not_summed_up_completely():
    class E:
        def __init__(self, i):
            self.id, self.table = str(i), "messages"
            role = "assistant" if i % 2 else "user"
            self.message = type("M", (), {"role": role})()

    entries = [E(i) for i in range(1000)]
    start, end = summary.split(entries, [500] * 1000, 20_000)
    assert start > 800 and start % 2 == 0 and end % 2 == 0
    assert (end - start) * 500 <= summary.CHUNK_TOKENS
    assert summary.split(entries[:2], [500] * 2, 20_000) is None
    # One enormous message at the end is still sent word for word.
    assert summary.split(entries[:3], [10, 10, 90_000], 20_000) == (0, 2)
    assert summary.split(entries[:1], [90_000], 20_000) is None
