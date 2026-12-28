import pytest
from fake_claude import settings

from app.routing import decide

HARD = "Please debug this race condition in my scheduler"


@pytest.mark.parametrize(
    ("text", "tokens", "target"),
    [
        ("Hi, how was your day?", 5, "local"),
        ("What does algorithm mean?", 5, "local"),
        (HARD, 10, "cloud"),
        ("Refactor this:\n```py\nx = 1\n```", 10, "cloud"),
        ("A long text", 6000, "cloud"),
        ("This is confidential. " + HARD, 6000, "local"),
        ("Don't upload this. " + HARD, 10, "local"),
    ],
)
def test_automatic_mode(text, tokens, target):
    decision = decide(settings("auto"), text, tokens)
    assert decision.target == target
    assert decision.automatic
    assert decision.reason


def test_modes_and_choices():
    assert decide(settings("local"), HARD, 9999).target == "local"
    assert decide(settings("cloud"), "Hi", 1).target == "cloud"
    assert decide(settings("cloud"), "Hi", 1, "local").target == "local"
    assert decide(settings("auto", enabled=False), HARD, 9999).target == "local"
    assert decide(settings("auto"), HARD, 9999, cloud_installed=False).target == "local"


def test_automatic_uses_claude_while_the_local_model_is_off():
    current = settings("auto")
    current.local.allow_loading = False
    assert decide(current, "Hi", 1).target == "cloud"
    assert decide(current, "Hi, keep this private", 1).target == "local"
