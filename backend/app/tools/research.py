"""Research: several websites at once, and a report with the pages that were really read."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import Field

from app.browser.sites import is_download
from app.tools import browser, files
from app.tools.paths import personal_folders
from app.tools.registry import Action, Arguments, Context, Output, Tool, ToolError, visible
from app.voice.answers import SEND_LONG

MOST = 4  # the extension keeps five tabs of its own, so none of these is closed too early
FOLDER = "Research reports"
LONGEST_REPORT = 60_000


class ReadTogether(Arguments):
    addresses: list[str] = Field(
        min_length=2, max_length=MOST, description="Web addresses, or the numbers of links"
    )


class SaveReport(Arguments):
    title: str = Field(min_length=3, max_length=100)
    text: str = Field(
        min_length=80,
        max_length=LONGEST_REPORT,
        description="Markdown: the answer first, then what it rests on, with [1] after each "
        "statement for source 1. Without a list of sources, the app adds it",
    )


async def read_together(context: Context, given: ReadTogether) -> Action:
    web = context.web
    tabs = await browser.call(web, "tabs")
    pages = []
    for text in dict.fromkeys(given.addresses):
        address, link, written = browser.wanted(web, text)
        question = browser.question_for(web, address, link, tabs, written=written)
        if question.important or question.deletes or is_download(address) or link.download:
            raise ToolError(
                f"{visible(address.url)[:200]} needs a question of its own. Leave it out here, and "
                "use open_page for it if it is needed."
            )
        pages.append((address, question))
    asking = [question for _, question in pages if question.asks]
    shown: list[dict[str, Any]] = [
        {"title": address.site, "site": address.site, "lines": [], "marked": [], "read": False}
        for address, _ in pages
    ]

    async def run() -> Output:
        context.show_pages(shown)

        async def opened(address: Any) -> Any:
            await browser.refuse_home(address)
            return await browser.call(web, "open", url=address.url, show=False)

        found = await asyncio.gather(
            *(opened(address) for address, _ in pages), return_exceptions=True
        )
        each = replace(context, max_chars=max(2500, context.max_chars // len(pages)))
        texts, sources, worked = [], set(), 0
        # Loading takes the time. Reading is quick, and one after the other keeps the numbers of
        # the links apart.
        for at, ((address, _), tab) in enumerate(zip(pages, found, strict=True)):
            try:
                if isinstance(tab, BaseException):
                    raise tab
                if not tab["url"].startswith(("http://", "https://")):
                    raise ToolError("It may be a download, so it was not read.")
                output = await browser.arrived(
                    each, tab, address.site, f"Opened in tab {tab['id']}."
                )
            except ToolError as exc:
                texts.append(f"{address.site}: {exc}")
                shown[at] = shown[at] | {"title": "This page could not be read", "read": True}
            else:
                texts.append(output.text)
                sources.update(filter(None, output.source.split("\n")))
                worked += bool(output.page)
                shown[at] = (output.page or shown[at]) | {"read": True}
            context.show_pages(shown)
        if not worked:
            raise ToolError("None of these pages could be read.\n" + "\n".join(texts))
        return Output("\n\n---\n\n".join(texts), source="\n".join(sorted(sources)))

    def approved(_: Any) -> None:
        for address, question in pages:
            if question.allows:
                browser.allow(web, address.site, "allow")

    sites = list(dict.fromkeys(address.site for address, _ in pages))
    notes = dict.fromkeys(note for question in asking for note in question.notes)
    return Action(
        f"Read {', '.join(sites)}",
        run,
        visible("\n".join(address.url for address, _ in pages)),
        tuple(notes),
        always_ask=bool(asking),
        visit=all(question.visit for question in asking),
        place=tuple(address.url for address, _ in pages),
        on_approved=approved,
        phrase=SEND_LONG if any(question.phrase for question in asking) else "",
        warn=next((question.warn for question in asking if question.warn), ""),
    )


def _folder(context: Context) -> str:
    own = next((each for each in personal_folders() if "document" in each.lower()), "")
    roots = [str(root) for root in context.workspace.roots.values()]
    if own and str(Path(own).resolve()) in roots:
        return own
    if not roots:
        raise ToolError("There is no folder that you may write to. The user can add one.")
    return roots[0]


def save_report(context: Context, given: SaveReport) -> Action:
    sources = context.sources
    if not sources:
        raise ToolError("No website was read in this conversation since the app started.")
    cited = {int(number) for number in re.findall(r"\[(\d{1,3})\]", given.text)}
    if not cited:
        raise ToolError("Put the numbers of the sources behind the statements, such as [1].")
    if wrong := sorted(number for number in cited if not 1 <= number <= len(sources)):
        raise ToolError(
            f"There is no source {wrong[0]}. Sources 1 to {len(sources)} were read. Correct it."
        )
    title = " ".join(given.title.split())
    name = re.sub(r"[^\w \-]+", "", title).strip()[:80] or "Report"
    path = Path(_folder(context), FOLDER, f"{date.today():%Y-%m-%d} {name}.md")
    for number in range(2, 100):
        if not path.exists():
            break
        path = path.with_name(f"{date.today():%Y-%m-%d} {name} {number}.md")
    # Only what is cited, with the numbers that the text uses.
    lines = [
        f"{number}. {re.sub(r'[\[\]\n]', ' ', named).strip() or url}\n   <{url}>"
        for number, (url, named) in enumerate(sources, 1)
        if number in cited
    ]
    text = f"# {title}\n\n{given.text.strip()}\n\n## Sources\n\n" + "\n".join(lines) + "\n"
    return files.write(context, context.workspace.resolve(str(path)), text)


RESEARCH_TOOLS = [
    Tool(
        "read_together",
        "Opens and reads two to four web pages at the same time, for research. The user sees a "
        "pop-up for each.",
        ReadTogether,
        "site",
        read_together,
    ),
    Tool(
        "save_report",
        "Saves the result of research as a file for the user. The app adds the sources.",
        SaveReport,
        "change",
        save_report,
    ),
]
