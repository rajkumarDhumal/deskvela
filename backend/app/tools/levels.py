"""What the assistant may do at each access level. This is the only place that decides whether a
step happens at once, needs a yes, or is refused. The tools only describe what a step is, by fixed
rules, and no model has a say in it.

look: reads and answers, and changes nothing.
everyday: ordinary use of programs, windows and websites. It asks before files change, before
commands, and before whatever may have consequences or is not recognised.
full: does what it is asked to do, and asks only before what is important or cannot be undone.

At every level passwords, payments and games are left to the user; the tools refuse those.
"""

from __future__ import annotations

from typing import Literal

from app.config import Level
from app.tools.registry import Action, Tool

Verdict = Literal["do", "ask", "refuse"]
ORDER: tuple[Level, ...] = ("look", "everyday", "full")
NAMES: dict[Level, str] = {"look": "Look only", "everyday": "Everyday", "full": "Full"}
WHAT: dict[Level, str] = {
    "look": "You can read and answer, but not open or change anything.",
    "everyday": "You can use programs, windows and websites. The app asks the user before files "
    "change, before commands, and before anything that may have consequences.",
    "full": "You can also change files and run commands at once, in all personal folders. The app "
    "asks the user before anything important or that cannot be undone.",
}
# These only look at a program, and change nothing in it.
LOOKING = {
    "read_window",
    "scroll",
    "look_at_window",
    "look_at_screen",
    "show_on_screen",
    "guide_step",
}
_ONLY_LOOKS = LOOKING | {"laptop_status", "restart_app", "list_tabs", "read_page"}
REFUSED = (
    "Nothing was done. The access level is “Look only”, so you can read and answer, but not change "
    "or open anything. Tell the user. Only they can choose a higher level, in the settings of this "
    "app."
)


def verdict(tool: Tool, action: Action, level: Level) -> Verdict:
    if tool.risk in ("none", "read", "memory", "delegate"):
        return "ask" if action.deletes or action.confirms else "do"
    unsure = _may_have_consequences(tool, action)
    if level == "look":
        if tool.name == "restart_app" and action.important:
            return "ask"
        opens = tool.name == "open_page" and not unsure
        return "do" if opens or tool.name in _ONLY_LOOKS else "refuse"
    if action.deletes or action.confirms or action.important:
        return "ask"
    return "ask" if level == "everyday" and unsure else "do"


def _may_have_consequences(tool: Tool, action: Action) -> bool:
    if action.deletes or action.confirms or action.important:
        return True
    if tool.risk == "app":
        return action.always_ask
    if tool.risk == "site":  # opening a site for the first time is no consequence
        return action.always_ask and not action.visit
    return not action.free  # changes of files, commands, and everything about the laptop
