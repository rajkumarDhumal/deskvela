"""Watch me once: the user shows a task, and it is kept as steps that name programs, pages and
controls. Repeating it is up to the model with its ordinary tools, so every rule still applies."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from app.config import WatchSettings
from app.db import Database
from app.desktop import uia
from app.desktop.programs import plain
from app.desktop.win32 import Window
from app.watch.store import iso
from app.watch.watcher import State, Watcher

if TYPE_CHECKING:
    from app.browser.link import BrowserLink

log = logging.getLogger(__name__)
LONGEST_SECONDS = 15 * 60
MOST_STEPS, MOST_TASKS = 40, 50
_NAME = re.compile(r"“(.*)”")


class ShownStep(BaseModel):
    """`what` is the name of a control, the address of a page, or for a note any text."""

    do: Literal["open", "page", "click", "fill", "note"]
    app: str = Field("", max_length=80)
    what: str = Field("", max_length=300)

    @property
    def text(self) -> str:
        where = f" in {self.app}" if self.app else ""
        return {
            "open": f"Go to {self.app}",
            "page": f"Open {self.what}",
            "click": f"Click {self.what}{where}",
            "fill": f"Fill in {self.what}{where}",
            "note": self.what,
        }[self.do]


@dataclass(frozen=True)
class ShownTask:
    id: int
    name: str
    steps: tuple[ShownStep, ...]

    @property
    def text(self) -> str:
        return "\n".join(f"{at}. {step.text}" for at, step in enumerate(self.steps, 1))


class _Recorder(Watcher):
    """Looks like watch mode and by the same rules, whether that is on or not. It keeps the steps in
    memory only, and also which fields were used, never what was typed."""

    def __init__(
        self, db: Database, settings: Callable[[], WatchSettings], link: BrowserLink | None
    ) -> None:
        super().__init__(db, settings, link)
        self.steps: list[ShownStep] = []
        self._address = ""
        self.store = self  # type: ignore[assignment]

    @property
    def state(self) -> State:
        return "on"

    def clean(self) -> None:
        pass

    def add(self, at: datetime, kind: str, app: str, title="", site="", what="") -> None:
        if kind == "click":
            step = ShownStep(do="fill" if what.startswith("field ") else "click", app=app,
                             what=what)  # fmt: skip
        elif kind == "page":
            step = ShownStep(do="page", app=app, what=self._address or site)
        else:
            step = ShownStep(do="open", app=app)
        if (not self.steps or self.steps[-1] != step) and len(self.steps) < 200:
            self.steps.append(step)

    async def _page(self, window: Window) -> dict[str, Any] | None:
        tab = await super()._page(window)
        parts = urlsplit(tab["url"]) if tab else None
        # What stands behind the path can be private, and is often different the next time.
        self._address = f"{parts.scheme}://{parts.netloc}{parts.path}"[:300] if parts else ""
        return tab

    def _what_at(self, x: int, y: int) -> str:
        return uia.button_at(x, y, fields=True)


class Showing:
    def __init__(
        self, db: Database, settings: Callable[[], WatchSettings], link: BrowserLink | None = None
    ) -> None:
        self._db, self._settings, self._link = db, settings, link
        self._recorder: _Recorder | None = None
        self._task: asyncio.Task[None] | None = None
        self.seen: list[ShownStep] = []  # of the last time

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def sign(self) -> dict[str, Any] | None:
        return {"state": "showing", "until": None} if self.active else None

    # Showing ------------------------------------------------------------------------------------

    async def start(self) -> None:
        await self.stop()
        self.seen = []
        self._recorder = _Recorder(self._db, self._settings, self._link)

        async def record(recorder: _Recorder) -> None:
            with contextlib.suppress(TimeoutError):  # it was forgotten
                async with asyncio.timeout(LONGEST_SECONDS):
                    await recorder.run()

        self._task = asyncio.create_task(record(self._recorder))

    async def stop(self) -> list[ShownStep]:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self._recorder:
            self.seen = self._recorder.steps
        self._task = self._recorder = None
        return self.seen

    async def cancel(self) -> None:
        await self.stop()
        self.seen = []

    def unseen(self, steps: list[ShownStep]) -> list[ShownStep]:
        """Steps that nobody showed. The model may leave out and describe, but not invent."""

        def names(step: ShownStep) -> set[tuple[str, str, str]]:
            inner = _NAME.search(step.what)
            found = {plain(step.what), plain(inner[1]) if inner else plain(step.what)}
            app = "" if step.do == "page" else plain(step.app)
            return {(step.do, app, "" if step.do == "open" else name) for name in found}

        known = set().union(*map(names, self.seen))
        return [step for step in steps if step.do != "note" and not names(step) & known]

    # Kept tasks ---------------------------------------------------------------------------------

    def all(self) -> list[ShownTask]:
        found = []
        for row in self._db.query("SELECT * FROM shown_tasks ORDER BY name COLLATE NOCASE"):
            try:
                steps = tuple(ShownStep.model_validate(step) for step in json.loads(row["steps"]))
            except ValueError:
                log.warning("The shown task %s is not understood any more", row["id"])
                continue
            found.append(ShownTask(row["id"], row["name"], steps))
        return found

    def find(self, name: str) -> ShownTask | None:
        wanted, tasks = plain(name), self.all()
        exact = [task for task in tasks if plain(task.name) == wanted]
        found = exact or [
            task
            for task in tasks
            if wanted and (wanted in plain(task.name) or plain(task.name) in wanted)
        ]
        return found[0] if len(found) == 1 else None

    def same(self, name: str) -> ShownTask | None:
        return next((task for task in self.all() if plain(task.name) == plain(name)), None)

    def save(self, name: str, steps: list[ShownStep]) -> None:
        """Replaces the one with the same name."""
        old = self.same(name)
        with self._db.transaction() as conn:
            if old:
                conn.execute("DELETE FROM shown_tasks WHERE id = ?", (old.id,))
            conn.execute(
                "INSERT INTO shown_tasks (name, steps, created_at) VALUES (?, ?, ?)",
                (name, json.dumps([s.model_dump() for s in steps]), iso(datetime.now(UTC))),
            )
        self.seen = []

    def delete(self, number: int) -> bool:
        with self._db.transaction() as conn:
            return bool(conn.execute("DELETE FROM shown_tasks WHERE id = ?", (number,)).rowcount)

    def told(self) -> str:
        """For the model, so that it knows the names."""
        if self.active:
            return (
                "The user is showing you a task now. When they are done, use shown_task with "
                "“finish”."
            )
        names = ", ".join(f"“{task.name}”" for task in self.all())
        return f"Tasks that the user showed you, for shown_task: {names}." if names else ""
