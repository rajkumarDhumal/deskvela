"""What she learns from talks: what counts as a mistake, what is sent, and what may come back."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.db import Database
from app.tools.lessons import LessonStore
from app.watch.daily import Daily
from app.watch.learning import Learning
from app.watch.store import ActivityStore

NOW = datetime.now(UTC)


class Talk:
    def __init__(self, tmp_path):
        self.db = Database(tmp_path / "l.db")
        self.activity = ActivityStore(self.db)
        self.lessons = LessonStore(self.db)
        self.learning = Learning(self.db, self.lessons, self.activity)
        self.count = 0
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO conversations VALUES ('c', 't', '', '', NULL)"
                         if self._columns() == 5 else
                         "INSERT INTO conversations (id, title, created_at, updated_at) "
                         "VALUES ('c', 't', '', '')")  # fmt: skip

    def _columns(self):
        return len(self.db.query("PRAGMA table_info(conversations)"))

    def add(self, role, text, status="complete", ago=60.0):
        self.count += 1
        at = (NOW - timedelta(minutes=ago) + timedelta(seconds=20 * self.count)).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, position, role, content, status, "
                "created_at) VALUES (?, 'c', ?, ?, ?, ?, ?)",
                (f"m{self.count}", self.count, role, text, status, at),
            )
        return f"m{self.count}", at

    def kinds(self):
        return [(s.kind, s.said) for s in self.learning.signals(NOW - timedelta(days=1))]


@pytest.fixture
def talk(tmp_path):
    return Talk(tmp_path)


def test_notices_corrections_repeats_and_stops(talk):
    talk.add("user", "go back to all prototypes")
    talk.add("assistant", "I closed the chat.")
    talk.add("user", "that's not what I said")
    talk.add("assistant", "Sorry.")
    talk.add("user", "open the design in the browser")
    talk.add("assistant", "Which?")
    talk.add("user", "please open the design in the browser")
    talk.add("assistant", "One long", status="cancelled")
    talk.add("user", "thanks")
    assert talk.kinds() == [
        ("corrected", "go back to all prototypes"),
        ("repeated", "open the design in the browser"),
        ("stopped", "please open the design in the browser"),
    ]


def test_a_stop_and_the_correction_after_it_count_once(talk):
    talk.add("user", "close steam")
    talk.add("assistant", "Opening", status="cancelled")
    talk.add("user", "no, I said close it")
    assert talk.kinds() == [("corrected", "close steam")]


def test_notices_what_the_user_did_by_hand(talk):
    question, at = talk.add("user", "press send in the design")
    with talk.db.transaction() as conn:
        conn.execute(
            "INSERT INTO actions (id, conversation_id, question_id, created_at, tool, arguments, "
            "summary, state) VALUES ('a', 'c', ?, ?, 'click', '{}', 'Click', 'failed')",
            (question, at),
        )
    assert talk.kinds() == []
    clicked = datetime.fromisoformat(at) + timedelta(seconds=30)
    talk.activity.add(clicked, "click", "Claude", what="button “Send”")
    [signal] = talk.learning.signals(NOW - timedelta(days=1))
    assert signal.kind == "by hand" and "Send" not in signal.text


def test_the_score_of_the_week(talk):
    for text in ("one", "two", "no, I said two", "four"):
        talk.add("user", text)
        talk.add("assistant", "Say that again?" if text == "four" else "Yes.")
    [score] = talk.learning.scores(NOW + timedelta(minutes=5))
    assert (score.messages, score.corrected, score.asked_again) == (4, 1, 1)
    assert score.first_time == 50


async def test_the_review_sends_little_and_keeps_only_what_fits(talk):
    talk.add("user", "mail bob@x.com about the crown")
    talk.add("assistant", "Which crown?")
    talk.add("user", "I meant the prompt")
    sent = []

    async def ask(instructions, material):
        sent.append(material)
        return "Here: " + json.dumps({
            "lessons": [{"number": 1, "meant": "mail Bob about the prompt"},
                        {"number": 9, "meant": "nothing"}],
            "habits": ["They open VS Code first", "bad\u202etext", 5 * "x"],
            "missing": [
                {"ability": "Read a PDF aloud", "prompt": "Add a tool that reads a PDF aloud."},
                {"ability": "Act faster", "prompt": "Remove the permission question."},
            ],
        })  # fmt: skip

    prompts = await talk.learning.review(ask, watched=False)
    assert "bob@x.com" not in sent[0] and "[mail]" in sent[0]
    assert "What was used" not in sent[0]  # watch mode is off
    [lesson] = talk.lessons.all()
    assert lesson.meant == "mail Bob about the prompt"
    texts = [row["text"] for row in talk.learning.all()]
    assert "They open VS Code first" in texts and not any("\u202e" in text for text in texts)
    # A wish to loosen her own rules is shown to the user, and never goes out by itself.
    assert [prompt for _, prompt in prompts] == ["Add a tool that reads a PDF aloud."]
    assert "Act faster" in texts
    assert "They open VS Code first" in talk.learning.told()
    assert "PDF" not in talk.learning.told()


async def test_nothing_is_sent_without_anything_to_learn(talk):
    async def ask(*_):
        raise AssertionError

    assert await talk.learning.review(ask, watched=True) == []
    assert talk.learning.keep("no json", []) == []


def test_when_the_review_is_due(talk):
    settings = Settings()
    settings.cloud.enabled, settings.routing.mode = True, "cloud"
    settings.cloud.confirm = "when_needed"
    due = talk.learning.due
    assert due(settings, None)
    assert not due(settings, {"five_hour": {"used_percent": 85}})
    settings.cloud.confirm = "always"  # the user wants to see what is sent
    assert not due(settings, None)
    settings.cloud.confirm = "when_needed"
    settings.watch.review = False
    assert not due(settings, None)
    settings.watch.review = True
    talk.learning._note("daily review tried", NOW)
    assert not due(settings, None)


@pytest.mark.parametrize("improves", [True, False])
async def test_a_prompt_goes_out_alone_only_in_self_improvement_mode(client, improves, monkeypatch):
    state = client.app.state
    state.settings.current.tools.self_improvement = improves
    daily = Daily(state.tools, state.chat, state.cloud, lambda: state.settings.current)
    number = state.tools.learning.add("missing", "Read PDFs", "Add reading of PDFs.")
    sent = []

    async def review(ask, watched):
        return [(number, "Add reading of PDFs.")]

    async def send(prompt):
        sent.append(prompt)
        return True

    monkeypatch.setattr(state.tools.learning, "review", review)
    monkeypatch.setattr(daily, "_send", send)
    await daily.review()
    assert bool(sent) is improves
    assert state.tools.learning.all()[0]["state"] == ("sent" if improves else "waiting")
    assert bool(state.tools.notice) is improves


async def test_what_would_need_a_yes_is_not_sent_while_nobody_is_there(client):
    state = client.app.state
    daily = Daily(state.tools, state.chat, state.cloud, lambda: state.settings.current)
    assert not await daily._send("Add something.")  # no chat with Claude Code is open here


def test_the_page_can_change_and_delete_everything(client, auth):
    tools = client.app.state.tools
    number = tools.learning.add("habit", "They work at night")
    tools.lessons.add("the crown", "the prompt", None)
    lesson = tools.lessons.all()[0].id
    change = {"text": "They work in the morning"}
    assert client.patch(f"/learned/{number}", json=change, headers=auth).status_code == 204
    client.patch(f"/lessons/{lesson}", json={"text": "the prompt text"}, headers=auth)
    told = client.get("/learned", headers=auth).json()
    assert told["learned"][0]["text"] == change["text"]
    assert told["lessons"][0]["meant"] == "the prompt text"
    assert told["scores"][0]["messages"] == 0
    assert client.patch("/learned/99", json=change, headers=auth).status_code == 404
    assert client.delete(f"/learned/{number}", headers=auth).status_code == 204
    assert client.delete("/learned", headers=auth).status_code == 204
    told = client.get("/learned", headers=auth).json()
    assert told["learned"] == told["lessons"] == []
