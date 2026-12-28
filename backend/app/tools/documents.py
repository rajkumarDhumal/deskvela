"""The text of PDF, Word, Excel and PowerPoint files. Nothing in them is ever run."""

from __future__ import annotations

import logging
import re
import time
import zipfile
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from datetime import time as clock
from functools import lru_cache
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree  # noqa: S405 - expat limits what entities can grow to

from app.tools.registry import ToolError

MAX_BYTES = 100 * 2**20
MAX_UNPACKED = 500 * 2**20  # a small file can unpack to an enormous one
MAX_CHARS = 5_000_000
SECONDS = 20
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_LINKED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_OLD = {".doc": "Word", ".xls": "Excel", ".ppt": "PowerPoint"}


class _Rest:
    """Stops a file that is too long or takes too long, and says so."""

    def __init__(self) -> None:
        self.end = time.monotonic() + SECONDS
        self.chars = MAX_CHARS

    def used_up(self, line: str) -> bool:
        self.chars -= len(line) + 1
        return self.chars < 0 or time.monotonic() > self.end


def is_document(path: Path) -> bool:
    return path.suffix.lower() in _READERS or path.suffix.lower() in _OLD


def lines_of(path: Path) -> tuple[str, ...]:
    info = path.stat()
    return _lines(path, info.st_mtime_ns, info.st_size)


@lru_cache(maxsize=4)  # long files are read in several steps
def _lines(path: Path, _changed: int, size: int) -> tuple[str, ...]:
    kind = path.suffix.lower()
    if kind in _OLD:
        raise ToolError(
            f"{path.name} is in the old format of {_OLD[kind]}. Open it there and save it as "
            f"{kind}x, then it can be read."
        )
    if size > MAX_BYTES:
        raise ToolError(f"{path.name} is larger than {MAX_BYTES // 2**20} MB.")
    if size == 0:
        raise ToolError(f"{path.name} is empty.")
    with path.open("rb") as file:
        if file.read(4) == b"\xd0\xcf\x11\xe0" and kind != ".pdf":
            raise ToolError(f"{path.name} is protected with a password.")
    lines, rest = [], _Rest()
    try:
        for line in _READERS[kind](path):
            lines.append(line)
            if rest.used_up(line):
                lines.append("[The file is too long. The rest was left out.]")
                break
    except (ToolError, OSError):
        raise
    except Exception as exc:  # the libraries raise all kinds of errors for damaged files
        logging.getLogger(__name__).info("A document could not be read: %s", type(exc).__name__)
        raise ToolError(f"{path.name} is damaged, or not really a {kind} file.") from exc
    return tuple(lines)


def _pdf(path: Path) -> Iterator[str]:
    from pypdf import PasswordType, PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(path)
    if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
        raise ToolError(f"{path.name} is protected with a password.")
    count, empty = len(reader.pages), 0
    for number, page in enumerate(reader.pages, 1):
        text = [line.rstrip() for line in page.extract_text().splitlines() if line.strip()]
        empty += not text
        yield f"# Page {number} of {count}"
        yield from text or ["(No text. It may be a picture or a scan.)"]
    if count and empty == count:
        raise ToolError(f"{path.name} has only pictures or scans, no text that can be read.")


def _open(path: Path) -> zipfile.ZipFile:
    file = zipfile.ZipFile(path)
    if sum(part.file_size for part in file.infolist()) > MAX_UNPACKED:
        file.close()
        raise ToolError(f"{path.name} is too large when it is unpacked.")
    return file


def _text(element: ElementTree.Element, space: str) -> str:
    """Text in reading order. Deleted text of tracked changes has another name and stays out."""
    if element.tag == _FALLBACK:  # the same again for older programs
        return ""
    if element.tag == f"{space}t":
        return element.text or ""
    if element.tag in (f"{space}tab", f"{space}br", f"{space}cr"):
        return " "
    return "".join(_text(child, space) for child in element)


def _word(path: Path) -> Iterator[str]:
    with _open(path) as file:
        body = ElementTree.fromstring(file.read("word/document.xml")).find(f"{_WORD}body")  # noqa: S314
    yield from _word_blocks(body if body is not None else ())


def _word_blocks(parent: ElementTree.Element | tuple[()]) -> Iterator[str]:
    for block in parent:
        if block.tag == f"{_WORD}p":
            text = " ".join(_text(block, _WORD).split())
            style = block.find(f"{_WORD}pPr/{_WORD}pStyle")
            named = style.get(f"{_WORD}val", "") if style is not None else ""
            level = re.fullmatch(r"(?:Heading|heading|berschrift)\s?([1-6])", named)
            listed = block.find(f"{_WORD}pPr/{_WORD}numPr") is not None
            if text:
                mark = "#" * int(level[1]) + " " if level else "# " if named == "Title" else ""
                yield (mark or ("- " if listed else "")) + text
        elif block.tag == f"{_WORD}tbl":
            for row in block.iter(f"{_WORD}tr"):
                cells = [" ".join(_text(c, _WORD).split()) for c in row.findall(f"{_WORD}tc")]
                if any(cells):
                    yield " | ".join(cells)
        elif block.tag == f"{_WORD}sdt":  # a part that Word fills in, such as contents
            content = block.find(f"{_WORD}sdtContent")
            yield from _word_blocks(content if content is not None else ())


def _slides(path: Path) -> Iterator[str]:
    with _open(path) as file:
        links = ElementTree.fromstring(file.read("ppt/_rels/presentation.xml.rels"))  # noqa: S314
        targets = {link.get("Id"): link.get("Target", "") for link in links}
        show = ElementTree.fromstring(file.read("ppt/presentation.xml"))  # noqa: S314
        slides = [each for each in show.iter() if each.tag.endswith("}sldId")]
        for number, slide in enumerate(slides, 1):
            target = targets.get(slide.get(_LINKED), "").lstrip("/")
            name = target if target.startswith("ppt/") else str(PurePosixPath("ppt", target))
            yield f"# Slide {number} of {len(slides)}"
            page = ElementTree.fromstring(file.read(name))  # noqa: S314
            for paragraph in page.iter(f"{_DRAWING}p"):
                if text := " ".join(_text(paragraph, _DRAWING).split()):
                    yield text


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        whole = value.time() == clock()
        return f"{value:%Y-%m-%d}" if whole else f"{value:%Y-%m-%d %H:%M}"
    if isinstance(value, date | clock | timedelta):
        return str(value)
    if isinstance(value, float):
        return f"{value:.10g}"
    return " ".join(str(value).split())


def _sheets(path: Path) -> Iterator[str]:
    from openpyxl import load_workbook

    _open(path).close()
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in book.worksheets:
            hidden = "" if sheet.sheet_state == "visible" else ", hidden"
            yield f"# Sheet “{sheet.title}”{hidden}. Each line begins with the number of the row."
            sheet.reset_dimensions()  # some programs write a wrong size
            for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                cells = [_cell(value) for value in row]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    yield f"{number}: " + " | ".join(cells)
    finally:
        book.close()


_READERS = {
    ".pdf": _pdf,
    ".docx": _word,
    ".docm": _word,
    ".xlsx": _sheets,
    ".xlsm": _sheets,
    ".pptx": _slides,
    ".pptm": _slides,
}
