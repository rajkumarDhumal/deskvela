"""One-time codes: takes one from the newest mail and types it where the user wants it.

The app finds and types the code itself, so no model gets it and it is in no log. It only happens
when the user's own words ask for it. A code that confirms a payment is always left to the user."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from pydantic import Field

from app.browser import windows
from app.browser.session import Control, WebSession
from app.browser.sites import Address
from app.tools.apps import TypeText, find_control, type_text
from app.tools.browser import call, find_tab, page_words
from app.tools.browser_steps import GONE
from app.tools.preferences import own_words
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError

GMAIL = "mail.google.com"
# Where the newest mails are, for each site with mails. {} is the account, if several are signed in.
INBOXES = {
    GMAIL: "https://mail.google.com/mail/u/{}/#inbox",
    "outlook.live.com": "https://outlook.live.com/mail/{}/inbox",
    "outlook.office.com": "https://outlook.office.com/mail/inbox",
}
FRESH_MINUTES = 30
JUST_NOW_MINUTES = 2
TRIES, WAIT_SECONDS = 6, 3.0  # a mail can take a moment to arrive
SETTLES = 2  # tries after which an older mail, or one of another sender, is taken
OPENS_TRIES = 5

_NOT_MEANT = re.compile(r"\b(claude|vs|visual studio|source|qr|promo|discount) codes?\b", re.I)
_ASKED = re.compile(
    r"\b(otps?|o\.? ?t\.? ?p\b|codes?|pass ?codes?|pin|2fa|verification|one[- ]time)\b", re.I
)
_WORD = re.compile(
    r"\b(codes?|otp|pass ?code|pin|one[- ]time password|verification|verify)\b", re.I
)
_SURE = re.compile(
    r"\b(verif\w+|otp|one[- ]time|log[- ]?in|sign[- ]?in|security|authenti\w+)\b", re.I
)
_PROMO = re.compile(r"\b(promo\w*|coupons?|discount|voucher|gift|referral)\b|% ?off", re.I)
_PAYS = re.compile(
    r"\b(pay(ment|ing)?|transactions?|purchase|debit(ed)?|credit card|card ending|net ?banking|upi|"
    r"beneficiary|withdraw\w*|fund transfer|bank)\b|[₹€£$] ?\d|\b(rs\.?|inr|usd|eur) ?\d",
    re.I,
)
_PAYING_SITE = re.compile(r"bank|(^|[.-])(pay\w*|upi|3ds\w*|acs\w*|checkout)([.-]|$)", re.I)
_CODE = re.compile(
    r"(?<![\w.,:/#+@&=-])(?<!\d )(?:G-)?(\d{4,8}|\d{3}[ -]\d{3}|[A-Z0-9]{5,8})(?![\w:/%@-]|[.,]\d)"
)
_YEAR = re.compile(r"(19|20)\d\d")
_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])\s*([ap])?\.?(?:m\b)?", re.I)
_WEEKDAY = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s*$", re.I)
_MARKUP = re.compile(r"\[\d+ item\]|\[\d+(?: [a-z]+)?: |\]")
_PARTS = re.compile(r"\[(\d+)")
# Companies whose mails have another name than their site.
_ALSO = {
    "claude": ("anthropic",),
    "anthropic": ("claude",),
    "openai": ("chatgpt",),
    "chatgpt": ("openai",),
    "live": ("microsoft",),
    "microsoftonline": ("microsoft",),
    "steampowered": ("steam",),
    "steamcommunity": ("steam",),
    "x": ("twitter",),
}
# Names of sites that are in every such mail and so prove nothing.
_EVERYWHERE = {"code", "codes", "verify", "verification", "login", "mail", "email", "secure",
               "security", "account", "accounts", "your", "inbox", "unread", "signin"}  # fmt: skip
_typed: set[int] = set()  # mails whose code was typed since the start
FOR_USER = (
    "This code confirms a payment or belongs to a bank, so only the user types it. Tell them that."
)


class EnterCode(Arguments):
    sender: str = Field("", max_length=60, description="Who sent the mail, if the user said it")
    tab: str = Field("current", description="Where it goes: current (in front), a number or a site")
    control: int = Field(0, description="For a program instead: number of the field in read_window")


@dataclass(frozen=True)
class Mail:
    line: str  # its row in the list, as text
    number: int  # of the control that opens it, or 0
    control: Control | None

    @property
    def sender(self) -> str:
        """As the list calls it. Only for the user."""
        for cell in self.line.split(" | "):
            name = page_words(re.sub(r"\b(not starred|starred|unread)\b,?", " ", cell, flags=re.I))
            if re.search(r"[^\W\d_]{2}", name):
                return " ".join(name.split()[:4])
        return "an unknown sender"


def asks_for_code(text: str) -> bool:
    return bool(_ASKED.search(_NOT_MEANT.sub(" ", own_words(text))))


def _squeezed(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def names_of(site: str) -> set[str]:
    parts = site.split(":")[0].split(".")
    at = -3 if len(parts) > 2 and len(parts[-2]) <= 3 else -2
    name = parts[at] if len(parts) >= -at else parts[0]
    if all(part in _EVERYWHERE for part in name.split("-")):
        return set()
    return {name, *_ALSO.get(name, ())}


def is_from(line: str, names: set[str]) -> bool:
    """Whether the sender or the beginning of the subject has one of these names."""
    start = line[:90]
    words = {_squeezed(word) for word in start.split()}
    return any(
        name in words or (len(name) >= 4 and name in _squeezed(start))
        for name in map(_squeezed, names)
        if name
    )


def age_of(line: str, now: datetime) -> int | None:
    """Minutes since a mail came. Lists show a time only for today: a row without one is older."""
    ages = []
    for found in _TIME.finditer(line):
        hour, minute = int(found[1]), int(found[2])
        if hour > 23 or minute > 59 or _WEEKDAY.search(line[: found.start()]):
            continue
        if found[3]:
            hour = hour % 12 + (12 if found[3].lower() == "p" else 0)
        age = (now.hour * 60 + now.minute - hour * 60 - minute) % 1440
        ages.append(0 if age >= 1438 else age)  # the clocks may differ a little
    return min(ages, default=None)


def is_fresh(line: str, now: datetime) -> bool:
    age = age_of(line, now)
    return age is not None and age <= FRESH_MINUTES


def code_in(text: str) -> str:
    """The code that is nearest to a word such as "code", or nothing."""
    text = " ".join(text.split())
    words = [found.span() for found in _WORD.finditer(text)]
    best: tuple[int, str] | None = None
    for found in _CODE.finditer(text):
        code = re.sub(r"[ -]", "", found[1])
        if not any(char.isdigit() for char in code) or _YEAR.fullmatch(code):
            continue
        for start, end in words:
            # What follows the word is meant more often than what comes before it.
            away = found.start() - end if found.start() >= end else (start - found.end()) * 2 + 20
            if 0 <= away <= 160 and (best is None or away < best[0]):
                best = away, code
    return best[1] if best else ""


def is_about_code(line: str) -> bool:
    return bool(_WORD.search(line)) and not (_PROMO.search(line) and not _SURE.search(line))


def pick(mails: list[Mail], names: set[str], now: datetime) -> tuple[Mail | None, bool]:
    """The newest mail with a code, and whether one of these names sent it."""
    fresh = [each for each in mails if is_about_code(each.line) and is_fresh(each.line, now)]
    named = [each for each in fresh if is_from(each.line, names)]
    return next(iter(named or fresh), None), bool(named)


def mails_of(page: dict[str, Any], tab: int) -> list[Mail]:
    mails = []
    for frame in page["frames"]:
        for line in frame["lines"]:
            opener, control = 0, None
            for number in _PARTS.findall(line):
                item = frame["items"].get(number)
                if item and item["kind"] in ("item", "link", "option", "row"):
                    opener = int(number)
                    control = Control(
                        tab, frame["document"], frame["site"], item["kind"], item["label"]
                    )
                    break
            mails.append(Mail(" ".join(_MARKUP.sub(" ", line).split()), opener, control))
    return mails


# The mailbox --------------------------------------------------------------------------------------


async def _read(web: WebSession, tab: int, site: str) -> dict[str, Any]:
    page = await call(web, "read", tab=tab, sites=[site], first=web.link.numbers)
    if page.get("missing"):
        raise ToolError(
            f"The browser does not let the extension reach {site}. The user has to click the "
            "Personal AI icon in Brave and choose “Let it reach all sites”."
        )
    web.link.numbers = page["next"]
    return page


async def _open_inbox(web: WebSession, tabs: list[dict[str, Any]]) -> tuple[int, str]:
    """The list of mails in a tab of its own, so the user's own tab stays as it is."""
    mine = [each for each in tabs if each["site"] in INBOXES]
    mine.sort(key=lambda each: (each["own"], not each["active"]))
    site = mine[0]["site"] if mine else GMAIL
    account = re.search(r"/mail/(?:u/)?(\d+)", mine[0]["url"]) if mine else None
    url = INBOXES[site].format(account[1] if account else "0")
    known = next((each for each in tabs if each["own"] and each["url"] == url), None)
    if known:
        return known["id"], site
    tab = await call(web, "open", url=url, show=False)
    if tab["site"] != site:
        raise ToolError("The user is not signed in to their mail in Brave. Tell them that.")
    return tab["id"], site


async def _newest(web: WebSession, tab: int, site: str, names: set[str]) -> tuple[Mail, bool]:
    """A site that is asked again sends another code, so one that was typed before, or that is some
    minutes old, only counts if no newer one comes."""
    for at in range(TRIES):
        if at:
            await asyncio.sleep(WAIT_SECONDS)
        mails, now = mails_of(await _read(web, tab, site), tab), datetime.now()
        new, named = pick([each for each in mails if hash(each.line) not in _typed], names, now)
        if new and named:
            if at >= SETTLES or (age_of(new.line, now) or 0) <= JUST_NOW_MINUTES:
                return new, True
        elif new and at >= SETTLES:
            break
    mail, named = pick(mails, names, now)  # the right sender counts more than a new mail
    if mail is None:
        raise ToolError(
            f"No mail with a code came in the last {FRESH_MINUTES} minutes. Tell the user, and "
            "that the site may have to send it again."
        )
    return mail, named


async def _code_from(web: WebSession, mail: Mail, tab: int, site: str) -> str:
    """The code from the row in the list, or from the mail itself."""
    if _PAYS.search(mail.line):
        raise ToolError(FOR_USER)
    if code := code_in(_TIME.sub(" ", mail.line)):
        return code
    if mail.control is None:
        raise ToolError("The mail is there, but no code could be found in it. Tell the user.")
    place = {"tab": tab, "document": mail.control.document, "number": mail.number,
             "sites": [site], "mode": "click"}  # fmt: skip
    found = await call(web, "look", **place)
    if "about" not in found:
        raise ToolError(GONE)
    await call(web, "act", expected=found["key"], change={"click": True}, **place)
    try:
        for _ in range(OPENS_TRIES):
            page = await _read(web, tab, site)
            text = "\n".join(each.line for each in mails_of(page, tab))
            if mail.line in text:  # still the list, with the codes of other mails
                await asyncio.sleep(1)
                continue
            if _PAYS.search(text):
                raise ToolError(FOR_USER)
            if code := code_in(text):
                return code
            await asyncio.sleep(1)
    finally:
        await call(web, "move", tab=tab, to="back")
    raise ToolError("The mail is open, but no code could be found in it. Tell the user.")


# The tool -----------------------------------------------------------------------------------------


def _check_field(found: dict[str, Any], site: str) -> None:
    if found.get("payment"):
        raise ToolError(FOR_USER)
    if found.get("unclear"):
        raise ToolError(f"{site} has several fields that could be for the code. Ask the user.")
    if not (found.get("found") or found.get("done")):
        raise ToolError(
            f"There is no field for a code on {site} now. If the code goes to another tab, name "
            "it. Otherwise the user has to get to the page that asks for it."
        )


async def _target(web: WebSession, wanted: str, tabs: list[dict[str, Any]]) -> tuple[int, Address]:
    tab, address = await find_tab(web, wanted, tabs)
    if tab is None:
        raise ToolError(f"{address.site} is not open in any tab.")
    if address.site in INBOXES:
        raise ToolError("The mail itself is in front. Name the tab where the code goes.")
    if _PAYING_SITE.search(address.site):
        raise ToolError(FOR_USER)
    return tab["id"], address


async def enter_code(context: Context, given: EnterCode) -> Action:
    if not asks_for_code(f"{context.earlier}\n{context.asked}"):
        raise ToolError(
            "Nothing was done. Only the user can ask for this, in their own message, such as "
            "“enter the code from my mail”."
        )
    web = context.web
    tabs = await call(web, "tabs")
    if given.control:
        window, _ = find_control(context.desktop, given.control)
        where, names = window.app, {window.app}
    else:
        target, address = await _target(web, given.tab, tabs)
        where, names = address.site, names_of(address.site)
        _check_field(await call(web, "code", tab=target, sites=[where], value=None), where)
    if given.sender and _squeezed(given.sender) in _squeezed(own_words(context.said())):
        names = {given.sender}  # the user said so
    tab, site = await _open_inbox(web, tabs)
    mail, named = await _newest(web, tab, site, names)
    if _PAYS.search(mail.line):
        raise ToolError(FOR_USER)

    async def in_page() -> Output:
        code = await _code_from(web, mail, tab, site)
        done = await call(web, "code", tab=target, sites=[where], value=code)
        if done.get("wrong"):
            raise ToolError(f"The code in the mail does not fit the {done['boxes']} boxes.")
        _check_field(done, where)
        _typed.add(hash(mail.line))
        if not done["kept"]:
            raise ToolError(f"{where} did not take the code. The user has to type it.")
        return Output(
            f"The code is in on {where}. Say only “The code is in.” Press the page's button only "
            "if the user wants to go on. The code itself is not told to you."
        )

    async def in_program() -> Output:
        code = await _code_from(web, mail, tab, site)
        typing = type_text(context, TypeText(control=given.control, text=code))
        try:
            told = await typing.run()
        finally:  # nothing else gets to know it
            for texts in context.desktop.typed.values():
                texts[:] = [each for each in texts if each != code]
        _typed.add(hash(mail.line))
        text = told.text if isinstance(told, Output) else told
        if "the field contains it" not in text:
            raise ToolError(f"It is not certain that {where} took the code. The user should look.")
        return Output(f"The code is in {where}. Say only “The code is in.”")

    asks = not named or bool(given.control)
    action = Action(
        f"Enter the code from your newest mail on {where}",
        in_program if given.control else in_page,
        f"The mail is from: {mail.sender}" if asks else "",
        always_ask=asks,
        important=asks,
        title=f"Enter the code from {mail.sender} on {where}",
        warn="" if named else f"The mail does not seem to be from {where}.",
        place=(where, mail.line),
    )
    if given.control:
        return replace(action, interrupt=context.desktop.stop.set)
    return replace(action, area=lambda: windows.area_of(tabs, target))


CODE_TOOL = Tool(
    "enter_code",
    "Takes the one-time code from the user's newest mail and types it into the page in front, "
    "another tab, or a field of a program. The app does it by itself and never tells you the code. "
    "Only when the user asks for it. Not for payments.",
    EnterCode,
    "site",
    enter_code,
)
