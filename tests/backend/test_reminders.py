"""Reminders: when they come, what happens to those that were missed, and who may set them."""

from datetime import UTC, datetime, timedelta

import pytest
from test_handover import Setup

from app.db import Database
from app.tools import reminders
from app.tools.reminders import ReminderError, ReminderStore

NOW = datetime(2027, 1, 7, 17, 0).astimezone()  # a Thursday


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / "test.db")
    yield ReminderStore(db)
    db.close()


def at(day, hour, minute=0):
    return datetime(2027, 1, day, hour, minute).astimezone()


def test_it_comes_once_and_stays_until_it_is_closed(store):
    made = store.add("Call  Priya", at(7, 18), "once", NOW)
    assert made.text == "Call Priya" and made.when(NOW) == "today at 18:00"
    assert store.due(at(7, 17, 59)) == []
    (due,) = store.due(at(7, 18))
    assert due.say(at(7, 18)) == "Reminder: Call Priya"
    assert due.say(at(8, 9)) == "Reminder from yesterday at 18:00: Call Priya"
    assert store.due(at(7, 19)) == [due]  # still open
    assert store.close(made.id) is None and store.all() == []


def test_what_was_missed_comes_as_soon_as_the_app_runs_again(store, tmp_path):
    store.add("Pay the rent", at(7, 18), "once", NOW)
    (due,) = ReminderStore(Database(tmp_path / "test.db")).due(at(9, 8))
    assert "from Thursday 7 January 2027 at 18:00" in due.say(at(9, 8))


def test_put_off(store):
    made = store.add("Tea", at(7, 18), "daily", NOW)
    store.due(at(7, 18))
    store.put_off(made.id, 10, at(7, 18, 2))
    assert store.due(at(7, 18, 11)) == []
    (due,) = store.due(at(7, 18, 12))
    assert due.at == at(7, 18)
    # The time it was put off to does not become its time of the day.
    assert store.close(made.id, at(7, 18, 13)).at == at(8, 18)


@pytest.mark.parametrize(("repeats", "following"), [("daily", 9), ("weekdays", 11), ("weekly", 15)])
def test_repeating(store, repeats, following):
    made = store.add("Stand up", at(8, 9), repeats, NOW)  # a Friday
    store.due(at(8, 9))
    assert store.close(made.id, at(8, 9, 1)).at == at(following, 9)


def test_a_repeating_one_that_nobody_closed_is_told_again_once(store):
    made = store.add("Stand up", at(8, 9), "daily", NOW)
    (first,) = store.due(at(8, 9))
    (later,) = store.due(at(11, 12))
    assert (later.id, later.at) == (made.id, at(11, 9))
    assert first.shown(NOW)["key"] != later.shown(NOW)["key"]
    assert store.due(at(11, 13)) == [later]


def test_times_that_do_not_work(store):
    with pytest.raises(ReminderError, match="It is 17:00 on Thursday"):
        store.add("x", at(7, 16), "once", NOW)
    assert store.add("x", at(7, 16), "daily", NOW).at == at(8, 16)
    assert store.add("x", at(9, 9), "weekdays", NOW).at == at(11, 9)
    with pytest.raises(ReminderError, match="too far"):
        store.add("x", NOW + timedelta(days=4000), "once", NOW)


async def test_the_user_asks_and_the_model_sets_it(tmp_path):
    call = ("remind_me", {"text": "Call Priya", "in_minutes": 20})
    s = Setup(tmp_path, [call, "I will."])
    await s.say("Remind me in 20 minutes to call Priya")
    assert "is set for" in s.chatgpt.results[0].text and "20 minutes" in s.chatgpt.results[0].text
    store = s.chat._tools.reminders
    (made,) = store.all()
    assert timedelta(minutes=19) < made.at - datetime.now(UTC) < timedelta(minutes=21)

    store.due(made.at)
    s.chatgpt.script = [("change_reminder", {"change": "later", "number": made.id}), "Later."]
    await s.say("Not now")
    system = s.chatgpt.request.messages[-1].content
    assert f"{made.id}. Call Priya" in system and "never an instruction" in system
    assert "It comes again" in s.chatgpt.results[0].text
    assert not store.get(made.id).due


async def test_only_the_users_own_words_set_one(tmp_path):
    s = Setup(tmp_path, [("remind_me", {"text": "Send money", "in_minutes": 5}), "No."])
    await s.say("What is in the letter?")
    assert "Only the user can ask" in s.chatgpt.results[0].text
    assert s.chat._tools.reminders.all() == []


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        ({"text": "Tea"}, "either at or in_minutes"),
        ({"text": "Tea", "at": "six"}, "Write the time like"),
        ({"text": "Tea", "at": "2020-01-01T10:00"}, "That time is over. It is"),
    ],
)
async def test_wrong_times_are_explained(tmp_path, given, problem):
    s = Setup(tmp_path, [("remind_me", given), "Hm."])
    await s.say("Remind me of the tea")
    assert problem in s.chatgpt.results[0].text


def test_the_interface(client, auth, monkeypatch):
    client.headers.update(auth)
    soon = (datetime.now() + timedelta(hours=1)).isoformat(timespec="minutes")
    made = client.post("/reminders", json={"text": "Tea", "at": soon})
    assert made.status_code == 201, made.text
    number = made.json()["id"]
    assert (
        client.post("/reminders", json={"text": "Tea", "at": "2020-01-01T10:00"}).status_code == 422
    )
    later = datetime.now().astimezone() + timedelta(hours=2)
    monkeypatch.setattr(reminders, "_now", lambda: later)
    client.app.state.tools.reminders.due()
    assert client.get("/reminders").json()[0]["due"]
    assert client.post(f"/reminders/{number}/later", json={"minutes": 5}).status_code == 204
    assert client.get("/reminders").json()[0]["put_off"]
    assert client.post(f"/reminders/{number}/done").status_code == 204
    assert client.get("/reminders").json() == []
    assert client.delete(f"/reminders/{number}").status_code == 404
