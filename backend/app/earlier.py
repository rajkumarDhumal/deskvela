"""What is kept of the tool results of earlier replies.

Only their beginning goes along with the next message. That has to be said clearly: with a plain
"cut off here" the model believed that it had never seen the rest, said so, and read it again.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

KEPT_CHARS = 1500
_LAST_LINE = 300  # a note of the tool at the end, such as where to go on
_LINES = re.compile(r"\[Lines (\d+)-(\d+) of (\d+)\.\]")
_PIECE = re.compile(r"\[Line (\d+) of (\d+), characters (\d+)-(\d+) of (\d+)\.\]")


def _joined(parts: list[tuple[int, int]]) -> list[tuple[int, int]]:
    joined: list[tuple[int, int]] = []
    for first, last in sorted(parts):
        if joined and first <= joined[-1][1] + 1:
            joined[-1] = (joined[-1][0], max(joined[-1][1], last))
        else:
            joined.append((first, last))
    return joined


class _Read:
    """Which lines of one file were read."""

    def __init__(self, total: int) -> None:
        self.total = total
        self._lines: list[tuple[int, int]] = []
        self._pieces: dict[int, list[tuple[int, int]]] = {}

    def add_piece(self, line: int, first: int, last: int, length: int) -> None:
        pieces = self._pieces[line] = _joined([*self._pieces.get(line, []), (first, last)])
        if pieces == [(1, length)]:
            self.add(line, line)

    def add(self, first: int, last: int) -> None:
        self._lines = _joined([*self._lines, (first, last)])

    def told(self) -> str:
        if self._lines == [(1, self.total)]:
            return f"[Up to here you have read the whole file, all {self.total} lines.]"
        parts = ", ".join(f"{first}-{last}" for first, last in self._lines) or "none completely"
        return f"[Up to here you have read these lines of {self.total}: {parts}. Not the rest.]"


class Earlier:
    """Goes through the steps of a conversation from the oldest to the newest."""

    def __init__(self) -> None:
        self._files: dict[str, _Read] = {}

    def kept(self, tool: str, arguments: Mapping[str, Any], result: str) -> str:
        text = result
        if len(result) > KEPT_CHARS:
            end = result.rstrip().rsplit("\n", 1)[-1]
            note = f"\n{end}" if end.startswith("[") and len(end) <= _LAST_LINE else ""
            text = (
                f"{result[:KEPT_CHARS]}\n[You received all {len(result)} characters of this result "
                "in that reply. To save room the app keeps only the beginning here. If you need a "
                f"detail from the rest, use the tool again.]{note}"
            )
        if tool == "read_file" and (read := self._read(str(arguments.get("path")), result)):
            text += f"\n{read.told()}"
        return text

    def _read(self, path: str, result: str) -> _Read | None:
        lines, piece = _LINES.match(result), _PIECE.match(result)
        if not lines and not piece:
            return None
        total = int(lines[3] if lines else piece[2])  # type: ignore[index]
        key = path.replace("\\", "/").lower()
        read = self._files.get(key)
        if not read or read.total != total:  # the file has changed
            read = self._files[key] = _Read(total)
        if lines:
            read.add(int(lines[1]), int(lines[2]))
        elif piece:
            read.add_piece(int(piece[1]), int(piece[3]), int(piece[4]), int(piece[5]))
        return read
