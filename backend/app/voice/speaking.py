"""The voices, and what makes the speech of each of them sound even.

Another one needs an entry in `VOICES` and its file in config/runtime.json. A new kind of model
needs a class with `say` in `KINDS`, too.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import numpy as np

from app.voice.kokoro import RATE as KOKORO_RATE
from app.voice.kokoro import Kokoro, her_name

THREADS = max(2, (os.cpu_count() or 4) // 2)
_SUPERTONIC_STEPS = 5  # more sounds slightly better and takes longer
_LOUDNESS = 0.09  # of every sentence, or some are clearly quieter than others
_LOUDEST = 0.95
_BEFORE, _AFTER = 0.02, 0.1  # seconds of silence kept. The interface makes the pauses
# Of the loudest. Higher, it cuts off the breath and the "s" at the end of a sentence.
_SILENT = 0.004
_FADE_IN, _FADE_OUT = 0.005, 0.04  # seconds


class Voice(NamedTuple):
    name: str
    about: str
    kind: str  # see KINDS
    part: str  # in config/runtime.json
    number: int = 0  # for models with several voices
    pace: float = 1.0  # evens out how fast the models speak by themselves
    noise: float = 0.667  # Piper: how much the sound varies. Low is flat, high is hoarse
    rhythm: float = 0.8  # Piper: how much the length of the sounds varies
    slow: bool = False  # it takes about two thirds of the time that it speaks


# The user wants only female voices. The first installed one is used if the chosen one is missing.
VOICES = {
    "bella": Voice("Bella", "Kokoro", "kokoro", "speak_kokoro", 2, 0.92, slow=True),
    "heart": Voice("Heart", "Kokoro", "kokoro", "speak_kokoro", 3, 0.9, slow=True),
    "grace": Voice("Grace", "Piper, high quality", "piper", "speak_grace", pace=0.84),
    "hannah": Voice("Hannah", "Piper", "piper", "speak_hannah", pace=0.8),
    "amy": Voice("Amy", "Piper", "piper", "speak_amy"),
    "ava": Voice("Ava", "Supertonic", "supertonic", "speak", 0),
    "emma": Voice("Emma", "Supertonic", "supertonic", "speak", 1),
    "maya": Voice("Maya", "Supertonic", "supertonic", "speak", 2),
    "zoe": Voice("Zoe", "Supertonic", "supertonic", "speak", 3),
    "clara": Voice("Clara", "Supertonic", "supertonic", "speak", 4),
}


class Speech(Protocol):
    def __init__(self, folder: Path) -> None: ...

    def say(self, text: str, voice: Voice, speed: float) -> tuple[np.ndarray, int]:
        """The sound, and how many samples a second has."""


class Supertonic:
    def __init__(self, folder: Path) -> None:
        import sherpa_onnx

        models = ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
        model = sherpa_onnx.OfflineTtsSupertonicModelConfig(
            **{name: str(folder / f"{name}.int8.onnx") for name in models},
            tts_json=str(folder / "tts.json"),
            unicode_indexer=str(folder / "unicode_indexer.bin"),
            voice_style=str(folder / "voice.bin"),
        )
        config = sherpa_onnx.OfflineTtsModelConfig(supertonic=model, num_threads=THREADS)
        self._model = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=config))

    def say(self, text: str, voice: Voice, speed: float) -> tuple[np.ndarray, int]:
        import sherpa_onnx

        options = sherpa_onnx.GenerationConfig()
        options.sid, options.speed, options.num_steps = voice.number, speed, _SUPERTONIC_STEPS
        options.extra = {"lang": "en"}
        audio = self._model.generate(text, options)
        return np.array(audio.samples, dtype=np.float32), audio.sample_rate


class Piper:
    """Gets one sentence at a time, because one that ends in the middle of its input loses its
    melody."""

    def __init__(self, folder: Path) -> None:
        import onnxruntime
        from piper_tts.config import PiperConfig
        from piper_tts.voice import PiperVoice

        onnxruntime.disable_telemetry_events()
        [model] = folder.glob("*.onnx")
        config = json.loads(Path(f"{model}.json").read_text("utf-8"))
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = 2, 1
        # Otherwise it keeps the memory of its longest sentence: 240 to 360 MB instead of 90.
        options.enable_cpu_mem_arena = options.enable_mem_pattern = False
        session = onnxruntime.InferenceSession(
            str(model), options, providers=["CPUExecutionProvider"]
        )
        self._voice: Any = PiperVoice(config=PiperConfig.from_dict(config), session=session)

    def say(self, text: str, voice: Voice, speed: float) -> tuple[np.ndarray, int]:
        from piper_tts.config import SynthesisConfig

        options = SynthesisConfig(
            length_scale=1 / speed, noise_scale=voice.noise, noise_w_scale=voice.rhythm
        )

        def one(sentence: str) -> np.ndarray:
            sounds = []
            for part in filter(None, self._voice.phonemize(sentence)):
                numbers = self._voice.phonemes_to_ids(list(her_name("".join(part))))
                sounds.append(self._voice.phoneme_ids_to_audio(numbers, options))
            return np.concatenate(sounds) if sounds else np.zeros(0, dtype=np.float32)

        rate = self._voice.config.sample_rate
        return joined(text, one, rate), rate


class KokoroVoice:
    def __init__(self, folder: Path) -> None:
        self._model = Kokoro(folder)

    def say(self, text: str, voice: Voice, speed: float) -> tuple[np.ndarray, int]:
        def one(sentence: str) -> np.ndarray:
            return self._model.one(sentence, voice.number, speed)

        return joined(text, one, KOKORO_RATE), KOKORO_RATE


def joined(text: str, one: Callable[[str], np.ndarray], rate: int) -> np.ndarray:
    """Sentence by sentence, with the same pauses that the interface makes."""
    sounds, pause = [], 0.0
    for sentence in sentences(text):
        sound = one(sentence)
        if not len(sound):
            continue
        if pause:
            sounds.append(np.zeros(int(pause * rate), dtype=np.float32))
        sounds.append(even(sound, rate))
        pause = pause_after(sentence)
    return np.concatenate(sounds) if sounds else np.zeros(1, dtype=np.float32)


KINDS: dict[str, type[Speech]] = {
    "piper": Piper,
    "kokoro": KokoroVoice,
    "supertonic": Supertonic,
}


def sentences(text: str) -> list[str]:
    """Each with a sign at its end, because without one the voice stays up in the air."""
    parts = re.split(r"(?:(?<=[.!?…])|(?<=[.!?][)\]']))\s+(?![a-z])", text.strip())
    return [part if re.search(r"[.!?…:;,][)\]']*$", part) else f"{part}." for part in parts if part]


def pause_after(sentence: str) -> float:
    """In seconds. The same numbers are in frontend/src/voice.ts."""
    end = sentence.rstrip(")]' ")[-1:]
    return {"?": 0.42, ":": 0.28, ",": 0.18, ";": 0.25}.get(end, 0.34)


def even(sound: np.ndarray, rate: int) -> np.ndarray:
    """The same loudness for every sentence, and no silence around it that differs each time."""
    loud = np.abs(sound)
    heard = np.flatnonzero(loud > _SILENT * loud.max(initial=0))
    if not len(heard) or loud.max() < 1e-4:
        return sound
    start = max(0, heard[0] - int(_BEFORE * rate))
    sound = sound[start : heard[-1] + int(_AFTER * rate)].copy()
    spoken = sound[np.abs(sound) > 0.05 * loud.max()]
    gain = _LOUDNESS / float(np.sqrt(np.mean(spoken**2)))
    sound *= min(gain, _LOUDEST / float(loud.max()))
    # Or the cut can be heard as a click, and the end as if somebody had stopped a tape.
    begin, end = (min(len(sound) // 2, int(fade * rate)) for fade in (_FADE_IN, _FADE_OUT))
    sound[:begin] *= np.linspace(0, 1, begin, dtype=np.float32)
    sound[len(sound) - end :] *= np.linspace(1, 0, end, dtype=np.float32)
    return sound
