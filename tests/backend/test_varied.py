from test_handover import Setup

from app.varied import told


def test_what_is_said_again_and_again_is_named():
    note = told(["Fine, handsome. 😏", "Sent.", "Loud and clear. 😏", "Okay, handsome, done."])
    assert "“😏”" in note and "“handsome”" in note


def test_once_is_fine_and_words_in_a_sentence_do_not_count():
    assert told([]) == ""
    assert told(["Fair, trouble. 😏", "Sent."]) == ""
    assert told(["That is no trouble at all.", "The trouble is the cable.", "I love it."]) == ""


def test_what_is_long_past_is_forgotten():
    assert told(["Hey, pal. 😏"] * 2 + ["Done."] * 6) == ""
    assert told(["Hey, pal. 😏"] * 2 + ["", " "] * 6) != ""  # steps without words do not count


async def test_the_note_is_below_the_newest_message(tmp_path):
    s = Setup(tmp_path, ["Hi there, handsome. 😏", "Done, handsome. 😏", "Third"])
    await s.say("Hello")
    conversation = s.chat.conversations()[0]["id"]
    assert (
        "several times"
        not in s.chat.plan(conversation, "One", None, None).request.messages[-1].content
    )
    await s.say("Again", conversation)
    asked = s.chat.plan(conversation, "Two", None, None).request.messages[-1].content
    assert asked.startswith("Two\n\n[Added by the app") and "“handsome”" in asked
