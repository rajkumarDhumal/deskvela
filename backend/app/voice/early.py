"""Begins to understand a sentence while it is still open whether it is over. The detector waits 0.7
seconds for the user to go on; a second one, which waits less, starts the work. If nothing more was
said, the answer is there almost half a second sooner. If the user went on, the work is thrown away.
"""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.voice.engine import RATE, SpeechEngine

PAUSE = 0.25  # seconds. Shorter pauses are mostly inside a sentence
SAME = RATE // 10  # both detectors find the same sentence, with this much difference
Understood = tuple[str, str, str, np.ndarray]  # text, quick text, second opinion, voice


@dataclass
class _Run:
    first: int
    end: int
    asking: bool
    stale: threading.Event
    result: Future[Understood | None]


class Early:
    def __init__(self, engine: SpeechEngine) -> None:
        self._engine = engine
        self._detector: Any = engine.detector(PAUSE)
        self._worker = ThreadPoolExecutor(1, "early")
        self._start: int | None = None  # of the sentence that is still open
        self._run: _Run | None = None

    def accept(self, window: np.ndarray) -> None:
        self._detector.accept_waveform(window)

    def pieces(self) -> list[tuple[int, int]]:
        """From the start of the open sentence to each short pause in it."""
        if self._run and self._detector.is_speech_detected():
            self._run.stale.set()  # the user went on
        found = []
        while not self._detector.empty():
            segment = self._detector.front
            start, end = segment.start, segment.start + len(segment.samples)
            self._detector.pop()  # after this, the segment is empty
            self._start = start if self._start is None else self._start
            found.append((self._start, end))
        return found

    def begin(self, first: int, end: int, sound: np.ndarray, voice: np.ndarray, ask: bool) -> None:
        self.drop()
        stale = threading.Event()
        result = self._worker.submit(self._engine.early, sound, voice, ask, stale.is_set)
        self._run = _Run(first, end, ask, stale, result)

    def take(self, first: int, end: int, asking: bool) -> Understood | None:
        """What was understood, if it was this sentence. Waits until it is done."""
        run, self._run, self._start = self._run, None, None
        if run is None:
            return None
        same = abs(run.first - first) <= SAME and abs(run.end - end) <= SAME
        if not same or run.asking != asking:
            run.stale.set()
            return None
        return run.result.result()

    def drop(self) -> None:
        if self._run:
            self._run.stale.set()
            self._run = None

    def close(self) -> None:
        self.drop()
        self._worker.shutdown(cancel_futures=True)
