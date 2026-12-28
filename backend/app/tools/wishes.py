"""Whether a wish comes from the user, also if the speech recognition got the words wrong."""

from __future__ import annotations

import re

from app.tools.preferences import own_words
from app.tools.registry import Context

_SWITCHES = re.compile(
    r"\b(turn\w*|switch\w*|put|start|stop|enable|disable|(de)?activate|open|close|show|hide)\b"
)
_AGREES = re.compile(r"\W*(yes|yeah|yep|yup|sure|ok|okay|right|correct|exactly|do it|go ahead)\b")


def named(context: Context, about: re.Pattern[str]) -> bool:
    return bool(about.search(own_words(f"{context.earlier}\n{context.asked}")))


def wished(context: Context, about: re.Pattern[str]) -> bool:
    """For harmless switches. The model works out what was meant, so any request to switch something
    is enough, or a yes. Without one, nothing from outside may have been read lately: a page or
    file must not switch anything by itself."""
    return bool(
        named(context, about)
        or named(context, _SWITCHES)
        or _AGREES.match(own_words(context.asked))
        or not context.read_outside()
    )
