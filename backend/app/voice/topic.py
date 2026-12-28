"""Names from the newest answers, which the user is likely to say next. They stay on this laptop."""

from __future__ import annotations

import re
from collections.abc import Iterable

MOST = 10
_QUOTED = re.compile(r"[“\"]([A-Z][\w'’.-]*(?: [A-Z0-9][\w'’.-]*){0,3})[”\"]")
# Capitals in the middle of a sentence. The first word of one always has a capital.
_NAME = re.compile(r"(?<=[a-z,;:] )([A-Z][\w'’-]*(?: (?:[A-Z][\w'’-]*|\d+))*)")
_NO_NAMES = {
    *("i", "i'm", "i’m", "i'll", "i’ll", "i've", "i’ve", "i'd", "i’d", "yes", "no", "ok", "okay"),
    *("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "windows"),
}


def names(texts: Iterable[str]) -> list[str]:
    """`texts` are answers, the newest first."""
    found: dict[str, str] = {}
    for text in texts:
        text = re.sub(r"```.*?```|`[^`]*`|https?://\S+|[*_#>]", " ", text, flags=re.DOTALL)
        quoted = _QUOTED.findall(text)
        for name in (*quoted, *_NAME.findall(_QUOTED.sub(" ", text))):
            name = re.sub(r"['’]s$", "", name.strip(" .-'’"))
            if len(name) > 2 and name.lower() not in _NO_NAMES:
                found.setdefault(name.lower(), name)
    return list(found.values())[:MOST]
