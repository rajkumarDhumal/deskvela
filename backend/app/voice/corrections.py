"""What the speech recognition writes again and again instead of what the user says. The user edits
the list in the settings, and Luna adds to it when the user told her what was meant.

It changes messages only. Whether a "yes" or "no" was said is decided by what was really heard."""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.config import Correction
from app.voice.answers import decides_something, words


def _pattern(heard: str) -> str:
    return r"[\W_]+".join(re.escape(word) for word in words(heard)).replace("'", "['’]")


def why_not(heard: str, meant: str, name: str) -> str:
    """Why this cannot be a correction, or nothing."""
    if not words(heard) or not words(meant):
        return "Both sides need a word."
    if words(heard) == words(meant):
        return "Both sides are the same."
    if words(heard) == words(name):
        return f"“{name}” is how the app is called."
    if decides_something(heard):
        return "Words such as yes, no and stop always keep their meaning."
    return ""


def correct(text: str, corrections: Iterable[Correction]) -> str:
    """All of them at once, so that one never changes what another one wrote."""
    meant = {" ".join(words(c.heard)): c.meant for c in corrections if words(c.heard)}
    if not meant:
        return text
    longest = sorted(meant, key=len, reverse=True)
    found = re.compile(rf"(?<!\w)({'|'.join(map(_pattern, longest))})(?!\w)", re.IGNORECASE)

    def put(match: re.Match[str]) -> str:
        new = meant[" ".join(words(match[0]))]
        starts = not re.search(r"\w", text[: match.start()]) or text[: match.start()].rstrip()[
            -1:
        ] in (".", "!", "?")
        return new[:1].upper() + new[1:] if starts else new

    return found.sub(put, text)
