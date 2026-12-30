"""Finds out with which microphone the user is understood best. They read some sentences once, and
all microphones record at the same time. Each recording goes through the same steps as real speech.

The recordings stay in the data folder of this app until the user deletes them. They are only used
to make recognition better, and are never sent anywhere."""

from __future__ import annotations

import asyncio
import re
import shutil
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.config import VoiceSettings
from app.voice.answers import understand_answer, words
from app.voice.engine import RATE
from app.voice.listener import LEARN_SECONDS, LEARN_SENTENCES, Listener

if TYPE_CHECKING:
    from app.voice.routes import VoiceService

# As the user really talks to her, with the names that were misheard most.
SENTENCES = (
    "{name}, turn on developer mode.",
    "Can you check how far Claude Code is with the last prompt?",
    "Bring Visual Studio Code to the front.",
    "Send this prompt to Claude Code and tell me when it is finished.",
    "Open Steam and put it on my other screen.",
    "Is War Thunder still running in the background?",
    "Go back, I want to see all the prototypes again.",
    "Pause the video that is playing in Brave.",
    "Change it to never and tell me what you changed.",
    "What does this error on my screen mean?",
    "Self improvement mode is already on, so do not ask me again.",
    "Remind me tomorrow morning to call the bank.",
    "No, not that one, I meant the window on the left.",
    "How much of my Claude plan is used this week?",
    "Show me the new design tab in my browser.",
    "Please make the text a little bigger and move it to the right.",
)
# Short replies are misheard most.
SHORT = (
    "I said it's good.",
    "Yes, I did.",
    "You do that.",
    "No, the opposite.",
    "Not that one.",
    "Read it all.",
    "Go back.",
    "What did you send?",
    "Say it again.",
    "Send it now.",
)
ANSWERS = ("Yes.", "Yes.", "Yes, do it.", "Yes.")
TEXTS = SENTENCES + SHORT
ALL = TEXTS + ANSWERS
LONGEST = 30 * RATE * 2  # bytes of one recording
SILENCE = np.zeros(RATE * 12 // 10, dtype="<i2").tobytes()  # so that the end is noticed
CLEAR = 0.1  # of the words may be wrong in a sentence that counts as understood


@dataclass(frozen=True)
class Sample:
    text: str
    wrong: float  # part of the words, 0 to 1
    level: float
    vectors: tuple[np.ndarray, ...]
    seconds: float
    others: tuple[str, ...] = ()  # what each model understood


@dataclass
class Comparison:
    folder: Path
    heard: dict[str, dict[int, Sample]] = field(default_factory=dict)  # microphone -> sentences
    name: str = "Deskvela"  # what she is called

    def begin(self) -> None:
        self.heard.clear()
        self.delete()

    def text(self, number: int) -> str:
        return ALL[number].replace("{name}", self.name)

    def delete(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)

    def keep(self, microphone: str, number: int, sound: bytes) -> None:
        name = re.sub(r"[^A-Za-z0-9]+", "-", microphone).strip("-")[:60] or "microphone"
        file = self.folder / name / f"{number + 1:02}.wav"
        file.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(file), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(sound)

    def results(self) -> list[dict[str, Any]]:
        """The best microphone first."""
        found = [_result(name, samples, self.text) for name, samples in self.heard.items()]
        return sorted(found, key=lambda each: (-each["understood"], each["wrong_words"]))


def word_errors(wanted: str, heard: str) -> float:
    a, b = words(wanted), words(heard)
    row = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, other in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (word != other))
    return min(1.0, row[-1] / max(1, len(a)))


def _result(name: str, samples: dict[int, Sample], text: Callable[[int], str]) -> dict[str, Any]:
    long = [sample for number, sample in samples.items() if number < len(TEXTS)]
    short = [sample for number, sample in samples.items() if number >= len(TEXTS)]
    missing = [
        {"wanted": text(number), "heard": sample.text}
        for number, sample in sorted(samples.items())
        if number < len(TEXTS) and sample.wrong > CLEAR
    ]
    return {
        "microphone": name,
        "understood": sum(sample.wrong <= CLEAR for sample in long),
        "of": len(long),
        "wrong_words": round(float(np.mean([s.wrong for s in long])), 3) if long else 1.0,
        "answers": sum(understand_answer(s.text, {"allow": "do it"}) == "allow" for s in short),
        "answers_of": len(short),
        "quiet": bool(long) and float(np.median([s.level for s in long])) < 0.004,
        "misheard": missing,
        "enough": _print(samples) is not None,
    }


def _print(samples: dict[int, Sample]) -> np.ndarray | None:
    long = [s for number, s in samples.items() if number < len(SENTENCES) and s.vectors]
    if len(long) < LEARN_SENTENCES or sum(s.seconds for s in long) < LEARN_SECONDS:
        return None
    mean = np.mean([vector for sample in long for vector in sample.vectors], axis=0)
    return mean / np.linalg.norm(mean)


def understand(voice: VoiceService, wanted: str, sound: bytes) -> Sample:
    """The same way as while she listens. Runs on the thread for the microphone."""
    listener = Listener(voice.engine, voice.print)
    listener.asking = wanted in ANSWERS
    sentences = listener.feed(sound + SILENCE)
    names = voice.engine.names
    text = " ".join(names.repair(s.text, s.second or s.plain) for s in sentences)
    return Sample(
        text,
        word_errors(wanted, text),
        max((sentence.level for sentence in sentences), default=0.0),
        tuple(s.vector for s in sentences if s.seconds >= 1.5 or listener.asking),
        sum(sentence.seconds for sentence in sentences),
        tuple(
            dict.fromkeys(
                " ".join(filter(None, (of(sentence) for sentence in sentences)))
                for of in (lambda s: s.text, lambda s: s.second or s.text, lambda s: s.plain)
            )
        ),
    )


compare_router = APIRouter(prefix="/voice/compare")


def _state(request: Request) -> tuple[VoiceService, Comparison, Callable[[], VoiceSettings]]:
    state = request.app.state
    if not state.voice.engine.installed:
        raise HTTPException(409, "The speech models are not installed")
    return state.voice, state.voice.comparison, lambda: state.settings.current.voice


@compare_router.post("")
async def begin(request: Request) -> dict[str, Any]:
    voice, comparison, settings = _state(request)
    await asyncio.to_thread(comparison.begin)
    chosen = settings()
    comparison.name = chosen.name
    await voice.work(voice.engine.load, chosen.voice, chosen.precise, chosen.best)
    if not voice.listening:  # while she listens, she is told more names than these
        await voice.work(voice.engine.expect, chosen.expected, len(chosen.expected))
    return {"sentences": [comparison.text(number) for number in range(len(ALL))]}


@compare_router.post("/{number:int}", status_code=204)
async def add(request: Request, number: int, microphone: str) -> None:
    voice, comparison, _ = _state(request)
    sound = await request.body()
    if not 0 <= number < len(ALL) or not microphone or len(microphone) > 200:
        raise HTTPException(422, "There is no such sentence or microphone")
    if not sound or len(sound) > LONGEST or len(sound) % 2:
        raise HTTPException(422, "This recording is empty or too long")
    await asyncio.to_thread(comparison.keep, microphone, number, sound)
    sample = await voice.work(understand, voice, comparison.text(number), sound)
    comparison.heard.setdefault(microphone, {})[number] = sample


@compare_router.get("")
async def results(request: Request) -> list[dict[str, Any]]:
    voice, comparison, _ = _state(request)
    found = comparison.results()
    if not voice.listening:
        await voice.work(voice.engine.unload)
    return found


class Chosen(BaseModel):
    microphone: str = Field(max_length=200)


@compare_router.post("/use", status_code=204)
def use(request: Request, body: Chosen) -> None:
    """From now on the user is recognised by how this microphone sounds."""
    voice, comparison, _ = _state(request)
    samples = comparison.heard.get(body.microphone, {})
    if (vector := _print(samples)) is None:
        raise HTTPException(409, "This microphone heard too little to know the voice")
    voice.print.save(vector)
    for number, sample in sorted(samples.items()):
        if number >= len(TEXTS) and sample.vectors:
            voice.print.save_answer(sample.vectors[0])
    voice.practice.learn(
        (comparison.text(number), sample.others)
        for number, sample in sorted(samples.items())
        if number < len(TEXTS)
    )


@compare_router.delete("", status_code=204)
async def forget(request: Request) -> None:
    _, comparison, _ = _state(request)
    comparison.heard.clear()
    await asyncio.to_thread(comparison.delete)
