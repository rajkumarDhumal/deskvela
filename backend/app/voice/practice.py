"""How this user's words come out of the speech recognition. They practise with known sentences, and
the differences are shown to the model when a later message looks alike. Only the fixed sentences of
the practice are kept, nothing that the user says at other times."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path

from app.voice.answers import words

log = logging.getLogger(__name__)
ALIKE = 0.7  # of the letters, for a whole short sentence
TOLD = 4
Pair = tuple[str, str]  # what was understood, and what the user had said


def differences(said: str, heard: str) -> list[Pair]:
    """The places that came out wrong: “cloud coat” for “Claude Code”. Small words alone say
    nothing. If hardly anything is right, only the whole sentence counts."""
    a, b = words(said), words(heard)
    if not b or a == b:
        return []
    match = SequenceMatcher(None, a, b, autojunk=False)
    whole = (" ".join(b), said)
    if match.ratio() < 0.5:
        return [whole]
    found = [] if len(a) > 5 else [whole]
    for kind, i, j, k, m in match.get_opcodes():
        wrong, right = " ".join(b[k:m]), " ".join(a[i:j])
        if kind == "replace" and len(wrong) > 3 and len(right) > 2:
            found.append((wrong, right))
    return found


class Practice:
    def __init__(self, file: Path) -> None:
        self._file = file
        self._pairs: list[Pair] = []
        try:
            known = json.loads(file.read_text("utf-8"))
            self._pairs = [(str(heard), str(said)) for heard, said in known]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            log.warning("What was learned in the practice could not be read")

    def learn(self, heard: Iterable[tuple[str, Iterable[str]]]) -> int:
        """Each sentence with what the models understood. Replaces what was learned before."""
        pairs = [p for said, all_ in heard for each in all_ for p in differences(said, each)]
        self._pairs = list(dict.fromkeys(pairs))
        unfinished = self._file.with_suffix(".tmp")
        unfinished.parent.mkdir(parents=True, exist_ok=True)
        unfinished.write_text(json.dumps(self._pairs, ensure_ascii=False), encoding="utf-8")
        unfinished.replace(self._file)
        return len(self._pairs)

    def told(self, *understood: str) -> str:
        """What fits a message, for the note below it. Usually nothing."""
        texts = [" ".join(words(text)) for text in understood if text]
        fitting: list[tuple[float, Pair]] = []
        for heard, said in self._pairs:
            alike = max((_alike(heard, text) for text in texts), default=0.0)
            if alike >= ALIKE:
                fitting.append((alike, (heard, said)))
        best = [pair for _, pair in sorted(fitting, key=lambda each: -each[0])[:TOLD]]
        if not best:
            return ""
        lines = "; ".join(f"“{said}” was written as “{heard}”" for heard, said in best)
        return f" When this user practised, {lines}. The same may have happened here."


def _alike(heard: str, text: str) -> float:
    if re.search(rf"(?<!\S){re.escape(heard)}(?!\S)", text):
        return 1.0
    if len(text) > 2 * len(heard) + 8:
        return 0.0
    return SequenceMatcher(None, heard.replace(" ", ""), text.replace(" ", "")).ratio()
