import time

import pytest

from app.tools import calculator
from app.tools.registry import ToolError


@pytest.mark.parametrize(
    ("expression", "result"),
    [("17 * 23", "391"), ("17 x 23", "391"), ("17 × 23", "391"), ("=0.1 + 0.2", "0.3"),
     ("10 / 4", "2.5"), ("9 / 3", "3"), ("1 / 3", "about 0.333333333333333"), ("2^10", "1024"),
     ("1,250 + 1,000,000", "1001250"), ("15% of 80", "12"), ("sqrt(16)", "4"), ("-(3 - 5)", "2"),
     ("max(1,200)", "200"), ("round(2.675, 2)", "2.68"), ("2 ** 0.5", "about 1.4142135623731"),
     ("10 ** 30", "1" + "0" * 30), ("7 // 2", "3")],
)  # fmt: skip
def test_sums(expression, result):
    assert calculator.evaluate(expression) == result


@pytest.mark.parametrize(
    "expression",
    ["9 ** 9 ** 9", "1 / 0", "200 + 10%", "__import__('os')", "open('x')", "x + 1", "1 +",
     "1,5 + 2", "'a' * 9", "(1).real", "[1] * 9", "sqrt(-1)", "10.0 ** 999999999999",
     "(" * 300, "True + 1", "abs()", "2 ** (3 ** 40)"],
)  # fmt: skip
def test_everything_else_is_refused(expression):
    with pytest.raises(ToolError):
        calculator.evaluate(expression)


@pytest.mark.parametrize("ending", ["", " ** 1.5", " / 7", " // 3"])
def test_the_longest_sums_do_not_hold_up_the_app(ending):
    """A sum is worked out without a question, and nothing else runs meanwhile, not even Stop."""
    started = time.monotonic()
    with pytest.raises(ToolError, match="too large"):
        calculator.evaluate(f"({'*'.join(['9**1000'] * 54)}){ending}")
    calculator.evaluate("(9 ** 1000) ** 1.5")
    assert time.monotonic() - started < 0.5
