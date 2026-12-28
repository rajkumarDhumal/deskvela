"""Watch me once: what is kept of a shown task, the look at the steps, and repeating by name."""

import asyncio

import pytest
from test_watch import tab, window

from app.config import Settings, ToolSettings
from app.db import Database
from app.desktop import programs, uia, win32
from app.tools.runner import ToolService, ToolSession
from app.watch import showing, watcher


class NoMouse:
    def __init__(self, clicked):
        import threading

        self.quiet = threading.Event()

    def stop(self):
        pass


class Shown:
    def __init__(self, tmp_path):
        self.db = Database(tmp_path / "s.db")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) "
                "VALUES ('c', 'x', '2026', '2026')"
            )
        settings = Settings(tools=ToolSettings(level="full"))
        self.service = ToolService(self.db, lambda: settings)
        self.showing = self.service.showing
        self.front, self.answers, self.questions = None, [], []
        self.said = 0

    async def use(self, asked, tool, /, **given):
        self.said += 1
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, role, content, status, created_at, "
                "position) VALUES (?, 'c', 'user', ?, 'complete', '2026', ?)",
                (f"q{self.said}", asked, self.said),
            )

        def emit(event):
            if event["state"] == "waiting":
                self.questions.append(event)
                answer = self.answers.pop(0)
                asyncio.get_running_loop().call_soon(
                    lambda: self.service.decide(event["id"], answer)
                )

        session = ToolSession(self.service, conversation_id="c", question_id=f"q{self.said}",
                              reader="Claude", max_chars=4000, emit=emit)  # fmt: skip
        try:
            return await session.call(tool, given)
        finally:
            await session.close()

    async def shows(self, front):
        self.front = front
        for _ in range(2):
            await self.showing._recorder.look()


@pytest.fixture
async def s(tmp_path, monkeypatch):
    found = Shown(tmp_path)
    monkeypatch.setattr(watcher, "_Clicks", NoMouse)
    monkeypatch.setattr(watcher, "LOOK_SECONDS", 60)  # the test itself looks
    monkeypatch.setattr(watcher, "_in_front", lambda: (found.front, False))
    monkeypatch.setattr(watcher, "window_at", lambda x, y: found.front)
    monkeypatch.setattr(win32, "own_processes", set)
    monkeypatch.setattr(programs, "is_game", lambda window: False)
    names = {1: "button “Export”", 2: "field “File name”"}
    monkeypatch.setattr(uia, "button_at", lambda x, y, fields=False: names[x] if fields else "")
    yield found
    await found.showing.cancel()
    found.db.close()


async def show(s):
    assert (await s.use("Watch me once, this is how I export", "shown_task", do="start")).ok
    await s.shows(window("Word", "secret plan.docx"))
    await s.showing._recorder.click(1, 0)
    await s.showing._recorder.click(2, 0)
    await s.shows(window("Bitwarden", "Vault", r"c:\x\bitwarden.exe"))
    return await s.use("done", "shown_task", do="finish")


STEPS = [{"do": "open", "app": "Word"}, {"do": "click", "app": "Word", "what": "Export"},
         {"do": "fill", "app": "Word", "what": "field “File name”"},
         {"do": "note", "what": "The name is the date of today"}]  # fmt: skip


async def test_a_task_is_shown_once_and_repeated_by_name(s):
    seen = await show(s)
    assert "2. click | Word | button “Export”" in seen.text
    assert "fill | Word | field “File name”" in seen.text
    assert "Bitwarden" not in seen.text and "secret plan" not in seen.text
    assert s.showing.sign is None
    assert s.db.query("SELECT * FROM activity") == []  # watch mode itself is off

    s.answers = ["allow"]
    saved = await s.use("call it export the report", "save_shown_task",
                        name="export the report", steps=STEPS)  # fmt: skip
    assert saved.ok
    assert s.questions[0]["detail"].splitlines()[1] == "2. Click Export in Word"
    assert "export the report" in s.showing.told()

    again = await s.use("export the report", "shown_task", do="repeat", name="export report please")
    assert not again.ok and "There are: export the report" in again.text
    again = await s.use("export the report", "shown_task", do="repeat", name="Export the report")
    assert again.ok and "4. The name is the date of today" in again.text
    assert "by its name with read_window" in again.text


async def test_nothing_is_kept_without_the_yes_of_the_user(s):
    await show(s)
    s.answers = ["decline"]
    assert not (await s.use("ok", "save_shown_task", name="export", steps=STEPS)).ok
    assert s.showing.all() == []


async def test_only_what_was_shown_can_be_kept(s):
    await show(s)
    made_up = [*STEPS, {"do": "click", "app": "Word", "what": "Delete all"}]
    result = await s.use("save it", "save_shown_task", name="export", steps=made_up)
    assert not result.ok and "did not show this: Click Delete all" in result.text


async def test_only_the_words_of_the_user_start_it_and_delete_a_task(s):
    refused = await s.use("What does this page say?", "shown_task", do="start")
    assert not refused.ok and not s.showing.active
    s.showing.save("export", [showing.ShownStep(do="open", app="Word")])
    assert not (await s.use("What is new?", "shown_task", do="forget", name="export")).ok
    assert (await s.use("Forget the export task", "shown_task", do="forget", name="export")).ok
    assert s.showing.all() == []


async def test_pages_are_kept_without_what_can_be_private_in_the_address(s, monkeypatch):
    page = tab("https://docs.example.com/reports?token=abc#x", "Reports")

    async def shown(self, window):
        return page

    monkeypatch.setattr(watcher.Watcher, "_page", shown)
    await s.use("watch me once", "shown_task", do="start")
    assert s.showing.sign == {"state": "showing", "until": None}
    await s.shows(window("Brave", "Reports - Brave", r"c:\x\brave.exe"))
    page = tab("https://netbanking.example.com/pay", "Bank")
    await s.shows(window("Brave", "Bank - Brave", r"c:\x\brave.exe"))
    assert [step.what for step in await s.showing.stop()] == ["https://docs.example.com/reports"]


async def test_it_ends_by_itself_when_it_is_forgotten(s, monkeypatch):
    monkeypatch.setattr(showing, "LONGEST_SECONDS", 0.05)
    await s.showing.start()
    await asyncio.sleep(0.2)
    assert not s.showing.active
