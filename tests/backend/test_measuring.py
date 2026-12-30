"""The tool that measures hearing (tools/hearing.py): its counting, and what it is given."""

import json
import sys

import numpy as np
import pytest

from app.config import EXPECTED_WORDS, PROJECT_ROOT, VoiceSettings

sys.path.insert(0, str(PROJECT_ROOT / "tools"))
import hearing  # noqa: E402

DATA = PROJECT_ROOT / "tools" / "hearing"
RECORDINGS = json.loads((DATA / "recordings.json").read_text("utf-8"))
SENTENCES = json.loads((DATA / "sentences.json").read_text("utf-8"))


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("It's 1,250, OK?", "its one thousand two hundred fifty okay"),
        ("In 1984 and 2015", "in nineteen eighty four and twenty fifteen"),
        ("Uh, 20 per-cent of 3", "twenty per cent of three"),
        ("Restart the fast API, please", "restart the fastapi please"),
    ],
)
def test_the_same_words_count_as_the_same(text, words):
    assert hearing.plain(text, ("FastAPI",)) == words.split()


def test_wrong_words_are_counted():
    count = hearing.wrong_words
    assert count(["open", "the", "door"], ["open", "a", "door", "now"]) == 2
    assert count(["stop"], []) == count([], ["stop"]) == 1
    assert hearing.said("VS Code", "in VSCode now") and not hearing.said("Steam", "a steamer")


def test_a_difference_comes_with_its_range():
    change, low, high = hearing.difference([1, 0, 1, 0] * 20, [0] * 80, [10] * 80)
    assert change == pytest.approx(-5) and low < -5 < high < 0


def test_packed_sound_is_unpacked():
    # "abcd" as it is, then ten letters from four before, then two from six before.
    assert (
        hearing.unsnap(b"\x0cabcd" + b"\x26\x04\x00" + b"\x06\x06\x00")
        == b"abcdabcdabcdabcd"[:14] + b"ab"
    )
    assert hearing.unsnap(b"\xf0\x3c" + b"x" * 61) == b"x" * 61


def test_another_rate_keeps_the_sound_and_its_length():
    seconds = np.arange(44_100) / 44_100
    low, high = (np.sin(2 * np.pi * hertz * seconds) for hertz in (440, 12_000))
    found = hearing.at_rate(low + high, 44_100)
    wanted = np.sin(2 * np.pi * 440 * np.arange(16_000) / 16_000)
    assert len(found) == 16_000
    assert np.abs(found - wanted)[800:-800].max() < 0.01  # the high tone is gone, not folded back


def test_nobody_speaks_in_both_parts_and_every_recording_is_pinned():
    speakers = {part: set() for part in ("tune", "check")}
    for clip in RECORDINGS["clips"]:
        speakers[clip["part"]].add(clip["speaker"])
        assert len(clip["sha256"]) == 64 and clip["source"] in RECORDINGS["sources"]
    assert all(speakers.values()) and not speakers["tune"] & speakers["check"]
    for source in RECORDINGS["sources"].values():
        assert source["licence"] in ("Apache-2.0", "CC BY 4.0") and source["about"]


def test_the_sentences_have_their_names_and_the_ordinary_ones_none():
    for part, kinds in SENTENCES["parts"].items():
        known = [*EXPECTED_WORDS, *SENTENCES["own_words"][part], *SENTENCES["programs"]]
        # What the settings would take: at most 40 words.
        VoiceSettings(words=[*EXPECTED_WORDS, *RECORDINGS["own_words"][part]])
        for text, *names in kinds["names"]:
            assert names and all(hearing.said(name, text) and name in known for name in names), text
        for [text] in kinds["ordinary"]:
            # "The green shot glass" only sounds like Greenshot, which is what it is there for.
            assert not [name for name in known if len(name) > 8 and name.lower() in text.lower()]
