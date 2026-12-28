"""What a spoken sentence means: a message, "stop", or the answer to an open question.

A plain "yes" allows what was asked. The words of the question may follow, such as "yes, delete it".
Any other words make it unclear, and "no" wins over everything else.
"""

from __future__ import annotations

import re
from collections.abc import Set

Names = Set[str]
SEND = "send it"
GO_AHEAD = "go ahead"
SEND_LONG = "send all of it"
BUY = "buy it"
RUN_LONG = "run all of it"  # the command was too long to be read aloud completely
_YES = {"yes", "yeah", "yep", "yup", "ya", "okay", "ok", "sure"}
_NO = {"no", "nope", "nah", "not", "don't", "dont", "never", "stop", "cancel", "decline", "deny",
       "refuse", "wait", "abort"}  # fmt: skip
_THINKING = {"um", "uh", "hmm", "now", "so"}
_FILLERS = _THINKING | {"please"}
_STOP = {"stop", "cancel", "quiet"}
_WITH_STOP = {"please", "be", "it", "that", "this", "now", "talking", "reading", "speaking",
              "everything", "ok", "okay"}  # fmt: skip
_BEFORE_NAME = {"hey", "hi", "hello", "ok", "okay", "so", "um", "uh", "and", "yes", "please", "a"}
# Never learnt as the name, or ordinary talk would become a message.
_ORDINARY = frozenset(
    """
    a about all allow alone am an and any are as at be been but by can close come could did do
    does down for from get give go good got had has have he hello her here hey hi him his how i
    if in into is it its just know later let like line loan long look low lunch made make many
    may me moon more much my new no noon not now of oh ok okay on one open or our out over play
    please put right run said say see she show so some soon stop sure take tell than thank
    thanks that the their them then there these they this time to too turn two uh um up us very
    was way we well were what when where which who why will with would yeah yes you your
    """.split()  # noqa: SIM905
)
_PHRASES = {"Delete": "delete it", "Move": "move it", "Run": "run it", "Ask": SEND, "Send": SEND,
            "Create": "write it", "Replace": "write it", "Change": "write it"}  # fmt: skip

# What the speech recognition writes instead, although the same was said. Never another action.
_MISHEARD = {"deleted": "deleteit", "deletedit": "deleteit", "sentit": "sendit", "ranit": "runit",
             "rightit": "writeit", "movedit": "moveit", "gohead": "goahead",
             "byit": "buyit", "closedit": "closeit"}  # fmt: skip


def words(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("-", " ")
    return re.sub(r"[^a-z0-9' ]+", " ", text).split()


def decides_something(text: str) -> bool:
    """Whether it consists only of words that answer a question or stop something."""
    said = set(words(text))
    return bool(said & (_YES | _NO | _STOP)) and said <= _YES | _NO | _STOP | _WITH_STOP | _FILLERS


def is_ordinary(text: str) -> bool:
    """A single word that people often say. Replacing it would change other sentences."""
    said = words(text)
    return len(said) < 2 and (len(text.strip()) < 6 or set(said) <= _ORDINARY)


def phrases_for(
    summary: str, choices: list[str], shortened: bool = False, phrase: str = ""
) -> dict[str, str]:
    """What has to be said after "yes" for each choice. `summary` was written by the app."""
    if "allow_app" in choices:
        return {"allow_app": GO_AHEAD}
    if "allow_reads" in choices:
        return {"allow": GO_AHEAD, "allow_reads": "allow all reading"}
    if phrase:
        return {"allow": phrase}
    if shortened:
        return {"allow": RUN_LONG}
    return {"allow": _PHRASES.get(summary.split(" ", 1)[0], "do it")}


def understand_answer(text: str, phrases: dict[str, str]) -> str | None:
    """The decision, or None if it is not clear. "No" wins over everything else."""
    said = [word for word in words(text) if word not in _FILLERS]
    if _NO & set(said):
        return "decline"
    rest = list(said)
    while rest and rest[0] in _YES:
        rest.pop(0)
    joined = "".join(rest)  # "go a head" is the same as "go ahead"
    if set(said) <= {"ok", "okay"} and _THINKING & set(words(text)):
        return None  # "Okay, so ..." is how a question starts, too
    if said and joined.removeprefix("goaheadand") in ("", "goahead", "doit", "runit"):
        return next(iter(phrases))
    for decision, phrase in phrases.items():
        wanted = longer(phrase).replace(" ", "")
        said_it = joined.removeprefix("goaheadand") if joined.startswith("goaheadand") else joined
        said_it = _MISHEARD.get(said_it, said_it)
        if said_it == phrase.replace(" ", "") or joined == wanted:
            return decision
    return None


def longer(phrase: str) -> str:
    """The same approval in more words, from which the voice can be recognised better."""
    return "go ahead and do it" if phrase == GO_AHEAD else f"go ahead and {phrase}"


def ask_again(why: str) -> str:
    """What the app says if an answer did not count. The microphone may hear it, and answers count
    meanwhile, so it must not contain one."""
    if why == "voice":
        return "Was that you? Say it again."
    return "Sorry, what was that? Say it again."


def is_stop(text: str, name: str, also: Names = frozenset()) -> bool:
    """Only a bare "stop", with or without the name. "Stop the music" is a message."""
    said = words(text)
    ways = [said, words(after_name(text, name, also) or "")]
    if said and _sounds_like(said[-1], name):  # "Stop Luna", also without a pause
        ways.append(said[:-1])
    return any(
        len(way) <= 5 and _STOP & set(way) and set(way) <= _STOP | _WITH_STOP for way in ways
    )


def after_name(text: str, name: str, also: Names = frozenset()) -> str | None:
    """The message in "Hey Luna, what is new?", or None if the name was not said. It may be a little
    misheard at the start, such as Lunar, or come last after a pause. `also` is what the app
    understood when the user taught it the name. The voice is checked separately."""
    found = list(re.finditer(r"[\w']+", text))
    said = [match[0].lower() for match in found]
    first = 0
    while first < min(2, len(said)) and said[first] in _BEFORE_NAME:
        first += 1
    message = None
    pair = "".join(said[first : first + 2]).replace("oo", "u")
    if len(said) > first and (
        _sounds_like(said[first], name)
        or said[first].replace("oo", "u") in also
        or (_lost_its_start(said[first], name) and _is_called(text[found[first].end() :]))
    ):
        message = text[found[first].end() :]
    elif len(said) > first + 1 and (pair == name.lower() or pair in also):  # "Lu na"
        message = text[found[first + 1].end() :]
    elif last := re.search(rf"([,;]|(?<=[.?!]))\s*{re.escape(name)}\W*$", text, re.IGNORECASE):
        message = text[: last.start()]  # not "Who is Luna?"
    if message is None:
        return None
    message = re.sub(r"^[\s,.!?:;–—-]+|[\s,:;–—-]+$", "", message)
    return message[:1].upper() + message[1:]


def name_like(text: str) -> str:
    """What to remember when this was understood instead of the name, or nothing."""
    said = words(text)
    while said and said[0] in _BEFORE_NAME:  # left out when the name is looked for, too
        said.pop(0)
    if not 1 <= len(said) <= 2 or set(said) <= _ORDINARY | _YES | _NO | _STOP:
        return ""
    joined = "".join(said).replace("oo", "u")
    return joined if 3 <= len(joined) <= 12 and joined not in _ORDINARY else ""


def _lost_its_start(word: str, name: str) -> bool:
    """Una or Nuna instead of Luna: a microphone that was quiet often swallows the first sound."""
    word, rest = word.replace("oo", "u"), name.lower().replace("oo", "u")[1:]
    return len(rest) >= 3 and word not in _ORDINARY and word in (rest, word[:1] + rest)


def _is_called(rest: str) -> bool:
    """After the name of somebody who is spoken to, the recogniser writes a comma or a full stop."""
    return not rest or rest[0] in ",.!?"


def _sounds_like(word: str, name: str) -> bool:
    """At most one letter after the first is different, missing or added. "oo" counts as "u"."""
    name, word = name.lower().replace("oo", "u"), word.replace("oo", "u")
    if word == name or word == f"{name}'s":
        return True
    if len(name) < 4 or abs(len(word) - len(name)) > 1 or word[:1] != name[0]:
        return False
    short, long = sorted((word, name), key=len)
    at = next((i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), len(short))
    return short[at + (len(short) == len(long)) :] == long[at + 1 :]
