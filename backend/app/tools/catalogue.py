"""What a model is told about the tools. Every message carries it, so it has to be short.

The tools that are needed often come with everything about them. The others share one tool,
`ability`, that lists each in a line. It does nothing itself: the runner puts the real tool in its
place before any rule is applied, so questions, levels and the log are the same for both ways."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from app.providers.base import ToolSpec

ABILITY = "ability"
# In the catalogue, with what they are for. What is only for a certain wish says so.
SELDOM = {
    "enter_code": "“enter the code from my mail”, “put the OTP in”: the app takes it "
    "from the newest mail and types it into the page in front; you never see it",
    "write_file": "creates a text file or replaces all of it",
    "edit_file": "changes one part of a text file; old_text exactly as it is there",
    "move_file": "moves or renames",
    "delete_file": "to the Recycle Bin",
    "undo_files": "undoes what your file tools changed last",
    "look_at_project": "first look at a software project",
    "search_text": "finds text in all files of a folder",
    "calculate": "works out a sum exactly",
    "assistant_settings": "shows or changes who answers in this app, the model and effort; not for "
    "Claude Code in VS Code",
    "access_level": "shows how much you may do on this laptop, or lowers it",
    "self_improvement": "shows whether self-improvement mode is on, or turns it off; only the user "
    "can turn it on",
    "undo_self_change": "“undo your last change”: takes back what Claude Code changed in you",
    "developer_mode": "“turn on Developer mode”: progress of Claude Code and your answers "
    "beside the code",
    "move_yourself": "“go to the other screen”, “go to the top left”, “a bit higher”, “go where my "
    "mouse is”, “float around”: you move there yourself; for windows arrange_window",
    "show_yourself": "“hide”, “minimize yourself”: figure and window; “come back”: figure",
    "screens": "brightness, and which screens are used",
    "windows_setting": "switches one, or opens a settings page such as night light",
    "spotify": "plays, searches or queues music in the Spotify app, without its window",
    "power": "lock, sleep, restart or shut down",
    "save_preference": "what the user wants every time a program opens (when_opened yes, one step "
    "with open), or a list of steps to do at certain words",
    "use_preference": "does a saved list of steps",
    "forget_preference": "deletes one",
    "save_report": "the end of research: Markdown with [1] behind each statement for source 1",
    "forget_memory": "deletes a note about the user",
    "change_reminder": "lists, closes, puts off or deletes reminders",
    "day_overview": "what the user has today",
    "weekly_check": "“what went wrong lately”; name the two or three points that matter most",
    "conversation_style": "shows or changes how you talk",
    "custom_instructions": "“add this as a rule”: a rule for how you talk and answer",
    "speech_corrections": "words that speech recognition gets wrong again and again",
    "watch_mode": "“watch me”: you see which programs and pages the user uses and what they click",
    "recent_activity": "“what did I just do”, from watch mode",
    "shown_task": "“watch me once”: the user shows you a task and you repeat it later by name",
    "save_shown_task": "keeps the task that was just shown",
    "night_shift": "“do this while I sleep”: a list that Claude Code works through at night; "
    "items: one complete task each",
    "speaking_up": "“don't tell me anything for an hour”: your own notices",
    "held_back": "“what did you want to tell me?”",
    "perfect_memory": "switches the memory of what was open earlier",
    "search_history": "finds windows and websites that were open earlier",
}


def compact(schema: Any) -> Any:
    """A schema without what a model does not need. The app checks with the full one."""
    return _compact(schema, schema.get("$defs", {}))


def _compact(schema: Any, known: dict[str, Any]) -> Any:
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        inner = known[schema["$ref"].rsplit("/", 1)[1]]
        return _compact(inner | {k: v for k, v in schema.items() if k != "$ref"}, known)
    if "anyOf" in schema:
        kinds = [kind for kind in schema["anyOf"] if kind.get("type") != "null"]
        around = {k: v for k, v in schema.items() if k != "anyOf"}
        if len(kinds) == 1:
            return _compact(kinds[0] | around, known)
        if all("enum" in kind for kind in kinds):
            values = [value for kind in kinds for value in kind["enum"]]
            return _compact({"type": "string", "enum": values} | around, known)
    kept: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "properties":
            kept[key] = {name: _compact(about, known) for name, about in value.items()}
        elif key == "items":
            kept[key] = _compact(value, known)
        elif key == "anyOf":
            kept[key] = [_compact(kind, known) for kind in value]
        elif key == "default":
            if value not in (None, "", False, []):
                kept[key] = value
        elif key in ("type", "enum", "const", "description", "required", "minimum", "maximum"):
            kept[key] = value
    if "enum" in kept:
        kept.pop("type", None)
    return kept


def _kind(about: dict[str, Any], inside: bool = False) -> str:
    if "enum" in about:
        return "|".join(map(str, about["enum"]))
    match about.get("type"):
        case "boolean":
            return "true|false"
        case "integer" | "number":
            return "number"
        case "array":
            return f"[{_kind(about.get('items', {}), True)}]"
        case "object":
            inner = about.get("properties", {})
            return "{" + ", ".join(_field(n, a, about) for n, a in inner.items()) + "}"
    return "text" if inside else ""


def _field(name: str, about: dict[str, Any], schema: dict[str, Any]) -> str:
    kind = _kind(about)
    optional = "" if name in schema.get("required", []) else "?"
    return f"{name}{optional}: {kind}" if kind else f"{name}{optional}"


def signature(spec: ToolSpec) -> str:
    fields = spec.parameters.get("properties", {})
    inside = ", ".join(_field(name, about, spec.parameters) for name, about in fields.items())
    return f"{spec.name}({inside})"


def in_short(specs: Iterable[ToolSpec]) -> tuple[ToolSpec, ...]:
    """The tools of a cloud model, the seldom ones in one."""
    specs = tuple(specs)
    seldom = [spec for spec in specs if spec.name in SELDOM]
    if len(seldom) < 4:
        return specs
    lines = "\n".join(f"- {signature(spec)}: {SELDOM[spec.name]}" for spec in seldom)
    ability = ToolSpec(
        ABILITY,
        "Uses one of the abilities below, just like a tool. Fields with ? can be left out. "
        f"With only its name you get all details of one.\n{lines}",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "object", "description": 'Such as {"do": "show"}'},
            },
            "required": ["name"],
        },
    )
    return (*(spec for spec in specs if spec.name not in SELDOM), ability)


def details(spec: ToolSpec) -> str:
    fields = json.dumps(spec.parameters, ensure_ascii=False)
    return f"{spec.name}: {spec.description}\nArguments: {fields}"


def unwrap(arguments: Any) -> tuple[str, Any, bool]:
    """The tool that is meant, its arguments, and whether any were given. Models also write the
    arguments as text, or beside the name."""
    if not isinstance(arguments, dict):
        return "", {}, False
    name = str(arguments.get("name") or "").strip().rsplit("__", 1)[-1]
    beside = {key: value for key, value in arguments.items() if key not in ("name", "arguments")}
    given = arguments.get("arguments")
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            return name, given, True  # refused by the real tool, with its details
    if beside and not given:
        given = beside
    return name, given or {}, bool(given)
