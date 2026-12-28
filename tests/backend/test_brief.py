"""Around a prompt that is typed or sent there are almost no words, whatever the model writes."""

import pytest

from app.brief import ON_THE_WAY, brief, only
from app.chat import Reply
from app.providers.base import TextDelta
from app.tools.runner import TOOLS

PROMPT = (
    "Make the text on the screen a little bigger. Fix the login button, which does nothing when "
    "it is clicked twice."
)


@pytest.mark.parametrize(
    ("said", "left"),
    [
        ("Sent. Claude Code will make the text bigger and fix the login button.", "Sent."),
        ("Sent! I'll let you know when it's finished.", "Sent!"),
        ("Here is the prompt I would send:", ""),
        ("It is in the queue, because Claude Code is busy.",) * 2,
        ("One. Two. Three.", "One. Two."),
    ],
)
def test_what_is_left(said, left):
    assert brief(said, PROMPT) == left


def test_other_things_are_kept_when_more_was_done():
    text = (
        "Steam is open.\n\nYou have three messages.\nThe first is from Priya. Login button fixed."
    )
    assert brief(text, PROMPT, None) == text.removesuffix(" Login button fixed.")


@pytest.fixture
def reply():
    events = []
    made = Reply(events.append, lambda *args, **more: "saved")
    made.events = events
    made.begin("chatgpt", "m", frozenset())
    return made


def step(state, said=None, tool="fill_in_page", id="a", prompt=PROMPT):
    told = {"id": id, "tool": tool, "state": state, "summary": "Fill in a box"}
    if not prompt:
        return told
    said = ("sent" if state == "done" else "") if said is None else said
    return told | {"prompt": {"text": prompt, "said": said}}


def text(reply):
    return "".join(reply._parts)


def finish(reply):
    return reply.end("complete")[0]


def test_nothing_is_said_before_and_only_sent_after(reply):
    reply.take(TextDelta("Good idea. I'll ask Claude Code to fix the login button and the text:"))
    reply.show_action(step("waiting"))
    assert {"type": "rewrite", "text": "Good idea."} in reply.events
    reply.show_action(step("running"))
    reply.show_action(step("done"))
    reply.take(TextDelta("I sent it. It asks for a bigger text on the screen "))
    reply.take(TextDelta("and a login button that works."))
    assert text(reply) == "Good idea."  # held back until it is known what is left
    assert finish(reply) == "Good idea.\n\nSent."


# What she really said on 27 December, although a custom instruction forbids it.
@pytest.mark.parametrize(
    ("said", "words"),
    [
        ("typed", "Got it, face only. I've swapped the text in the box, so have a look."),
        ("typed", "I added the ball-of-light bit to the prompt. It's still in the box, not sent."),
        ("typed", "Typed in the design chat. I took it as “hologram”, not Telegram. Say “send”."),
        ("sent", "Yep, it's sent. Claude is already replying in the design chat."),
        ("sent", "Sent! I asked for:\n- a bigger text\n- a login button that works"),
        ("sent", "It fixes the problem with the login button."),
        ("sent", ""),
    ],
)
def test_only_the_word_is_left(reply, said, words):
    reply.show_action(step("running", ""))
    reply.show_action(step("done", said))
    reply.take(TextDelta(words))
    assert finish(reply) == {"typed": "Typed.", "sent": "Sent."}[said]


def test_a_problem_is_added_but_only_one():
    words = "Sent. It wants a bigger text. The page shows an error: limit reached. It also failed."
    assert only(words, PROMPT, "sent") == "Sent. The page shows an error: limit reached."


def test_looking_at_the_page_before_or_after_changes_nothing(reply):
    reply.show_action(step("done", tool="read_page", id="b", prompt=""))
    reply.show_action(step("done", "typed"))
    reply.show_action(step("done", tool="look_at_screen", id="c", prompt=""))
    reply.take(TextDelta("The box now asks for a bigger text. Have a look. Anything else?"))
    assert finish(reply) == "Typed."
    assert set(TOOLS) >= ON_THE_WAY


def test_typed_and_then_sent_is_sent(reply):
    reply.show_action(step("done", "typed"))
    reply.take(TextDelta("Now I send the text for the login button."))
    reply.show_action(step("done", "sent", id="b"))
    reply.take(TextDelta("Done, it is on its way."))
    assert finish(reply) == "Sent."


def test_the_interface_does_not_get_the_mark(reply):
    reply.show_action(step("done"))
    assert reply.events == [{"type": "action", "action": step("done", prompt="")}]


@pytest.mark.parametrize("tool", ["open", "volume"])
def test_the_answer_about_other_work_is_kept(reply, tool):
    reply.show_action(step("done", tool=tool, id="b", prompt=""))
    reply.show_action(step("done"))
    reply.take(TextDelta("Steam is open. Sent. It asks for a login button and a bigger text."))
    assert finish(reply) == "Steam is open. Sent."


def test_a_declined_prompt_is_not_repeated(reply):
    reply.show_action(step("waiting"))
    reply.show_action(step("declined"))
    reply.take(TextDelta("The login button and the text on the screen."))
    assert finish(reply) == "Not sent."


def test_nothing_is_claimed_if_it_is_not_certain(reply):
    reply.show_action(step("done", ""))
    reply.take(TextDelta("Enter did nothing. The login button text is still in the box there."))
    assert finish(reply).startswith("Enter did nothing.")
    assert "Sent" not in finish(reply)


def test_a_failure_is_explained(reply):
    reply.show_action(step("waiting"))
    reply.show_action(step("failed"))
    reply.take(TextDelta("VS Code did not take it. It is minimized. Open it. Then say go on."))
    assert finish(reply).endswith("Then say go on.")


def test_ordinary_answers_are_left_alone(reply):
    reply.show_action(step("done", tool="open", prompt=""))
    reply.take(TextDelta("One. Two. Three. Four:"))
    assert finish(reply) == "One. Two. Three. Four:"
