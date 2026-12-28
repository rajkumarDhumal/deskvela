"""Jobs with several steps: they are stored, checked, and go on after a stop or a restart."""

import pytest
from test_handover import Setup

from app.db import Database
from app.tools import runner
from app.tools.tasks import TaskStore, told


def step(text, state="todo", note=""):
    return {"text": text, "state": state, "note": note}


def plan(*steps, goal="Tidy the reports"):
    return ("work_plan", {"goal": goal, "steps": list(steps)})


SUM = ("calculate", {"expression": "1 + 2"})


def tasks(s):
    return s.chat._tools.tasks


async def test_a_plan_is_shown_kept_and_told_in_the_next_reply(tmp_path):
    first = plan(step("Find them", "doing"), step("Sort them"))
    second = plan(step("Find them", "done", "saw 3 files"), step("Sort them", "doing"))
    s = Setup(tmp_path, [first, SUM, second, "I am half way. Go on?"])
    events = await s.say("Tidy my reports")
    conversation = events[0]["conversation_id"]
    shown = [e["task"] for e in events if e["type"] == "task"]
    assert [t["state"] for t in shown] == ["active", "active", "paused"]
    assert "Go on with step 1: Find them" in s.chatgpt.results[0].text
    assert "Go on with step 2: Sort them" in s.chatgpt.results[2].text
    assert tasks(s).unfinished(conversation).steps[0]["note"] == "saw 3 files"

    s.chatgpt.script = [
        SUM,
        plan(step("Find them", "done", "ok"), step("Sort them", "done", "sorted")),
    ]
    events = await s.say("Go on", conversation)
    system = s.chatgpt.request.messages[-1].content
    assert "Goal: Tidy the reports" in system
    assert "1. [x] Find them (saw 3 files)" in system
    assert "may be partly done" in system
    assert "All steps are closed." in s.chatgpt.results[1].text
    assert [e["task"]["state"] for e in events if e["type"] == "task"] == ["done"]

    s.chatgpt.script = ["Hi."]
    await s.say("Hello", conversation)
    assert "Tidy the reports" not in s.chatgpt.request.messages[0].content


async def test_another_conversation_does_not_know_the_plan(tmp_path):
    s = Setup(tmp_path, [plan(step("One"), step("Two")), "Later."])
    await s.say("Do it")
    s.chatgpt.script = ["Hi."]
    await s.say("Hello")
    assert "Tidy the reports" not in s.chatgpt.request.messages[0].content


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        ([step("One", "done")], "its note is empty"),
        ([step("One", "failed", " ")], "its note is empty"),
        ([step("One", "doing"), step("Two", "doing")], "Only one step"),
    ],
)
async def test_a_step_is_not_done_without_saying_how_it_was_checked(tmp_path, steps, problem):
    s = Setup(tmp_path, [plan(*steps)])
    events = await s.say("Do it")
    assert problem in s.chatgpt.results[0].text
    assert tasks(s).newest(events[0]["conversation_id"]) is None


async def test_finished_steps_cannot_be_forgotten(tmp_path):
    done = [step("One", "done", "ok"), step("Two", "done", "ok"), step("Three")]
    s = Setup(tmp_path, [plan(*done), plan(step("Three", "doing"))])
    await s.say("Do it")
    assert "complete list" in s.chatgpt.results[1].text


async def test_a_job_with_a_plan_may_take_more_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "MAX_CALLS_PER_REPLY", 3)
    monkeypatch.setattr(runner, "MAX_CALLS_WITH_PLAN", 6)
    look = ("list_folder", {})
    s = Setup(tmp_path, [look] * 5)
    await s.say("Look")
    assert ["Too many" in r.text for r in s.chatgpt.results] == [False] * 3 + [True] * 2
    s.chatgpt.script = [plan(step("One", "doing"), step("Two")), *[look] * 7]
    await s.say("Look long")
    assert ["Too many" in r.text for r in s.chatgpt.results] == [False] * 6 + [True] * 2


def test_a_plan_survives_that_the_app_ends(tmp_path):
    db = Database(tmp_path / "x.db")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES ('c','t','','')"
        )
    TaskStore(db).save("c", "Goal", [step("One", "doing"), step("Two")])
    after = TaskStore(db)
    task = after.unfinished("c")
    assert task.state == "paused"
    assert "1. […] One" in told(task)
    assert after.drop("c").state == "dropped"
    assert after.unfinished("c") is None
    assert told(None) == ""
