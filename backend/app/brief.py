"""Around a prompt or message that she types or sends, the user wants almost no words: they see its
text. A rule in the instructions is forgotten now and then, so this is done by the app."""

from __future__ import annotations

import re
from typing import Literal

Said = Literal["", "typed", "sent"]  # what certainly happened to a prompt
WORDS: dict[Said, str] = {"typed": "Typed.", "sent": "Sent."}
MOST_SENTENCES = 2
# Steps that only lead to the prompt or check it. After others, the answer is about them as well.
ON_THE_WAY = frozenset(
    """claude_code_progress click click_at click_in_page fill_in_page list_tabs list_windows
    look_at_project look_at_screen look_at_window move_in_page open_page press_keys read_file
    read_page read_window scroll search_text show_tab type_text
    """.split()  # noqa: SIM905
)
# In every sentence about sending, so they do not show that a prompt is repeated.
_USUAL = frozenset(
    """about again already also answer arrived asked been claude code done finished from going have
    here into just luna deskvela message please need prompt ready send sending sent should some tell
    text that them then there they this want went what when which will with work working would your
    """.split()  # noqa: SIM905
)
# The app tells this by itself.
_PROMISES = re.compile(r"\b(I'll|I will|I’ll|will) (tell|let) you\b", re.IGNORECASE)


_PROBLEM = re.compile(
    r"\b(could ?n[o’']?t|could not|can[’']?t|cannot|unable|fail\w*|errors?|problems?|went wrong"
    r"|did(n[’']t| not) (go|work|take|arrive|send)|not sure|not certain|twice|duplicate|stuck"
    r"|cut off|missing|limit|signed out|logged out|sign in|log in|offline)\b",
    re.IGNORECASE,
)


def rule(said: Said) -> str:
    """What a tool tells the model after it typed or sent a prompt."""
    return (
        f" Answer only “{WORDS[said]}”. The user sees the text, so never repeat, sum up or explain "
        "it. Only if something went wrong, add that in one sentence."
    )


def _content(text: str) -> set[str]:
    """What it is about: the starts of longer words, so that "fixes" is the same as "fix"."""
    found = re.findall(r"[^\W_]{4,}", text.lower())
    return {word[:5] for word in found if word not in _USUAL}


def repeats(sentence: str, prompt: str) -> bool:
    said, there = _content(sentence), _content(prompt)
    shared = len(said & there)
    return shared >= 2 and shared >= len(said) / 2


def only(text: str, prompt: str, said: Said) -> str:
    """“Typed.” or “Sent.”, and at most one sentence about a problem."""
    there = _content(prompt)
    for sentence in re.split(r"(?<=[.!?…])\s+", " ".join(text.split())):
        about = _content(sentence)
        if _PROBLEM.search(sentence) and len(about & there) * 2 < max(1, len(about)):
            return f"{WORDS[said]} {sentence}"
    return WORDS[said]


def brief(text: str, prompt: str, most: int | None = MOST_SENTENCES) -> str:
    """The text without sentences that repeat the prompt, announce a list, or promise news."""
    kept: list[str] = []
    count = 0
    for line in text.strip().splitlines():
        sentences = []
        for sentence in re.split(r"(?<=[.!?…])\s+", line.strip()):
            plain = sentence.strip(" *_#-")
            if not plain or plain.endswith(":") or _PROMISES.search(plain):
                continue
            if repeats(plain, prompt) or (most is not None and count >= most):
                continue
            count += 1
            sentences.append(sentence)
        kept.append(" ".join(sentences))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
