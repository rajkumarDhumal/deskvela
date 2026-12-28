"""What watch mode may keep. Fixed rules: whatever they do not know well is left out or kept
without its title. They cannot know every bank, so the user can exclude programs and sites."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

from app.browser import sites
from app.browser.sites import Address, AddressError
from app.desktop.programs import plain
from app.desktop.win32 import Window
from app.logging_setup import Redactor
from app.tools.registry import shorten, visible

LONGEST = 120
# Their titles contain messages, names of people, or what the user has just written.
_NAME_ONLY = {
    "notepad", "notepad++", "microsoft.notes", "stickynotes", "onenote", "whatsapp",
    "whatsapp.root", "telegram", "signal", "discord", "slack", "teams", "ms-teams", "outlook",
    "olk", "hxoutlook", "thunderbird", "messenger", "skype", "zoom", "viber", "phoneexperiencehost",
}  # fmt: skip
_MONEY = (
    "paypal.com", "wise.com", "stripe.com", "revolut.com", "razorpay.com", "paytm.com",
    "phonepe.com", "billdesk.com", "payu.in", "onlinesbi.sbi", "sbi.co.in", "icici.bank.in",
    "kotak.com", "zerodha.com", "groww.in", "upstox.com", "coinbase.com", "binance.com",
    "americanexpress.com", "visa.com", "mastercard.com", "cred.club", "mobikwik.com",
)  # fmt: skip
_MONEY_HOST = re.compile(r"bank|\bpay|payment|checkout|wallet|billing|invoice|netbanking|\bupi\b")
_SIGN_IN = re.compile(
    r"^(log|sign)[-_]?(in|on|up)$|^(auth|oauth\d?|sso|session|sessions|password|passwords|passwd|"
    r"reset|forgot|otp|2fa|mfa|verify|register|account|accounts|security|credentials?)$|"
    r"check-?out|payment|billing|^pay$|^cart$|wallet"
)
_SECRET_TITLE = re.compile(
    r"\b(sign.?(in|up)|log.?(in|on)|password|passcode|one.?time|otp|verification code|two.?factor|"
    r"checkout|payment|pay now|net.?banking|bank\w*|credit card|debit card|upi|cvv|incognito|"
    r"inprivate|private (window|browsing))\b",
    re.IGNORECASE,
)
# The assistants themselves. That they are open says something, and their sites are no secret.
_TOLD_WITH_TITLE = ("claude.ai", "chatgpt.com")


def _clean(text: str) -> str:
    return shorten(visible(" ".join(Redactor()(text).split())), LONGEST).split("\n")[0]


def excluded_app(window: Window, excluded: Iterable[str]) -> bool:
    names = {plain(window.app), plain(Path(window.exe).stem)}
    return any(plain(name) in names for name in excluded)


def of_window(window: Window, game: bool) -> str | None:
    """The title that may be kept, "" if only the name of the program may be, None for nothing."""
    if _SECRET_TITLE.search(window.title):
        return None
    if game or Path(window.exe).stem.lower() in _NAME_ONLY:
        return ""
    return _clean(window.title)


def _is_personal(address: Address) -> bool:
    private = sites.is_private(address.site) and address.site not in _TOLD_WITH_TITLE
    return private and not sites.is_search(address)


def of_page(tab: dict[str, Any], excluded: Iterable[str]) -> tuple[str, str] | None:
    """The site and the title of a page, or None if nothing of it may be kept."""
    try:
        address = sites.parse(tab["url"])
    except AddressError:
        return None
    host = address.site.split(":")[0]
    if any(host == name or host.endswith(f".{name}") for name in (*_MONEY, *excluded)):
        return None
    path = [unquote(part).lower() for part in urlsplit(address.url).path.split("/")]
    if _MONEY_HOST.search(host) or any(map(_SIGN_IN.search, [*host.split(".")[:-1], *path])):
        return None
    if _SECRET_TITLE.search(tab["title"]):
        return None
    if _is_personal(address):
        return address.site, ""  # such as mail: the title would tell what it is about
    return address.site, _clean(tab["title"])


# What was searched for, and which video it was. Everything else behind the "?" can be a key.
_SEARCHED = {"q", "query", "search", "search_query", "k", "p"}
_NEEDED = {"youtube.com": {"v"}, "m.youtube.com": {"v"}, "news.ycombinator.com": {"id"}}
_TRACKING = re.compile(r"^(utm_\w+|\w*clid|ref|ref_src|si|feature|igsh|mc_\w+)$")
# Whoever has such an address gets in.
_DOOR = re.compile(r"^(invit\w*|join\w*|token|magic\w*|magic-link|unlock|key|share|shared|guest)$")
_MAIL = re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-", re.IGNORECASE)


def _is_key(text: str) -> bool:
    """Whether it looks like a random key and not like words."""
    return bool(_UUID.search(text)) or any(
        len(part) >= 16 and re.search(r"\d", part) and re.search(r"[A-Za-z]", part)
        for part in re.split(r"[^A-Za-z0-9]+", text)
    )


def address_of(tab: dict[str, Any]) -> tuple[str, bool] | None:
    """The address with which a page can be opened again, and whether it still leads to exactly this
    page. In doubt only the start page of the site. None: nothing of the page may be kept. Only
    for pages that `of_page` allows."""
    address = sites.parse(tab["url"])
    parts = urlsplit(address.url)
    start = f"{parts.scheme}://{parts.netloc}/"
    asked = parse_qsl(parts.query)
    # Pages that are built from one address say behind "#" or "?" that they are a sign-in page.
    inner = [parts.fragment, *(value for name, value in asked if name.lower() not in _SEARCHED)]
    if any(_SIGN_IN.search(word.lower()) for text in inner for word in re.split(r"[/?&=]", text)):
        return None
    path = [unquote(part) for part in parts.path.split("/")]
    chat = address.site in _TOLD_WITH_TITLE  # only its owner can open it
    if (
        _is_personal(address)
        or sites.has_consequences(address)
        or any(
            _DOOR.search(part.lower()) or _MAIL.search(part) or Redactor()(part) != part
            for part in path
        )
        or (not chat and any(map(_is_key, path)))
    ):
        return start, address.is_front_page
    wanted = _SEARCHED | _NEEDED.get(address.site, set())
    kept = [
        (name, value)
        for name, value in asked
        if name.lower() in wanted
        and len(value) <= LONGEST
        and not (_is_key(value) or _SECRET_TITLE.search(value) or bare(value) != value.strip())
    ]
    left = [name for name, _ in asked if not _TRACKING.search(name.lower())]
    whole = bool(kept or not left) and not parts.fragment.startswith(("/", "!"))
    found = f"{start}{parts.path.lstrip('/')}"
    return found + (f"?{urlencode(kept, quote_via=quote)}" if kept else ""), whole


_BARE = (
    (re.compile(r"https?://\S+|\bwww\.\S+", re.I), "[address]"),
    (_MAIL, "[mail]"),
    (re.compile(r"\b[a-z]:\\\S+", re.I), "[path]"),
    (re.compile(r"\+?\d[\d ()-]{6,}\d"), "[number]"),
)


def bare(text: str, limit: int = 160) -> str:
    """Short, and without private details, for the daily review."""
    text = Redactor()(" ".join(text.split()))
    for pattern, instead in _BARE:
        text = pattern.sub(instead, text)
    return visible(text if len(text) <= limit else f"{text[: limit - 1].rstrip()}…")
