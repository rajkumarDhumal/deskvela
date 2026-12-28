"""Whether a message needs more thought: the stronger Claude model, if the user allows it, more
effort, or a plan first. Small requests stay quick.

Fixed rules, because a model that has to decide this first would make every answer slower."""

from __future__ import annotations

import re
from collections.abc import Sequence

# The user was misunderstood. Another quick guess would make it worse.
_CORRECTS = re.compile(
    r"\b(that.?s not (what|it|right|the)|not what i|i (didn.?t|did not|never) (say|said|mean|ask)|"
    r"i (said|meant|mean|asked|told)\b|you (did not|didn.?t|don.?t) (understand|get|listen)|"
    r"wrong (one|window|place|chat)|why (did|do|are) you|not that|who said)",
    re.IGNORECASE,
)
_LOOKS = re.compile(
    r"\b(check|find|look (for|up|into)|search|see if|is there (a|an|any)|are there any|compare|"
    r"figure out|investigate|go back|show me (all|the)|why (is|are|does|do|did|can.?t|won.?t)|"
    r"what.?s wrong|how (can|could|should|would) (i|we|you))\b",
    re.IGNORECASE,
)
_WORKS = re.compile(
    r"\b(plan|design|prototypes?|mock.?ups?|artifacts?|prompt|implement|build|improve\w*|fix|"
    r"research|summar\w+|review|rewrite|organi[sz]e|sort|step by step|debug|explain|decide|"
    r"recommend|suggest|ideas?|options?)\b",
    re.IGNORECASE,
)
_THEN = re.compile(r"\b(and then|then|after that|once (it|that|you)|first)\b", re.IGNORECASE)
# What Luna writes when she is unsure.
_ASKED_BACK = re.compile(
    r"\b(do|did) you mean|\bsounds like\b|\byou mean\b|\bnot sure (what|which|i)\b|\bmisheard\b",
    re.IGNORECASE,
)
LONG = 22  # words
VERY_LONG = 40
_DOES = re.compile(
    r"\b(open|close|find|check|look|search|compare|write|send|put|move|copy|rename|download|make|"
    r"create|build|fix|add|change|remove|play|install|read|summar\w+|sort|collect|test|show|tell)\b",
    re.IGNORECASE,
)


def corrects(text: str) -> bool:
    """Whether the user says that something was understood wrongly."""
    return bool(_CORRECTS.search(text))


def misunderstood(text: str, answer: str) -> bool:
    """Whether `answer` was a wrong guess, seen from what the user said next."""
    return bool(corrects(text) or _ASKED_BACK.search(answer))


def needs_thought(text: str, answers: Sequence[str] = (), unfinished: bool = False) -> bool:
    """`answers` are Luna's, the newest last. `unfinished`: a plan with steps is being worked on."""
    if unfinished or len(text.split()) >= LONG or "```" in text:
        return True
    if answers and _ASKED_BACK.search(answers[-1]):
        return True
    return any(found.search(text) for found in (_CORRECTS, _LOOKS, _WORKS, _THEN))


def is_hard(text: str, answers: Sequence[str] = (), unfinished: bool = False) -> bool:
    """Worth more effort, which costs more of the plan. So it is much stricter than the above."""
    if unfinished or corrects(text) or len(text.split()) >= VERY_LONG or "```" in text:
        return True
    if answers and "?" in answers[-1][-80:] and _ASKED_BACK.search(answers[-1]):
        return True
    signs = sum(bool(found.search(text)) for found in (_LOOKS, _WORKS, _THEN))
    return signs >= 2 and len(text.split()) >= 8


def has_parts(text: str) -> bool:
    """Whether several things have to be done, one after the other."""
    words = len(text.split())
    does = len({match.group().lower() for match in _DOES.finditer(text)})
    return (words >= 10 and does >= 3) or (words >= 12 and does >= 2 and bool(_THEN.search(text)))
