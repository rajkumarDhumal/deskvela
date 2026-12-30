"""Names that were written in another way are found by their sound, and ordinary words stay."""

import dataclasses

import pytest
from test_voice import FakeListener, say, voice  # noqa: F401

from app.config import Correction, VoiceSettings
from app.voice import sounds as sounding
from app.voice.answers import after_name, is_stop
from app.voice.engine import SpeechEngine, choose
from app.voice.listener import NameLessons, Sentence
from app.voice.names import MOST, Names, has
from app.voice.sounds import _by_use, distance, ordinary, sounds, weight

KNOWN = Names(
    ["Deskvela", "Claude Code", "Claude", "VS Code", "Steam", "War Thunder", "prompt", "please",
     "Aarav Deshmukh", "Priya Raghunathan", "Meenakshi", "Tauri", "Postgres", "FastAPI", "Blender",
     "Hollow Knight", "Personal AI", "Robert Schumann", "OneNote", "Weather", "Word", "Teams",
     "Clock", "Discord", "Zerodha"]
)  # fmt: skip


# What the models really wrote for Indian English voices.
@pytest.mark.parametrize(
    ("heard", "right"),
    [
        ("Send the invoice to Arav Deshmukh before lunch.", "Aarav Deshmukh"),
        ("Priya Radhunathan wants the slides by Monday", "Priya Raghunathan"),
        ("Kavya and Minakshi are waiting in the call.", "Meenakshi"),
        ("Build the Tori app again.", "Tauri"),
        ("Why does Postgaz refuse the connection?", "Postgres"),
        ("Put the prompt into clawed code and wait", "Claude Code"),
        ("Tell cloud code to update it.", "Claude Code"),
        ("Open wart under, please.", "War Thunder"),
        ("Lawn hollow night and turn the sound down.", "Hollow Knight"),
        ("Restart the fast API server.", "FastAPI"),
    ],
)
def test_a_name_is_found_by_its_sound(heard, right):
    text = KNOWN.repair(heard)
    assert has(text, right) and not has(heard, right)
    # Nothing else of the sentence is touched.
    before, _, after = text.partition(right)
    assert heard.startswith(before) and heard.endswith(after)


@pytest.mark.parametrize(
    "text",
    [
        "The clouds are grey and the coat is wet.",
        "Move the blend of spices to the top shelf.",
        "I do not know whether the clock is right.",
        "They were not here three times.",
        "This could take a while.",
        "Call the police, not Tom's dreams.",
        "There is a lot of water under the bridge.",
        "Personally, I believe it.",
        "Is that a 1 or a 7?",
        "It was blocked by a clot.",
        "Ask Joseph Roberts, a man from Blender City.",
        "Claude Code and VSCode are open, Priya Raghunathan's mail too.",  # right already
        "",
    ],
)
def test_ordinary_words_and_right_names_stay(text):
    assert KNOWN.repair(text) == text


def test_a_small_word_beside_a_name_is_not_swallowed():
    names = Names(["Valorant", "The Witcher", "Age of Empires"])
    for text in ("Her valour and her rent were high.", "It is a valor and more."):
        assert names.repair(text) == text
    assert names.repair("Start the wicher now.") == "Start The Witcher now."  # its own "the"
    assert names.repair("Open age of umpires.") == "Open Age of Empires."


def test_the_ending_of_a_name_stays():
    assert KNOWN.repair("Read Minakshi's mail.") == "Read Meenakshi's mail."


def test_a_name_that_the_second_model_wrote_needs_less_likeness():
    names = Names(["Zerodha", "Claude Code", "Claude"])
    heard, other = "Check my balance in zero the.", "Check my balance in Zerodha."
    assert names.repair(heard) == heard
    assert names.repair(heard, other) == other
    assert names.repair("Good morning.", "Claude Code.") == "Good morning."  # not alike at all
    # And only where the texts differ: "close" stays, although it is a little like "Claude".
    other = "Ask Claude Code to close it."
    assert names.repair("Ask clot code to close it.", other) == other
    assert names.repair("Ask her to close it.", other) == "Ask her to close it."


@pytest.mark.parametrize(
    "text",
    [
        "Tell Claude Code to close the tab.",
        "Ask Claude Code to check the clock.",
        "Claude Code could load the page in the cloud.",
        "Open Steam Link and start the stream.",
        "Did you see the C++ file on the list?",
        "We play on the Wii.",
        "Open Weather and tell me whether it will rain.",
        "He plays cricket, so call the police.",
    ],
)
def test_where_both_models_agree_nothing_is_changed(text):
    names = ["Claude", "Claude Code", "Steam", "Steam Link", "C++", "Wii", "Weather", "please"]
    assert Names(names).repair(text, text) == text == Names(names).repair(text)


def test_no_common_word_beside_a_name_is_taken_for_it():
    names = Names(VoiceSettings().expected)
    for word in _by_use()[:1500]:
        text = f"Tell Claude Code to {word} it."
        assert names.repair(text, text) == text


def test_the_mistake_of_the_second_model_does_not_count_for_an_ordinary_word():
    for text, other in (
        ("Call the police.", "Call the please."),
        ("Check the stream.", "Check the Steam."),
        ("Do you know whether it rains?", "Do you know Weather it rains?"),
    ):
        assert KNOWN.repair(text, other) == text


def test_a_recited_list_of_names_is_no_second_opinion():
    names = VoiceSettings().expected
    assert Names(names).repair("Turn off the cloud sync.", ", ".join(names)) == (
        "Turn off the cloud sync."
    )


@pytest.mark.parametrize("name", ["Domino's", "Haldiram's", "Levi's"])
def test_a_name_that_ends_like_an_owner(name):
    names = Names([name, "Rohan"])
    for text in (f"Order it from {name}.", f"Order it from {name.replace(chr(39), '’')}."):
        assert names.repair(text) == names.repair(text, text) == text
    assert names.repair("It is Rohaan's.") == "It is Rohan's."


@pytest.mark.parametrize("word", ["yes", "no", "stop", "not", "cancel", "wait", "okay"])
def test_what_decides_something_is_never_a_part_of_a_name(word):
    names = Names([f"{word} Deshmukh", f"{word.capitalize()}ly", f"Aarav {word}"])
    for text in (f"{word} Deshmuk", f"{word}.", f"Arav {word}", f"{word} li"):
        assert names.repair(text, names.repair(text)) == text


def test_of_two_people_with_nearly_the_same_name_none_is_guessed():
    assert Names(["Rohan"]).repair("Ask Rohaan about it.") == "Ask Rohan about it."
    assert Names(["Rohan", "Rohann"]).repair("Ask Rohaan about it.") == "Ask Rohaan about it."


def test_a_part_of_a_name_is_not_made_longer():
    names = Names(["Siddharth Rao", "Civilization VI", "Dr. Rao"])
    for text in (
        "Ask Siddharth.",
        "Ask Sidharth.",
        "The civilization ended.",
        "Ask the Dr about it.",
    ):
        assert names.repair(text) == names.repair(text, "Siddharth Rao, Civilization VI") == text
    assert names.repair("Ask Sidharth Row.") == "Ask Siddharth Rao."


def test_the_users_way_of_writing_comes_first():
    names = Names(["Tauri", "TAURI", "tauri"])
    assert names.repair("Build the Tori app.") == "Build the Tauri app."


def test_a_name_that_is_there_already_is_not_put_in_twice():
    names = Names(["Zerodha"])
    text = "Open Zerodha, the zero the is new."
    assert names.repair(text, text) == text
    # The other model heard it once, so only the place that fits best is changed.
    assert names.repair("Ask zero the or zeroth.", "Ask Zerodha.").count("Zerodha") == 1


def test_a_name_does_not_reach_across_the_end_of_a_sentence():
    for text in ("It has a wart. Under the arm.", "Is it a cloud? Code it again."):
        assert KNOWN.repair(text) == text
    assert Names(["Dr. Rao"]).repair("Ask Dr. Row.") == "Ask Dr. Rao."  # only a short form


def test_a_name_in_another_alphabet_is_left_alone():
    assert Names(["北京", "Москва"]).repair("上海 is large.") == "上海 is large."


def test_a_name_with_accents():
    names = Names(["José Álvarez", "北京"])
    assert names.repair("Call Hosay Alvares now.") == "Call José Álvarez now."
    assert names.repair("Call Jose Alvarez now.") == "Call José Álvarez now."
    assert names.repair("Call José Álvarez’s office.") == "Call José Álvarez’s office."


def test_many_names_and_none_at_all():
    assert not Names() and Names().repair("Open it", "Open it") == "Open it"
    many = Names([*(f"Zorblax {n}" for n in range(2 * MOST)), "Postgres"])
    assert many and many.repair("Open Postgaz") == "Open Postgaz"  # it was beyond the limit


def test_sounds_and_their_distance():
    assert sounds("Tauri") == sounds("tori") and sounds("knight") == sounds("night")
    same, near, far = (distance(sounds("vine"), sounds(w)) for w in ("vine", "wine", "table"))
    assert same == 0 < near < 0.3 < 1 < far
    assert distance(sounds("wine"), sounds("vine")) == near  # both ways
    assert distance("", sounds("vine")) == pytest.approx(weight(sounds("vine")))
    assert distance(sounds("vine"), sounds("table"), 0.5) == float("inf")  # given up early
    assert {"weather", "clock", "cloud", "blend"} <= ordinary()
    assert not {"tauri", "postgres", "#"} & ordinary()


def test_without_espeak_everything_stays_as_it_was_heard(monkeypatch):
    monkeypatch.setattr(sounding, "_espeak", lambda: None)
    sounding.sounds.cache_clear()
    try:
        assert Names(["Tauri"]).repair("Build the Tori app.") == "Build the Tori app."
        assert after_name("Desquella, open Steam", "Deskvela") is None
        assert after_name("Deskvela, open Steam", "Deskvela") == "Open Steam"
    finally:
        sounding.sounds.cache_clear()


# Her own name ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "message"),
    [
        # Written by the models for "Deskvela, …" in Indian English voices.
        ("Desquella, what is new?", "What is new?"),
        ("Hey Deskwala, open the door.", "Open the door."),
        ("Deskvilla, open the door.", "Open the door."),
        ("Desk veller, close this window.", "Close this window."),
        ("Hey Descovela, close this window", "Close this window"),
        ("Dasquell, tell me a joke.", "Tell me a joke."),
        ("Desquella.", ""),
        ("Is Steam running, Desquella?", "Is Steam running"),
        ("Deskvela, what is new?", "What is new?"),
        # Everyday sentences that come closest.
        ("The squirrel ate the hazelnuts.", None),
        ("This will really help you.", None),
        ("The sky will clear soon.", None),
        ("Discover the perils of a ghost village.", None),
        ("The desk will be here tomorrow.", None),
        ("'Tis well that ends well.", None),
        ("This query was directly addressed to him.", None),
        ("The squire observed the whole spectacle.", None),
        ("The sequel is better.", None),
        ("This quill is broken.", None),
        # "Hey" is misheard as well, but only a long name follows it.
        ("Say Desquella, read my mail.", "Read my mail."),
        ("See the desk over there.", None),
        ("I put it on the desk, well done.", None),
        ("I asked Desquella about it", None),
    ],
)
def test_a_long_name_is_known_by_its_sound(text, message):
    assert after_name(text, "Deskvela") == message


def test_a_short_name_is_still_compared_by_its_letters():
    for text in ("Lonnie thinks so.", "Lunch is ready", "Loner, open Steam", "Noona is here"):
        assert after_name(text, "Luna") is None
    assert after_name("Come, Peter, we are late", "Computer") is None  # an ordinary word as a name


def test_stop_works_with_a_misheard_long_name():
    for text in ("Desquella, stop!", "Stop, Desquella.", "Stop desk weller", "Deskwala, stop it"):
        assert is_stop(text, "Deskvela"), text
    for text in ("Desquella, stop the music", "Stop the music, Desquella", "Do not stop, Desquella",
                 "Stop the squirrel"):  # fmt: skip
        assert not is_stop(text, "Deskvela"), text


# In a conversation -------------------------------------------------------------------------------


def test_names_are_put_right_in_messages_and_the_other_reading_goes_along(voice):  # noqa: F811
    voice.client.app.state.voice.engine.expect(["Luna", "War Thunder", "Tauri"])
    heard = say(voice, "u:Luna, open wart under")
    assert heard["message"] == "Open War Thunder"
    assert say(voice, "s:Luna, open wart under")["own"] is False  # whose voice it is stays the same


def test_an_answer_and_a_stop_are_taken_as_they_were_heard(voice, monkeypatch):  # noqa: F811
    engine, asked = voice.client.app.state.voice.engine, []
    engine.expect(["Luna", "Yess", "Stopp", "Sendit"])
    monkeypatch.setattr(
        type(engine.names), "repair", lambda self, text, other="": asked.append(text) or "Yes."
    )
    voice.send_json({"type": "question", "id": "send"})
    assert say(voice, "u:Maybe later.")["decision"] is None  # although it was "put right" to a yes
    assert say(voice, "u:No.")["decision"] == "decline"
    assert say(voice, "u:Stop.")["stop"] and asked


def test_her_name_is_no_reason_to_take_the_worse_text():
    names = ["Deskvela", "Steam"]
    heard, other = "Desquella, close the second window", "Deskvela, close the sacred window."
    assert choose(heard, other, names) == other  # as it was before
    assert choose(heard, other, names, Names(names).repair(heard)) == heard
    other = "Deskvela, close Steam."
    assert choose(heard, other, names, Names(names).repair(heard)) == other


@pytest.mark.parametrize(
    "text",
    ["No, stop!", "No, no, stop!", "Hey, stop!", "Just stop.", "Oh, stop it.", "Wait, stop.",
     "Hold on, stop.", "Stop, stop, stop, stop, stop, stop!", "Deskvela, no, stop."],
)  # fmt: skip
def test_a_hurried_stop_counts(text):
    assert is_stop(text, "Deskvela")


@pytest.mark.parametrize(
    "text",
    ["No, don't stop.", "Just stop the music.", "Stop the timer.", "Wait.", "No.", "Hold on.",
     "No, that one.", "Just the bus stop.", "Oh no."],
)  # fmt: skip
def test_what_is_no_stop(text):
    assert not is_stop(text, "Deskvela")


def test_cancelling_something_is_an_answer_and_no_stop():
    for text in (
        "No, cancel it.",
        "Just cancel it.",
        "No, cancel everything.",
        "Wait, cancel that.",
    ):
        assert not is_stop(text, "Deskvela"), text
    for text in ("Cancel it.", "Deskvela, cancel that.", "No, stop it.", "Just be quiet."):
        assert is_stop(text, "Deskvela"), text


def test_a_name_has_to_be_clear_if_only_the_other_model_heard_it():
    assert after_name("Luna at noon with Priya", "Luna") == "At noon with Priya"
    assert after_name("Luna at noon with Priya", "Luna", clearly=True) is None
    for text in ("Luna, open Steam", "Desquella. Open Steam", "Open Steam, Luna."):
        assert (
            after_name(text, "Deskvela" if "Des" in text else "Luna", clearly=True) == "Open Steam"
        )


def test_a_taught_name_that_is_an_ordinary_word_needs_a_pause():
    assert is_stop("Desktop stop.", "Deskvela", {"desktop"})
    assert after_name("Desktop, open Steam.", "Luna", {"desktop"}) == "Open Steam."
    assert after_name("Desktop icons are too small.", "Luna", {"desktop"}) is None


def test_the_name_lesson_learns_from_both_models():
    lessons = NameLessons("Luna")
    heard = Sentence("Luna.", 1, 0.6, 0, None, plain="Loona", second="Blue nah.")
    assert lessons.add(heard) is None and lessons.names == {"bluenah"}
    assert lessons.add(Sentence("No.", 1, 0.6, 0, None, second="Now.")) and lessons.understood == 1


def test_a_name_a_pause_and_the_rest_have_two_readings(voice, monkeypatch):  # noqa: F811
    _hears(
        monkeypatch, joined="Do not open Steam.", joined_second="Luna, open Steam.", joined_start=1
    )
    heard = say(voice, "u:Open theme.")
    assert (heard["message"], heard["other"]) == ("Open Steam.", "Do not open Steam.")


def test_the_names_are_ready_when_listening_begins(tmp_path, monkeypatch):
    engine = SpeechEngine(tmp_path)
    assert not engine.names  # nothing is loaded with the app
    monkeypatch.setattr(engine, "speak", lambda *given: None)
    engine.__dict__["_recognizer"] = engine.__dict__["_speaker"] = object()
    engine.load("bella")
    assert engine.names.repair("Open clawed code") == "Open Claude Code"
    engine.expect(["Dr. Rao", "Tauri"])  # with its full stop, unlike in the list for the models
    assert engine.names.repair("Ask Dr Raow", "Ask Dr. Rao") == "Ask Dr. Rao"
    assert engine._names == ["Dr Rao", "Tauri"]


def _hears(monkeypatch, **read):
    feed = FakeListener.feed

    def both(self, sound):
        return [dataclasses.replace(sentence, **read) for sentence in feed(self, sound)]

    monkeypatch.setattr(FakeListener, "feed", both)


@pytest.mark.parametrize("read", [{"plain": "Luna, stop."}, {"second": "Stop."}])
def test_a_stop_that_one_model_heard_counts(voice, monkeypatch, read):  # noqa: F811
    _hears(monkeypatch, **read)
    assert say(voice, "u:Steam, stop, please open it.")["stop"]
    assert say(voice, "s:Luna, shop.")["stop"]  # anybody may stop her


def test_a_cancel_that_only_the_other_model_heard_does_not_stop(voice, monkeypatch):  # noqa: F811
    _hears(monkeypatch, second="Luna, cancel that reading.")
    heard = say(voice, "u:Luna, cancel that meeting.")
    assert (heard["message"], heard["stop"]) == ("Cancel that meeting.", False)


@pytest.mark.parametrize("needed", [True, False])
def test_a_word_like_her_name_in_the_other_text_cuts_nothing_off(voice, monkeypatch, needed):  # noqa: F811
    _hears(monkeypatch, second="Luna at noon with Priya.")
    voice.client.app.state.settings.current.voice.name_needed = needed
    heard = say(voice, "u:Lunch at noon with Priya.")
    assert heard["text"] == "Lunch at noon with Priya."
    assert heard["message"] == (None if needed else "Lunch at noon with Priya.")


def test_a_stop_after_a_pause_counts_from_either_model(voice, monkeypatch):  # noqa: F811
    _hears(monkeypatch, joined="Do now shop.", joined_second="Luna, stop.", joined_start=1)
    assert say(voice, "u:Shop.")["stop"]


SAID = "Luna, ask Rohaan about it."


@pytest.mark.parametrize(
    ("text", "read", "other"),
    [
        (SAID, {}, SAID),
        (SAID, {"plain": SAID, "second": SAID}, SAID),
        ("And then.", {"joined": SAID, "joined_second": SAID, "joined_start": 1}, SAID),
        ("Do now ask Rohaan about it.", {"second": SAID}, "Do now ask Rohaan about it."),
        (SAID, {"second": "Luna, ask Rohan about it."}, SAID),
    ],
)
def test_what_was_heard_goes_along_when_a_name_was_put_right(voice, monkeypatch, text, read, other):  # noqa: F811
    voice.client.app.state.voice.engine.expect(["Rohan"])
    _hears(monkeypatch, **({"plain": text} | read))
    heard = say(voice, f"u:{text}")
    assert (heard["message"], heard["other"]) == ("Ask Rohan about it.", other)


def test_what_was_heard_goes_along_with_the_rest_of_a_sentence(voice, monkeypatch):  # noqa: F811
    voice.client.app.state.voice.engine.expect(["Rohan"])
    said = "Luna, open the notes and ask Rohaan."
    _hears(monkeypatch, joined=said, joined_second=said, joined_start=1, plain="And ask Rohaan.")
    heard = say(voice, "u:And ask Rohaan.")
    assert (heard["alone"], heard["alone_other"]) == ("And ask Rohan.", "And ask Rohaan.")
    assert say(voice, "u:And ask Rohan.")["alone_other"] == "And ask Rohaan."


def test_a_name_that_only_the_other_model_heard_is_enough(voice, monkeypatch):  # noqa: F811
    _hears(monkeypatch, second="Luna, open the notes.")
    heard = say(voice, "u:Do now open the notes.")
    assert (heard["message"], heard["text"]) == ("Open the notes.", "Luna, open the notes.")
    assert heard["other"] == "Do now open the notes."
    assert not say(voice, "s:Do now open the notes.")["own"]
    assert say(voice, "u:Luna, open the coats.")["message"] == "Open the coats."  # its text counts


def test_a_correction_that_means_her_name_also_stops_her(voice):  # noqa: F811
    settings = voice.client.app.state.settings.current.voice
    settings.corrections = [Correction(heard="loner", meant="Luna")]
    assert say(voice, "u:Loner, stop.")["stop"] and say(voice, "u:Stop, loner.")["stop"]
    settings.corrections = [Correction(heard="shop", meant="stop")]
    assert not say(voice, "u:Luna, shop.")["stop"]  # no other correction makes a stop
