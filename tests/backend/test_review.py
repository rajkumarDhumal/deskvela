"""The weekly look at what went wrong."""

from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.db import Database
from app.tools import morning
from app.tools.morning import Morning
from app.tools.reminders import ReminderStore
from app.tools.review import Review

NOW = datetime(2026, 12, 28, 8, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "a.db")
    with db.transaction() as conn:
        for chat in ("c", "d"):
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) "
                "VALUES (?, 'x', '2026', '2026')",
                (chat,),
            )
    return db


def wrote(db, *messages, days=1, chat="c"):
    with db.transaction() as conn:
        at = conn.execute("SELECT count(*) FROM messages").fetchone()[0]
        for number, (role, text) in enumerate(messages, at + 1):
            when = NOW - timedelta(days=days) + timedelta(seconds=number)
            conn.execute(
                "INSERT INTO messages (id, conversation_id, role, content, status, created_at, "
                "position) VALUES (?, ?, ?, ?, 'complete', ?, ?)",
                (f"m{number}", chat, role, text, when.isoformat(), number),
            )


def failed(db, tool, why, days=1):
    with db.transaction() as conn:
        number = conn.execute("SELECT count(*) FROM actions").fetchone()[0]
        when = (NOW - timedelta(days=days) + timedelta(seconds=number)).isoformat()
        conn.execute(
            "INSERT INTO actions (id, conversation_id, question_id, created_at, tool, arguments, "
            "summary, state, result) VALUES (?, 'c', NULL, ?, ?, '{}', '', 'failed', ?)",
            (f"a{number}", when, tool, why),
        )


def test_counts_what_went_wrong(db):
    wrote(
        db,
        ("user", "Turn on your phone"),
        ("assistant", "I cannot do that."),
        ("user", "That's not what I said"),
        ("assistant", "Say that again?"),
        ("user", "Developer mode"),
    )
    wrote(db, ("user", "I said stop"), chat="d")  # the first message corrects nothing
    failed(db, "click", "No such control")
    failed(db, "click", "The window is gone")
    week = Review(db).week(NOW)
    assert (week.messages, week.again, week.steps) == (4, 1, 2)
    assert week.wrong == (("Turn on your phone", "That's not what I said"),)
    assert week.failed == (("click", 2, "The window is gone"),)
    assert week.short == (
        "This week I misunderstood you once, I asked you to repeat something once and "
        "2 steps failed"
    )
    assert "“Turn on your phone” → “That's not what I said”" in week.text


def test_older_things_are_over(db):
    wrote(db, ("user", "Hi"), ("user", "That's not what I said"), days=9)
    failed(db, "click", "x", days=9)
    assert Review(db).week(NOW).short == ""


def test_is_told_once_a_week_in_the_morning(db, monkeypatch):
    monkeypatch.setattr(morning, "user_is_there", lambda: True)
    failed(db, "click", "x", days=0)
    review = Review(db)
    told = Morning(db, ReminderStore(db), Settings, review)
    first = told.look(NOW)
    assert "1 step failed" in first["say"] and "weekly check" in first["say"]
    told.close()
    assert told.look(NOW + timedelta(days=1)) is None
    assert review.due(NOW + timedelta(days=6)) == ""
    assert "failed" in review.due(NOW + timedelta(days=6, hours=20))


def test_a_good_week_is_not_mentioned(db, monkeypatch):
    monkeypatch.setattr(morning, "user_is_there", lambda: True)
    wrote(db, ("user", "Hi"), ("assistant", "Hello."))
    assert Morning(db, ReminderStore(db), Settings, Review(db)).look(NOW) is None
