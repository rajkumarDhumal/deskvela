"""What she says again and again. A rule against it is forgotten, so the app counts it."""

from __future__ import annotations

import re
from collections import Counter

LOOKS_BACK = 6  # answers
TOO_OFTEN = 2
_SYMBOL = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf]")
_NAMES = (
    "angel|babe|baby|beautiful|boss|captain|champ|cutie|darling|dear|genius|gorgeous|handsome|"
    "honey|hotshot|love|lover|mister|pal|sir|stud|sugar|sunshine|sweetheart|sweetie|tiger|trouble"
)
# Only where somebody is spoken to: “Fair, trouble.” but not “no trouble at all”.
_CALLED = re.compile(rf"(?:,\s+({_NAMES})\b|^({_NAMES}),)", re.IGNORECASE | re.MULTILINE)


def told(answers: list[str]) -> str:
    """For the note below the newest message, from the last answers in their order."""
    last = [text for text in answers if text.strip()][-LOOKS_BACK:]
    used: Counter[str] = Counter()
    for text in last:
        names = {(a or b).lower() for a, b in _CALLED.findall(text)}
        used.update(names | set(_SYMBOL.findall(text)))
    worn = [f"“{what}”" for what, count in used.most_common() if count >= TOO_OFTEN]
    if not worn:
        return ""
    return (
        f"In your last answers you used {', '.join(worn[:5])} several times. That sounds like a "
        "machine: leave it out of this answer, also a close replacement, and do not mention this."
    )
