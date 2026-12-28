"""Pictures that the user puts into a message. ChatGPT and Claude see the newest ones; of older ones
they only learn that there was one."""

from __future__ import annotations

import base64
import binascii
import sqlite3
import uuid
from collections.abc import Sequence
from dataclasses import replace

from app.db import Database
from app.providers.base import ChatMessage, Picture

MOST, SHOWN = 4, 4  # in one message, and in all that is sent
LARGEST_BYTES = 5_000_000
_STARTS = {
    "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda data: data[:4] == b"RIFF" and data[8:12] == b"WEBP",
}


def read_picture(url: str) -> Picture:
    """From a data URL. The type is checked, because it is used when the picture is shown."""
    head, _, body = url.partition(";base64,")
    kind = head.removeprefix("data:")
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("This picture could not be read") from exc
    if kind not in _STARTS or not _STARTS[kind](data):
        raise ValueError("Only JPEG, PNG and WebP pictures can be used")
    if len(data) > LARGEST_BYTES:
        raise ValueError("This picture is too large")
    return Picture(kind, data)


class PictureStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, message_id: str, pictures: Sequence[Picture]) -> None:
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT INTO pictures (id, message_id, position, type, data) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (str(uuid.uuid4()), message_id, number, picture.type, picture.data)
                    for number, picture in enumerate(pictures)
                ],
            )

    @staticmethod
    def copy(conn: sqlite3.Connection, old: str, new: str) -> None:
        """For a copied conversation, inside its transaction."""
        conn.execute(
            "INSERT INTO pictures SELECT lower(hex(randomblob(16))), ?, position, type, data "
            "FROM pictures WHERE message_id = ?",
            (new, old),
        )

    def get(self, picture_id: str) -> Picture | None:
        rows = self._db.query("SELECT type, data FROM pictures WHERE id = ?", (picture_id,))
        return Picture(rows[0]["type"], rows[0]["data"]) if rows else None

    def of(self, message_id: str) -> tuple[Picture, ...]:
        rows = self._db.query(
            "SELECT type, data FROM pictures WHERE message_id = ? ORDER BY position",
            (message_id,),
        )
        return tuple(Picture(row["type"], row["data"]) for row in rows)

    def ids(self, conversation_id: str) -> dict[str, list[str]]:
        """The pictures of each message that has any."""
        found: dict[str, list[str]] = {}
        for row in self._db.query(
            "SELECT p.id, p.message_id FROM pictures p JOIN messages m ON m.id = p.message_id "
            "WHERE m.conversation_id = ? ORDER BY p.message_id, p.position",
            (conversation_id,),
        ):
            found.setdefault(row["message_id"], []).append(row["id"])
        return found

    def load(self, messages: Sequence[ChatMessage], room: int) -> list[ChatMessage]:
        """Puts in the newest pictures, at most `room`. The others stay as places without one."""
        loaded = []
        for message in reversed(messages):
            pictures = []
            for picture in reversed(message.pictures):
                if room > 0 and picture.data is None:
                    picture = self.get(picture.id) or picture
                    room -= 1
                pictures.append(picture)
            loaded.append(replace(message, pictures=tuple(reversed(pictures))))
        return loaded[::-1]
