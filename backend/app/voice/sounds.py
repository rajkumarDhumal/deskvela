"""How words sound, and how much two of them differ: "wart under" is almost "War Thunder".

The sounds come from espeak-ng, which the voices need anyway (piper-tts). A word takes less than a
millisecond, and nothing leaves this laptop.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from functools import cache, lru_cache
from typing import Any

from app.config import PROJECT_ROOT

log = logging.getLogger(__name__)
# What espeak writes, with one letter for each sound. In this order.
_ALPHABET = (
    ("aɪ", "I"), ("aʊ", "W"), ("eɪ", "A"), ("ɔɪ", "Y"), ("oʊ", "O"), ("əʊ", "O"), ("dʒ", "J"),
    ("tʃ", "C"), ("ɜː", "ɜ"), ("ɚ", "əɹ"), ("ɐ", "ə"), ("ᵻ", "ɪ"), ("ɾ", "t"), ("ʔ", "t"),
    ("r", "ɹ"), ("x", "k"), ("ɡ", "g"), ("ɬ", "l"), ("ɒ", "ɑ"), ("a", "ɑ"), ("e", "ɛ"),
    ("o", "ɔ"), ("ç", "h"),
)  # fmt: skip
_VOWELS = "iɪɛæɑɔʊuʌəɜAIOWY"
_CONSONANTS = "pbtdkgfvθðszʃʒCJhmnŋlɹjw"
# What a sound that is missing or added costs. Weak ones are swallowed all the time.
_WEIGHT = dict.fromkeys(_CONSONANTS, 0.8) | dict.fromkeys(_VOWELS, 0.6)
_WEIGHT |= {"ə": 0.25, "ɪ": 0.4, "ʌ": 0.5, "ɹ": 0.35, "h": 0.35, "j": 0.35}
# What it costs if one is heard as the other. Close are those that Indian English does not tell
# apart (v and w, t and th), and those that the speech models mix up.
_CLOSE = {
    0.1: "vw θt ðd ɑɔ ɑʌ ʌə iɪ uʊ ɜə Oɔ ɪə",
    0.2: "sz nŋ ʃʒ ʒJ æɛ æɑ ɛɪ ɛA ɔʌ əɛ əɑ əæ θð ʊə æʌ ɜʌ Ou",
    0.3: "pb td kg fv bv ʃs ʃC CJ zJ Wɔ WO Wɑ Iɑ Aɪ Ai ɔʊ Oʊ Oʌ ɜɛ iɛ Oə æA Yɔ ʌʊ ɔə ɔu ðz θs θd",
    0.4: "nm ɹd ɹt lɹ jJ Cs Ct dJ fθ vð bw kC wu ji hf pf Iɪ Iə Iɛ Wʌ",
}


def _swaps() -> dict[tuple[str, str], float]:
    found = {}
    for one in _VOWELS + _CONSONANTS:
        for other in _VOWELS + _CONSONANTS:
            kinds = (one in _VOWELS) + (other in _VOWELS)
            found[one, other] = 0.0 if one == other else {0: 0.9, 1: 1.2, 2: 0.5}[kinds]
    for cost, pairs in _CLOSE.items():
        for one, other in pairs.split():
            found[one, other] = found[other, one] = cost
    return found


_SWAP = _swaps()


@cache
def _espeak() -> tuple[Any, Any] | None:
    try:
        from piper_tts.phonemize_espeak import ESPEAK_LOCK, EspeakPhonemizer

        return EspeakPhonemizer(), ESPEAK_LOCK
    except Exception:  # names are then only known by their letters, as before
        log.exception("Words cannot be compared by their sound")
        return None


@lru_cache(20_000)
def sounds(word: str) -> str:
    """One letter for each sound. Capitals alone are spelled: "OBS" is not "obs". Empty if espeak is
    missing."""
    if (espeak := _espeak()) is None:
        return ""
    speaker, lock = espeak
    word = word if word.isupper() else word.replace("’", "'")
    with lock:
        parts = speaker.phonemize("en-us", word)
    text = unicodedata.normalize("NFD", "".join("".join(part) for part in parts))
    for espeaks, own in _ALPHABET:
        text = text.replace(espeaks, own)
    text = "".join(sound for sound in text if sound in _WEIGHT)
    return re.sub(r"(.)\1+", r"\1", text)


def _by_use() -> list[str]:
    """The commonest first."""
    lines = (PROJECT_ROOT / "config" / "ordinary_words.txt").read_text("utf-8").splitlines()
    return [line for line in lines if not line.startswith("#")]


@cache
def ordinary() -> frozenset[str]:
    """Words that people say all the time. The speech models know them."""
    return frozenset(_by_use())


@cache
def small() -> frozenset[str]:
    """Words such as "and", "the" and "is", which stand beside every other word."""
    return frozenset(_by_use()[:100])


def weight(row: str) -> float:
    """What it costs to leave out all of these sounds."""
    return sum(_WEIGHT[sound] for sound in row)


def distance(one: str, other: str, most: float = float("inf")) -> float:
    """What it costs to turn one row of sounds into the other. Given up above `most`."""
    row = [0.0]
    for sound in other:
        row.append(row[-1] + _WEIGHT[sound])
    for sound in one:
        last, row[0] = row[0], row[0] + _WEIGHT[sound]
        for at, wanted in enumerate(other, 1):
            changed = last + _SWAP[sound, wanted]
            last = row[at]
            row[at] = min(changed, last + _WEIGHT[sound], row[at - 1] + _WEIGHT[wanted])
        if min(row) > most:
            return float("inf")
    return row[-1]
