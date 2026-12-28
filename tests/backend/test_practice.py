import json

from test_handover import Setup

from app.voice.practice import Practice, differences


def test_what_came_out_wrong():
    said = "Send this prompt to Claude Code and tell me when it is finished."
    heard = "Send this prompt to cloud coat and tell me when it is finished"
    assert differences(said, heard) == [("cloud coat", "claude code")]
    assert differences("You do that.", "Yurudat") == [("yurudat", "You do that.")]
    assert differences("Add this as a good one", "Artist a good one") == [("artist", "add this as")]
    assert differences("Go back.", "go back") == differences("Go back.", "") == []


def test_only_what_fits_is_told_and_it_stays(tmp_path):
    practice = Practice(tmp_path / "practice.json")
    assert practice.told("Yurudat") == ""
    assert (
        practice.learn([("You do that.", ["Yurudat", "You do that."]), ("Go back.", ["Go back."])])
        == 1
    )
    for one in (practice, Practice(tmp_path / "practice.json")):
        assert "“You do that.” was written as “yurudat”" in one.told("Yuru dat.", "")
        assert one.told("What is the weather like today?", "Open Steam") == ""
        assert one.told("", "") == ""
    practice.learn([("Send it now.", ["Sounded now"])])
    assert practice.told("yurudat") == ""  # the newest practice counts


def test_a_part_of_a_longer_message_fits(tmp_path):
    practice = Practice(tmp_path / "practice.json")
    practice.learn([("Is War Thunder still running in the background?",
                     ["Is water under still running in the background?"])])  # fmt: skip
    assert "“war thunder” was written as “water under”" in practice.told(
        "Can you please close water under now"
    )
    assert practice.told("the water under the bridge") != ""  # she decides what is meant
    assert practice.told("waterfall undertaking") == ""


def test_a_broken_file_is_no_problem(tmp_path):
    file = tmp_path / "practice.json"
    for text in ("{", json.dumps([["one"]]), json.dumps(5)):
        file.write_text(text, "utf-8")
        assert Practice(file).told("one") == ""


def test_the_model_sees_it_only_with_spoken_messages(tmp_path):
    s = Setup(tmp_path, [])
    s.chat.practised = lambda *texts: f" Practised: {texts[0]}."

    def newest(**more):
        return s.chat.plan(None, "Yurudat", None, None, **more).request.messages[-1].content

    assert "Practised: Yurudat.]" in newest(spoken="")
    assert "Practised" not in newest()
