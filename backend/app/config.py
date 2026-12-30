"""Configuration: shipped TOML defaults, overridden by the user's settings.json."""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.browser.sites import parse

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FOLDER = "~/Documents/PersonalAI"


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoggingSettings(Section):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    max_file_mb: int = Field(5, ge=1, le=100)
    backup_files: int = Field(3, ge=0, le=20)


class MonitoringSettings(Section):
    interval_seconds: float = Field(2.0, ge=0.5, le=60)


class LocalSettings(Section):
    model: str = Field("qwen3.5-text:4b-q4_K_M", min_length=1)
    allow_loading: bool = True
    context_length: int = Field(8192, ge=1024, le=262144)
    gpu_layers: int = Field(-1, ge=-1, le=999)
    keep_alive_minutes: int = Field(10, ge=1, le=1440)
    thinking: bool = False
    flash_attention: bool = True
    kv_cache_type: Literal["f16", "q8_0", "q4_0"] = "f16"


class RoutingSettings(Section):
    mode: Literal["local", "auto", "cloud", "chatgpt"] = "local"


ClaudeEffort = Literal["auto", "low", "medium", "high", "xhigh", "max"]


class CloudSettings(Section):
    enabled: bool = False
    model: Literal["haiku", "sonnet", "opus"] = "opus"
    effort: ClaudeEffort = "auto"  # auto: what Claude Code chooses for the model
    opus_for_hard: bool = True  # requests that need thought go to Opus. See app/thought.py
    confirm: Literal["when_needed", "always"] = "when_needed"
    context_length: int = Field(48000, ge=2048, le=200_000)

    @property
    def strongest(self) -> Literal["sonnet", "opus"]:
        """For hard work. Opus uses up much more of the plan, so only if the user chose it."""
        return "opus" if self.model == "opus" or self.opus_for_hard else "sonnet"


class ChatGptSettings(Section):
    enabled: bool = False
    model: str = Field("gpt-6-luna", pattern=r"^[a-z0-9.\-]{1,64}$")
    thinking: Literal["low", "medium", "high"] = "medium"
    delegate: bool = True  # may hand hard tasks to Claude, if Claude is enabled too
    confirm: Literal["when_needed", "always"] = "when_needed"
    context_length: int = Field(48000, ge=2048, le=200_000)


def _protected_folders() -> list[Path]:
    """Places with passwords, sign-ins, programs, or this app's own rules and data."""
    names = ("APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)",
             "PROGRAMDATA")  # fmt: skip
    return [*(Path(os.environ[n]) for n in names if n in os.environ), PROJECT_ROOT, data_dir()]


def folder_problem(folder: str) -> str | None:
    """Why a folder can never be approved for the tools, or None."""
    path = Path(folder).expanduser()
    if folder.startswith(("\\\\", "//")) or not path.is_absolute():
        return "Choose a folder on this laptop, with its full path."
    path, home = Path(os.path.normpath(path)), Path.home()
    if home.is_relative_to(path):  # also covers C:\ itself
        return "This is too broad. Choose a folder inside your user folder."
    if path.is_relative_to(home) and path.relative_to(home).parts[0].startswith("."):
        return "Hidden folders often hold keys and sign-ins, so they cannot be approved."
    for protected in _protected_folders():
        if path.is_relative_to(protected) or protected.is_relative_to(path):
            return "This holds Windows, programs, sign-ins or this app itself."
    return None


MOST_TRUSTED = 100  # sites
# What the assistant may do, and when it asks. See tools/levels.py.
Level = Literal["look", "everyday", "full"]


class ToolSettings(Section):
    enabled: bool = True
    apps: bool = True
    browser: bool = True
    level: Level = "everyday"
    # Tells the user when Claude Code in VS Code is finished or waits for them.
    claude_code_news: bool = True
    # Prompts about this app itself go to Claude Code without a question. See tools/improving.py.
    self_improvement: bool = False
    # Shows the work of Claude Code and Luna's full answers beside the code. See app/developer.py.
    developer_mode: bool = False
    # Tells her with every message which windows are visible. See tools/sight.py.
    shared_view: bool = True
    morning: bool = True  # tells once in the morning what the day holds
    # Read and opened without a question. Added by the user, or by their yes to a question.
    trusted_sites: list[str] = Field(default_factory=list, max_length=MOST_TRUSTED)
    folders: list[str] = Field(default_factory=lambda: [DEFAULT_FOLDER], max_length=20)

    @model_validator(mode="before")
    @classmethod
    def _without_old_names(cls, given: Any) -> Any:
        """The level replaced this setting. An old file must not be thrown away because of it."""
        if isinstance(given, dict):
            return {name: value for name, value in given.items() if name != "questions"}
        return given

    @field_validator("trusted_sites")
    @classmethod
    def _check_sites(cls, trusted: list[str]) -> list[str]:
        return list(dict.fromkeys(parse(site).site for site in trusted))

    @field_validator("folders")
    @classmethod
    def _check_folders(cls, folders: list[str]) -> list[str]:
        for folder in folders:
            if problem := folder_problem(folder):
                raise ValueError(problem)
        return folders


# What people say to this app and speech recognition easily takes for something else.
EXPECTED_WORDS = (
    "Claude Code",
    "Claude",
    "ChatGPT",
    "Personal AI",
    "VS Code",
    "Steam",
    "War Thunder",
    "Brave",
    "prompt",
    "please",
)
Word = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .'&+-]{1,39}$")
]


class Correction(Section):
    """What the speech recognition writes, and what the user really said."""

    heard: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    meant: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


MOST_CORRECTIONS = 60
VoiceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,40}$")]
Speed = Annotated[float, Field(ge=0.7, le=1.6)]


class VoiceSettings(Section):
    name: str = Field("Deskvela", pattern=r"^[A-Za-z]{2,20}$")  # said first to send a message
    voice: VoiceId = "bella"  # see app/voice/speaking.py
    speed: Speed = 1.05  # of every voice without one of its own
    speeds: dict[VoiceId, Speed] = Field(default_factory=dict, max_length=40)
    precise: bool = True  # a second model checks what was understood: better, but heavier
    best: bool = False  # the most accurate one instead, which needs 3.6 GB of memory
    read_answers: bool = True
    read_prompts: bool = False  # what goes to Claude Code is read before the yes
    name_needed: bool = True  # false: whatever the user says is a message
    at_start: bool = False  # turned on together with the app
    microphone: str = Field("", max_length=200)  # as the interface knows it; empty: the standard
    words: list[Word] = Field(default_factory=lambda: list(EXPECTED_WORDS), max_length=40)
    corrections: list[Correction] = Field(
        default_factory=lambda: [
            Correction(heard="self-employment mode", meant="self-improvement mode"),
        ],
        max_length=MOST_CORRECTIONS,
    )

    @model_validator(mode="before")
    @classmethod
    def _without_number(cls, given: Any) -> Any:
        """Voices had numbers before Piper came. A file with one must not be refused."""
        if isinstance(given, dict):
            return {key: value for key, value in given.items() if key != "speaker"}
        return given

    @property
    def expected(self) -> list[str]:
        """What the user is likely to say: her name, their own words, and what corrections mean."""
        return [self.name, *self.words, *(correction.meant for correction in self.corrections)]

    @property
    def own_speed(self) -> float:
        return self.speeds.get(self.voice, self.speed)


class WatchSettings(Section):
    """Watch mode and learning. What may never be kept is in watch/private.py, and no setting."""

    enabled: bool = False  # only the user's own words or the switch turn it on
    keep_days: int = Field(7, ge=1, le=30)
    excluded_apps: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2,
                                                         max_length=60)]] = Field(
        default_factory=list, max_length=60
    )  # fmt: skip
    excluded_sites: list[str] = Field(default_factory=list, max_length=60)
    review: bool = True  # once a day, a few shortened examples go to Claude

    @field_validator("excluded_sites")
    @classmethod
    def _check_sites(cls, excluded: list[str]) -> list[str]:
        return list(dict.fromkeys(_site(site) for site in excluded))


Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class SpeaksUpSettings(Section):
    """What she tells by herself. News of Claude Code has its switch in ToolSettings. Reminders and
    timers are not part of this: the user set them for a time."""

    enabled: bool = True
    battery: bool = True
    plans: bool = True  # jobs with several steps that were left unfinished
    prompts: bool = True  # prepared for an ability she does not have, and waiting for the user
    quiet_hours: bool = True
    quiet_from: Clock = "23:00"
    quiet_to: Clock = "07:00"
    most_per_hour: int = Field(6, ge=1, le=30)


def _site(text: str) -> str:
    """Also a sign-in page, which can be excluded but never opened."""
    host = re.sub(r"^\w+://", "", text.strip().lower()).split("/")[0].removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        raise ValueError("This is not a website, such as example.com.")
    return host


class RecallSettings(Section):
    """Perfect memory: what was open when. It leaves out what watch mode leaves out."""

    enabled: bool = False  # only the user's own words or the switch turn it on
    keep_days: int = Field(7, ge=1, le=30)


class MemorySettings(Section):
    enabled: bool = True
    learn: bool = True  # false: only what the user asks to remember


Amount = Literal["less", "normal", "more"]


class ConversationSettings(Section):
    """How the assistant talks. It never changes what it may do."""

    profile: str = Field("companion", max_length=60)
    humour: Amount = "normal"
    directness: Amount = "normal"
    formality: Amount = "normal"
    freedom: bool = True  # Conversational Freedom Mode


class Settings(Section):
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    monitoring: MonitoringSettings = Field(default_factory=MonitoringSettings)
    local: LocalSettings = Field(default_factory=LocalSettings)
    routing: RoutingSettings = Field(default_factory=RoutingSettings)
    cloud: CloudSettings = Field(default_factory=CloudSettings)
    chatgpt: ChatGptSettings = Field(default_factory=ChatGptSettings)
    tools: ToolSettings = Field(default_factory=ToolSettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    watch: WatchSettings = Field(default_factory=WatchSettings)
    speaks_up: SpeaksUpSettings = Field(default_factory=SpeaksUpSettings)
    recall: RecallSettings = Field(default_factory=RecallSettings)
    conversation: ConversationSettings = Field(default_factory=ConversationSettings)

    @property
    def asks_before_sending(self) -> bool:
        """Who confirms every message wants to know what the tools read and send, too."""
        return any(s.enabled and s.confirm == "always" for s in (self.cloud, self.chatgpt))


def link_file(data: Path | None = None) -> Path:
    """Where the browser's relay learns how to reach this app. It looks there too, so a test with a
    folder of its own never meets the user's browser."""
    if data or os.environ.get("PAI_DATA_DIR"):
        return (data or data_dir()) / "browser.json"
    return Path(os.environ["LOCALAPPDATA"]) / "PersonalAI" / "browser.json"


def data_dir() -> Path:
    override = os.environ.get("PAI_DATA_DIR")
    return Path(override) if override else PROJECT_ROOT / "data"


def app_home() -> Path:
    """Runtime and model files, kept outside the repository because they are large."""
    override = os.environ.get("PAI_HOME")
    return Path(override) if override else Path(os.environ["LOCALAPPDATA"]) / "PersonalAI"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


class SettingsStore:
    """Loads and saves settings. Only the user's own changes are written to disk."""

    def __init__(self, defaults_file: Path, user_file: Path) -> None:
        self._user_file = user_file
        self.warnings: list[str] = []
        self._defaults = tomllib.loads(defaults_file.read_text(encoding="utf-8"))
        self._overrides: dict[str, Any] = {}
        self.current = Settings.model_validate(self._defaults)
        self._load_user_file()

    def _load_user_file(self) -> None:
        if not self._user_file.exists():
            return
        try:
            overrides = json.loads(self._user_file.read_text(encoding="utf-8"))
            if not isinstance(overrides, dict):
                raise ValueError("the top level must be an object")
            self.current = Settings.model_validate(deep_merge(self._defaults, overrides))
            self._overrides = overrides
        except (ValueError, OSError) as exc:  # JSON and validation errors are ValueErrors
            # Keep the broken file so nothing the user wrote is lost.
            detail = _safe_error(exc)
            self.warnings.append(f"settings.json was ignored, defaults are in use: {detail}")

    def update(self, changes: dict[str, Any]) -> Settings:
        """Validate and persist a partial change. Raises ValidationError if invalid."""
        overrides = deep_merge(self._overrides, changes)
        updated = Settings.model_validate(deep_merge(self._defaults, overrides))
        self._user_file.parent.mkdir(parents=True, exist_ok=True)
        if self.warnings and self._user_file.exists():
            os.replace(self._user_file, self._user_file.with_suffix(".invalid.json"))
        temporary = self._user_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
        os.replace(temporary, self._user_file)
        self._overrides, self.current, self.warnings = overrides, updated, []
        return updated


def _safe_error(exc: Exception) -> str:
    """Describe a validation problem without echoing the offending values."""
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    return str(exc)
