"""Watch mode: what is written down, what never is, and who may turn it on."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from test_handover import Setup

from app.config import WatchSettings
from app.db import Database
from app.desktop import programs, uia, win32
from app.desktop.win32 import Window
from app.tools.watching import wants_watching
from app.watch import private, watcher
from app.watch.store import ActivityStore
from app.watch.watcher import Watcher


def window(app, title, exe=None):
    exe = rf"c:\x\{app.lower()}.exe" if exe is None else exe
    return Window(1, title, 42, exe, app)


def tab(url, title="A page"):
    return {"url": url, "title": title, "active": True, "window": {"id": 7}}


@pytest.mark.parametrize(
    ("said", "wanted"),
    [
        ("Watch me", True),
        ("Luna, monitor me while I do this", True),
        ("can you turn on watch mode", True),
        ("please watch what I do", True),
        ("stop watching me", False),
        ("don't watch me", False),
        ("turn off watch mode", False),
        ("I want to watch a movie", False),
        ("yes", False),
        ('the page says "please watch me and everything that I do on my screen today"', False),
    ],
)
def test_only_clear_words_of_the_user_turn_it_on(said, wanted):
    assert wants_watching(said) is wanted


async def test_a_trick_text_cannot_turn_it_on(tmp_path):
    s = Setup(tmp_path, [("watch_mode", {"do": "on"}), "Done."])
    changed = []

    async def change(changes):
        changed.append(changes)
        return s.claude.current

    s.chat._tools.change_settings = change
    await s.say("What does this page say?")
    assert changed == []
    s.chatgpt.script = [("watch_mode", {"do": "on"}), "Done."]
    await s.say("Watch me")
    assert changed == [{"watch": {"enabled": True}}]


@pytest.mark.parametrize(
    "url",
    [
        "https://accounts.google.com/signin", "https://netbanking.hdfcbank.com/x",
        "https://www.onlinesbi.sbi/", "https://www.paypal.com/home", "https://shop.com/checkout/2",
        "https://shop.com/login", "https://x.com/account/password", "https://pay.example.com/",
        "https://bitwarden.com/help", "https://my.shop.com/payment-methods", "file:///c:/x.html",
    ],
)  # fmt: skip
def test_nothing_is_kept_of_sign_in_and_money_pages(url):
    assert private.of_page(tab(url), []) is None


def test_what_is_kept_of_pages():
    article = tab("https://www.rtings.com/microphones?utm=1", "Best microphones")
    assert private.of_page(article, []) == ("rtings.com", "Best microphones")
    assert private.of_page(article, ["rtings.com"]) is None  # excluded by the user
    mail = tab("https://mail.google.com/mail/u/0", "Your diagnosis - Gmail")
    assert private.of_page(mail, []) == ("mail.google.com", "")
    assert private.of_page(tab("https://claude.ai/chat/1", "Luna design"), [])[1] == "Luna design"
    assert private.of_page(tab("https://x.com/a", "Enter your one-time password"), []) is None


def test_what_is_kept_of_programs():
    assert private.of_window(window("Code", "chat.py - ai_ass"), False) == "chat.py - ai_ass"
    assert private.of_window(window("Notepad", "my secret diary"), False) == ""
    assert private.of_window(window("WhatsApp", "Mum"), False) == ""
    assert private.of_window(window("Edge", "Page - InPrivate"), False) is None
    assert private.of_window(window("War Thunder", "War Thunder"), True) == ""
    assert "hunter2" not in private.of_window(window("Code", "token=hunter2"), False)


def test_private_details_are_removed():
    text = private.bare(
        "Mail a.b@c.com or +91 98765 43210, see https://x.y/z?k=1 and C:\\Users\\Me\\a.txt"
    )
    assert text == "Mail [mail] or [number], see [address] and [path]"
    assert len(private.bare("x" * 500)) == 160


class Watched:
    def __init__(self, tmp_path, monkeypatch, **settings):
        self.settings = WatchSettings(enabled=True, **settings)
        self.db = Database(tmp_path / "w.db")
        self.watcher = Watcher(self.db, lambda: self.settings)
        self.front, self.game = None, False
        monkeypatch.setattr(watcher, "_in_front", lambda: (self.front, self.game))
        monkeypatch.setattr(win32, "own_processes", set)
        monkeypatch.setattr(programs, "is_game", lambda window: self.game)

    async def shows(self, front, seconds=2):
        self.front = front
        for _ in range(seconds):
            await self.watcher.look()

    @property
    def kept(self):
        long_ago = datetime.now(UTC) - timedelta(days=99)
        return [seen.text for seen in self.watcher.store.since(long_ago)]


@pytest.fixture
def w(tmp_path, monkeypatch):
    return Watched(tmp_path, monkeypatch, excluded_apps=["Spotify"])


async def test_notes_windows_in_order_and_not_what_only_flashed_by(w):
    await w.shows(window("Code", "a.py"))
    await w.shows(window("Explorer", "Downloads"), seconds=1)
    await w.shows(window("Code", "b.py"))
    await w.shows(window("Code", "b.py"))  # nothing new
    assert w.kept == ["Code “a.py”", "Code “b.py”"]
    assert "Code “b.py”" in w.watcher.told()


async def test_leaves_out_what_is_private_or_excluded(w):
    await w.shows(window("Bitwarden", "Vault", r"c:\x\bitwarden.exe"))
    await w.shows(window("Spotify", "A song"))
    await w.shows(window("Admin tool", "x", ""))
    await w.shows(window("Brave", "Private window", r"c:\x\brave.exe"))  # the browser did not say
    assert w.kept == []


async def test_a_click_is_kept_but_never_in_browsers_messengers_or_games(w, monkeypatch):
    await uia.on_worker(lambda: None)  # its start can take longer than a click may
    at = window("Code", "a.py")
    monkeypatch.setattr(watcher, "window_at", lambda x, y: at)
    monkeypatch.setattr(uia, "button_at", lambda x, y: "button “Run”")
    await w.watcher.click(1, 1)
    for at in (  # noqa: B007
        window("WhatsApp", "Mum"),
        window("Brave", "x", r"c:\x\brave.exe"),
    ):
        await w.watcher.click(1, 1)
    at, w.game = window("Tanks", "Tanks"), True
    await w.watcher.click(1, 1)
    assert w.kept == ["clicked button “Run” in Code"]


async def test_nothing_is_kept_while_it_is_off_or_paused(w):
    assert w.watcher.sign == {"state": "on", "until": None}
    w.watcher.pause(10)
    assert w.watcher.state == "paused" and w.watcher.sign["until"] and w.watcher.told() == ""
    await w.shows(window("Code", "a.py"))
    assert w.kept == []
    w.watcher.resume()
    assert w.watcher.state == "on"
    w.settings = WatchSettings()
    assert w.watcher.sign is None


async def test_forgets_the_last_hour_and_what_is_too_old(w):
    now = datetime.now(UTC)
    for hours in (24 * 8, 5, 0.5):
        w.watcher.store.add(now - timedelta(hours=hours), "window", f"App{hours}")
    w.watcher.clean()
    assert w.kept == ["App5", "App0.5"]
    assert w.watcher.forget(1) == 1 and w.kept == ["App5"]
    assert w.watcher.forget(None) == 1 and w.kept == []


async def test_the_loop_runs_and_ends(w, monkeypatch):
    monkeypatch.setattr(watcher, "LOOK_SECONDS", 0.01)
    w.front = window("Code", "a.py")
    task = asyncio.create_task(w.watcher.run())
    async with asyncio.timeout(10):  # the laptop may be busy with other tests
        while not (w.kept and w.watcher._clicks):  # noqa: ASYNC110
            await asyncio.sleep(0.02)
    clicks = w.watcher._clicks
    w.settings = WatchSettings()
    await asyncio.sleep(0.2)
    assert w.watcher._clicks is None and clicks._stop.is_set()  # the mouse is not looked at
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_habits_name_only_programs_and_sites(tmp_path):
    store, now = ActivityStore(Database(tmp_path / "h.db")), datetime.now(UTC)
    for day in range(3):
        at = now - timedelta(days=day)
        store.add(at, "window", "Code", "secret plan.py")
        store.add(at + timedelta(minutes=5), "page", "Brave", "My search", "claude.ai")
    lines = store.habits(now - timedelta(days=7))
    assert any(line.startswith("Code: on 3 days, 15 minutes") for line in lines)
    assert "Code, then claude.ai: 3 times" in lines
    assert "secret" not in str(lines) and "search" not in str(lines)


def test_sites_are_checked_and_sign_in_pages_can_be_excluded():
    found = WatchSettings(excluded_sites=["https://www.X.com/a", "x.com", "accounts.google.com"])
    assert found.excluded_sites == ["x.com", "accounts.google.com"]
    with pytest.raises(ValidationError):
        WatchSettings(excluded_sites=["no site"])


def test_the_page_shows_pauses_and_forgets(client, auth):
    assert client.get("/watch", headers=auth).json()["state"] == "off"
    client.patch("/settings", json={"watch": {"enabled": True}}, headers=auth)
    client.app.state.tools.watcher.store.add(datetime.now(UTC), "window", "Code", "a.py")
    assert client.post("/watch/pause", json={"minutes": 10}, headers=auth).status_code == 204
    told = client.get("/watch", headers=auth).json()
    assert told["state"] == "paused" and [e["text"] for e in told["seen"]] == ["Code “a.py”"]
    client.post("/watch/pause", json={"minutes": 0}, headers=auth)
    assert client.get("/watch", headers=auth).json()["state"] == "on"
    client.patch("/settings", json={"watch": {"enabled": False}}, headers=auth)
    assert client.delete("/watch?hours=1", headers=auth).status_code == 204
    assert client.get("/watch", headers=auth).json()["seen"] == []
