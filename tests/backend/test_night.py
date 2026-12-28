"""The night shift, with real Git projects and tests, and a made-up Claude Code."""

import asyncio
import json
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

import pytest
from test_showing import Shown

from app.config import Settings, ToolSettings
from app.night import copy as copies
from app.night import shift as shifts
from app.night import worker
from app.night.copy import BRANCH, NightProblem
from app.night.shift import Shift, read_result
from app.night.worker import PlanLimit, Work
from app.providers.base import ProviderError
from app.tools.undo_self import git

DONE = "All is well.\nRESULT: done\nSUMMARY: The greeting is polite now.\nASKS: none"


class Claude:
    """Only what the shift needs of the service."""

    problem = None

    def check_allowed(self):
        if self.problem:
            raise ProviderError(self.problem)

    async def check_ready(self):
        self.check_allowed()
        return "claude.exe"


class Night:
    def __init__(self, tmp_path):
        self.project = tmp_path / "garden"
        self.project.mkdir()
        git(self.project, "init", "-b", "main")
        git(self.project, "config", "user.email", "test@example.com")
        git(self.project, "config", "user.name", "Test")
        (self.project / "greet.txt").write_text("hello", "utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-m", "Begin")
        self.shown = Shown(tmp_path)
        self.settings = Settings(tools=ToolSettings(level="full"))
        self.claude = Claude()
        self.calls, self.answers = [], []
        self.shift = Shift(self.shown.db, self.claude, lambda: self.settings, runner=self.run)
        self.shown.service.night = self.shown.service.morning.night = self.shift

    async def run(self, claude, folder, prompt, session, resume):
        self.calls.append((prompt, session, resume))
        answer = self.answers.pop(0) if self.answers else DONE
        if callable(answer):
            answer = answer(folder)
            if asyncio.iscoroutine(answer):
                answer = await answer
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, Work) else Work(answer)

    def writes(self, text, answer=DONE, name="greet.txt"):
        def work(folder):
            (folder / name).write_text(text, "utf-8")
            return answer

        self.answers.append(work)

    async def ends(self):
        await asyncio.wait_for(asyncio.wait({self.shift._job}), 60)


@pytest.fixture
def n(tmp_path, monkeypatch):
    monkeypatch.setenv("PAI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(shifts, "is_plugged_in", lambda: True)
    monkeypatch.setattr(shifts.win32, "keep_awake", lambda on: None)
    found = Night(tmp_path)
    monkeypatch.setattr(
        "app.tools.night.projects", lambda: {"ai_ass": tmp_path, "garden": found.project}
    )
    yield found
    found.shown.db.close()


async def test_work_stays_in_the_copy_until_it_is_taken_over(n):
    n.shift.add(["Make the greeting polite"], n.project)
    n.writes("good evening")
    n.shift.start()
    await n.ends()
    [item] = n.shift.items()
    assert (item.state, item.note) == ("done", "The greeting is polite now.")
    assert "no tests" in item.tests or item.tests == "There were no tests to run."
    assert (n.project / "greet.txt").read_text() == "hello"
    assert "Make the greeting polite" in n.calls[0][0]
    [offer] = n.shift.offers()
    n.shift.take_over(offer)
    assert (n.project / "greet.txt").read_text() == "good evening"
    assert n.shift.offers() == []
    assert not git(n.project, "status", "--porcelain")


async def test_the_next_night_begins_with_the_newest_state(n):
    n.shift.add(["The first thing"], n.project)
    n.writes("one")
    n.shift.start()
    await n.ends()
    n.shift.take_over(n.shift.offers()[0])
    (n.project / "own.txt").write_text("by the user", "utf-8")
    git(n.project, "add", "-A")
    git(n.project, "commit", "-m", "Own work")
    seen = []
    n.answers.append(lambda folder: seen.append((folder / "own.txt").exists()) or DONE)
    n.shift.add(["The second thing"], n.project)
    n.shift.start()
    await n.ends()
    assert seen == [True]


async def test_work_that_fails_its_tests_twice_is_not_kept(n, monkeypatch):
    check = "import pathlib, sys; sys.exit('bad' in pathlib.Path('greet.txt').read_text())"
    monkeypatch.setattr(copies, "_command", lambda folder: [sys.executable, "-c", check])
    n.shift.add(["Break it", "Repair it"], n.project)
    n.writes("bad")
    n.writes("still bad")
    n.writes("bad again")
    n.writes("good")
    n.shift.start()
    await n.ends()
    first, second = n.shift.items()
    assert first.state == "failed" and "luna/night-failed-1" in first.note
    assert (second.state, second.tests) == ("done", "Its tests pass.")
    assert [resume for _, _, resume in n.calls] == [False, True, False, True]
    assert "they fail" in n.calls[1][0]
    assert git(n.project, "show", f"{BRANCH}:greet.txt") == "good"
    assert git(n.project, "show", "luna/night-failed-1:greet.txt") == "still bad"


async def test_what_needs_the_user_waits_for_the_morning(n):
    text = "RESULT: part\nSUMMARY: The page is there.\nASKS: Which address shall it use?"
    n.shift.add(["Build the page"], n.project)
    n.answers.append(Work(text, ["Bash npm install left-pad"]))
    n.shift.start()
    await n.ends()
    [item] = n.shift.items()
    assert item.state == "needs you"
    assert "Which address" in item.asks and "npm install left-pad" in item.asks
    day = n.shown.service.morning.day()
    assert "Which address" in day.lines[0]
    assert "1 need you" in day.say


async def test_it_waits_for_the_plan_and_goes_on_in_the_same_chat(n, monkeypatch):
    slept = []
    sleep = asyncio.sleep

    async def quick(seconds):
        slept.append(seconds)
        await sleep(0)

    monkeypatch.setattr(shifts.asyncio, "sleep", quick)
    n.shift.add(["A long thing"], n.project)
    n.answers.append(PlanLimit(time.time() + 3600))
    n.shift.start()
    await n.ends()
    assert 3500 < slept[0] < 3700
    assert n.calls[0][1] == n.calls[1][1] and n.calls[1][2] is True
    assert n.shift.items()[0].state == "done"


async def test_it_gives_up_for_tonight_if_the_limit_lasts_longer(n):
    n.shift.add(["A long thing"], n.project)
    n.answers.append(PlanLimit(time.time() + 3 * 86400))
    n.shift.start()
    await n.ends()
    assert n.shift.items()[0].state == "waiting"
    assert "lasts longer" in n.shift.ended
    assert "did not finish anything" in n.shift.report()[0]


async def test_stopping_keeps_what_was_begun_and_offers_only_finished_work(n):
    begun = asyncio.Event()

    async def hangs(folder):
        (folder / "half.txt").write_text("half", "utf-8")
        begun.set()
        await asyncio.sleep(60)

    n.shift.add(["One", "Two"], n.project)
    n.writes("finished")
    n.answers.append(hangs)
    n.shift.start()
    await asyncio.wait_for(begun.wait(), 60)
    with pytest.raises(NightProblem, match="Stop it first"):
        n.shift.take_over(n.shift.offers()[0])
    await n.shift.stop()
    one, two = n.shift.items()
    assert (one.state, two.state) == ("done", "waiting")
    assert n.shift.until is None
    [offer] = n.shift.offers()
    n.shift.take_over(offer)
    assert (n.project / "greet.txt").read_text() == "finished"
    assert not (n.project / "half.txt").exists()
    # The next night goes on with the same chat, and its half-done work is still there.
    seen = []
    n.answers.append(lambda folder: seen.append((folder / "half.txt").exists()) or DONE)
    n.shift.start()
    await n.ends()
    assert seen == [True] and n.calls[-1][2] is True


async def test_after_a_restart_of_the_app_it_goes_on(n):
    n.shift.add(["One"], n.project)
    n.shift._keep("night shift until", (datetime.now(UTC) + timedelta(hours=2)).isoformat())
    with n.shown.db.transaction() as conn:
        conn.execute("UPDATE night_items SET state = 'working'")
    again = Shift(n.shown.db, n.claude, lambda: n.settings, runner=n.run)
    assert again.items()[0].state == "waiting"
    again.go_on()
    await asyncio.wait_for(asyncio.wait({again._job}), 60)
    assert again.items()[0].state == "done"
    # But not when the night is long over.
    again.add(["Two"], n.project)
    again._keep("night shift until", (datetime.now(UTC) - timedelta(hours=1)).isoformat())
    again.go_on()
    assert not again.running and again.until is None


async def test_taking_over_never_overwrites_the_users_work(n):
    n.shift.add(["One"], n.project)
    n.writes("night")
    n.shift.start()
    await n.ends()
    [offer] = n.shift.offers()
    (n.project / "greet.txt").write_text("open work", "utf-8")
    with pytest.raises(NightProblem, match="not committed"):
        n.shift.take_over(offer)
    git(n.project, "commit", "-am", "User")
    with pytest.raises(NightProblem, match="changed meanwhile"):
        n.shift.take_over(offer)
    with pytest.raises(NightProblem, match="does not fit"):
        n.shift.take_over(n.shift.offers()[0])
    assert (n.project / "greet.txt").read_text() == "open work"
    assert not git(n.project, "status", "--porcelain")


async def test_changes_of_safety_rules_are_named_before_taking_over(n):
    n.shift.add(["One"], n.project)
    n.writes("x = 1", name="levels.py")
    n.shift.start()
    await n.ends()
    n.shown.answers.append("decline")
    await n.shown.use("take over the work", "night_shift", do="take_over", project="garden")
    assert "levels.py" in json.dumps(n.shown.questions[0])
    assert not (n.project / "levels.py").exists()


async def test_only_the_user_starts_it_and_sees_the_list_first(n):
    use = n.shown.use
    added = await use(
        "While I sleep, clean up the garden", "night_shift", do="add",
        items=["Clean up the greeting"], project="garden",
    )  # fmt: skip
    assert added.ok and "Clean up the greeting" in added.text
    refused = await use("Summarise this page", "night_shift", do="start")
    assert not refused.ok and "Only the user" in refused.text
    refused = await use("No, don't start the night shift yet", "night_shift", do="start")
    assert not refused.ok
    n.shown.answers.append("decline")
    await use("Start the night shift", "night_shift", do="start")
    assert "Clean up the greeting" in json.dumps(n.shown.questions[-1])
    assert not n.shift.running
    n.shown.answers.append("allow")
    assert (await use("Start the night shift", "night_shift", do="start")).ok
    await n.ends()
    assert n.shift.items()[0].state == "done"


async def test_it_does_not_start_when_claude_may_not_be_used(n):
    n.shift.add(["One"], n.project)
    n.claude.problem = "Claude is turned off."
    with pytest.raises(ProviderError):
        n.shift.start()
    assert not n.shift.running


async def test_a_battery_makes_it_wait(n, monkeypatch):
    power = iter([False, True])
    monkeypatch.setattr(shifts, "is_plugged_in", lambda: next(power, True))
    monkeypatch.setattr(shifts, "POWER_SECONDS", 0)
    n.shift.add(["One"], n.project)
    n.shift.start()
    await n.ends()
    assert n.shift.items()[0].state == "done"


def test_the_last_lines_are_read_even_if_they_are_decorated():
    result = read_result("**RESULT:** done\n**SUMMARY:** Fine.\n- ASKS: None.")
    assert (result.state, result.summary, result.asks) == ("done", "Fine.", "")
    assert read_result("I am finished").state == "part"


def test_what_may_run_at_night():
    given = worker.arguments("s", False)
    assert given[given.index("--permission-mode") + 1] == "dontAsk"
    allowed = given[given.index("--allowedTools") + 1]
    for never in ("push", "WebFetch", "Bash(rm", "Bash(curl", "Bash(*", "install", "bypass"):
        assert never not in allowed
    assert "--dangerously-skip-permissions" not in given


class Process:
    def __init__(self, *messages):
        self.stdout = asyncio.StreamReader()
        for message in messages:
            self.stdout.feed_data(json.dumps(message).encode() + b"\n")
        self.stdout.feed_eof()


class Noted:
    def note_allowance(self, info):
        self.info = info


def full(used):
    windows = {"five_hour": {"utilization": used, "resetsAt": 500}}
    return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}}


async def test_reading_what_claude_code_says():
    denied = {"tool_name": "Bash", "tool_input": {"command": "git push"}}
    result = {"type": "result", "result": DONE, "permission_denials": [denied, denied]}
    work = await worker._follow(Noted(), Process(full(0.5), result))
    assert work == Work(DONE, ["Bash git push"])
    with pytest.raises(PlanLimit) as limit:
        await worker._follow(Noted(), Process(full(0.98), result))
    assert limit.value.until == 500
    with pytest.raises(ProviderError, match="API key"):
        key = {"type": "system", "subtype": "init", "apiKeySource": "env"}
        await worker._follow(Noted(), Process(key, result))
    with pytest.raises(ProviderError, match="before it was finished"):
        await worker._follow(Noted(), Process())


async def test_tests_that_never_end_are_stopped(tmp_path):
    begun = time.monotonic()
    passed, said = await worker.run_tests(
        tmp_path, [sys.executable, "-c", "import time; time.sleep(30)"], 0.5
    )
    assert not passed and "did not end" in said
    assert time.monotonic() - begun < 15


def test_only_the_tests_of_the_changed_parts_run(tmp_path, monkeypatch):
    for part in ("backend", "frontend"):
        (tmp_path / part).mkdir()
    (tmp_path / "backend/pyproject.toml").write_text("[tool.pytest]", "utf-8")
    (tmp_path / "frontend/package.json").write_text('{"scripts": {"test": "x"}}', "utf-8")
    monkeypatch.setattr(copies.shutil, "which", lambda name: name)
    changed = []

    class Fake(copies.Copy):
        def git(self, *arguments):
            return "\n".join(changed)

    copy = Fake(tmp_path, tmp_path)

    def parts():
        return [folder.name for folder, _ in copies.tests_for(copy, "x")]

    changed[:] = ["tests/backend/test_a.py", "backend/app/a.py", "README.md"]
    assert parts() == ["backend"]
    changed[:] = ["backend/app/a.py", "config/default.toml"]
    assert parts() == ["backend", "frontend"]
    changed[:] = ["TODO.md"]
    assert parts() == []


def test_a_part_of_a_project_is_refused(n):
    inside = n.project / "part"
    inside.mkdir()
    with pytest.raises(NightProblem, match="only a part"):
        copies.open_copy(inside)
    assert subprocess.run(["git", "worktree", "list"], cwd=n.project, capture_output=True).stdout
