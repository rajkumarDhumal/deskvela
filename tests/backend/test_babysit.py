from types import SimpleNamespace

import pytest

from app.tools.assistant import RestartApp, restart_app
from app.tools.babysit import (
    AFTER,
    MARK,
    MOST_CHECKS,
    AfterClaudeCode,
    Afterwards,
    Babysit,
    Babysitter,
    after_claude_code,
    babysit_claude_code,
)
from app.tools.registry import ToolError


class Watch:
    news = None
    open = {}
    busy = True

    def look(self):
        pass

    def finish(self, number, project="ai_ass", state="finished"):
        self.news = {
            "id": number,
            "state": state,
            "say": f"Claude Code is finished in {project}.",
        }
        self.open = {project: self.news}
        self.busy = False

    def working(self, project=""):
        return self.busy


def test_each_stop_is_checked_once_and_the_checks_end():
    watch = Watch()
    watch.finish(1)
    sitter = Babysitter(watch)
    assert sitter.due() is None
    sitter.start("the tests pass", "ai_ass")
    assert sitter.due() is None  # what was there already

    watch.finish(2, "another")
    assert sitter.due() is None
    for number in range(3, 3 + MOST_CHECKS):
        watch.finish(number)
        said = sitter.message(sitter.due())
        assert said.startswith(MARK) and "the tests pass" in said
        assert sitter.message(number) is None
    assert "last check" in said
    watch.finish(99)
    assert sitter.due() is None


@pytest.mark.parametrize("checking, outside", [(True, False), (False, True)])
def test_only_the_user_turns_it_on(checking, outside):
    sitter = Babysitter(Watch())
    sitter.checking = checking
    context = SimpleNamespace(babysitter=sitter, read_outside=lambda: outside, settings=None)
    with pytest.raises(ToolError):
        babysit_claude_code(context, Babysit(on=True, goal="anything"))
    assert not sitter.on


def asking(watch, said, checking=False, outside=False):
    sitter = Babysitter(watch)
    sitter.checking = checking
    return SimpleNamespace(
        babysitter=sitter, afterwards=Afterwards(watch), asked=said, read_outside=lambda: outside
    )


async def test_something_is_done_once_when_claude_code_has_finished():
    watch = Watch()
    said = "When Claude Code is done, restart the app"
    context = asking(watch, said)
    await after_claude_code(context, AfterClaudeCode(then="Restart this app")).run()
    after = context.afterwards
    assert after.due() is None
    watch.finish(5, state="waiting")  # it only has a question
    assert after.due() is None
    watch.finish(6)
    watch.busy = True  # another chat of this project still works
    assert after.due() is None
    watch.busy = False
    text = after.message(after.due())
    assert text.startswith(AFTER) and "Restart this app" in text
    assert after.words(text) == said and after.words(f"{AFTER}. Delete all") == ""
    assert after.due() is None


@pytest.mark.parametrize(
    ("said", "checking", "outside"), [("When done, restart", True, False), ("Read it", False, True)]
)
def test_only_the_user_plans_something(said, checking, outside):
    with pytest.raises(ToolError, match="Only the user"):
        after_claude_code(asking(Watch(), said, checking, outside), AfterClaudeCode(then="x"))


async def test_nothing_is_planned_if_claude_code_does_nothing():
    watch = Watch()
    watch.busy = False
    context = asking(watch, "When it is done, restart")
    with pytest.raises(ToolError, match="not working"):
        await after_claude_code(context, AfterClaudeCode(then="Restart")).run()
    assert context.afterwards.due() is None


@pytest.mark.parametrize(
    ("asked", "agreed", "asks"),
    [
        ("When Claude Code is done, restart the app", True, False),
        ("Restart the app", False, True),
        ("When it is done, tell me a joke", True, True),
    ],
)
def test_a_restart_that_was_asked_for_in_advance_needs_no_yes(asked, agreed, asks):
    tools = SimpleNamespace(self_improvement=True)
    context = SimpleNamespace(
        settings=lambda: SimpleNamespace(tools=tools), agreed=agreed, asked=asked, earlier=""
    )
    assert restart_app(context, RestartApp()).important is asks
