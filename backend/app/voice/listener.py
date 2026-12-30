"""Turns the sound of one microphone into sentences, and says whether they are the user's own."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.voice.answers import after_name, name_like, understand_answer
from app.voice.early import Early
from app.voice.engine import PINS, RATE, SpeechEngine

WINDOW = 512
# Measured on 25 December 2026 with 24 Indian English speakers. A phrase of 1.5 seconds of somebody
# else passes at 0.45 in 1 of 200 cases, and the user is refused in 1 of 50.
OWN_VOICE = 0.45
VOICE_SAMPLES = 3 * RATE  # shorter speech is repeated up to this length
# The detector notices a sentence a little late. Without the sound before it, a short word such as
# "stop" is sometimes lost.
LEAD = RATE * 4 // 10
# "Luna", a pause, and the rest are two pieces. The short one alone is often misunderstood.
SHORT_PIECE = RATE * 12 // 10
PAUSE = RATE * 5 // 2
KEPT = LEAD + SHORT_PIECE + PAUSE + RATE  # while nobody speaks
LOUD, MOST_GAIN = 0.3, 30.0
# How much of the loudest sound still counts after each 32 ms, while somebody speaks and else. With
# the first one always, typing or a door was remembered for half a minute, and quiet speech after it
# was silence beside that: in 15 of 48 cases a part was lost, now in none.
FADES, FADES_FAST = 0.995, 0.95
LEARN_SENTENCES = 5
LEARN_SECONDS = 12
LEARN_NAMES = 3
KEPT_ANSWERS, ENOUGH_ANSWERS = 8, 3


class VoicePrint:
    """What the user's voice sounds like, as numbers. No recording can be made from them."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._vector: np.ndarray | None = None
        self.names: frozenset[str] = frozenset()  # what is understood when the user says the name
        self._answers: list[np.ndarray] = []  # how the user's last short answers sounded
        self._read()

    def _read(self) -> None:
        try:
            stored = json.loads(self._file.read_text("utf-8"))
            if stored["model"] == PINS["speaker"]["name"]:
                self._vector = np.array(stored["vector"], dtype=np.float32)
                self.names = frozenset(map(str, stored.get("names", [])))
                self._answers = [np.array(v, dtype=np.float32) for v in stored.get("answers", [])]
        except (OSError, ValueError, KeyError, TypeError):
            self._vector = None  # has to be learnt again

    @property
    def known(self) -> bool:
        return self._vector is not None

    def similarity(self, vector: np.ndarray) -> float:
        return float(vector @ self._vector) if self._vector is not None else 0.0

    def answer_similarity(self, vector: np.ndarray) -> float | None:
        """Half a second says little about a voice, but the same word in the same voice says more:
        compared with earlier answers as well. None until there are enough of them."""
        if self._vector is None or len(self._answers) < ENOUGH_ANSWERS:
            return None
        mean = np.mean(self._answers, axis=0)
        return float(vector @ mean / np.linalg.norm(mean) + self.similarity(vector)) / 2

    def save_answer(self, vector: np.ndarray) -> None:
        """Of an answer that counted. Old ones go, because microphones and voices change."""
        self._answers = [*self._answers, vector][-KEPT_ANSWERS:]
        self._write()

    def save(self, vector: np.ndarray) -> None:
        self._vector, self._answers = vector, []
        self._write()

    def save_names(self, names: set[str]) -> None:
        self.names = frozenset(names)
        if self._vector is not None:
            self._write()

    def _write(self) -> None:
        content = {
            "model": PINS["speaker"]["name"],
            "vector": [round(float(x), 6) for x in self._vector],
            "names": sorted(self.names),
            "answers": [[round(float(x), 4) for x in vector] for vector in self._answers],
        }
        unfinished = self._file.with_suffix(".tmp")
        unfinished.write_text(json.dumps(content), encoding="utf-8")
        unfinished.replace(self._file)

    def forget(self) -> None:
        self._file.unlink(missing_ok=True)
        self._vector, self.names, self._answers = None, frozenset(), []


@dataclass(frozen=True)
class Sentence:
    text: str
    similarity: float
    seconds: float
    start: int  # position in the sound of this microphone
    vector: np.ndarray
    joined: str = ""  # understood together with the short piece just before it
    joined_start: int | None = None  # where that piece began
    joined_second: str = ""  # the same as the other model understood it
    level: float = 0.0  # how loud it was, 0 to 1
    twice: str = ""  # what a short one is taken for when it is heard twice, if a question is open
    plain: str = ""  # what the quick model understood
    second: str = ""  # what the model understood whose text does not count

    @property
    def ended(self) -> bool:
        """Measured on 27 December 2026: 22 of 28 sentences that were cut off had no full stop, and
        4 of 36 complete ones."""
        return bool(re.search(r"[.!?]\W*$", self.plain or self.text))


class Listener:
    def __init__(self, engine: SpeechEngine, voice_print: VoicePrint, early: bool = False) -> None:
        """`early`: the sound comes while it is spoken, so time can be saved."""
        self._early = Early(engine) if early else None
        self._engine = engine
        self._print = voice_print
        self._detector = engine.detector()
        self._rest = np.zeros(0, dtype=np.float32)
        self._recent = np.zeros(0, dtype=np.float32)  # the sound up to `position`
        self._last_end = 0  # of the sentence before
        self.position = 0  # samples heard so far
        self._loudest = 0.0  # lately
        self._piece: tuple[int, int, int] | None = None  # the last short one: lead, end, start
        self.asking = False  # whether a question is open

    @property
    def speaking(self) -> bool:
        return self._detector.is_speech_detected()

    def feed(self, pcm: bytes) -> list[Sentence]:
        """Takes 16-bit mono sound. Returns the sentences that ended in it."""
        new = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
        samples = np.concatenate([self._rest, new])
        full = len(samples) // WINDOW * WINDOW
        for index in range(0, full, WINDOW):
            window = self._louder(samples[index : index + WINDOW])
            self._detector.accept_waveform(window)
            if self._early:
                self._early.accept(window)
        self._rest = samples[full:]
        self.position += full
        self._recent = np.concatenate([self._recent, samples[:full]])
        self._begin_early()
        sentences = []
        while not self._detector.empty():
            segment = self._detector.front
            start, end = segment.start, segment.start + len(segment.samples)
            self._detector.pop()
            first = max(start - LEAD, self._last_end)
            self._last_end = end
            before = self._piece
            self._piece = (first, end, start) if end - start <= SHORT_PIECE else None
            speech = self._sound(start, end)
            sound = _even(self._sound(first, end))
            known = self._early.take(first, end, self.asking) if self._early else None
            text, plain, second, vector = known or self._hear(sound)
            twice = ""
            if self.asking and self._piece and not _is_answer(text):
                # A single "yes" is sometimes taken for "run" or for nothing. Said twice, it is
                # understood in more voices, and "right" and "guess" are not taken for it.
                gap = np.zeros(RATE * 3 // 10, dtype=np.float32)
                with self._engine.hearing:
                    twice = self._engine.transcribe(np.concatenate([sound, gap, sound]), True)
                twice = twice if _is_answer(twice) else ""
            if text or twice:
                joined, joined_start, joined_second = "", None, ""
                if before and start - before[1] <= PAUSE:
                    whole = _even(self._sound(before[0], end))
                    with self._engine.hearing:
                        joined, plain_joined = self._engine.hear(whole, self.asking)
                        joined_second = self._engine.second or plain_joined
                    joined_start = before[2]
                if vector is None:
                    with self._engine.hearing:
                        vector = self._engine.voice_print(_long_enough(speech))
                level = float(np.sqrt(np.mean(speech**2)))
                similarity = self._print.similarity(vector)
                seconds = len(speech) / RATE
                sentences.append(
                    Sentence(
                        text or twice,
                        similarity,
                        seconds,
                        start,
                        vector,
                        joined,
                        joined_start,
                        joined_second,
                        level,
                        twice,
                        plain,
                        second,
                    )  # fmt: skip
                )
        if not self.speaking:
            self._recent = self._recent[-KEPT:]
        return sentences

    def _hear(self, sound: np.ndarray) -> tuple[str, str, str, np.ndarray | None]:
        with self._engine.hearing:
            text, plain = self._engine.hear(sound, self.asking)
            return text, plain, self._engine.second, None

    def _begin_early(self) -> None:
        """After a short pause, when the sentence may be over."""
        pieces = self._early.pieces() if self._early else []
        if pieces and self.speaking and self._detector.empty():
            start, end = pieces[-1]
            first = max(start - LEAD, self._last_end)
            speech = _long_enough(self._sound(start, end))
            self._early.begin(first, end, _even(self._sound(first, end)), speech, self.asking)

    def close(self) -> None:
        if self._early:
            self._early.close()

    def _sound(self, start: int, end: int) -> np.ndarray:
        """As the microphone recorded it."""
        oldest = self.position - len(self._recent)
        return self._recent[max(start - oldest, 0) : max(end - oldest, 0)]

    def _louder(self, window: np.ndarray) -> np.ndarray:
        """The detector misses quiet speech, so it gets everything about equally loud."""
        fading = FADES if self.speaking else FADES_FAST
        self._loudest = max(float(np.abs(window).max()), self._loudest * fading)
        gain = min(LOUD / max(self._loudest, 1e-4), MOST_GAIN)
        return np.clip(window * gain, -1, 1).astype(np.float32)


def _is_answer(text: str) -> bool:
    return understand_answer(text, {"allow": "do it"}) is not None


def _long_enough(speech: np.ndarray) -> np.ndarray:
    """A short answer says more about the voice when it is repeated."""
    return np.tile(speech, -(-VOICE_SAMPLES // len(speech))) if len(speech) else speech


def _even(samples: np.ndarray) -> np.ndarray:
    loudest = float(np.abs(samples).max()) if len(samples) else 0.0
    return samples * min(0.5 / loudest, MOST_GAIN) if loudest else samples


class Lessons:
    """Learns the user's voice from a few sentences."""

    def __init__(self) -> None:
        self._vectors: list[np.ndarray] = []
        self._seconds = 0.0
        self._refused = 0

    @property
    def done(self) -> int:
        return len(self._vectors)

    def add(self, sentence: Sentence) -> str | None:
        """What was wrong with this sentence, or None."""
        if sentence.seconds < 1.5:
            return "That was too short. Please read the whole sentence."
        if self._vectors:
            mean = np.mean(self._vectors, axis=0)
            if float(sentence.vector @ mean) / float(np.linalg.norm(mean)) < OWN_VOICE:
                self._refused += 1
                if self._refused > 1:  # perhaps the first one was not the user
                    self.__init__()
                    return "The sentences did not match. Let us start again."
                return "That sounded like somebody else, or there was noise. Please read it again."
        self._refused = 0
        self._vectors.append(sentence.vector)
        self._seconds += sentence.seconds
        return None

    @property
    def result(self) -> np.ndarray | None:
        if len(self._vectors) < LEARN_SENTENCES or self._seconds < LEARN_SECONDS:
            return None
        mean = np.mean(self._vectors, axis=0)
        return mean / np.linalg.norm(mean)


class NameLessons:
    """Learns what the app understands when the user says its name."""

    def __init__(self, name: str) -> None:
        self._name = name
        self.names: set[str] = set()
        self.done = 0
        self.understood = 0

    def add(self, sentence: Sentence) -> str | None:
        """What was wrong, or None."""
        if len(sentence.text.split()) > 3 or sentence.seconds > 2:
            return f"Please say only “{self._name}”."
        self.done += 1
        # Either model may have to do without the other one later, so what both wrote is learnt.
        readings = {sentence.text, sentence.plain, sentence.second} - {""}
        right = {reading for reading in readings if after_name(reading, self._name) == ""}
        names = set(filter(None, map(name_like, readings - right)))
        self.names |= names
        if names or right:
            self.understood += 1
        else:
            return f"I heard “{sentence.text}”, which people say often. Please try again."
        return None

    @property
    def over(self) -> bool:
        return self.understood >= LEARN_NAMES or self.done >= LEARN_NAMES * 2
