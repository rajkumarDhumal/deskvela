"""Taking back the last change to the app itself, in a made-up project with a real Git."""

import subprocess

import pytest

from app.db import Database
from app.tools import undo_self
from app.tools.improving import Improving
from app.tools.levels import verdict
from app.tools.registry import Action, ToolError
from app.tools.runner import TOOLS
from app.tools.undo_self import changes_since, git, head, take_back


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    git(folder, "init", "-q")
    for name, value in (("user.name", "Test"), ("user.email", "t@example.invalid")):
        git(folder, "config", name, value)
    write(folder, "size.txt", "small", "Start")
    return folder


def write(folder, name, text, title):
    file = folder / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", title)


def test_takes_back_everything_since_the_prompt_and_can_be_undone(project):
    before = head(project)
    write(project, "size.txt", "big", "Bigger text")
    write(project, "new.txt", "x", "Add a file")
    found = changes_since(project, before)
    assert found.titles == ("Add a file", "Bigger text")
    take_back(project, found)
    assert (project / "size.txt").read_text() == "small"
    assert not (project / "new.txt").exists()
    assert "Taken back by the assistant" in git(project, "log", "-1", "--format=%B")
    assert git(project, "rev-list", "--count", "HEAD") == "4"  # nothing is lost
    git(project, "revert", "--no-edit", "HEAD")
    assert (project / "size.txt").read_text() == "big"


def test_says_so_if_nothing_was_changed(project):
    with pytest.raises(ToolError, match="Nothing was committed"):
        changes_since(project, head(project))


def test_never_loses_work_that_was_not_committed(project):
    before = head(project)
    write(project, "size.txt", "big", "Bigger text")
    found = changes_since(project, before)
    (project / "size.txt").write_text("half done")
    with pytest.raises(ToolError, match="not committed"):
        changes_since(project, before)
    with pytest.raises(ToolError, match="Something changed"):
        take_back(project, found)
    assert (project / "size.txt").read_text() == "half done"


def test_refuses_a_change_of_the_stored_data_and_too_many_changes(project):
    before = head(project)
    write(project, undo_self.MIGRATIONS + "0099_x.sql", "SELECT 1;", "New table")
    with pytest.raises(ToolError, match="data is stored"):
        changes_since(project, before)
    before = head(project)
    for number in range(undo_self.MOST_COMMITS + 1):
        write(project, "n.txt", str(number), f"Change {number}")
    with pytest.raises(ToolError, match="11 changes"):
        changes_since(project, before)


def test_an_unknown_commit_is_a_clear_answer(project):
    with pytest.raises(ToolError, match="could not find out"):
        changes_since(project, "0" * 40)


def test_a_failed_undo_leaves_everything_as_it_was(project, monkeypatch):
    before = head(project)
    write(project, "size.txt", "big", "Bigger text")
    found, real = changes_since(project, before), undo_self.git

    def broken(folder, *arguments):
        if arguments[0] == "commit":
            raise undo_self.GitProblem("no")
        return real(folder, *arguments)

    monkeypatch.setattr(undo_self, "git", broken)
    with pytest.raises(ToolError, match="as it was before"):
        take_back(project, found)
    assert (project / "size.txt").read_text() == "big"
    assert not real(project, "status", "--porcelain")


def test_only_a_prompt_that_asked_for_a_change_counts(tmp_path):
    store = Improving(Database(tmp_path / "a.db"))
    assert store.last_head() == ""
    for kind, state, commit in (
        ("build", "arrived", "a1"),
        ("build", "not sent", "b2"),
        ("question", "arrived", "c3"),
    ):
        store.finish(store.begin(kind, "Do it", "", commit), state)
    assert store.last_head() == "a1"


def test_it_is_always_asked_first():
    action = Action("x", None, important=True)
    levels = [verdict(TOOLS["undo_self_change"], action, x) for x in ("look", "everyday", "full")]
    assert levels == ["refuse", "ask", "ask"]


def test_git_problems_never_stop_a_prompt(monkeypatch, tmp_path):
    def slow(*arguments, **options):
        raise subprocess.TimeoutExpired("git", 60)

    monkeypatch.setattr(subprocess, "run", slow)
    assert head(tmp_path) == ""
