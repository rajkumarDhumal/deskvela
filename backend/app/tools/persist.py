"""What to do after a step that failed: try another way, but never without end.

The model gets this below the result of the step. It is not stored, because it is only about now."""

from __future__ import annotations

import json
import re
from typing import Any

MOST_IN_A_ROW = 4  # failures without a success between them
MOST_IN_ALL = 8  # in one reply
SAME_AGAIN = 3  # how often exactly the same step may fail

ENOUGH = 12  # after that nothing is carried out any more
ENOUGH_TOLD = (
    "Too much has failed in this reply, so nothing more is tried. Tell the user in one or two "
    "sentences what you tried, what is in the way, and what would help."
)

# Refusals and rules. Another way around them is never looked for.
_FINAL = re.compile(
    r"\bonly the user\b|\bonly they can\b|\bthe user (said no|does not want|has turned|has to|"
    r"declined)|\bgames? (are|is) never\b|\bis protected\b|\bnever (used|read|clicked)\b|"
    r"\bpassword field\b|\bpay(ing|ment)\b|\bnot allowed\b|\bas administrator\b|\baccess level\b|"
    r"\bdo not try again\b|^stopped\b|\btoo many tool calls\b|\bnobody can answer\b|\boutside\b",
    re.IGNORECASE,
)
_UNKNOWN = re.compile(r"\bunknown whether\b|\bpartly done\b|\bdid not answer\b", re.IGNORECASE)

_ABOUT_WINDOWS = (
    "read the window again and use the new numbers, scroll or search it with contains, use the "
    "menu or a key of the program, or look at the window"
)
_ABOUT_PAGES = (
    "read the page again and use the new numbers, look in its menus, or open the address directly"
)
_WAYS = {
    "open": "another spelling of the name, list_windows if it is open already, or its web page",
    "tell_claude_code": "call it once more with the same text",
    "open_page": "search for it, or another address of the same site",
    "read_page": "list_tabs for the right tab, or open the address again",
    "run_command": "read the error, and correct the command",
    "read_file": "search the approved folders for the name",
    **dict.fromkeys(
        ("click", "click_at", "type_text", "press_keys", "scroll", "read_window", "look_at_window"),
        _ABOUT_WINDOWS,
    ),
    **dict.fromkeys(("click_in_page", "fill_in_page", "move_in_page"), _ABOUT_PAGES),
}


def is_final(problem: str) -> bool:
    """Whether a rule or the user stands in the way, and not a mistake."""
    return bool(_FINAL.search(problem))


class Tries:
    """The failed steps of one reply."""

    def __init__(self, can_search: bool = False) -> None:
        self._can_search = can_search
        self._failed: dict[str, int] = {}
        self._row = 0
        self._all = 0
        self.last = ""  # the problem of the newest step, if it failed
        self.given_up = False
        self.refused = False  # the newest step met a rule or a no

    @staticmethod
    def _key(name: str, arguments: Any) -> str:
        return f"{name} {json.dumps(arguments, sort_keys=True, default=str)}"

    def next_step(self) -> None:
        """The plan has moved on, so this is about something else."""
        self._failed.clear()
        self._row, self._all, self.given_up = 0, 0, False

    def blocked(self, name: str, arguments: Any) -> str:
        """Why this step is not even tried once more."""
        if self._all >= ENOUGH and name != "work_plan":
            return ENOUGH_TOLD
        if self._failed.get(self._key(name, arguments), 0) < SAME_AGAIN:
            return ""
        return (
            f"Exactly this step has failed {SAME_AGAIN} times, so it was not tried again. Do "
            "something different, or tell the user what is in the way."
        )

    def after(self, name: str, arguments: Any, ok: bool, text: str) -> str:
        """What to add to the result."""
        if ok or name == "ask_claude":  # that one says itself how to go on
            self._row, self.last, self.refused = 0, "", False
            return ""
        self.last, self.refused = text, is_final(text)
        if self.refused:
            return ""
        key = self._key(name, arguments)
        self._failed[key] = self._failed.get(key, 0) + 1
        self._row += 1
        self._all += 1
        if self._row >= MOST_IN_A_ROW or self._all >= MOST_IN_ALL:
            self.given_up = True
            return (
                "Several ways have failed now. Stop trying. Tell the user in one or two sentences "
                "what you tried, what is in the way, and what would help."
            )
        if _UNKNOWN.search(text):
            return "First look whether it happened after all. Repeat it only if it did not."
        ways = _WAYS.get(name, "correct what the message says, or use another tool")
        hint = f"The wish is not fulfilled yet. Try another way before you answer: {ways}."
        if self._row >= 2 and self._can_search:
            hint += " If you do not know how it is done there, look it up on the web first."
        return hint
