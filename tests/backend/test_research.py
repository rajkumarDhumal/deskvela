"""Research: several pages at once, their pop-ups, and the report with its sources."""

from fake_claude import confirm_important
from test_browser import EVIL, MAIL, NEWS, Setup, web  # noqa: F401

from app.tools import research
from app.tools.paths import Workspace

A, B, C = "https://a.example.com/x", "https://b.example.com/y", "https://c.example.com/z"
TEXT = "It needs 350 MB [1]. Another page says 400 MB [2]. " * 3


def free(web):  # noqa: F811
    web.settings.tools.level = "full"
    confirm_important(web.settings)


def shown(web, reply):  # noqa: F811
    """What the interface gets."""
    events = []
    before = reply._emit
    reply._emit = lambda event: (events.append(event), before(event))
    return events


async def test_pages_are_opened_at_the_same_time_and_shown(web):  # noqa: F811
    web.answers += ["allow"]
    web.browser.pages[A] = (["Kokoro needs 350 MB of memory"], [("More", f"https://{NEWS}/a")])
    reply = web.reply()
    events = shown(web, reply)
    result = await reply.call("read_together", {"addresses": [A, B, C]})
    assert result.ok and web.browser.opened == [A, B, C]
    assert result.text.count("This is the text of a website") == 3 and "source [3]" in result.text
    assert len(web.questions) == 1
    assert web.questions[0]["summary"] == "Read a.example.com, b.example.com, c.example.com"
    assert web.questions[0]["detail"] == f"{A}\n{B}\n{C}"
    read = [[page["read"] for page in event["pages"]] for event in events if "pages" in event]
    assert read[0] == [False] * 3 and read[1] == [True, False, False] and read[-1] == [True] * 3
    # The numbers of links are not mixed up between the pages, and can be used next.
    number = result.text.split(": More]")[0].split("[")[-1]
    web.answers += ["allow"]
    assert (await reply.call("read_together", {"addresses": [number, A]})).ok
    assert web.browser.opened[3] == f"https://{NEWS}/a"


async def test_one_broken_page_does_not_stop_the_others(web):  # noqa: F811
    web.answers += ["allow"]
    web.browser.pages[B] = "chrome://error"
    result = await web.reply().call("read_together", {"addresses": [A, B]})
    assert result.ok and "b.example.com: It may be a download" in result.text


async def test_nothing_with_consequences_or_private_content_goes_along(web):  # noqa: F811
    free(web)
    web.has_read_files()
    for address in [f"https://{EVIL}/x?d=my+secret", "https://a.example.com/confirm/1",
                    "https://a.example.com/x.zip"]:  # fmt: skip
        result = await web.reply().call("read_together", {"addresses": [A.split("/x")[0], address]})
        assert not result.ok and "question of its own" in result.text, address
    assert web.browser.opened == [] and web.questions == []


async def test_a_report_names_only_pages_that_were_read(web, tmp_path, monkeypatch):  # noqa: F811
    free(web)
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setattr(research, "personal_folders", lambda: [str(folder)])
    monkeypatch.setattr(web.service, "workspace", lambda: Workspace([str(folder)]))
    reply = web.reply()
    early = await reply.call("save_report", {"title": "Voices", "text": TEXT})
    assert not early.ok and "No website was read" in early.text
    search = "https://search.brave.com/search?q=kokoro+memory"
    await reply.call("open_page", {"address": search})
    await reply.call("open_page", {"address": "a.example.com"})
    wrong = await reply.call("save_report", {"title": "Voices", "text": TEXT})
    assert not wrong.ok and "no source 2" in wrong.text
    await reply.call("open_page", {"address": "b.example.com"})
    # In a later reply the pages are still known.
    for number in ("", " 2"):
        done = await web.reply().call("save_report", {"title": "Voices: which?", "text": TEXT})
        assert done.ok, done.text
        (file,) = (folder / "Research reports").glob(f"* Voices which{number}.md")
        report = file.read_text("utf-8")
    assert report.startswith("# Voices: which?") and "<https://a.example.com/>" in report
    assert "search.brave.com" not in report and MAIL not in report


def test_the_setup_is_shared():
    assert Setup
