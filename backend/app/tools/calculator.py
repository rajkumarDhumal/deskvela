"""Sums. Small models are bad at them and would otherwise ask to run a command."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from decimal import Context as Precision
from decimal import Decimal, DecimalException, localcontext

from pydantic import Field

from app.tools.registry import Action, Arguments, Context, Tool, ToolError, shorten

Number = int | Decimal
MAX_BITS = 4000  # about 1200 digits
_SIGNS = str.maketrans({"×": "*", "·": "*", "÷": "/", "−": "-", "–": "-", "^": "**"})
_HELP = "Use numbers, + - * / // ** ( ) and sqrt, abs, round, min, max."


class Calculate(Arguments):
    expression: str = Field(min_length=1, max_length=500, description="Such as (17 * 23) / 2")


def _power(base: Number, exponent: Number) -> Number:
    if isinstance(base, int) and isinstance(exponent, int) and exponent >= 0:
        if base.bit_length() * exponent > MAX_BITS:
            raise ToolError("The result is too large.")
        return base**exponent
    return (+Decimal(base)) ** (+Decimal(exponent))  # the plus shortens both to 40 digits


def _divide(a: Number, b: Number) -> Number:
    if isinstance(a, int) and isinstance(b, int) and b and a % b == 0:
        return a // b
    return Decimal(a) / Decimal(b)


_OPERATIONS: dict[type, Callable[..., Number]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: _divide,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Pow: _power,
    ast.USub: lambda a: -a,
    ast.UAdd: lambda a: a,
}
_FUNCTIONS: dict[str, Callable[..., Number]] = {
    "sqrt": lambda a: Decimal(a).sqrt(),
    "abs": abs,
    "round": lambda a, digits=0: round(Decimal(a), int(digits)),
    "min": min,
    "max": max,
}


def _value(node: ast.AST) -> Number:
    result = _calculated(node)
    if isinstance(result, int) and result.bit_length() > MAX_BITS:
        raise ToolError("The result is too large.")
    return result


def _calculated(node: ast.AST) -> Number:
    match node:
        case ast.Constant(value=int() | float() as number) if not isinstance(number, bool):
            return number if isinstance(number, int) else Decimal(repr(number))
        case ast.BinOp(left, operator, right) if type(operator) in _OPERATIONS:
            return _OPERATIONS[type(operator)](_value(left), _value(right))
        case ast.UnaryOp(operator, operand) if type(operator) in _OPERATIONS:
            return _OPERATIONS[type(operator)](_value(operand))
        case ast.Call(ast.Name(name), arguments, []) if name in _FUNCTIONS:
            return _FUNCTIONS[name](*map(_value, arguments))
    raise ToolError(f"This is not a sum that can be calculated. {_HELP}")


def _shown(value: Number) -> str:
    if isinstance(value, int):
        return str(value)
    short = Precision(prec=15).create_decimal(value)
    text = f"{short.normalize():f}" if -20 < short.adjusted() < 20 else str(short.normalize())
    return text if short == value else f"about {text}"


def evaluate(expression: str) -> str:
    text = expression.strip().lstrip("=").translate(_SIGNS)
    text = re.sub(r"(?<=[\d)])\s*x\s*(?=[\d(.])", "*", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\b", r"\1/100*", text, flags=re.IGNORECASE)
    if "%" in text:  # in Python this is the remainder, which nobody expects here
        raise ToolError("Write a percentage as a fraction, such as 200 * 15 / 100.")
    if not re.search(r"[a-zA-Z]", text):  # 1,000 but not max(1,200)
        text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    try:
        with localcontext(prec=40):
            return _shown(_value(ast.parse(text.strip(), mode="eval").body))
    except ToolError:
        raise
    except (ZeroDivisionError, DecimalException) as exc:
        raise ToolError("This has no result, for example because it divides by zero.") from exc
    except (SyntaxError, ValueError, TypeError, OverflowError, RecursionError, MemoryError) as exc:
        raise ToolError(f"This is not a sum that can be calculated. {_HELP}") from exc


def calculate(context: Context, given: Calculate) -> Action:
    result = evaluate(given.expression)

    async def run() -> str:
        return f"{given.expression.strip()} = {result}"

    return Action(f"Calculate {shorten(given.expression.strip(), 80)}", run)


CALCULATOR_TOOL = Tool(
    "calculate", "Work out a sum exactly. Needs no approval.", Calculate, "none", calculate
)
