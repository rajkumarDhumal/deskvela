"""Decides who answers: the local model, Claude or ChatGPT."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.config import Settings

Target = Literal["local", "cloud", "chatgpt"]  # "cloud" is Claude

_PRIVATE = re.compile(
    r"\b(confidential|keep (this|it) (private|secret)|between us|stay(s)? local|"
    r"(don'?t|do not|never) (send|share|upload)|offline only)\b",
    re.IGNORECASE,
)
_CODE = re.compile(r"```|Traceback \(most recent call last\)|^\s*at .+\(.+:\d+\)", re.MULTILINE)
_HARD = re.compile(
    r"\b(debug|refactor|architect(ure)?|race condition|deadlock|algorithm|complexity|prove|proof|"
    r"derive|optimi[sz]e|security review|code review|root cause|trade-?offs?|migrat(e|ion)|"
    r"in depth|thorough(ly)?|step[- ]by[- ]step)\b",
    re.IGNORECASE,
)
LONG_MESSAGE_CHARS = 1500


@dataclass(frozen=True)
class Decision:
    target: Target
    reason: str
    automatic: bool = False


def decide(
    settings: Settings,
    text: str,
    text_tokens: int,
    wanted: Target | None = None,
    cloud_installed: bool = True,
) -> Decision:
    mode = settings.routing.mode
    if wanted:
        return Decision(wanted, "You chose this for the message")
    if mode == "local":
        return Decision("local", "Local Only mode")
    if mode == "cloud":
        return Decision("cloud", "Claude mode")
    if mode == "chatgpt":
        return Decision("chatgpt", "ChatGPT mode")
    return _automatic(settings, text, text_tokens, cloud_installed)


def _automatic(settings: Settings, text: str, text_tokens: int, cloud_installed: bool) -> Decision:
    def choose(target: Target, reason: str) -> Decision:
        return Decision(target, reason, automatic=True)

    if not settings.cloud.enabled or not cloud_installed:
        return choose("local", "Claude is not available")
    if _PRIVATE.search(text):
        return choose("local", "You asked to keep this private")
    if not settings.local.allow_loading:
        return choose("cloud", "the local model is turned off")
    if text_tokens > settings.local.context_length // 2:
        return choose("cloud", "the message is too long for the local model")
    signals = [
        bool(_CODE.search(text)),
        len(text) > LONG_MESSAGE_CHARS,
    ]
    hard_words = {match.group().lower() for match in _HARD.finditer(text)}
    if sum(signals) + min(len(hard_words), 2) >= 2:
        return choose("cloud", "this looks like a hard technical or reasoning task")
    return choose("local", "An ordinary message")
