"""She tries other ways, goes on until the plan is finished, and stops at a limit."""

import pytest
from test_handover import Setup

from app.cloud.claude_cli import ClaudeCli
from app.providers.base import Completed, TextDelta
from app.thought import has_parts, is_hard
from app.tools import persist
from app.tools.persist import Tries, is_final

MISSING = ("read_file", {"path": "missing.txt"})


class InRounds:
    """Each stream of ChatGPT follows the next script."""

    def __init__(self, setup, *scripts):
        self.requests = []
        rounds = iter(scripts)

        async def stream(request):
            self.requests.append(request)
            for step in next(rounds):
                if isinstance(step, str):
                    yield TextDelta(step)
                else:
                    await request.tool_access.start(*step)
            yield Completed("end_turn", 5, 1, model=request.model)

        setup.chatgpt.stream_chat = stream


def plan(*states):
    steps = [{"text": f"Step {n}", "state": s, "note": "seen" if s == "done" else ""}
             for n, s in enumerate(states, 1)]  # fmt: skip
    return ("work_plan", {"goal": "Tidy up", "steps": steps})


def answer(events):
    return "".join(e["text"] for e in events if e["type"] == "text")


@pytest.fixture
def setup(tmp_path, home):
    folder = home / "Documents" / "PersonalAI"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("teal", "utf-8")
    return Setup(tmp_path, [])


READ = ("read_file", {"path": "notes.txt"})


async def test_a_plan_is_worked_through_without_the_user(setup):
    rounds = InRounds(
        setup,
        [plan("doing", "todo"), "Starting."],
        [READ, plan("done", "doing"), "One is done."],
        [READ, plan("done", "done"), "All tidy."],
    )
    events = await setup.say("Tidy up my notes")
    assert len(rounds.requests) == 3
    assert answer(events) == "Starting.\n\nOne is done.\n\nAll tidy."
    assert [e["type"] for e in events].count("done") == 1
    note = rounds.requests[1].messages[-1].content
    assert note.startswith("[From the app, not from the user.")
    assert "step 1: Step 1" in note
    assert "step 2: Step 2" in rounds.requests[2].messages[-1].content
    [_, message] = setup.chat.messages(events[0]["conversation_id"])
    assert (message["status"], message["content"]) == ("complete", answer(events))


@pytest.mark.parametrize("end", ["Which folder do you mean?", "Which one? 😏"])
async def test_a_question_to_the_user_ends_the_reply(setup, end):
    rounds = InRounds(setup, [plan("doing"), end])
    await setup.say("Tidy up")
    assert len(rounds.requests) == 1


async def test_a_round_without_progress_is_the_last_one(setup):
    rounds = InRounds(setup, [plan("doing", "todo"), "Hm."], ["Still thinking."], ["Never."])
    await setup.say("Tidy up")
    assert len(rounds.requests) == 2


async def test_there_is_a_limit_for_the_rounds(setup):
    scripts = [[READ, plan(*["done"] * n, *["todo"] * (9 - n)), "On."] for n in range(9)]
    rounds = InRounds(setup, *scripts)
    await setup.say("Tidy up")
    assert len(rounds.requests) == 5


async def test_an_old_plan_does_not_start_again_after_small_talk(setup):
    InRounds(setup, [plan("doing"), "Which one?"])
    events = await setup.say("Tidy up")
    rounds = InRounds(setup, ["Good morning."])
    await setup.say("Good morning", events[0]["conversation_id"])
    assert len(rounds.requests) == 1


async def test_after_a_failed_last_step_she_is_asked_once(setup):
    rounds = InRounds(setup, [MISSING, "I cannot find it."], [READ, "Found it: teal."])
    events = await setup.say("What do my notes say")
    assert len(rounds.requests) == 2
    assert rounds.requests[1].harder
    assert "Your last step failed" in rounds.requests[1].messages[-1].content
    assert answer(events) == "I cannot find it.\n\nFound it: teal."


async def test_ok_is_not_shown(setup):
    InRounds(setup, [MISSING, "There is no such file."], ["OK."])
    assert answer(await setup.say("Read it")) == "There is no such file."


async def test_what_was_said_stays_if_going_on_fails(setup):
    InRounds(setup, [MISSING, "I cannot find it."])
    first = setup.chatgpt.stream_chat

    async def stream(request):
        from app.providers.base import ProviderError

        if "[From the app" in request.messages[-1].content:
            raise ProviderError("Your plan's limit is used up.")
        async for event in first(request):
            yield event

    setup.chatgpt.stream_chat = stream
    events = await setup.say("Read it")
    assert events[-1]["type"] == "done"
    assert setup.chat.messages(events[0]["conversation_id"])[-1]["status"] == "complete"


async def test_a_no_of_the_user_is_final(setup):
    setup.claude.current.tools.level = "everyday"
    write = ("write_file", {"path": "a.txt", "content": "x"})
    rounds = InRounds(setup, [write, "All right, not saved."])
    await setup.say("Write it", answer="decline")
    assert len(rounds.requests) == 1


async def test_a_step_needs_something_that_shows_it(setup):
    setup.chatgpt.script = [plan("doing", "todo"), plan("done", "doing"), READ,
                            plan("done", "doing"), "Which one next?"]  # fmt: skip
    await setup.say("Tidy up")
    results = setup.chatgpt.results
    assert "nothing shows that this step is done" in results[1].text
    assert results[3].ok


@pytest.mark.parametrize("text", [
    "Nothing was changed. Only the user can ask for this", "The user said no.",
    "War Thunder: Games are never read, clicked or typed in", "This is a password field.",
    "Claude: This program is protected and cannot be operated.",
    "Windows does not let this app close it. It may run as administrator.",
])  # fmt: skip
def test_rules_are_final(text):
    assert is_final(text)
    tries = Tries(True)
    assert tries.after("click", {}, False, text) == ""
    assert tries.refused


def test_mistakes_are_not_final():
    assert not is_final("The page changed, so this number is not valid any more.")


def test_another_way_is_named_and_then_it_ends():
    tries = Tries(can_search=True)
    first = tries.after("click", {"control": 1}, False, "There is no control 1.")
    assert "read the window again" in first
    assert "web" not in first
    assert "look it up on the web" in tries.after("click", {"control": 2}, False, "No control 2.")
    tries.after("click", {"control": 3}, False, "No.")
    assert "Stop trying" in tries.after("click", {"control": 4}, False, "No.")
    assert tries.given_up
    tries.next_step()
    assert not tries.given_up


def test_looking_in_between_does_not_make_it_endless():
    tries = Tries()
    for number in range(persist.ENOUGH):
        assert not tries.blocked("click", {"control": number})
        tries.after("click", {"control": number}, False, "No.")
        tries.after("read_window", {}, True, "[1] Button")
    assert "nothing more is tried" in tries.blocked("click", {"control": 99})
    assert not tries.blocked("work_plan", {})


def test_the_same_step_is_not_repeated_forever():
    tries = Tries()
    for _ in range(persist.SAME_AGAIN):
        assert not tries.blocked("open", {"what": "x"})
        tries.after("open", {"what": "x"}, False, "Not found.")
    assert "Exactly this step" in tries.blocked("open", {"what": "x"})
    assert not tries.blocked("open", {"what": "y"})


def test_what_may_have_happened_is_looked_at_first():
    text = "The browser did not answer in time. It is unknown whether this step happened."
    assert Tries().after("click_in_page", {}, False, text).startswith("First look")


@pytest.mark.parametrize(("text", "hard"), [
    ("Open Steam", False), ("Is there a new mail?", False), ("Check the usage", False),
    ("No, that's not what I said", True),
    ("Compare these two laptops and then suggest which one I should buy", True),
])  # fmt: skip
def test_only_hard_requests_get_more_effort(text, hard):
    assert is_hard(text) is hard


@pytest.mark.parametrize(("text", "parts"), [
    ("Open Steam", False), ("Open YouTube and play some lofi music", False),
    ("What do you think about the new design that I made for you today?", False),
    ("Find the three newest invoices, copy them to a folder and write a list of the sums", True),
])  # fmt: skip
def test_a_wish_with_several_parts_needs_a_plan(text, parts):
    assert has_parts(text) is parts


@pytest.mark.parametrize(("effort", "model", "harder", "used"), [
    ("medium", "sonnet", True, "high"), ("medium", "sonnet", False, "medium"),
    ("low", "sonnet", True, "medium"), ("max", "sonnet", True, "max"),
    ("medium", "opus", True, "medium"),
])  # fmt: skip
async def test_the_effort_goes_up_only_for_sonnet(tmp_path, effort, model, harder, used):
    from dataclasses import replace

    from fake_claude import FakeClaude, settings

    from app.providers.base import ChatMessage, ChatRequest

    claude = FakeClaude(tmp_path / "c", current=settings(effort=effort))
    request = ChatRequest(model, [ChatMessage("system", "s"), ChatMessage("user", "Hi")])
    async for _ in claude.stream_chat(replace(request, harder=harder)):
        pass
    arguments = claude.calls[0]["arguments"]
    assert arguments[arguments.index("--effort") + 1] == used


async def test_opus_stays_out_if_the_user_does_not_want_it(tmp_path):
    from test_handover import hand_over

    s = Setup(tmp_path, [hand_over("opus"), "There."])
    s.claude.current.cloud.model, s.claude.current.cloud.opus_for_hard = "sonnet", False
    await s.say("Find the race condition")
    assert "claude-sonnet-5-6" in s.claude.calls[0]["arguments"]
    assert ClaudeCli.strongest.fget(s.claude) == "sonnet"
