"""A sentence is understood while it is still open whether it is over."""

import threading

import numpy as np
import pytest

from app.voice.engine import RATE, SpeechEngine
from app.voice.listener import LEAD, WINDOW, Listener, VoicePrint

USER = np.array([1.0, 0.0])


class Detector:
    """Speech is where the sound is loud. A sentence ends after `pause` seconds."""

    def __init__(self, pause):
        self._pause, self._at, self._start, self._loud = int(pause * RATE), 0, None, 0
        self._found = []

    def accept_waveform(self, window):
        if np.abs(window).max() > 0.1:
            self._start = self._at if self._start is None else self._start
            self._loud = self._at + WINDOW
        self._at += WINDOW
        if self._start is not None and self._at - self._loud >= self._pause:
            samples = np.zeros(self._loud - self._start, dtype=np.float32)
            self._found.append(type("S", (), {"start": self._start, "samples": samples}))
            self._start = None

    def is_speech_detected(self):
        return self._start is not None

    def empty(self):
        return not self._found

    @property
    def front(self):
        return self._found[0]

    def pop(self):
        self._found.pop(0).samples = ()  # as the real one does


@pytest.fixture
def heard(tmp_path):
    """Feeds sound in small pieces and notes how much of each was understood."""
    engine = SpeechEngine(tmp_path)
    engine.log, engine.said = [], "Open Steam."
    engine.detector = lambda pause=0.7: Detector(pause)
    engine.voice_print = lambda samples: USER

    def transcribe(samples, quick=False):
        engine.log.append((len(samples), threading.current_thread().name.startswith("early")))
        return engine.said

    engine.transcribe = transcribe
    listener = Listener(engine, VoicePrint(tmp_path / "print.json"), early=True)

    def feed(*seconds):
        found = []
        for number, length in enumerate(seconds):  # speech, pause, speech, …
            sound = np.full(int(length * RATE), 0 if number % 2 else 9000, dtype="<i2").tobytes()
            for start in range(0, len(sound), 3200):
                found += listener.feed(sound[start : start + 3200])
                listener._early._worker.submit(int).result()  # as if there were enough time
        return found

    yield engine, listener, feed
    listener.close()


def test_the_work_is_done_during_the_pause_and_only_once(heard):
    engine, _, feed = heard
    assert feed(2, 0.5) == []
    assert len(engine.log) == 1 and engine.log[0][1]
    [sentence] = feed(0, 0.5)
    assert len(engine.log) == 1
    assert sentence.text == "Open Steam." and sentence.vector is USER


def test_what_was_begun_is_thrown_away_if_the_user_goes_on(heard):
    engine, _, feed = heard
    [sentence] = feed(1, 0.4, 1, 1)
    assert sentence.seconds == pytest.approx(2.4, abs=0.1)
    (first, _), (whole, early) = engine.log
    assert early and whole > first + RATE
    assert whole <= 2.4 * RATE + LEAD + 2 * WINDOW


def test_a_sentence_without_an_end_is_understood_in_the_usual_way(heard):
    engine, _, feed = heard
    engine.said = "Open the"
    [sentence] = feed(2, 1)
    assert sentence.text == "Open the" and [early for _, early in engine.log] == [True, False]


def test_an_answer_to_a_question_that_came_meanwhile_is_heard_again(heard):
    engine, listener, feed = heard
    feed(1, 0.5)
    listener.asking = True
    [sentence] = feed(0, 0.5)
    assert sentence.text == "Open Steam." and not engine.log[1][1]


def test_the_large_model_does_not_begin_when_the_user_went_on(tmp_path):
    engine, used = SpeechEngine(tmp_path), []
    engine.hear = lambda samples, quick: used.append("heard") or ("A.", "A.")
    engine.voice_print = lambda samples: used.append("voice") or USER
    sound = np.zeros(RATE, dtype=np.float32)
    assert engine.early(sound, sound, False, lambda: True) is None and used == []
    assert engine.early(sound, sound, False, lambda: False)[0] == "A."
    assert engine._stale is None


def test_two_sentences_do_not_get_each_others_text(heard):
    engine, _, feed = heard
    [one] = feed(2, 1)
    engine.said = "And now the other one."
    [two] = feed(2, 1)
    assert (one.text, two.text) == ("Open Steam.", "And now the other one.")
    assert len(engine.log) == 2 and two.start > one.start


def test_a_quiet_sentence_after_a_loud_noise_is_not_taken_for_silence(tmp_path):
    engine, given = SpeechEngine(tmp_path), []
    detector = Detector(0.7)
    engine.detector = lambda pause=0.7: detector
    engine.transcribe, engine.voice_print = lambda *given: "", lambda samples: USER
    listener = Listener(engine, VoicePrint(tmp_path / "print.json"))
    inner = detector.accept_waveform
    detector.accept_waveform = lambda window: given.append(np.abs(window).max()) or inner(window)
    detector.is_speech_detected = lambda: detector.talking
    detector.talking = False

    def hear(seconds, level):
        given.clear()
        listener.feed(np.full(int(seconds * RATE), level * 32767, dtype="<i2").tobytes())
        return given[-1]

    hear(0.1, 0.9)  # a door
    hear(3, 0)
    assert hear(0.3, 0.02) == pytest.approx(0.3, rel=0.05)  # as loud as any other speech
    # While somebody speaks, a pause does not make the room louder.
    hear(0.5, 0.2)
    detector.talking = True
    assert hear(1, 0.004) < 0.02
