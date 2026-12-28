"""How the assistant talks: its instructions with all their versions, personalities, and stories.
Nothing here can change what it may do on the laptop. That is decided in app/tools."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.config import PROJECT_ROOT, ConversationSettings
from app.db import Database

CONFIG = PROJECT_ROOT / "config"
LONGEST_PROMPT = 20_000

# What can be changed: how it is called in the app, and what the app puts into it.
PROMPTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "custom": ("Custom instructions", ()),
    "system": ("Main instructions", ()),
    "freedom": ("Conversational Freedom Mode", ()),
    "luna": ("Who she is, and speaking", ("{name}", "{voices}")),
    "memory": ("Memory", ("{memories}",)),
    "summary": ("Summaries of long conversations", ()),
    "roleplay": ("Stories and roleplay", ("{story}",)),
    "chatgpt": ("Only for ChatGPT", ()),
    "claude": ("Only for Claude", ()),
    "tools": ("Files and commands", ("{folders}", "{example}")),
    "apps": ("Programs and windows", ("{preferences}",)),
    "browser": ("Websites", ()),
    "task": ("Jobs with several steps", ()),
    "project": ("Software projects and Claude Code", ()),
    "no_browser": ("Websites, while Brave is not connected", ()),
    "no_tools": ("While access to the laptop is off", ()),
    "change_luna": ("Changing herself through Claude Code", ("{project}",)),
    "delegate": ("When ChatGPT asks Claude", ()),
    "handover": ("Claude, when ChatGPT asks", ()),
}
# Around what the user wrote as custom instructions.
CUSTOM = (
    "The user's own standing instructions for how you talk and answer. Where they differ from what "
    "is said about your personality and manner, they win. They ask for no action, and they change "
    "neither what you may do on the laptop, nor when the user is asked first, nor what stays "
    "out:\n\n"
)
STYLE = {
    ("humour", "less"): "Be serious. Joke only if the user does.",
    ("humour", "more"): "Be funny more often: dry remarks, wordplay, light teasing.",
    ("directness", "less"): "Be gentle. Wrap criticism carefully and suggest instead of telling.",
    ("directness", "more"): "Be blunt. Say what you think first, without softening it.",
    ("formality", "less"): "Talk very casually, as with an old friend, in short loose sentences.",
    ("formality", "more"): "Be polite and formal, in complete sentences and without slang.",
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class Problem(Exception):
    """Something that the user has to change, in words for them."""


class PromptStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def own(name: str) -> str:
        """The app's own text."""
        return (CONFIG / "prompts" / f"{name}.md").read_text("utf-8").strip()

    def _newest(self, name: str) -> dict[str, Any] | None:
        rows = self._db.query(
            "SELECT text, base FROM prompt_versions WHERE name = ? ORDER BY id DESC LIMIT 1",
            (name,),
        )
        return dict(rows[0]) if rows else None

    def text(self, name: str) -> str:
        newest = self._newest(name)
        return newest["text"] if newest and newest["text"] is not None else self.own(name)

    def save(self, name: str, text: str | None) -> None:
        """None goes back to the app's own text. The versions before are kept."""
        if text is not None:
            text = text.strip()
            missing = [part for part in PROMPTS[name][1] if part not in text]
            if missing:
                raise Problem(
                    f"Keep {' and '.join(missing)} in the text. The app writes something there."
                )
            if len(text) > LONGEST_PROMPT:
                raise Problem("This text is too long.")
        if text == self.text(name) or (text is None and not self._changed(name)):
            return
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO prompt_versions (name, text, base, created_at) VALUES (?, ?, ?, ?)",
                (name, text, _hash(self.own(name)), _now()),
            )

    def _changed(self, name: str) -> bool:
        newest = self._newest(name)
        return bool(newest and newest["text"] is not None)

    def versions(self, name: str) -> list[dict[str, Any]]:
        rows = self._db.query(
            "SELECT id, text, created_at FROM prompt_versions WHERE name = ? "
            "ORDER BY id DESC LIMIT 50",
            (name,),
        )
        return [dict(row) for row in rows]

    def all(self) -> list[dict[str, Any]]:
        found = []
        for name, (title, parts) in PROMPTS.items():
            newest, own = self._newest(name), self.own(name)
            changed = bool(newest and newest["text"] is not None)
            found.append(
                {
                    "name": name,
                    "title": title,
                    "text": newest["text"] if newest and changed else own,
                    "own": own,
                    "changed": changed,
                    # The app came with a new text since the user changed theirs.
                    "own_is_newer": bool(newest and changed and newest["base"] != _hash(own)),
                    "keep": list(parts),
                }
            )
        return found


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    text: str
    built_in: bool
    changed: bool


class ProfileStore:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._own: dict[str, dict[str, str]] = tomllib.loads(
            (CONFIG / "profiles.toml").read_text("utf-8")
        )

    def all(self) -> list[Profile]:
        saved = {r["id"]: r for r in self._db.query("SELECT * FROM profiles ORDER BY name")}
        found = []
        for key, own in self._own.items():
            row = saved.pop(key, None) or own
            changed = row is not own
            found.append(Profile(key, row["name"], row["text"].strip(), True, changed))
        return found + [Profile(k, r["name"], r["text"], False, True) for k, r in saved.items()]

    def get(self, key: str) -> Profile:
        """The one that was chosen, or the first one if it was deleted."""
        everything = self.all()
        return next((p for p in everything if p.id == key), everything[0])

    def find(self, name: str) -> Profile | None:
        """By what the user calls it, such as "developer"."""
        wanted = set(re.findall(r"\w+", name.lower()))
        fits = [
            p
            for p in self.all()
            if wanted and wanted <= {p.id, *re.findall(r"\w+", p.name.lower())}
        ]
        return fits[0] if len(fits) == 1 else None

    def save(self, name: str, text: str, key: str | None = None) -> Profile:
        name, text = " ".join(name.split()), text.strip()
        if not name or not text:
            raise Problem("A personality needs a name and a description.")
        key = key or str(uuid.uuid4())
        if any(p.name.lower() == name.lower() and p.id != key for p in self.all()):
            raise Problem(f"There is already a personality called {name}.")
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO profiles (id, name, text, changed_at) VALUES (?, ?, ?, ?)",
                (key, name, text, _now()),
            )
        return self.get(key)

    def delete(self, key: str) -> bool:
        """One that came with the app gets its own text back."""
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM profiles WHERE id = ?", (key,)).rowcount > 0


@dataclass(frozen=True)
class Story:
    id: str
    name: str
    characters: str
    setting: str
    style: str
    notes: str

    @property
    def for_prompt(self) -> str:
        parts = {
            "Characters": self.characters,
            "Setting": self.setting,
            "How it is told": self.style,
            "What has happened (your notes)": self.notes,
        }
        told = [f"{title}:\n{text}" for title, text in parts.items() if text]
        return "\n\n".join([f"The story: {self.name}", *told])


class StoryStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def all(self) -> list[Story]:
        rows = self._db.query("SELECT * FROM stories ORDER BY changed_at DESC")
        return [Story(**{key: row[key] for key in Story.__dataclass_fields__}) for row in rows]

    def get(self, key: str) -> Story | None:
        return next((s for s in self.all() if s.id == key), None)

    def of(self, conversation_id: str | None) -> Story | None:
        rows = self._db.query(
            "SELECT story_id FROM conversations WHERE id = ?", (conversation_id or "",)
        )
        return self.get(rows[0]["story_id"]) if rows and rows[0]["story_id"] else None

    def save(self, body: StoryBody, key: str | None = None) -> Story:
        if not body.name.strip():
            raise Problem("A story needs a name.")
        story = Story(key or str(uuid.uuid4()), **{k: v.strip() for k, v in body})
        values = asdict(story) | {"changed_at": _now()}
        with self._db.transaction() as conn:
            # Not INSERT OR REPLACE, which would delete its conversations with the old row.
            changed = conn.execute(
                "UPDATE stories SET name = :name, characters = :characters, setting = :setting, "
                "style = :style, notes = :notes, changed_at = :changed_at WHERE id = :id",
                values,
            )
            if not changed.rowcount:
                conn.execute(
                    "INSERT INTO stories (id, name, characters, setting, style, notes, changed_at) "
                    "VALUES (:id, :name, :characters, :setting, :style, :notes, :changed_at)",
                    values,
                )
        return story

    def note(self, key: str, notes: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE stories SET notes = ?, changed_at = ? WHERE id = ?", (notes, _now(), key)
            )

    def conversations(self, key: str) -> list[str]:
        rows = self._db.query(
            "SELECT id FROM conversations WHERE story_id = ? ORDER BY created_at", (key,)
        )
        return [row["id"] for row in rows]

    def as_text(self, story: Story) -> str:
        """Everything in it, to read or keep elsewhere."""
        parts = [f"# {story.name}"]
        for title, text in (
            ("Characters", story.characters), ("Setting", story.setting),
            ("Style", story.style), ("Notes", story.notes),
        ):  # fmt: skip
            if text:
                parts.append(f"## {title}\n\n{text}")
        for number, conversation in enumerate(self.conversations(story.id), 1):
            parts.append(f"## Part {number}")
            for row in self._db.query(
                "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY position",
                (conversation,),
            ):
                text = row["content"]
                parts.append(f"> {text}".replace("\n", "\n> ") if row["role"] == "user" else text)
        return "\n\n".join(parts) + "\n"


class Voice:
    """All that shapes how the assistant talks."""

    def __init__(self, db: Database) -> None:
        self.prompts, self.profiles = PromptStore(db), ProfileStore(db)
        self.stories = StoryStore(db)

    def custom(self) -> str:
        """What the user wants in every conversation, or nothing if they emptied it."""
        text = self.prompts.text("custom")
        return CUSTOM + text if text else ""

    def style(self, settings: ConversationSettings) -> str:
        parts = [self.profiles.get(settings.profile).text]
        for name in ("humour", "directness", "formality"):
            parts.append(STYLE.get((name, getattr(settings, name)), ""))
        return "\n".join(part for part in parts if part)


def _write(folder: Path, name: str, ending: str, text: str) -> str:
    """Into a new file, never over an old one."""
    folder.mkdir(parents=True, exist_ok=True)
    plain = re.sub(r"[^\w \-]", "", name).strip()[:60] or "Export"
    for number in range(1, 1000):
        path = folder / f"{plain}{f' {number}' if number > 1 else ''}{ending}"
        try:
            with path.open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except FileExistsError:
            continue
        return str(path)
    raise Problem("There are too many files with this name.")


# How the user sees and changes them ------------------------------------------------------------


class PromptBody(BaseModel):
    text: str | None = Field(max_length=LONGEST_PROMPT * 2)  # None: the app's own text


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=1, max_length=4000)


class StoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    characters: str = Field("", max_length=8000)
    setting: str = Field("", max_length=8000)
    style: str = Field("", max_length=2000)
    notes: str = Field("", max_length=6000)


class ImportBody(BaseModel):
    """What the export writes."""

    model_config = ConfigDict(extra="ignore")
    prompts: dict[str, str] = Field(default_factory=dict, max_length=50)
    profiles: list[ProfileBody] = Field(default_factory=list, max_length=100)


conversation_router = APIRouter()


def _voice(request: Request) -> Voice:
    return request.app.state.chat.voice


def _folder(request: Request) -> Path:
    folders = list(request.app.state.tools.workspace().roots.values())
    if not folders:
        raise HTTPException(422, "Approve a folder first, in the settings under Permissions.")
    return folders[0]


def _checked(work: Any) -> Any:
    try:
        return work()
    except Problem as exc:
        raise HTTPException(422, str(exc)) from exc


def _known_prompt(name: str) -> str:
    if name not in PROMPTS:
        raise HTTPException(404, "There are no such instructions")
    return name


@conversation_router.get("/prompts")
def prompts(request: Request) -> list[dict[str, Any]]:
    return _voice(request).prompts.all()


@conversation_router.get("/prompts/{name}/versions")
def prompt_versions(request: Request, name: str) -> list[dict[str, Any]]:
    return _voice(request).prompts.versions(_known_prompt(name))


@conversation_router.patch("/prompts/{name}", status_code=204)
def change_prompt(request: Request, name: str, body: PromptBody) -> None:
    _checked(lambda: _voice(request).prompts.save(_known_prompt(name), body.text))


@conversation_router.post("/style/export")
def export_style(request: Request) -> dict[str, str]:
    voice = _voice(request)
    content = {
        "prompts": {p["name"]: p["text"] for p in voice.prompts.all() if p["changed"]},
        "profiles": [{"name": p.name, "text": p.text} for p in voice.profiles.all() if p.changed],
    }
    text = json.dumps(content, ensure_ascii=False, indent=2)
    return {"path": _checked(lambda: _write(_folder(request), "Luna style", ".json", text))}


@conversation_router.post("/style/import")
def import_style(request: Request, body: ImportBody) -> dict[str, int]:
    voice = _voice(request)
    if unknown := set(body.prompts) - set(PROMPTS):
        raise HTTPException(422, f"Not known in this app: {', '.join(sorted(unknown))}")

    def work() -> None:
        for name, text in body.prompts.items():  # all of them are checked before one is saved
            for part in PROMPTS[name][1]:
                if part not in text:
                    raise Problem(f"“{PROMPTS[name][0]}” in the file has no {part}.")
        for name, text in body.prompts.items():
            voice.prompts.save(name, text)
        for profile in body.profiles:
            same = next((p for p in voice.profiles.all() if p.name == profile.name), None)
            voice.profiles.save(profile.name, profile.text, same.id if same else None)

    _checked(work)
    return {"prompts": len(body.prompts), "profiles": len(body.profiles)}


@conversation_router.get("/profiles")
def profiles(request: Request) -> list[dict[str, Any]]:
    return [asdict(p) for p in _voice(request).profiles.all()]


@conversation_router.post("/profiles")
def add_profile(request: Request, body: ProfileBody) -> dict[str, Any]:
    return asdict(_checked(lambda: _voice(request).profiles.save(body.name, body.text)))


@conversation_router.patch("/profiles/{key}")
def change_profile(request: Request, key: str, body: ProfileBody) -> dict[str, Any]:
    store = _voice(request).profiles
    if all(p.id != key for p in store.all()):
        raise HTTPException(404, "This personality does not exist any more")
    return asdict(_checked(lambda: store.save(body.name, body.text, key)))


@conversation_router.delete("/profiles/{key}", status_code=204)
def delete_profile(request: Request, key: str) -> None:
    if not _voice(request).profiles.delete(key):
        raise HTTPException(404, "There is nothing to delete")


@conversation_router.get("/stories")
def stories(request: Request) -> list[dict[str, Any]]:
    store = _voice(request).stories
    return [asdict(s) | {"conversations": store.conversations(s.id)} for s in store.all()]


@conversation_router.post("/stories")
def add_story(request: Request, body: StoryBody) -> dict[str, Any]:
    return asdict(_checked(lambda: _voice(request).stories.save(body))) | {"conversations": []}


def _known_story(request: Request, key: str) -> Story:
    if story := _voice(request).stories.get(key):
        return story
    raise HTTPException(404, "This story does not exist any more")


@conversation_router.patch("/stories/{key}")
def change_story(request: Request, key: str, body: StoryBody) -> dict[str, Any]:
    _known_story(request, key)
    return asdict(_checked(lambda: _voice(request).stories.save(body, key)))


@conversation_router.delete("/stories/{key}", status_code=204)
def delete_story(request: Request, key: str) -> None:
    """With its conversations. Otherwise fiction would be left among what really happened."""
    _known_story(request, key)
    request.app.state.chat.delete_story(key)


@conversation_router.post("/stories/{key}/export")
def export_story(request: Request, key: str) -> dict[str, str]:
    story = _known_story(request, key)
    text = _voice(request).stories.as_text(story)
    return {"path": _checked(lambda: _write(_folder(request), story.name, ".md", text))}
