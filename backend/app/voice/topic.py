"""Names from the newest answers, which the user is likely to say next. They stay on this laptop."""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.voice.sounds import ordinary

MOST = 10
_QUOTED = re.compile(r"[“\"]([A-Z][\w'’.-]*(?: [A-Z0-9][\w'’.-]*){0,3})[”\"]")
# Capitals in the middle of a sentence. The first word of one always has a capital.
_NAME = re.compile(r"(?<=[a-z,;:] )([A-Z][\w'’-]*(?: (?:[A-Z][\w'’-]*|\d+))*)")
# In a list the first word always has one, so it needs a second, or what is told about it.
_LIST = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.MULTILINE)
_LISTED = re.compile(
    r"^- +([A-Z][\w'’-]*(?: [A-Z][\w'’-]*){1,3}|[A-Z][\w'’-]*(?= *:))", re.MULTILINE
)
# The first word of a sentence has one as well, so there it must not be an ordinary word.
_FIRST = re.compile(r"(?:^|(?<=[.!?] ))([A-Z][\w'’-]*(?: [A-Z][\w'’-]*)*)", re.MULTILINE)
_NO_NAMES = {
    *("i", "i'm", "i’m", "i'll", "i’ll", "i've", "i’ve", "i'd", "i’d", "yes", "no", "ok", "okay"),
    *("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "windows"),
}


def _is_name(words: str) -> bool:
    first = re.sub(r"['’].*", "", words.split()[0]).lower()
    return len(first) > 2 and first not in ordinary()


def names(texts: Iterable[str]) -> list[str]:
    """`texts` are answers, the newest first."""
    found: dict[str, str] = {}
    for text in texts:
        text = re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", text, flags=re.DOTALL)
        text = re.sub(r"[*_#>]", " ", _LIST.sub("- ", text))
        quoted, rest = _QUOTED.findall(text), _QUOTED.sub(" ", text)
        # “Save” and “Open” are buttons.
        quoted = [name for name in quoted if " " in name or name.lower() not in ordinary()]
        listed, rest = _LISTED.findall(rest), _LISTED.sub(" ", rest)
        begun = [name for name in _FIRST.findall(rest) if _is_name(name)]
        rest = _FIRST.sub(lambda match: " " if _is_name(match[1]) else match[0], rest)
        for name in (*quoted, *listed, *begun, *_NAME.findall(rest)):
            name = re.sub(r"['’]s$", "", name.strip(" .-'’"))
            if len(name) > 2 and name.lower() not in _NO_NAMES:
                found.setdefault(name.lower(), name)
    return list(found.values())[:MOST]
