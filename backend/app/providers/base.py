"""The interface every model provider implements, local or cloud."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema


@dataclass(frozen=True)
class ToolCall:
    """A model asks for a tool. Nothing has happened yet."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Picture:
    type: str = ""  # such as image/jpeg
    data: bytes | None = None  # None: there was a picture, but it is not sent again
    id: str = ""  # where it is stored


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: tuple[ToolCall, ...] = ()  # assistant messages only
    tool_name: str | None = None  # tool messages only
    pictures: tuple[Picture, ...] = ()  # messages of the user only


class ToolAccess(Protocol):
    """Lets a provider that runs its own tool loop reach our tools for one reply."""

    url: str
    token: str

    @property
    def busy(self) -> bool: ...

    def specs(self) -> tuple[ToolSpec, ...]: ...


class ToolDoor(Protocol):
    """Lets a program that waits for the next message already see which tools there will be."""

    def reserve(self, specs: tuple[ToolSpec, ...]) -> ToolAccess: ...

    def adopt(self, token: str, access: ToolAccess) -> None: ...

    def release(self, token: str) -> None: ...


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[ChatMessage]
    options: dict[str, object] = field(default_factory=dict)
    tools: tuple[ToolSpec, ...] = ()
    tool_access: ToolAccess | None = None
    harder: bool = False  # worth more effort than usual


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ThinkingDelta:
    text: str


@dataclass(frozen=True)
class Completed:
    stop_reason: str
    input_tokens: int
    output_tokens: int
    tokens_per_second: float | None = None
    model: str | None = None  # the exact model, if the request only named an alias
    api_equivalent_usd: float | None = None  # what the API would charge; not a bill


ChatEvent = TextDelta | ThinkingDelta | ToolCall | Completed


class ProviderError(Exception):
    """A failure that can be shown to the user as it is."""


class ChatProvider(Protocol):
    name: str
    is_cloud: bool

    def stream_chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]: ...
