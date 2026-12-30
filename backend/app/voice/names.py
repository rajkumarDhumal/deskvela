"""Names that the user may say, found in what was understood by how they sound.

A speech model writes a name that it does not know as something that sounds the same: "wart under",
"Postgaz", "Tori". Here every stretch of words is compared with the names that the app knows: the
user's own words, names from the newest answers, and programs. They stay on this laptop.

It changes messages only. Whether a "yes", a "no" or a "stop" was said is decided by what was really
heard, and a stretch with such a word is never taken for a name.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from difflib import SequenceMatcher
from typing import NamedTuple

import numpy as np

from app.voice.answers import DECIDING
from app.voice.sounds import distance, ordinary, small, sounds, weight

MOST = 400  # names
_WORD = re.compile(r"[^\W_]+(?:['’][^\W\d_]+)?")
_LONGEST = 7  # words in one stretch
# How much of a name may be different, as a part of its sounds: short names, middle ones, long ones.
# The more sounds there are, the less likely it is that other words come close by chance.
_SHORT, _LONG = 3.2, 5.0  # the weight of all sounds
_DIFFERENT = (0.10, 0.15, 0.20)
# Ordinary words that together sound like a name, such as "cloud code", have to be almost the same.
_ORDINARY, _ORDINARY_FROM = 0.07, 4.0
# If the other speech model wrote the name in this very place, a rough likeness is enough.
_AGREED = 0.4
_RECITED = 4  # names, if they are most of a text. A model that is told names writes them in noise
_CLEARLY = 0.03  # nearer than the next name, or it could be either of two people
_KINDS = {
    sound: number
    for number, group in enumerate(("pb", "fvw", "tdθð", "kg", "szʃʒCJ", "mnŋ", "l"))
    for sound in group
}


class _Name(NamedTuple):
    text: str
    sounds: str
    weight: float
    words: int
    parts: tuple[str, ...]  # the sounds without the last word, and without the first one
    owner: bool  # it ends in 's, such as Domino's


class _Word(NamedTuple):
    text: str  # without the ending of "Kavya's"
    start: int
    end: int
    whole: str  # with it
    stop: int


class _Stretch(NamedTuple):
    """Words of a text that could be one name."""

    first: int
    last: int
    said: list[str]
    sounds: str
    letters: str
    start: int
    end: int
    owner: bool | None  # whether the 's at its end belongs to it, if there is one


class _Found(NamedTuple):
    different: float
    name: str
    start: int
    end: int
    right: bool  # it is written as it should be
    rough: bool = False  # only likely because the other model wrote this name


def _words(text: str) -> list[_Word]:
    found = []
    for match in _WORD.finditer(text):
        word = re.sub(r"['’]s$", "", match[0])
        start = match.start()
        found.append(_Word(word, start, start + len(word), match[0], match.end()))
    return found


def _letters(text: str) -> str:
    """Without accents: "José" is written "Jose" just as well."""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", text).lower())


def has(text: str, name: str) -> bool:
    """As a word of its own. "VSCode" is "VS Code"."""
    parts = [re.escape(part) for part in re.findall(r"[a-z0-9]+", name.lower())]
    pattern = r"(?<![a-z0-9])" + r"[^a-z0-9]*".join(parts) + r"(?![a-z0-9])"
    return bool(parts) and re.search(pattern, text.lower()) is not None


def _kinds(row: str) -> list[int]:
    """How many sounds of each kind there are, for a quick first look."""
    found = [0] * (max(_KINDS.values()) + 1)
    for sound in row:
        if sound in _KINDS:
            found[_KINDS[sound]] += 1
    return found


class Names:
    def __init__(self, names: Iterable[str] = ()) -> None:
        known: dict[str, _Name] = {}
        for text in list(names)[:MOST]:
            words, letters = _words(text), _letters(text)
            # One letter is no name ("C++"). And the speech models know ordinary words, so "Weather"
            # and "Teams" need no help, and would be found where somebody says "whether" or "times".
            if len(letters) < 2 or len(words) == 1 and words[0].text.lower() in ordinary():
                continue
            rows = [sounds(word.text) for word in words[:-1]] + [sounds(words[-1].whole)]
            if row := "".join(rows):
                parts = ("".join(rows[:-1]), "".join(rows[1:])) if len(rows) > 1 else ()
                owner = words[-1].stop > words[-1].end
                # The user's own words come first, so their way of writing it stays.
                name = _Name(text, row, weight(row), len(words), parts, owner)
                known.setdefault(letters, name)
        self._names = list(known.values())
        self._by_letters = {letters: at for at, letters in enumerate(known)}
        self._kinds = np.array([_kinds(name.sounds) for name in self._names], dtype=np.int16)
        self._weights = np.array([name.weight for name in self._names])
        self._words = np.array([name.words for name in self._names])
        self._owner = np.array([name.owner for name in self._names])
        self._most = self._weights * np.array([_most(name) for name in self._names])

    def __bool__(self) -> bool:
        return bool(self._names)

    def repair(self, text: str, other: str = "") -> str:
        """The text with its names written right. `other` is what a second model understood."""
        if not self._names:
            return text
        taken: list[_Found] = []
        for found in self._found(text, other):
            again = found.rough and any(one.name == found.name for one in taken)
            if not again and all(found.end <= one.start or found.start >= one.end for one in taken):
                taken.append(found)
        for found in sorted(taken, key=lambda one: -one.start):
            if not found.right:
                text = text[: found.start] + found.name + text[found.end :]
        return text

    def _found(self, text: str, other: str) -> list[_Found]:
        """What may count, the likeliest first."""
        words = _words(text)
        stretches = list(_stretches(text, words))
        found = [*self._written(text, stretches), *self._sounding(stretches)]
        if other:
            found += self._agreed(words, stretches, _words(other))
        return sorted(found, key=lambda one: (one.different, one.start - one.end))

    def _written(self, text: str, stretches: list[_Stretch]) -> Iterator[_Found]:
        """The right letters, perhaps with other spaces: "fast API" is FastAPI."""
        for one in stretches:
            if (at := self._by_letters.get(one.letters)) is not None:
                name = self._names[at].text
                right = has(text[one.start : one.end], name) or _is_ordinary(one.said)
                yield _Found(0.0, name, one.start, one.end, right)

    def _sounding(self, stretches: list[_Stretch]) -> Iterator[_Found]:
        """Nothing but the sound speaks for these."""
        for one, possible in zip(stretches, self._possible(stretches), strict=True):
            near = []
            for name in (self._names[at] for at in possible):
                if most := _limit(one.said, name):
                    cost = distance(one.sounds, name.sounds, most * name.weight) / name.weight
                    if cost <= most and not _is_part(one.sounds, name, cost):
                        near.append((cost, name.text))
            near.sort()
            if near and (len(near) == 1 or near[1][0] - near[0][0] >= _CLEARLY):
                yield _Found(*near[0], one.start, one.end, False)

    def _agreed(
        self, words: list[_Word], stretches: list[_Stretch], other: list[_Word]
    ) -> Iterator[_Found]:
        """The other model wrote a name, and this one something else in the same place. Where both
        wrote the same, nothing was misheard."""
        ours, theirs = ([word.text.lower() for word in each] for each in (words, other))
        blocks = SequenceMatcher(None, ours, theirs, autojunk=False).get_opcodes()
        for at, start, end in self._names_in(other):
            name = self._names[at]
            for kind, a, b, c, d in blocks:
                if kind == "equal" or end <= c or start >= d:
                    continue
                # Words of the name that both wrote belong to its place, too.
                first, last = a - max(0, c - start), b + max(0, end - d)
                for one in stretches:
                    if first <= one.first and one.last < last and one.owner in (None, name.owner):
                        cost = distance(one.sounds, name.sounds, _AGREED * name.weight)
                        cost /= name.weight
                        if cost <= _AGREED and not _is_part(one.sounds, name, cost):
                            yield _Found(cost, name.text, one.start, one.end, False, True)

    def _names_in(self, words: list[_Word]) -> list[tuple[int, int, int]]:
        """Which names, and from which word to which. "Claude Code" does not contain "Claude"."""
        found, first = [], 0
        while first < len(words):
            for last in range(min(len(words), first + _LONGEST), first, -1):
                before = "".join(word.text for word in words[first : last - 1])
                ends = (words[last - 1].whole, words[last - 1].text)
                known = [self._by_letters.get(_letters(before + word)) for word in ends]
                if (at := next((each for each in known if each is not None), None)) is not None:
                    found.append((at, first, last))
                    first = last - 1
                    break
            first += 1
        written = sum(len(_letters(word.text)) for _, a, b in found for word in words[a:b])
        all_ = sum(len(_letters(word.text)) for word in words)
        return [] if len(found) >= _RECITED and written > 0.6 * all_ else found

    def _possible(self, stretches: list[_Stretch]) -> list[np.ndarray]:
        """The names that each could be. Looking at all of them closely would take too long."""
        if not stretches:
            return []
        kinds = np.array([_kinds(one.sounds) for one in stretches], dtype=np.int16)
        heavy = np.array([weight(one.sounds) for one in stretches])
        words = np.array([len(one.said) for one in stretches])
        ends = np.array([one.owner is not None for one in stretches])
        owner = np.array([bool(one.owner) for one in stretches])
        # Close sounds of two kinds, such as b and v, count twice here and cost only 0.3.
        near = np.abs(kinds[:, None] - self._kinds).sum(2) * 0.3 <= self._most + 0.4
        near &= np.abs(heavy[:, None] - self._weights) <= self._most + 0.4
        near &= words[:, None] <= self._words + 2
        near &= ~(ends[:, None] & (owner[:, None] != self._owner))
        return [np.flatnonzero(each) for each in near]


def _stretches(text: str, words: list[_Word]) -> Iterator[_Stretch]:
    rows = [sounds(word.text) for word in words]
    for first in range(len(words)):
        for last in range(first, min(len(words), first + _LONGEST)):
            if last > first and _is_over(text, words[last - 1], words[last]):
                break
            said = [word.text.lower().replace("’", "'") for word in words[first : last + 1]]
            if DECIDING & set(said):
                break
            word, before = words[last], "".join(rows[first:last])
            letters, start = _letters("".join(said[:-1])), words[first].start
            has_end = word.stop > word.end
            yield _Stretch(
                *(first, last, said, before + rows[last], letters + _letters(word.text)),
                *(start, word.end, False if has_end else None),
            )
            if has_end:
                yield _Stretch(
                    *(first, last, said, before + sounds(word.whole)),
                    *(letters + _letters(word.whole), start, word.stop, True),
                )


def _is_over(text: str, before: _Word, after: _Word) -> bool:
    """Whether there is a pause between two words: "Personally, I" is not Personal AI. "Dr. Rao" is
    one name."""
    between = text[before.stop : after.start]
    return bool(re.search(r"[,;:!?]", between)) or ("." in between and len(before.text) > 3)


def _is_part(row: str, name: _Name, cost: float) -> bool:
    """Whoever says "Siddharth" may mean another one than "Siddharth Rao"."""
    return any(distance(row, part) / name.weight < cost for part in name.parts)


def _is_ordinary(said: list[str]) -> bool:
    return all(word in ordinary() or word.isdigit() for word in said)


def _most(name: _Name) -> float:
    return _DIFFERENT[(name.weight >= _SHORT) + (name.weight >= _LONG)]


def _limit(said: list[str], name: _Name) -> float:
    """How much may be different if only the sound speaks for the name."""
    # "Her valour and her rent" is not about Valorant.
    if len(said) > 1 and small() & {said[0], said[-1]} - set(name.text.lower().split()):
        return 0.0
    if _is_ordinary(said):
        return _ORDINARY if len(said) > 1 and name.weight >= _ORDINARY_FROM else 0.0
    return _most(name)
