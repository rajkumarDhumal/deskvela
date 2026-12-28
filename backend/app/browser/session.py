"""What one reply knows about websites: which ones the user allowed, and which links it has seen."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from app.browser.link import BrowserLink
from app.browser.sites import Address


@dataclass(frozen=True)
class PageLink:
    address: Address
    labels: tuple[str, ...]  # the visible text, and the one for screen readers if it differs
    download: bool = False


@dataclass(frozen=True)
class Control:
    """Something on a page that can be used. `document` belongs to one page in one frame."""

    tab: int
    document: str
    site: str
    kind: str
    label: str


@dataclass
class WebSession:
    link: BrowserLink
    trusted: Callable[[], frozenset[str]]
    # What private content this conversation holds: "files", "mail.google.com" and so on.
    sources: Callable[[], frozenset[str]]
    # Sites that were private in any conversation, because the user allowed them one by one.
    once_private: Callable[[], frozenset[str]]
    user_text: Callable[[], str]
    # Whether the user wants to be asked before each new site is read.
    asks: Callable[[], bool] = lambda: True
    # Allowed sites, each with the private content that was known when the user allowed it.
    allowed: dict[str, frozenset[str]] = field(default_factory=dict)
    # Set by "allow all reading", in the same way.
    free: frozenset[str] | None = None
    links: dict[int, PageLink] = field(default_factory=dict)
    controls: dict[int, Control] = field(default_factory=dict)
    lines: dict[int, list[str]] = field(default_factory=dict)  # tab -> its text when last read
    typed: dict[int, str] = field(default_factory=dict)  # field -> what was typed into it
    in_front: set[int] = field(default_factory=set)  # tabs that were opened to be seen
    # Private pages that this conversation has read, and those on which typing was approved.
    pages: set[str] = field(default_factory=set)
    typing: set[str] = field(default_factory=set)

    def knows(self, site: str) -> bool:
        return site in self.allowed or site in self.trusted()

    def user_said(self, text: str) -> bool:
        """Whether the user wrote exactly this in the conversation."""
        wanted = " ".join(text.lower().split())
        return bool(wanted) and wanted in " ".join(self.user_text().lower().split())

    def user_wrote(self, address: Address) -> bool:
        def bare(text: str) -> str:
            return re.sub(r"^https?://", "", text.lower()).removeprefix("www.").rstrip("/")

        said = {bare(word.strip("<>()[]\"'“”.,;!?")) for word in self.user_text().split()}
        return bare(address.url) in said
