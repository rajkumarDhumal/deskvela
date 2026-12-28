"""The summary in the morning: once a day, only when the user is there, and only with something in
it."""

from datetime import datetime

import pytest
from test_handover import Setup

from app.config import Settings
from app.db import Database
from app.tools.morning import Morning
from app.tools.reminders import ReminderStore
from app.tools.tasks import TaskStore


class Here:
    there = True


@pytest.fixture
def made(tmp_path, monkeypatch):
    here = Here()
    monkeypatch.setattr("app.tools.morning.user_is_there", lambda: here.there)
    db = Database(tmp_path / "test.db")
    here.db, here.settings = db, Settings()
    here.reminders = ReminderStore(db)
    here.morning = Morning(db, here.reminders, lambda: here.settings)
    here.reminders.add("Stand up", at(7, 9), "daily", at(6, 20))
    yield here
    db.close()


def at(day, hour, minute=0):
    return datetime(2027, 1, day, hour, minute).astimezone()


def test_it_is_told_once_when_the_user_comes(made):
    made.there = False
    assert made.morning.look(at(7, 7)) is None  # the laptop was on all night
    made.there = True
    shown = made.morning.look(at(7, 8))
    assert shown["say"] == "Good morning. Today: 09:00 Stand up."
    assert made.morning.look(at(7, 8, 5)) == shown  # until it is closed
    made.morning.close()
    assert made.morning.look(at(7, 8, 6)) is None
    again = Morning(made.db, made.reminders, lambda: made.settings)  # the app was restarted
    assert again.look(at(7, 9)) is None


def test_not_at_night_not_in_the_afternoon_and_not_if_turned_off(made):
    assert made.morning.look(at(7, 3)) is None
    assert made.morning.look(at(7, 13)) is None
    made.settings.tools.morning = False
    assert made.morning.look(at(7, 8)) is None


def test_nothing_to_tell_says_nothing(made):
    made.reminders.delete(made.reminders.all()[0].id)
    assert made.morning.look(at(7, 8)) is None


def test_open_reminders_and_unfinished_tasks_are_in_it(made):
    with made.db.transaction() as conn:
        conn.execute("INSERT INTO conversations VALUES ('c', 'x', '2027', '2027', NULL)")
    steps = [{"text": "a", "state": "done", "note": "x"}, {"text": "b", "state": "todo"}]
    TaskStore(made.db).save("c", "Tidy the reports", steps)
    now = datetime.now().astimezone()
    late = made.reminders.add("Call Priya", at(7, 18), "once", at(6, 20))
    made.reminders.due(at(8, 1))
    day = made.morning.day(now)
    assert "Tidy the reports, 1 of 2 steps" in day.tasks
    lines = made.morning.day(at(8, 7)).reminders
    assert f"{late.text}, still open from Thursday" in lines


async def test_the_user_can_ask_for_it(tmp_path):
    s = Setup(tmp_path, [("day_overview", {}), "Nothing today."])
    await s.say("What do I have today?")
    assert s.chatgpt.results[0].text == "No reminders for today and no unfinished tasks."
