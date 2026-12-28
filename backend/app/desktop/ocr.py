"""Text in a picture, with its place, by the text recognition that is a part of Windows. It runs on
this laptop: no picture leaves it."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from PIL import Image

Rect = tuple[int, int, int, int]
LARGER = 2  # small letters are recognised much better in a larger picture
WIDEST = 5000  # pixels after that; Windows takes at most 10,000
SECONDS = 15


class NoRecognition(Exception):
    """This Windows has no text recognition for the languages of the user."""


@dataclass(frozen=True)
class Line:
    text: str
    area: Rect  # in the picture

    @property
    def middle(self) -> tuple[int, int]:
        left, top, right, bottom = self.area
        return (left + right) // 2, (top + bottom) // 2


async def _recognise(image: Image.Image) -> list[Line]:
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise NoRecognition("Windows has no text recognition for this language.")
    scale = min(LARGER, WIDEST / max(image.size))
    size = tuple(max(1, round(side * scale)) for side in image.size)
    pixels = image.convert("L").resize(size, Image.Resampling.LANCZOS)
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        _buffer(pixels.tobytes()), BitmapPixelFormat.GRAY8, *size
    )
    result = await engine.recognize_async(bitmap)
    lines = []
    for line in result.lines:
        boxes = [word.bounding_rect for word in line.words]
        area = (min(b.x for b in boxes), min(b.y for b in boxes),
                max(b.x + b.width for b in boxes), max(b.y + b.height for b in boxes))  # fmt: skip
        lines.append(Line(line.text, tuple(round(side / scale) for side in area)))
    return lines


def _buffer(data: bytes):
    from winrt.windows.storage.streams import Buffer

    buffer = Buffer(len(data))
    buffer.length = len(data)
    memoryview(buffer)[:] = data
    return buffer


def read(image: Image.Image) -> list[Line]:
    """From top to bottom. Takes about a second for a large window. Not for the event loop."""
    lines = asyncio.run(asyncio.wait_for(_recognise(image), SECONDS))
    return sorted(lines, key=lambda line: (line.area[1] // 12, line.area[0]))
