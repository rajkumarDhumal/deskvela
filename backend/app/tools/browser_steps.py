"""Tools that click and fill in fields on websites. What a step would really send is read from the
page itself, shown in the question, and compared again in the page directly before the step.

The last button of a payment is for the user, at every access level."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from typing import Any, Literal

from pydantic import Field

from app.brief import Said, rule
from app.browser import windows
from app.browser.session import Control, PageLink, WebSession
from app.browser.sites import AddressError
from app.browser.sites import parse as parse_address
from app.desktop import uia
from app.desktop.language import is_english
from app.tools.apps import CONFIRMS, CONSEQUENCES, REFUSES
from app.tools.browser import (
    ALLOWS,
    LONGEST_SPOKEN,
    allow,
    arrived,
    call,
    is_free,
    named,
    needs_more,
    page_words,
    parse,
    question_for,
    refuse_home,
)
from app.tools.pc_rules import DELETES, IMPORTANT, PAYS
from app.tools.registry import (
    Action,
    Arguments,
    Choice,
    Context,
    Output,
    Tool,
    ToolError,
    shorten,
    visible,
)
from app.voice.answers import BUY, SEND, SEND_LONG

LATE_STEP = (
    "It was probably done, but the page did not answer. A message of the page may be open in the "
    "browser. Tell the user, or read the page. Do not repeat the step."
)
GONE = "The page changed, so this number is not valid any more. Read the page again."
BROKEN = (
    "This could not be examined, although the page did not change, so reading it again does not "
    "help. Use another way, such as fill_in_page with send."
)
CHANGED = "Something on the page changed at the last moment. Nothing was done. Read it again."
_FIELDS = ("field", "editor", "list", "checkbox", "radio")
# Kinds whose text is content, such as a mail or a person, and says nothing about what happens.
_CONTENTS = ("item", "option", "row", "tab", "treeitem")
_WRITES = re.compile(r"^\W*(reply|reply to all|reply all|forward|compose|new mail)\W*$", re.I)
_SENDS = re.compile(r"\b(re)?(send|submit|post|publish|share|reply|forward|invite|comment)\b", re.I)
_BUYS = re.compile(
    r"\b(buy|pay|purchase|order|check ?out|subscribe|donate|book|transfer|bid|place)\b", re.I
)
# Boxes for a prompt or a message. The body of a mail is not one of them.
_CHAT = re.compile(r"^(?!.*\bbody\b).*\b(message|prompt|chat|ask|reply)\b", re.I | re.S)
UNSURE = (
    "Enter was pressed, but then the page did not answer, so it is not certain that it was sent. "
    "Read the page before you say so. Do not send it again."
)
LEAVES_SECONDS = 4.0  # how long a page may need until a sent text has left its box
_LEAVES_PAYING = (
    "The last step of a payment is for the user. Bring the page to the front with open_page and "
    "show, if it is not in front, and tell them which button to press."
)


class ClickInPage(Arguments):
    label: str = Field(description="The text after the number, such as Next page")
    number: int = Field(description="The number in square brackets")


class PageField(Arguments):
    number: int = Field(description="Number of a field, editor, list, checkbox or radio")
    value: str = Field(max_length=20_000, description="Text, an entry of the list, or on/off")


class FillInPage(Arguments):
    fields: list[PageField] = Field(min_length=1, max_length=40)
    keep: bool = Field(
        False, description="Keep the text that is there. New text goes before it in an editor"
    )
    search: bool = Field(False, description="Then press Enter. Only for a search field")
    send: bool = Field(
        False, description="Then press Enter to send it. Only for the box of a chat, such as Claude"
    )


class MoveInPage(Arguments):
    tab: int
    to: Literal["down", "up", "back"] = Field(description="Scroll, or go back to the page before")


def _words(text: str) -> str:
    # Delete_all, DeleteAll and "Delete all" are all the same to people.
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])|[\W\d_]+", " ", text).split())


def _find(web: WebSession, number: int) -> Control:
    control = web.controls.get(number)
    if control is None:
        raise ToolError(f"There is no [{number}]. Use a number from the last text of the page.")
    return control


async def _look(web: WebSession, number: int, control: Control, mode: str) -> dict[str, Any]:
    """What the control is now, and the key that proves later that nothing changed."""
    found = await call(web, "look", **_place(number, control, mode))
    if found.get("broken"):
        raise ToolError(BROKEN)
    if "about" not in found:
        raise ToolError(GONE)
    return found


def _place(number: int, control: Control, mode: str) -> dict[str, Any]:
    return {
        "tab": control.tab,
        "document": control.document,
        "number": number,
        "sites": [control.site],
        "mode": mode,
    }


async def _is_free_here(web: WebSession, control: Control, about: dict[str, Any]) -> bool:
    tabs = [each for each in await call(web, "tabs") if each["id"] != control.tab]
    return is_free(web, parse(about["url"]), tabs)


async def _after(context: Context, control: Control, head: str, before: set[int]) -> Output:
    """What the page shows after a step."""
    web = context.web
    tabs = await call(web, "tabs")
    for tab in tabs:
        if tab["id"] not in before and tab["site"]:
            head += f" It opened tab {tab['id']}. Use read_page with it."
    tab = next((each for each in tabs if each["id"] == control.tab), None)
    if tab is None:
        return Output(f"{head} The tab was closed.")
    try:
        parse_address(tab["url"])
    except AddressError:
        return Output(f"{head} The tab now shows a page that is only for the user.")
    try:
        return await arrived(context, tab, control.site, head, news=True)
    except ToolError as exc:  # the step itself worked
        return Output(f"{head} The page could not be read afterwards: {exc}")


async def _act(web: WebSession, number: int, control: Control, mode: str, **more: Any) -> Any:
    done = await call(web, "act", LATE_STEP, **_place(number, control, mode), **more)
    if done.get("gone"):
        raise ToolError(GONE)
    if done.get("changed"):
        raise ToolError(CHANGED)
    if "options" in done:
        raise ToolError(f"The list has no such entry. It has: {', '.join(done['options'])}")
    return done


# Clicking -----------------------------------------------------------------------------------------


async def _is_risky(kind: str, about: dict[str, Any]) -> bool:
    labels = [_words(text) for text in (about["label"], about["hidden"]) if text.strip()]
    if not any(labels):
        return True
    if about["submits"] and not about["search"]:
        return True
    if about["download"]:
        return True
    if any(_WRITES.match(label) for label in labels):
        return about["writing"]  # it only opens an editor, unless one is filled in already
    if _is_content(kind, labels):
        return any(_is_short_consequence(each) for each in labels)
    if any(CONSEQUENCES.search(label) for label in labels):
        return True
    try:
        return not all([await uia.on_worker(is_english, label) for label in labels])
    except uia.Gone:
        return True


def _deletes(kind: str, about: dict[str, Any]) -> bool:
    """Whether a click deletes something, or may do it."""
    labels = [_words(text) for text in (about["label"], about["hidden"]) if text.strip()]
    if _is_content(kind, labels):
        return any(len(each.split()) <= 4 and DELETES.search(each) for each in labels)
    if any(DELETES.search(each) for each in labels):
        return True
    # "Yes" in the question whether something should be deleted.
    if not DELETES.search(about["asks"]) or any(REFUSES.search(each) for each in labels):
        return False
    return not labels or any(CONFIRMS.search(each) for each in labels)


def _sends(kind: str, about: dict[str, Any]) -> bool:
    """Whether a click sends or publishes what is written there."""
    labels = [_words(text) for text in (about["label"], about["hidden"]) if text.strip()]
    if any(_WRITES.match(label) for label in labels) and not about["writing"]:
        return False  # it only opens an editor
    if about["search"] or _is_content(kind, labels):
        return False
    if about["submits"] and (about["writing"] or about["people"]):
        return True
    return any(len(label.split()) <= 4 and _SENDS.search(label) for label in labels)


def _is_important(kind: str, about: dict[str, Any]) -> bool:
    """Whether a click reaches other people, gives a permission or cannot be undone."""
    labels = [_words(text) for text in (about["label"], about["hidden"]) if text.strip()]
    if _sends(kind, about):
        return True
    if about["submits"] and not about["search"] and (not labels or about["fields"]):
        return True
    return any(len(label.split()) <= 4 and IMPORTANT.search(label) for label in labels) and not any(
        _WRITES.match(label) for label in labels
    )


def _pays(kind: str, about: dict[str, Any]) -> bool:
    labels = [_words(text) for text in (about["label"], about["hidden"]) if text.strip()]
    if _is_content(kind, labels):
        return False
    if about["total"] and any(re.search(r"\b(confirm|complete|finish)\b", x, re.I) for x in labels):
        return True
    return (about["card"] and about["submits"]) or any(
        len(label.split()) <= 6 and PAYS.search(label) for label in labels
    )


def _is_short_consequence(label: str) -> bool:
    """Long texts are headlines or content, and say nothing about what happens."""
    return len(label.split()) <= 4 and bool(CONSEQUENCES.search(label))


def _is_content(kind: str, labels: list[str]) -> bool:
    # A few words that react to a click can also be a button that is not marked as one.
    return kind in _CONTENTS and not (
        kind == "item" and all(len(each.split()) <= 3 for each in labels)
    )


def _is_plain_link(about: dict[str, Any]) -> bool:
    """Whether a click only opens an address. Pages also use links as buttons."""
    if not about["href"] or parse(about["href"]).document == parse(about["url"]).document:
        return False
    return not any(_is_short_consequence(_words(about[name])) for name in ("label", "hidden"))


def _what_it_sends(about: dict[str, Any]) -> str:
    """All that the page would send or change, as the page has it, not as the model says."""
    parts = [f"Page: “{visible(shorten(about['title'], 150))}”"]
    if about["href"]:
        parts.append(f"It leads to: {visible(about['href'])}")
    if about["hidden"] and about["hidden"] != about["label"]:
        parts.append(f"For screen readers it is called “{visible(about['hidden'])}”.")
    if about["target"]:
        parts.append(f"It is sent to: {about['target']}")
    if about["people"]:
        parts.append("Addresses here: " + ", ".join(map(visible, about["people"])))
    if about["chosen"]:
        parts.append("Selected: " + "; ".join(map(visible, about["chosen"])))
    if about["total"]:
        parts.append(visible(about["total"]))
    for each in about["fields"]:
        away = "" if each["shown"] else " (not visible on the page)"
        parts.append(f"{visible(each['name']) or 'A field'}{away}: {visible(each['value'])}")
    if about["more"]:
        parts.append(f"And {about['more']} more fields.")
    return "\n".join(parts)


async def click_in_page(context: Context, given: ClickInPage) -> Action:
    web = context.web
    control = _find(web, given.number)
    site = control.site
    found = await _look(web, given.number, control, "click")
    about = found["about"]
    guess = about.get("guess")  # for a button without a name, from its picture and place
    if guess:
        about = about | {"label": guess["word"]}
    asked, texts = _words(given.label).lower(), [about["label"], about["hidden"]]
    names = [_words(text).lower() for text in texts if text]
    if names and not any(asked and (asked in name or name in asked) for name in names if name):
        name = shorten(about["label"] or about["hidden"], 80)
        raise ToolError(f"[{given.number}] is “{name}”. Check the number.")
    if about["disabled"]:
        raise ToolError("This is disabled on the page at the moment.")
    if about["kind"] == "file":
        raise ToolError("Files on websites are chosen by the user.")
    if about["kind"] in _FIELDS:
        raise ToolError("Use fill_in_page for fields, lists, checkboxes and radio buttons.")

    tabs = await call(web, "tabs")
    before = {tab["id"] for tab in tabs}
    prompt, after = "", ""
    if about["writing"] and not about["people"] and _sends(control.kind, about):
        prompt = "\n".join(each["value"] for each in about["fields"])
        after = (
            " If the page shows that it was sent, answer only “Sent.”, otherwise say what is "
            "wrong. Never repeat, sum up or explain the text."
        )

    async def run() -> Output:
        if about["href"]:
            await refuse_home(parse(about["href"]))
        await _act(
            web, given.number, control, "click", expected=found["key"], change={"click": True}
        )
        return await _after(context, control, f"Clicked.{after}", before)

    if _is_plain_link(about):  # following a link is the same as opening its address
        address = parse(about["href"])
        labels = tuple(dict.fromkeys(filter(None, texts)))
        others = [each for each in await call(web, "tabs") if each["id"] != control.tab]
        question = question_for(web, address, PageLink(address, labels, about["download"]), others)

        def follow(choice: Choice) -> None:
            if question.allows:
                allow(web, address.site, choice)

        return Action(
            question.summary,
            run,
            question.detail,
            question.notes,
            always_ask=question.asks,
            place=found["key"],
            deletes=question.deletes,
            important=question.important,
            visit=question.visit,
            on_approved=follow,
            spoken=question.spoken,
            warn=question.warn,
            phrase=question.phrase,
        )

    if _pays(control.kind, about):
        raise ToolError(f"Nothing was pressed. {_LEAVES_PAYING}")
    deletes = _deletes(control.kind, about)
    risky = deletes or await _is_risky(control.kind, about)
    first, more = not web.knows(site), needs_more(web, site)
    label = shorten(about["label"] or about["hidden"], 60)
    if guess and not label:
        label = f"a button without a name, {shorten(guess['place'], 70)}"
    texts_here = f"{about['label']} {about['hidden']}"
    phrase = ""
    if risky and not deletes:
        if _BUYS.search(_words(texts_here)):
            phrase = BUY
        elif about["submits"] or _SENDS.search(_words(texts_here)):
            phrase = SEND
    notes = []
    if guess and guess["word"]:
        notes.append(
            f"The button has no name. That it means “{guess['word']}” was guessed from its "
            f"picture and its place: {visible(guess['place'])}."
        )
    if risky:
        notes.append("This step can have consequences, so it is asked every time.")
        if phrase == SEND and not about["people"]:
            notes.append("No recipient was found next to this button.")
    if first:
        notes.append(ALLOWS)
    if more:
        others = web.sources() - {site}
        notes.append(f"This conversation has read {named(others)}. {site} could learn from this.")

    called = page_words(about["label"] or about["hidden"])
    spoken = f"On {site}, click {called}?" if called else f"Click something on {site}?"
    warn = ""  # whom it reaches and what it costs, that is all somebody has to know
    if risky and about["people"]:
        warn = f"It goes to {' and '.join(about['people'][:2])}"
        warn += f" and {len(about['people']) - 2} more." if len(about["people"]) > 2 else "."
    if risky and about["total"]:
        warn += f" It says {page_words(about['total'].replace('.', ' point '))}."
    if more:
        warn += " The site could learn something private from this."

    def approved(choice: Choice) -> None:
        if first or more:
            allow(web, site, choice)

    return Action(
        f"Click “{visible(label)}” on {site}" if label else f"Click something on {site}",
        run,
        _what_it_sends(about),
        tuple(notes),
        always_ask=risky or first or more,
        deletes=deletes,
        # Nobody knows what a picture without a name does.
        important=_is_important(control.kind, about) or bool(guess and not guess["word"]),
        visit=not risky,
        place=found["key"],
        on_approved=approved,
        spoken=spoken,
        warn=warn.strip(),
        phrase=phrase,
        prompt=prompt,
        area=lambda: windows.area_of(tabs, control.tab),
    )


# Filling in ---------------------------------------------------------------------------------------


def _check_field(about: dict[str, Any], value: str) -> None:
    name = shorten(about["label"], 60)
    if about["secret"]:
        raise ToolError(f"“{name}” is only for the user to fill in.")
    if about["kind"] == "file":
        raise ToolError("Files on websites are chosen by the user.")
    if about["kind"] not in _FIELDS:
        raise ToolError(f"“{name}” is not a field. Use click_in_page.")
    if about["disabled"] or about["readonly"]:
        raise ToolError(f"“{name}” cannot be changed on the page at the moment.")
    if about["kind"] in ("checkbox", "radio") and value not in ("on", "off"):
        raise ToolError(f"“{name}” can only be on or off.")
    if about["kind"] == "radio" and value == "off":
        raise ToolError("Turn on another one of the group instead.")
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise ToolError("The text contains control characters. Leave them out.")


async def fill_in_page(context: Context, given: FillInPage) -> Action:
    web = context.web
    controls = [_find(web, each.number) for each in given.fields]
    site = controls[0].site
    if any(each.document != controls[0].document for each in controls):
        raise ToolError("Fill in only fields of one page at a time.")
    looks = []
    for each, control in zip(given.fields, controls, strict=True):
        found = await _look(web, each.number, control, "fill")
        _check_field(found["about"], each.value)
        looks.append(found)
    abouts = [found["about"] for found in looks]
    only_search = all(about["search"] for about in abouts)
    if given.search and not abouts[-1]["search"]:
        raise ToolError(
            "This is not a search field. Use send for a chat box, otherwise the page's button."
        )
    if given.send and (len(given.fields) > 1 or abouts[0]["kind"] != "editor"):
        raise ToolError("Only the box of a chat can be sent like this. Use the page's button.")

    others = web.sources() - {site}
    free = only_search and not web.sources() and await _is_free_here(web, controls[0], abouts[0])
    first = not web.knows(site) and not free
    more = needs_more(web, site)
    written = [
        each.value
        for each, about in zip(given.fields, abouts, strict=True)
        if about["kind"] in ("field", "editor", "list") and not web.user_said(each.value)
    ]
    carries = bool(others and any(text.strip() for text in written))
    # Two pages of one site can belong to different people.
    page = parse(abouts[0]["url"]).document
    known_pages = {each for each in web.pages if parse_address(each).site == site}
    elsewhere = (
        site in web.sources()
        and page not in web.typing
        and bool(written and known_pages - {page})
        and any(about["kind"] == "editor" for about in abouts)
    )
    replaced = {
        each.number
        for each, about in zip(given.fields, abouts, strict=True)
        if _loses_text(web, each, about, given.keep)
    }
    agrees = [
        about["label"]
        for each, about in zip(given.fields, abouts, strict=True)
        if about["kind"] in ("checkbox", "radio")
        and each.value == "on"
        and (not about["label"] or CONSEQUENCES.search(_words(about["label"])))
    ]

    lines = []
    for each, about in zip(given.fields, abouts, strict=True):
        name = visible(shorten(about["label"], 100)) or "A field without a name"
        lines.append(f"{name}: {visible(each.value) or '(empty)'}")
        if each.number in replaced:
            lines.append(f"  This replaces: {visible(shorten(about['value'], 3000))}")
    count = len(given.fields)
    chat = count == 1 and (
        given.send
        or (
            abouts[0]["kind"] in ("field", "editor")
            and not abouts[0]["search"]
            and bool(_CHAT.search(abouts[0]["label"]))
        )
    )
    what = f"“{visible(shorten(abouts[0]['label'], 60))}”" if count == 1 else f"{count} fields"
    summary = f"Fill in {what} on {site}"
    notes, phrase, spoken, warn = [], "", f"Fill in {count} fields on {site}?", ""
    if count == 1:
        spoken = f"Type into a field on {site}?"
    if carries or elsewhere:
        known = named(others) if carries else f"other pages of {site}"
        notes.append(f"This conversation has read {known}. The text can carry some of that.")
        summary = f"Send text to {site}"
        phrase = SEND_LONG if len(". ".join(written)) > LONGEST_SPOKEN else SEND
        spoken = f"Send text to {site}?"
        warn = "It can carry something private."
    if given.send:
        summary, phrase = f"Send this on {site}", SEND
        spoken = f"Send this on {site}?"
    if replaced:
        notes.append("Text that is there now is replaced.")
        warn += " It replaces the text that is there."
    if agrees:
        names = ", ".join(page_words(label) or "a box without a name" for label in agrees)
        notes.append(f"It also ticks what the page calls: {names}.")
        warn += f" It also ticks {names}."
    if first:
        notes.append(ALLOWS)

    tabs = await call(web, "tabs")
    before = {tab["id"] for tab in tabs}

    async def run() -> Output:
        results: list[str] = []
        said: Said = ""
        for at, (each, control, found) in enumerate(
            zip(given.fields, controls, looks, strict=True)
        ):
            enter = (given.search or given.send) and at == count - 1
            change = {"value": each.value, "keep": given.keep, "enter": enter}
            try:
                done = await _act(
                    web, each.number, control, "fill", expected=found["key"], change=change
                )
            except ToolError as exc:
                if at == 0:
                    raise
                raise ToolError(f"The first {at} fields were filled in. Then: {exc}") from exc
            now = done.get("value")
            if given.send:
                now, ignored = await _left(web, each, control, now, bool(done.get("ignored")))
                sent = _how_sent(each.value, now, ignored)
                said = "sent" if sent == SENT else ""
                results.append(sent)
                web.typed[each.number] = now or ""
                continue
            if now is not None:
                web.typed[each.number] = now
            results.append(filled := _result(found["about"], each.value, now, given.keep))
            if chat and each.value.strip() and filled.endswith(FILLED):
                said = "typed"
        web.typing.add(page)
        if given.search:
            results.append("Pressed Enter.")
        head = " ".join(results) + (rule(said) if said else "")
        return replace(await _after(context, controls[0], head, before), said=said)

    def approved(choice: Choice) -> None:
        if first or more:
            allow(web, site, choice)

    return Action(
        summary,
        run,
        "\n".join(lines),
        tuple(notes),
        always_ask=bool(first or more or carries or elsewhere or replaced or agrees) or given.send,
        important=given.send,
        visit=not (carries or elsewhere or replaced or agrees or given.send),
        place=tuple(found["key"] for found in looks),
        on_approved=approved,
        spoken=spoken,
        warn=warn.strip(),
        phrase=phrase,
        prompt=given.fields[0].value if chat else "",
        area=lambda: windows.area_of(tabs, controls[0].tab),
    )


async def _left(
    web: WebSession, given: PageField, control: Control, now: str | None, ignored: bool
) -> tuple[str | None, bool]:
    """What the box holds after Enter, and whether the page ignored it. Pages take a moment to send
    a text, and some never say that they noticed the key. So the box itself decides."""
    text = " ".join(given.value.split())
    end = asyncio.get_running_loop().time() + LEAVES_SECONDS
    if ignored and text not in " ".join((now or "").split()):
        return now, True  # it never took the text, so nothing was pressed
    while text and text in " ".join((now or "").split()):
        if asyncio.get_running_loop().time() > end:
            return now, True
        await asyncio.sleep(0.3)
        try:
            now = (await _look(web, given.number, control, "fill"))["about"]["value"]
        except ToolError as exc:
            if str(exc) == GONE:  # the page put another box there, which it does after sending
                return None, False
            raise ToolError(UNSURE) from exc
    return now, False


def _loses_text(web: WebSession, given: PageField, about: dict[str, Any], keep: bool) -> bool:
    """Whether something is overwritten that somebody else wrote."""
    if keep or about["search"] or about["kind"] not in ("field", "editor"):
        return False
    old = about["value"].strip()
    mine = web.typed.get(given.number, "").strip() == old
    return bool(old) and not mine and (about["kind"] == "editor" or len(old) > 60)


SENT = "Sent with Enter: the box does not hold the text any more."
FILLED = "is filled in."


def _how_sent(text: str, now: str | None, ignored: bool) -> str:
    if ignored and " ".join(text.split()) not in " ".join((now or "").split()):
        return "Not sent: the box did not take the text. Read the page and look at the box."
    if ignored or (now and " ".join(now.split()) == " ".join(text.split())):
        return (
            "The text is in the box, but it was not sent: Enter did nothing. Use click_in_page "
            "with the send button."
        )
    return SENT


def _result(about: dict[str, Any], wanted: str, now: str | None, keep: bool) -> str:
    name = shorten(about["label"], 60)
    if now is None:
        return f"“{name}”: the page went on before it could be checked."
    same = " ".join(now.split()).lower(), " ".join(wanted.split()).lower()
    if same[0] == same[1] or ((keep or about["kind"] == "list") and same[1] in same[0]):
        return f"“{name}” {FILLED}"
    return f"“{name}” now contains “{shorten(now, 200)}”, not exactly the text."


# Moving -------------------------------------------------------------------------------------------


async def move_in_page(context: Context, given: MoveInPage) -> Action:
    web = context.web
    tabs = await call(web, "tabs")
    tab = next((each for each in tabs if each["id"] == given.tab), None)
    others = [each for each in tabs if each is not tab]
    try:
        address = parse_address(tab["url"]) if tab else None
    except AddressError:
        address = None
    if not tab or not address or not (web.knows(address.site) or is_free(web, address, others)):
        raise ToolError("Read this tab with read_page first.")

    async def run() -> Output:
        now = await call(web, "move", tab=given.tab, to=given.to)
        head = "Went back." if given.to == "back" else f"Scrolled {given.to}."
        return await arrived(context, now, address.site, head, news=True)

    where = "Go back" if given.to == "back" else f"Scroll {given.to}"
    return Action(f"{where} on {address.site}", run)


STEP_TOOLS = [
    Tool(
        "click_in_page",
        "Clicks a button, link or item on a page. The result shows what changed.",
        ClickInPage,
        "site",
        click_in_page,
    ),
    Tool(
        "fill_in_page",
        "Fills in one or more fields on a page. Sends nothing, unless search or send is true.",
        FillInPage,
        "site",
        fill_in_page,
    ),
    Tool(
        "move_in_page",
        "Scrolls, which can load more, or goes back.",
        MoveInPage,
        "site",
        move_in_page,
    ),
]
