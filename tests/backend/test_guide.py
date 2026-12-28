"""The screen guide: it points, waits for the user's own click, and clicks nothing. The windows and
the mouse are made up."""

import asyncio

import pytest

from app.config import Settings, ToolSettings
from app.db import Database
from app.desktop import uia
from app.tools import guide
from app.tools.runner import ToolService, ToolSession
from app.tools.sight import Target
from app.watch import watcher

FILE = (100, 200, 140, 220)


class Mouse:
    """Instead of the real one."""

    last = None

    def __init__(self, clicked):
        self.click, self.stopped = clicked, False
        Mouse.last = self

    def stop(self):
        self.stopped = True


@pytest.fixture
async def step(tmp_path, monkeypatch):
    monkeypatch.setattr(watcher, "_Clicks", Mouse)
    monkeypatch.setattr(guide, "LOOK_SECONDS", 0.02)
    monkeypatch.setattr(guide, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(guide, "_is_luna", lambda point: point == (1, 1))
    there = {"area": FILE}
    monkeypatch.setattr(
        guide, "target", lambda session, given: Target("", lambda: there["area"], str)
    )
    Mouse.last = None
    db = Database(tmp_path / "x.db")
    settings = Settings(tools=ToolSettings(level="look"))
    service = ToolService(db, lambda: settings)
    events = []
    session = ToolSession(service, conversation_id="c", question_id="q", reader="Claude",
                          max_chars=4000, emit=events.append)  # fmt: skip

    async def begin():
        task = session.start("guide_step", {"what": "the File menu", "number": 1})
        for _ in range(200):
            if Mouse.last or task.done():
                break
            await asyncio.sleep(0.01)
        return task

    begin.there, begin.events, begin.session = there, events, session
    yield begin
    await session.close()
    await uia.on_worker(lambda: None)
    db.close()


async def test_goes_on_only_after_the_click_on_it(step):
    task = await step()
    Mouse.last.click(500, 500)
    Mouse.last.click(1, 1)  # on Luna herself
    await asyncio.sleep(0.1)
    assert not task.done()
    assert step.events[-1]["area"] == FILE and step.events[-1]["state"] == "running"
    Mouse.last.click(97, 205)
    result = await asyncio.wait_for(task, 2)
    assert result.ok and "The user clicked “the File menu”" in result.text
    assert Mouse.last.stopped


async def test_follows_what_moves_and_notices_when_it_is_gone(step):
    task = await step()
    step.there["area"] = (300, 200, 340, 220)
    await asyncio.sleep(0.1)
    assert step.events[-1]["area"] == (300, 200, 340, 220)
    step.there["area"] = None
    assert "is gone" in (await asyncio.wait_for(task, 2)).text


async def test_looks_again_when_the_user_clicks_elsewhere(step):
    task = await step()
    for _ in range(guide.MISSES):
        Mouse.last.click(700, 700)
    assert "somewhere else" in (await asyncio.wait_for(task, 2)).text


async def test_does_not_wait_for_ever(step, monkeypatch):
    monkeypatch.setattr(guide, "PATIENCE_SECONDS", 0.1)
    assert "Do not wait any longer" in (await asyncio.wait_for(await step(), 2)).text


async def test_stops_at_once_with_the_reply(step):
    await step()
    await asyncio.wait_for(step.session.close(), 2)
    assert Mouse.last.stopped
