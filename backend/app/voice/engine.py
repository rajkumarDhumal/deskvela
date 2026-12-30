"""The speech models. All run on the processor of this laptop."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
import wave
from collections.abc import Callable, Iterable
from functools import cached_property, partial
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from app.config import EXPECTED_WORDS, PROJECT_ROOT
from app.voice.answers import decides_something
from app.voice.cohere import Cohere
from app.voice.names import Names, has
from app.voice.speaking import KINDS, THREADS, VOICES, Speech, Voice, even

log = logging.getLogger(__name__)
RATE = 16_000
PINS = json.loads((PROJECT_ROOT / "config" / "runtime.json").read_text("utf-8"))["voice"]
# Names that the model should expect. Measured with artificial voices in noise: 14 of 18 sentences
# with names were right instead of 8, others stayed as they were, and each takes 0.25 seconds
# more. With a score of 3 it hears names that nobody said.
_NAME_SCORE = 2.0
_NAME_PATHS = 2
MOST_NAMES = 60

# The exact model is right about names far more often, but worse at single words, and it takes
# about a second. So the quick one always listens, and the exact one checks what is longer. Its
# text counts only if it brings a name that the quick one missed: on 40 recordings of Indian
# English it got 9 words in 100 wrong and the quick one 6 (in noise, 16 and 11).
# Names it is told, and at most how many if the user added words. 22 took twice as long as 11, and
# no more sentences were right.
_EXACT_NAMES, _MOST_EXACT_NAMES = 12, 24
_EXACT_FROM = 1.0  # seconds
# Cohere Transcribe 2 Nano comes first if it is installed (D138). It is better at ordinary words,
# too, so its whole text counts.
_COHERE_NEEDS = int(2.4 * 1024**3)  # bytes of free memory. It takes about half of that
# Cohere Transcribe: about half the errors of the others on recorded speech, but 3.6 GB of memory.
# Not part of the pins, because voice works without it.
_BEST = "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01"
_BEST_THREADS = max(2, min(6, (os.cpu_count() or 4) - 2))  # a tenth faster than with 4 of 8
_BEST_NEEDS = int(4.3 * 1024**3)
_EXACT_UP_TO = 10.0  # it takes half as long as the speech, on all of the processor
_EXACT_NEEDS = 3 * 1024**3  # bytes of free memory. It takes about half of that


def choose(plain: str, exact: str, names: Iterable[str], right: str = "") -> str:
    """The quick text, unless only the exact one has an expected name. `right` is the quick text
    with the names that it has by their sound: they are no reason to take all other words, too."""
    if not exact or len(exact) > 2 * len(plain) + 40:  # nothing, or it repeats itself
        return plain
    if any(char.isalpha() and ord(char) > 0x24F for char in exact):  # another alphabet
        return plain
    # In noise, it recites the names that it was told to expect.
    letters = re.sub(r"[^a-z0-9]", "", exact.lower())
    known = {re.sub(r"[^a-z0-9]", "", name.lower()) for name in names} - {""}
    found = re.findall("|".join(sorted(known, key=len, reverse=True)), letters) if known else []
    if len(found) >= 4 and len("".join(found)) > 0.6 * len(letters):
        return plain
    missing = (name for name in names if not has(right or plain, name))
    return exact if any(has(exact, name) for name in missing) else plain


def sensible(plain: str, best: str) -> str:
    """The text of the best model, unless it is empty, runs on or is in another alphabet."""
    if not best or len(best) > 2 * len(plain) + 40:
        return plain
    return plain if any(c.isalpha() and ord(c) > 0x24F for c in best) else best


def _vocabulary(folder: Path) -> Path:
    """The parts of words that the model knows, in the form needed to split up names. Its makers do
    not supply it. Earlier parts are more frequent, which is all that the numbers have to say."""
    file = folder / "names.vocab"
    if not file.exists():
        lines = (folder / "tokens.txt").read_text("utf-8").splitlines()
        text = "".join(f"{line.rsplit(' ', 1)[0]}\t{-at}\n" for at, line in enumerate(lines))
        unfinished = file.with_suffix(".tmp")
        unfinished.write_text(text, encoding="utf-8", newline="\n")
        unfinished.replace(file)
    return file


def _text(model: Any, stream: Any, sound: np.ndarray) -> str:
    stream.accept_waveform(RATE, sound)
    model.decode_stream(stream)
    return stream.result.text.strip()


def _ends(text: str) -> bool:
    return bool(re.search(r"[.!?]\W*$", text))


class SpeechEngine:
    """Loads each model when it is first needed. One caller at a time for each of them."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._speaking = threading.Lock()
        self.hearing = threading.RLock()  # the models keep what they understood last
        self._stale: Callable[[], bool] | None = None  # see early()
        self._speech: tuple[str, Speech] | None = None  # its part, and the loaded voice
        self._names = list(EXPECTED_WORDS)
        self.names = Names()  # the same and more, to find them in a text by their sound
        self._wanted = _EXACT_NAMES  # how many of them the exact model is told
        self._exact: Any = None  # the model that checks longer sentences
        self._is_best = False  # whether that is one of Cohere's, whose text counts
        self._is_large = False  # and the large one of them
        self._plain = ""  # what the quick model wrote last
        self.second = ""  # what the other model wrote, for a second opinion

    def _path(self, part: str) -> Path:
        return self._folder / PINS[part]["name"]

    @property
    def installed(self) -> bool:
        """A voice may be missing as long as there is another one."""
        spoken = {voice.part for voice in VOICES.values()}
        needed = (part for part in PINS if part not in spoken | {"listen_exact", "listen_cohere"})
        return all(self._path(part).exists() for part in needed) and bool(self.voices)

    @property
    def exact_installed(self) -> bool:
        return self._cohere_installed or self._path("listen_exact").exists()

    @property
    def _cohere_installed(self) -> bool:
        return self._path("listen_cohere").exists()

    def expect(self, names: Iterable[str], own: int = 0) -> None:
        """Names that are likely to be said, those of the user first: `own` says how many.
        The model would print errors about other characters. Not for the event loop."""
        names = list(names)
        self.names = Names(names)
        plain = (" ".join(re.findall(r"[A-Za-z0-9]+", name)) for name in names)
        self._names = list(dict.fromkeys(filter(None, plain)))[:MOST_NAMES]
        self._wanted = min(max(own, _EXACT_NAMES), _MOST_EXACT_NAMES)

    @property
    def best_installed(self) -> bool:
        return (self._folder / _BEST / "encoder.int8.onnx").exists()

    def load(self, chosen: str, precise: bool = False, best: bool = False) -> None:
        with self.hearing:
            if best and self.best_installed and not self._is_large:
                self._load_best()
            if precise and self._exact is None and self._cohere_installed:
                self._load_cohere()
            if precise and self._exact is None and self._path("listen_exact").exists():
                self._load_exact()
            if not self.names:
                self.expect(self._names)
            _ = (self._recognizer, self._speaker)
        self.speak("Ready.", chosen, 1.0)  # the first sentence takes longer than the next ones

    def unload(self) -> None:
        with self.hearing, self._speaking:
            self._speech = self._exact = None
            self._is_best = self._is_large = False
            for name in ("_recognizer", "_speaker"):
                self.__dict__.pop(name, None)

    def _load_best(self) -> None:
        import sherpa_onnx

        if (free := psutil.virtual_memory().available) < _BEST_NEEDS:
            log.warning(
                "Only %.1f GB of memory are free: not enough for the best model", free / 1e9
            )
            return
        folder = self._folder / _BEST
        files = ("encoder.int8.onnx", "decoder.int8.onnx", "tokens.txt")
        try:
            model = sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
                *(str(folder / file) for file in files), num_threads=_BEST_THREADS, language="en"
            )
        except Exception:  # the others can listen
            log.exception("The best model could not be loaded")
            return
        self.__dict__.pop("_recognizer", None)
        self._exact, self._is_best, self._is_large = model, True, True
        log.info("The best speech model is listening")

    def _load_cohere(self) -> None:
        if (free := psutil.virtual_memory().available) < _COHERE_NEEDS:
            log.warning(
                "Only %.1f GB of memory are free: the quick model listens alone", free / 1e9
            )
            return
        try:
            model = Cohere(self._path("listen_cohere"), _BEST_THREADS)
        except Exception:  # the others can listen
            log.exception("The small Cohere model could not be loaded")
            return
        self.__dict__.pop("_recognizer", None)  # beside this one it works in another way
        self._exact, self._is_best = model, True

    def _load_exact(self) -> None:
        import sherpa_onnx

        if (free := psutil.virtual_memory().available) < _EXACT_NEEDS:
            log.warning(
                "Only %.1f GB of memory are free: the quick model listens alone", free / 1e9
            )
            return
        folder = self._path("listen_exact")
        files = ("conv_frontend.onnx", "encoder.int8.onnx", "decoder.int8.onnx", "tokenizer")
        try:
            model = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
                *(str(folder / file) for file in files), num_threads=THREADS, max_total_len=512
            )
        except Exception:  # the quick one can listen alone
            log.exception("The exact model could not be loaded")
            return
        self.__dict__.pop("_recognizer", None)  # beside this one it works in another way
        self._exact = model

    @cached_property
    def _recognizer(self) -> Any:
        import sherpa_onnx

        folder = self._path("listen")
        parts = [str(folder / f"{n}.int8.onnx") for n in ("encoder", "decoder", "joiner")]
        make = partial(
            sherpa_onnx.OfflineRecognizer.from_transducer,
            *parts,
            str(folder / "tokens.txt"),
            num_threads=THREADS,
            model_type="nemo_transducer",
        )
        if self._exact:  # names are the task of the other one
            return make(decoding_method="greedy_search")
        return make(
            decoding_method="modified_beam_search",
            max_active_paths=_NAME_PATHS,
            hotwords_score=_NAME_SCORE,
            modeling_unit="bpe",
            bpe_vocab=str(_vocabulary(folder)),
        )

    @cached_property
    def _speaker(self) -> Any:
        import sherpa_onnx

        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(self._path("speaker")), num_threads=2
        )
        return sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def detector(self, pause: float = 0.7) -> Any:
        """Finds where somebody speaks, and ends a sentence after `pause` seconds. Keeps the state
        of one microphone."""
        import sherpa_onnx

        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(self._path("activity"))
        # Together with the even loudness of the Listener. With the usual 0.5 and quiet speech in
        # some noise, two thirds of the sound were lost; this way a sixth.
        config.silero_vad.threshold = 0.35
        config.silero_vad.min_silence_duration = pause
        config.silero_vad.min_speech_duration = 0.1  # at 0.2, one "stop" in 14 was lost
        config.silero_vad.max_speech_duration = 60
        config.sample_rate = RATE
        return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=90)

    def hear(self, samples: np.ndarray, quick: bool = False) -> tuple[str, str]:
        """What was understood, and what the quick model alone understood. It leaves out the full
        stop if a sentence stops in the middle. The other one always writes it."""
        self._plain = self.second = ""
        text = self.transcribe(samples, quick)
        return text, self._plain or text

    def early(
        self, samples: np.ndarray, voice: np.ndarray, quick: bool, stale: Callable[[], bool]
    ) -> tuple[str, str, str, np.ndarray] | None:
        """The same for a sentence that may not be over, with the voice print. Nothing if the user
        went on meanwhile, or if the quick model finds no end: 22 of 28 cut sentences have none."""
        with self.hearing:
            if stale():
                return None
            self._stale = stale
            try:
                text, plain = self.hear(samples, quick)
                second = self.second
                if stale() or not (quick or _ends(plain)):
                    return None
                return text, plain, second, self.voice_print(voice)
            finally:
                self._stale = None

    def transcribe(self, samples: np.ndarray, quick: bool = False) -> str:
        """`quick`: a short answer is expected."""
        # Without a pause before and after, first and last sounds are sometimes missed.
        pause = np.zeros(RATE // 4, dtype=np.float32)
        sound = np.concatenate([pause, samples, pause])
        if not self._exact:
            names = "/".join(self._names)
            return _text(self._recognizer, self._recognizer.create_stream(hotwords=names), sound)
        plain = self._plain = _text(self._recognizer, self._recognizer.create_stream(), sound)
        seconds = len(samples) / RATE
        is_short = seconds < _EXACT_FROM and len(plain.split()) < 3
        if quick or not plain or seconds > _EXACT_UP_TO:
            return plain
        if self._stale and (self._stale() or not _ends(plain)):
            return plain
        if is_short:
            # Alone, the best model is no better here: 13 of 44 pieces of real speech were right,
            # and 17 with the quick one. But together 18, so the other text goes along.
            if self._is_best and not decides_something(plain):
                self.second = self._best_text(sound)
            return plain
        if self._is_best:  # it takes no list of names, and knows most of them
            best = self._best_text(sound)
            text = sensible(plain, best)
            self.second = best if text == plain else plain
            return text
        names = self._names[: self._wanted]
        stream = self._exact.create_stream()
        stream.set_option("hotwords", ",".join(names))
        # Otherwise it guesses the language, and mumbled English became German, Indonesian or
        # Chinese, or nothing at all. The user only speaks English to this app.
        stream.set_option("language", "English")
        exact = _text(self._exact, stream, sound)
        text = choose(plain, exact, names, self.names.repair(plain))
        self.second = exact if text == plain else plain
        return text

    def _best_text(self, sound: np.ndarray) -> str:
        if self._is_large:
            return _text(self._exact, self._exact.create_stream(), sound)
        return self._exact.hear(sound, self._stale or (lambda: False))

    def voice_print(self, samples: np.ndarray) -> np.ndarray:
        stream = self._speaker.create_stream()
        stream.accept_waveform(RATE, samples)
        stream.input_finished()
        vector = np.array(self._speaker.compute(stream), dtype=np.float32)
        return vector / np.linalg.norm(vector)

    @property
    def voices(self) -> list[str]:
        """Those that are installed."""
        return [key for key, voice in VOICES.items() if self._path(voice.part).exists()]

    def _voice(self, chosen: str) -> tuple[Voice, Speech]:
        """Only one model is kept in memory."""
        installed = self.voices
        voice = VOICES[chosen if chosen in installed else installed[0]]
        if self._speech is None or self._speech[0] != voice.part:
            self._speech = None  # before the next one is loaded
            self._speech = (voice.part, KINDS[voice.kind](self._path(voice.part)))
        return voice, self._speech[1]

    def speak(self, text: str, chosen: str, speed: float) -> bytes:
        """A WAV file."""
        with self._speaking:
            voice, speech = self._voice(chosen)
            sound, rate = speech.say(text, voice, speed * voice.pace)
        sound = np.clip(even(sound, rate), -1, 1)
        file = io.BytesIO()
        with wave.open(file, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes((sound * 32767).astype("<i2").tobytes())
        return file.getvalue()
