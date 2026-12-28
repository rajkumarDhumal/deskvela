"""Which microphone understands the user better."""

import io
import os
import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from app.voice import compare
from app.voice.compare import ALL, SENTENCES, TEXTS, Comparison, Sample, word_errors
from app.voice.engine import RATE, SpeechEngine

ONE, OTHER = np.eye(256, dtype=np.float32)[:2]


def sample(wrong=0.0, text="Yes.", vector=ONE, level=0.05):
    return Sample(text, wrong, level, (vector,), 2.0)


def test_counts_wrong_missing_and_added_words():
    assert word_errors("Open Steam now.", "open steam, now") == 0
    assert word_errors("Open Steam now", "Open team now") == pytest.approx(1 / 3)
    assert word_errors("Open Steam now", "Open Steam") == pytest.approx(1 / 3)
    assert word_errors("Open", "Please do not open it") == 1  # never more than everything
    assert word_errors("Open Steam", "") == 1


def test_the_best_microphone_comes_first(tmp_path):
    many = range(len(SENTENCES))
    heard = {
        "Buds": {n: sample(0.5 if n < 6 else 0, "x") for n in many} | {len(TEXTS): sample()},
        "Laptop": {n: sample() for n in many},
    }
    first, second = Comparison(tmp_path, heard).results()
    assert (first["microphone"], first["understood"], first["of"]) == ("Laptop", 16, 16)
    assert (second["understood"], second["answers"], second["answers_of"]) == (10, 1, 1)
    assert second["misheard"][0] == {"wanted": SENTENCES[0].replace("{name}", "Deskvela"), "heard": "x"}
    assert first["enough"]


@pytest.fixture
def ready(client, monkeypatch):
    monkeypatch.setattr(SpeechEngine, "installed", True)
    monkeypatch.setattr(SpeechEngine, "load", lambda self, *chosen: None)
    monkeypatch.setattr(
        compare,
        "understand",
        lambda voice, wanted, sound: replace(
            sample(text=wanted, vector=ONE if sound[0] else OTHER),
            others=("Yurudat",) if wanted == "You do that." else (wanted,),
        ),
    )
    return client


def test_records_compares_learns_and_forgets(ready, auth):
    voice = ready.app.state.voice
    assert ready.post("/voice/compare", headers=auth).json()["sentences"][1:] == list(ALL)[1:]
    for number in range(len(ALL)):
        for microphone, sound in (("Buds (Bluetooth)", b"\1\0" * 80), ("Array", b"\0\0" * 80)):
            path = f"/voice/compare/{number}"
            answer = ready.post(
                path, params={"microphone": microphone}, content=sound, headers=auth
            )
            assert answer.status_code == 204
    files = sorted(voice.comparison.folder.rglob("*.wav"))
    assert len(files) == 2 * len(ALL) and files[-1].parent.name == "Buds-Bluetooth"
    found = ready.get("/voice/compare", headers=auth).json()
    assert [each["understood"] for each in found] == [26, 26]
    chosen = {"microphone": "Array"}
    assert ready.post("/voice/compare/use", json=chosen, headers=auth).status_code == 204
    assert voice.print.similarity(OTHER) == pytest.approx(1)
    assert "“You do that.”" in voice.practice.told("Yurudat")
    assert len(voice.print._answers) == 4  # the short answers are known at once
    assert ready.get("/voice", headers=auth).json()["recordings"]
    assert ready.delete("/voice/compare", headers=auth).status_code == 204
    assert not voice.comparison.folder.exists()


def test_refuses_what_is_no_recording(ready, auth):
    def put(number, sound, **more):
        path = f"/voice/compare/{number}"
        return ready.post(path, params=more, content=sound, headers=auth).status_code

    assert put(0, b"", microphone="a") == put(99, b"\0\0", microphone="a") == 422
    assert put(0, b"\0" * 3, microphone="a") == put(0, b"\0\0") == 422
    assert (
        ready.post("/voice/compare/use", json={"microphone": "x"}, headers=auth).status_code == 409
    )


def test_a_strange_name_of_a_microphone_stays_in_its_folder(tmp_path):
    comparison = Comparison(tmp_path / "samples")
    comparison.keep("..\\..\\evil/..", 0, b"\0\0")
    [file] = tmp_path.rglob("*.wav")
    assert file.parent.parent == tmp_path / "samples"


VOICES = Path(os.environ["LOCALAPPDATA"]) / "PersonalAI" / "voice"


@pytest.mark.skipif(not SpeechEngine(VOICES).installed, reason="needs the speech models")
def test_the_real_models_understand_a_recording(tmp_path):
    from app.voice.routes import VoiceService

    voice = VoiceService(VOICES, tmp_path)
    try:
        with wave.open(io.BytesIO(voice.engine.speak(SENTENCES[4], "bella", 1.0))) as said:
            sound = np.frombuffer(said.readframes(said.getnframes()), "<i2")
            at = np.arange(0, len(sound), said.getframerate() / RATE)
        heard = np.interp(at, np.arange(len(sound)), sound).astype("<i2").tobytes()
        found = compare.understand(voice, SENTENCES[4], b"\0\0" * (RATE // 2) + heard)
        assert found.wrong <= 0.2 and found.seconds > 1.5 and len(found.vectors) == 1
    finally:
        voice.engine.unload()
        voice.close()
