"""Turns written text into something that can be read aloud."""

from __future__ import annotations

import re

LONGEST_COMMAND = 160
LONGEST_QUESTION = LONGEST_COMMAND + 80
# In a command or a file name every sign counts, so none may be left out.
_SIGNS = {"*": "star", "|": "pipe", ";": "semicolon", "&": "ampersand", ">": "greater than",
          "<": "less than", "$": "dollar", "%": "percent", "~": "tilde", "#": "hash",
          "`": "backtick", "=": "equals", "+": "plus"}  # fmt: skip


_ADDRESS = re.compile(r"https?://([^\s/?#'\"|;&()<>]+)([^\s'\"|;&()<>]*)", re.IGNORECASE)
LONGEST_PATH = 60  # of an address in a command. It decides whose program runs


_SHORT_FORMS = {"e.g.": "for example", "i.e.": "that is", "vs.": "versus", "approx.": "about",
                "Dr.": "Dr", "Mr.": "Mr", "Mrs.": "Mrs", "Ms.": "Ms",
                "Prof.": "Professor"}  # fmt: skip
_UNITS = {"KB": "kilobyte", "MB": "megabyte", "GB": "gigabyte", "TB": "terabyte"}
_MONEY = {"$": "dollars", "€": "euros", "£": "pounds", "₹": "rupees"}


def _in_words(text: str) -> str:
    """What a voice would spell, read in the wrong order, or take for the end of a sentence."""
    for short, words in _SHORT_FORMS.items():
        text = re.sub(rf"(?<![\w.]){re.escape(short)}(?=[\s,])", words, text)

    def unit(match: re.Match[str]) -> str:
        words = _UNITS[match[2]] + ("" if match[1] == "1" else "s")
        return f"{match[1]} {words}{' per second' if match[3] else ''}"

    text = re.sub(r"(?<![\w.])(\d[\d.,]*)[ \u00a0]?([KMGT]B)(/s|ps)?\b", unit, text)
    text = re.sub(
        r"([$€£₹])[ ]?(\d[\d,]*(?:\.\d+)?)((?: (?:thousand|million|billion|lakh|crore))?)",
        lambda m: f"{m[2]}{m[3]} {_MONEY[m[1]]}",
        text,
    )
    text = re.sub(r"(?<=\d)[ ]?×[ ]?(?=\d)", " times ", text)
    text = re.sub(r"(?<=\d)x(?=\d)", " by ", text)
    return re.sub(r"(?<![\w~])~[ ]?(?=\d)", "about ", text)


def speakable(text: str) -> str:
    text = _in_words(text)
    text = re.sub(r"(?<=\d)[ \t]*\*[ \t]*(?=\d)", " times ", text)
    text = re.sub(r"\b(?:[A-Za-z]\.){2,}", lambda m: m[0].replace(".", ""), text)  # p.m.
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links and pictures
    text = re.sub(r"https?://\S+", "a web address", text)
    text = re.sub(r"^\s*(?:[-*+]|#{1,6}|>)\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*[-=_*|: ]{3,}$", "", text, flags=re.M)  # rules and table borders
    text = re.sub(r"[*`~“”\"]|(?<!\w)_|_(?!\w)", "", text).replace("|", ", ")
    text = re.sub(r"(?<=\w)[/\\](?=\w)", ", ", text)
    text = re.sub(r"(?<=\w)\.([A-Za-z]\w*)", _ending, text)
    text = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", text)  # emoji
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


def _ending(match: re.Match[str]) -> str:
    """notes.txt is read as "notes dot T X T", but example.com as "example dot com"."""
    ending = match[1]
    spell = len(ending) <= 3 and ending.lower() not in ("com", "org", "net")
    return " dot " + (" ".join(ending.upper()) if spell else ending)


def _literal(text: str) -> str:
    """Names the signs in a command or file name. What it returns is not changed by `speakable`."""

    def address(match: re.Match[str]) -> str:
        host = match[1].rsplit("@", 1)[-1]  # what comes before "@" only looks like the address
        return f" the web address {host}{match[2].replace('/', ' slash ')} "

    text = _ADDRESS.sub(address, text)
    text = re.sub(r"(?<!\S)\.\.?(?=[\\/\s]|$)", lambda m: " dot" * len(m[0]), text)
    text = "".join(f" {_SIGNS[sign]} " if sign in _SIGNS else sign for sign in text)
    return re.sub(r"\s+", " ", re.sub(r"[\[\](){}]", ", ", text)).strip()


def _command(summary: str, detail: str) -> str | None:
    """The complete command if this question is about one."""
    return detail.strip() if summary.startswith("Run ") else None


def is_shortened(summary: str, detail: str) -> bool:
    command = _command(summary, detail)
    if command is None:
        return False
    paths = (match[2] for match in _ADDRESS.finditer(command))
    return (
        len(command) > LONGEST_COMMAND
        or "\n" in command
        or any(len(path) > LONGEST_PATH for path in paths)
    )


def question_aloud(summary: str, detail: str, warn: str = "", spoken: str = "") -> str:
    """One short question, as the user wants it. What else there is to know is on the card, under
    Details. Only `warn` is always said: the one thing that could make somebody say no."""
    command = _command(summary, detail)
    if spoken:
        question = _literal(spoken)
    elif command is not None and is_shortened(summary, detail):
        question = "Run a long command? Please look at the details first."
    else:
        if command is not None:
            summary = f"{summary.partition(': ')[0]}: {command}"
        question = _literal(summary[:LONGEST_QUESTION].rstrip("…")) + "?"
    return f"{warn} {question}".strip()
