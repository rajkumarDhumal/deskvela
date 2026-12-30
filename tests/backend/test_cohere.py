"""The model that understands whole sentences best, and when it listens."""

import wave
from types import SimpleNamespace

import numpy as np
import pytest

from app.config import app_home
from app.voice import engine
from app.voice.cohere import Cohere, features, spelled
from app.voice.engine import PINS, RATE, SpeechEngine

GB = 1024**3


def test_the_sound_is_measured_as_the_makers_do_it():
    sound = (0.1 * np.sin(np.arange(517) * 0.07)).astype(np.float32)
    sound[0], sound[-1] = 0.7, -0.8
    seen = features(sound)
    assert seen.shape == (1, 128, 3) and seen.dtype == np.float32
    # From the test of sherpa-onnx for this model (CohereNemoFbank): 7 bands of each of 3 pieces.
    theirs = [
        [1.1415911, 1.1511884, 0.9894670, 0.9363831, 0.9005002, 0.8831466, 0.8763524],
        [-0.4205608, -0.4977490, 0.0207386, 0.1169465, 0.1757064, 0.2026597, 0.2129781],
        [-0.7210299, -0.6534393, -1.0102062, -1.0533295, -1.0762064, -1.0858063, -1.0893306],
    ]
    assert seen[0].T[:, [0, 10, 30, 60, 90, 110, 127]] == pytest.approx(np.array(theirs), abs=1e-4)


def test_without_any_sound_there_is_nothing_to_understand():
    assert features(np.zeros(RATE, dtype=np.float32)) is None
    assert features(np.ones(319, dtype=np.float32)) is None
    assert features(np.random.default_rng(1).normal(0, 0.01, RATE).astype(np.float32)) is not None


def test_tokens_become_text():
    pieces = ["<|x|>"] * 255 + ["<0xE2>", "<0x82>", "<0xAC>", "▁Open", "▁the", "▁door", "s", "."]
    assert spelled([2, 258, 259, 260, 261, 262], pieces) == "Open the doors."
    assert spelled([258, 255, 256, 257], pieces) == "Open€"
    assert spelled([258, 255], pieces) == "Open\ufffd"  # a sign that was cut off
    assert spelled([], pieces) == ""


class Session:
    """The encoder and the decoder: it writes what it is told to, one token after the other."""

    def __init__(self, tokens):
        self.tokens, self.given, self.asked = tokens, [], []

    def get_inputs(self):
        return [None, SimpleNamespace(shape=[4, "batch", 4, 1024, 128])]

    def run(self, _names, given):
        if "mel" in given:
            return [np.zeros((4, 1, 9, 8)), np.zeros((4, 1, 9, 8))]
        self.given.append(given["tokens"].tolist()[0])
        self.asked.append(int(given["offset"]))
        scores = np.zeros((1, len(self.given[-1]), 300), dtype=np.float32)
        scores[0, -1, self.tokens[min(len(self.given), len(self.tokens)) - 1]] = 1
        return scores, given["in_n_layer_self_k_cache"], given["in_n_layer_self_v_cache"]


@pytest.fixture
def model():
    made = object.__new__(Cohere)
    made._pieces = [f"<|{n}|>" for n in range(255)] + ["▁a", "▁b"]
    made._first, made._end = [9, 7, 4, 5, 8, 6], 3
    made._empty = np.zeros((4, 1, 4, 1024, 128), dtype=np.float32)
    made._encoder = made._decoder = Session([255, 256, 3])
    return made


SOUND = np.random.default_rng(1).normal(0, 0.1, RATE).astype(np.float32)


def test_it_writes_until_the_sentence_is_over(model):
    assert model.hear(SOUND) == "a b"
    assert model._decoder.given == [[9, 7, 4, 5, 8, 6], [255], [256]]
    assert model._decoder.asked == [0, 6, 7]


def test_it_never_writes_for_ever(model):
    model._decoder.tokens = [255]  # it repeats itself and finds no end
    assert len(model.hear(SOUND).split()) == 32
    assert len(model.hear(np.tile(SOUND, 5)).split()) == 60


def test_it_stops_when_the_user_goes_on(model):
    model._decoder.tokens = [255]
    assert model.hear(SOUND, lambda: len(model._decoder.given) >= 3) == ""
    assert len(model._decoder.given) == 3


# Which model listens -----------------------------------------------------------------------------


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """`ready.files` says what is installed, `ready.loaded` which models were loaded."""
    memory = SimpleNamespace(available=8 * GB)
    monkeypatch.setattr("app.voice.engine.psutil.virtual_memory", lambda: memory)
    made, loaded = SpeechEngine(tmp_path), []
    monkeypatch.setattr(SpeechEngine, "_recognizer", None)
    monkeypatch.setattr(SpeechEngine, "_speaker", None)
    monkeypatch.setattr(made, "speak", lambda *given: None)
    monkeypatch.setattr(made, "_load_exact", lambda: loaded.append("qwen"))
    monkeypatch.setattr(engine, "Cohere", lambda *given: loaded.append("cohere") or "small")
    monkeypatch.setattr(
        "sherpa_onnx.OfflineRecognizer.from_cohere_transcribe",
        lambda *files, **chosen: loaded.append("large") or "large",
    )

    def files(*parts):
        for part in parts:
            (tmp_path / PINS[part]["name"]).mkdir()

    def load(**chosen):
        made.load("bella", **chosen)

    return SimpleNamespace(engine=made, files=files, load=load, loaded=loaded, memory=memory,
                           folder=tmp_path)  # fmt: skip


def test_the_newer_model_comes_first(ready):
    ready.files("listen_exact", "listen_cohere")
    ready.load()
    assert ready.loaded == [] and ready.engine.exact_installed
    ready.load(precise=True)
    assert ready.loaded == ["cohere"] and ready.engine._is_best


def test_who_has_only_the_old_one_keeps_it(ready):
    ready.files("listen_exact")
    ready.load(precise=True)
    assert ready.loaded == ["qwen"] and ready.engine.exact_installed


def test_best_hearing_is_still_the_large_one(ready):
    ready.files("listen_cohere")
    assert not ready.engine.best_installed
    large = ready.folder / engine._BEST
    large.mkdir()
    (large / "encoder.int8.onnx").touch()
    assert ready.engine.best_installed
    ready.load(precise=True)
    assert ready.loaded == ["cohere"]
    for _ in range(2):  # switched on later, and loaded once
        ready.load(precise=True, best=True)
        assert ready.loaded == ["cohere", "large"] and ready.engine._exact == "large"
    ready.engine.unload()
    ready.memory.available = 4 * GB  # too little for the large one
    ready.load(precise=True, best=True)
    assert ready.loaded == ["cohere", "large", "cohere"] and ready.engine._exact == "small"


def test_too_little_memory_or_a_broken_file_leaves_the_others_listening(ready, monkeypatch):
    ready.files("listen_cohere")
    ready.memory.available = 2 * GB
    ready.load(precise=True)
    assert ready.loaded == [] and ready.engine._exact is None
    ready.memory.available = 8 * GB
    monkeypatch.setattr(engine, "Cohere", lambda *given: 1 / 0)
    ready.files("listen_exact")
    ready.load(precise=True)
    assert ready.loaded == ["qwen"]


def test_voice_works_without_the_new_files(tmp_path):
    for part in ("listen", "speaker", "activity", "speak_hannah"):
        (tmp_path / PINS[part]["name"]).mkdir()
    assert SpeechEngine(tmp_path).installed  # whoever did not run the setup again


def test_its_text_counts_and_the_other_one_goes_along(tmp_path, monkeypatch):
    class Small:
        def hear(self, sound, stale):
            assert not stale()
            return self.text

    made, small = SpeechEngine(tmp_path), Small()
    made._exact, made._is_best = small, True
    monkeypatch.setattr(engine, "_text", lambda *given: "What is the capital of Oxheke?")
    made.__dict__["_recognizer"] = SimpleNamespace(create_stream=lambda: None)
    small.text = "What is the capital of Oaxaca?"
    sound = np.zeros(2 * RATE, dtype=np.float32)
    assert made.hear(sound) == (small.text, "What is the capital of Oxheke?")
    assert made.second == "What is the capital of Oxheke?"
    assert made.hear(sound, quick=True)[0] == "What is the capital of Oxheke?"  # an answer
    small.text = ""  # it understood nothing
    assert made.hear(sound)[0] == "What is the capital of Oxheke?"


# The real model, if tools/setup_voice.ps1 has installed it.

FOLDER = app_home() / "voice" / PINS["listen_cohere"]["name"]
SENTENCE = "Appropriate use of blogs can empower students to become more analytical and critical."


@pytest.mark.skipif(not FOLDER.exists(), reason="the model is not installed")
def test_the_real_model_understands_its_makers_recording():
    """Also shows whether this processor calculates well enough with its small numbers."""
    with wave.open(str(FOLDER / "test_wavs" / "en_us-1852__row_000300.wav")) as file:
        sound = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(np.float32) / 32768
    model = Cohere(FOLDER, 4)
    assert model.hear(sound).startswith(SENTENCE)
    assert model.hear(np.zeros(RATE, dtype=np.float32)) == ""
    noise = np.random.default_rng(1).normal(0, 0.003, 2 * RATE).astype(np.float32)
    assert model.hear(noise) == ""  # it does not invent words
