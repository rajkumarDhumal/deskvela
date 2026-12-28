"""The list for the night, and working through it.

Only the user starts it. It asks nothing: each item is done in a copy of the project, kept only if
the tests pass, and what needs the user waits for the morning."""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app import claude_code
from app.config import PROJECT_ROOT, Settings
from app.db import Database
from app.desktop import win32
from app.desktop.win32 import is_plugged_in
from app.night import copy as copies
from app.night.copy import Copy, NightProblem, Offer
from app.night.worker import COMMANDS, PlanLimit, Work, run_tests, work
from app.providers.base import ProviderError

if TYPE_CHECKING:
    from app.cloud.claude_cli import ClaudeCli

log = logging.getLogger(__name__)
LONGEST = timedelta(hours=12)
MOST_ITEMS = 20
TEST_SECONDS, PREPARE_SECONDS = 40 * 60, 15 * 60
POWER_SECONDS = 60  # how often it looks whether the laptop is plugged in again
RETRY_SECONDS = 30 * 60  # if the plan does not say when it is free again
REPORT_HOURS = 18
GO_ON = "You were interrupted. Go on with the item, and end as described."
PROMPT_FILE = PROJECT_ROOT / "config" / "prompts" / "night.md"
_UNTIL = "night shift until"
_ENDED = "night shift ended"
Runner = Callable[["ClaudeCli", Path, str, str, bool], Any]


@dataclass(frozen=True)
class Item:
    id: int
    text: str
    folder: str
    state: str
    session: str
    base: str
    note: str
    asks: str
    tests: str
    ended_at: str

    @property
    def project(self) -> str:
        return Path(self.folder).name

    @property
    def line(self) -> str:
        parts = [f"{self.text}: {'needs you' if self.state == 'needs you' else self.state}."]
        parts += [part for part in (self.note, self.tests) if part]
        if self.asks:
            parts.append(f"For you: {self.asks}")
        return " ".join(parts)


@dataclass(frozen=True)
class Result:
    state: str
    summary: str
    asks: str


def read_result(text: str) -> Result:
    """The three lines at the end. Without them it is not known whether the work is complete."""

    def last(name: str) -> str:
        found = re.findall(rf"^\W*{name}\W*:\W*(.+)$", text, re.M | re.I)
        return " ".join(found[-1].replace("*", "").split())[:400] if found else ""

    state, asks = last("RESULT").lower(), last("ASKS")
    if re.fullmatch(r"(none|nothing|no|n/a|-)?\W*", asks, re.I):
        asks = ""
    word = next((w for w in ("done", "part", "failed") if state.startswith(w)), "part")
    return Result(word, last("SUMMARY") or "Claude Code gave no summary.", asks)


def instructions(text: str) -> str:
    prompt = PROMPT_FILE.read_text("utf-8").replace("{commands}", ", ".join(COMMANDS))
    return prompt.replace("{item}", text)


def projects() -> dict[str, Path]:
    """The projects that can be worked on: this app, and what is open in Claude Code."""
    found = {PROJECT_ROOT.name: PROJECT_ROOT}
    for chat in claude_code.open_chats():
        folder = Path(chat.folder)
        if chat.folder and (folder / ".git").exists():
            found.setdefault(folder.name, folder)
    return found


class Shift:
    def __init__(
        self,
        db: Database,
        claude: ClaudeCli,
        settings: Callable[[], Settings],
        wake: Callable[[], None] = lambda: None,
        runner: Runner = work,
    ) -> None:
        self._db = db
        self._claude = claude
        self._settings = settings
        self._wake = wake
        self._runner = runner
        self._job: asyncio.Task[None] | None = None
        self.waits = ""  # why nothing happens at the moment
        with db.transaction() as conn:  # the app closed in the middle of it
            conn.execute("UPDATE night_items SET state = 'waiting' WHERE state = 'working'")

    # The list ----------------------------------------------------------------------------------

    def items(self) -> list[Item]:
        rows = self._db.query("SELECT * FROM night_items ORDER BY id")
        return [Item(**dict(row)) for row in rows]

    @property
    def open_items(self) -> list[Item]:
        return [item for item in self.items() if item.state in ("waiting", "working")]

    def add(self, texts: list[str], folder: Path) -> None:
        if len(self.open_items) + len(texts) > MOST_ITEMS:
            raise NightProblem(f"The list is full. {MOST_ITEMS} items are the most for one night.")
        with self._db.transaction() as conn:
            for text in texts:
                conn.execute(
                    "INSERT INTO night_items (text, folder) VALUES (?, ?)",
                    (" ".join(text.split()), str(folder)),
                )

    async def remove(self, number: int) -> bool:
        item = next((item for item in self.items() if item.id == number), None)
        if item is None:
            return False
        if item.state == "working":
            raise NightProblem("This item is being worked on. Stop the night shift first.")
        if item.state == "waiting" and item.base:  # begun, and never finished
            await asyncio.to_thread(self._put_aside, item)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM night_items WHERE id = ?", (number,))
        return True

    def _put_aside(self, item: Item) -> None:
        folder = copies.place_of(Path(item.folder))
        if folder.exists():
            try:
                Copy(Path(item.folder), folder).put_aside(item.base, item.id)
            except (copies.GitProblem, OSError, subprocess.SubprocessError) as exc:
                raise NightProblem(f"Its unfinished work could not be put aside: {exc}") from exc

    def _set(self, item: Item, **values: str) -> None:
        names = ", ".join(f"{name} = ?" for name in values)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE night_items SET {names} WHERE id = ?",  # noqa: S608
                (*values.values(), item.id),
            )
        self._wake()

    # Starting and stopping ---------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._job is not None and not self._job.done()

    def _value(self, name: str) -> str:
        rows = self._db.query("SELECT value FROM app_state WHERE name = ?", (name,))
        return rows[0]["value"] if rows else ""

    def _keep(self, name: str, value: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR REPLACE INTO app_state VALUES (?, ?)", (name, value))

    @property
    def until(self) -> datetime | None:
        value = self._value(_UNTIL)
        return datetime.fromisoformat(value) if value else None

    @property
    def ended(self) -> str:
        return self._value(_ENDED)

    def start(self) -> None:
        """Raises a NightProblem or ProviderError that says why it cannot begin."""
        if self.running:
            raise NightProblem("The night shift is already at work.")
        if not self.open_items:
            raise NightProblem("The list for the night is empty.")
        self._claude.check_allowed()
        if self._settings().asks_before_sending:
            raise NightProblem(
                "You want to see every message before it is sent, and at night nobody can say yes."
            )
        self._keep(_UNTIL, (datetime.now(UTC) + LONGEST).isoformat())
        self._keep(_ENDED, "")
        self._go()

    def go_on(self) -> None:
        """After the app was closed in the middle of a night."""
        if (until := self.until) and until > datetime.now(UTC) and self.open_items:
            self._go()
        elif until:
            self._keep(_UNTIL, "")

    def _go(self) -> None:
        self.waits = ""
        self._job = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """The user's wish. What was begun stays, and can go on another night."""
        self._keep(_UNTIL, "")
        await self.pause()
        self._wake()

    async def pause(self) -> None:
        """The app closes. It goes on when the app is there again."""
        if self.running:
            self._job.cancel()
            await asyncio.wait({self._job})

    async def _run(self) -> None:
        win32.keep_awake(True)
        why = "The list is finished."
        try:
            while item := next(iter(self.open_items), None):
                if (until := self.until) is None or datetime.now(UTC) > until:
                    why = "The night was over before the list was finished."
                    break
                if not await self._can_work(until):
                    continue
                self._settings_allow()
                await self._claude.check_ready()
                try:
                    await self._do(item)
                except PlanLimit as limit:
                    if not await self._wait_for_plan(limit, until):
                        why = "The limit of the Claude plan was reached and lasts longer."
                        break
        except (ProviderError, NightProblem) as exc:
            why = str(exc)
        except Exception:
            log.exception("The night shift failed")
            why = "It stopped because of an error in the app."
        finally:
            self.waits = ""
            win32.keep_awake(False)
            with self._db.transaction() as conn:
                conn.execute("UPDATE night_items SET state = 'waiting' WHERE state = 'working'")
        self._keep(_UNTIL, "")
        self._keep(_ENDED, why)
        self._wake()

    def _settings_allow(self) -> None:
        if self._settings().asks_before_sending:
            raise NightProblem("You turned on that every message is asked about.")

    async def _can_work(self, until: datetime) -> bool:
        if await asyncio.to_thread(is_plugged_in):
            self.waits = ""
            return True
        self.waits = "It waits until the laptop is plugged in."
        win32.keep_awake(False)  # do not empty the battery
        await asyncio.sleep(POWER_SECONDS)
        win32.keep_awake(True)
        return False

    async def _wait_for_plan(self, limit: PlanLimit, until: datetime) -> bool:
        now = datetime.now(UTC)
        free = datetime.fromtimestamp(limit.until, UTC) if limit.until else now
        free = free + timedelta(minutes=1) if free > now else now + timedelta(seconds=RETRY_SECONDS)
        if free > until:
            return False
        self.waits = f"The plan's limit is reached. It goes on at {free.astimezone():%H:%M}."
        self._wake()
        await asyncio.sleep((free - now).total_seconds())
        self.waits = ""
        return True

    # One item ----------------------------------------------------------------------------------

    async def _do(self, item: Item) -> None:
        folder = Path(item.folder)
        try:
            copy = await asyncio.to_thread(copies.open_copy, folder)
            base = item.base or await asyncio.to_thread(lambda: copy.head)
        except (NightProblem, copies.GitProblem, OSError, subprocess.SubprocessError) as exc:
            self._finish(item, "failed", str(exc))
            return
        resume = bool(item.session)
        session = item.session or str(uuid.uuid4())
        self._set(item, state="working", session=session, base=base)
        try:
            await self._prepare(copy)
            result, tests = await self._work(copy, base, item, session, resume)
            await self._judge(copy, base, item, result, tests)
        except (ProviderError, copies.GitProblem, OSError, subprocess.SubprocessError) as exc:
            log.warning("An item of the night shift failed: %s", exc)
            kept = await self._aside(copy, base, item)
            self._finish(item, "failed", f"{exc} {kept}".strip())

    async def _prepare(self, copy: Copy) -> None:
        for part in copies.parts(copy.folder):
            for command in copies.prepare(part):
                await run_tests(part, command, PREPARE_SECONDS)

    async def _work(
        self, copy: Copy, base: str, item: Item, session: str, resume: bool
    ) -> tuple[Work, str]:
        """The work, with a second try if the tests fail. The text is empty if all is well."""
        prompt = instructions(item.text)
        done: Work | None = None
        if resume:
            try:
                done = await self._runner(self._claude, copy.folder, GO_ON, session, True)
            except ProviderError:  # this chat was never begun
                session = str(uuid.uuid4())
                self._set(item, session=session)
        done = done or await self._runner(self._claude, copy.folder, prompt, session, False)
        problem = await self._test(copy, base, item)
        if problem:
            again = (
                f"The app ran the tests, and they fail:\n\n{problem}\n\nFind the cause and correct "
                "it, without weakening or removing a test. Commit, and end as described."
            )
            second = await self._runner(self._claude, copy.folder, again, session, True)
            done = Work(second.text, list(dict.fromkeys(done.refused + second.refused)))
            problem = await self._test(copy, base, item)
        return done, problem

    async def _test(self, copy: Copy, base: str, item: Item) -> str:
        await asyncio.to_thread(copy.save, f"Night shift: {item.text[:60]}")
        runs = await asyncio.to_thread(copies.tests_for, copy, base)
        for folder, command in runs:
            passed, said = await run_tests(folder, command, TEST_SECONDS)
            if not passed:
                return f"In {folder.name}, {Path(command[0]).stem} {' '.join(command[1:])}:\n{said}"
        await asyncio.to_thread(copy.save, f"Night shift: {item.text[:60]}")
        return ""

    async def _judge(self, copy: Copy, base: str, item: Item, done: Work, problem: str) -> None:
        result = read_result(done.text)
        if problem:
            kept = await self._aside(copy, base, item)
            self._finish(
                item, "failed", f"The tests still fail, so it was not kept. {kept}", result.asks
            )
            return
        if result.state == "failed":
            kept = await self._aside(copy, base, item)
            self._finish(item, "failed", f"{result.summary} {kept}".strip(), result.asks)
            return
        changed = await asyncio.to_thread(lambda: copy.head != base)
        asks = result.asks
        if result.state == "part" and done.refused:
            asks = f"{asks} It was not allowed to use: {'; '.join(done.refused)}.".strip()
        note = result.summary if changed else f"{result.summary} Nothing was changed."
        tests = "" if not changed else await asyncio.to_thread(self._tests_told, copy, base)
        finished = result.state == "done" and not asks
        self._finish(item, "done" if finished else "needs you", note, asks, tests)

    def _tests_told(self, copy: Copy, base: str) -> str:
        return "Its tests pass." if copies.tests_for(copy, base) else "There were no tests to run."

    async def _aside(self, copy: Copy, base: str, item: Item) -> str:
        try:
            if await asyncio.to_thread(lambda: copy.head == base and not copy.git(
                "status", "--porcelain")):  # fmt: skip
                return ""
            name = await asyncio.to_thread(copy.put_aside, base, item.id)
        except (copies.GitProblem, OSError, subprocess.SubprocessError) as exc:
            raise NightProblem(f"The unfinished work could not be put aside: {exc}") from exc
        return f"The attempt is on the branch {name}."

    def _finish(self, item: Item, state: str, note: str, asks: str = "", tests: str = "") -> None:
        self._set(
            item, state=state, note=note, asks=asks, tests=tests, session="", base="",
            ended_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )  # fmt: skip

    # In the morning ----------------------------------------------------------------------------

    def report(self) -> list[str]:
        """What came of the last night, for the morning. Empty if there was none."""
        since = (datetime.now(UTC) - timedelta(hours=REPORT_HOURS)).isoformat()
        ended = [item for item in self.items() if item.ended_at > since]
        lines = [item.line for item in ended]
        if ended and (left := len(self.open_items)):
            lines.append(f"{left} not begun or not finished. {self.ended}".strip())
        elif not ended and self.open_items and self.ended:
            lines.append(f"The night shift did not finish anything. {self.ended}")
        return lines

    def in_short(self) -> str:
        """For the ear."""
        since = (datetime.now(UTC) - timedelta(hours=REPORT_HOURS)).isoformat()
        ended = [item.state for item in self.items() if item.ended_at > since]
        if not ended:
            return "; ".join(self.report())
        counted = [
            f"{ended.count(state)} {words}"
            for state, words in (("done", "done"), ("needs you", "need you"), ("failed", "failed"))
            if state in ended
        ]
        return f"The night shift: {', '.join(counted)}. Ask me for the night report"

    def offers(self) -> list[Offer]:
        """The work that can be taken over, without an item that is still being worked on."""
        folders = dict.fromkeys(item.folder for item in self.items())
        unfinished = {item.folder: item.base for item in self.open_items if item.base}
        found = [copies.offer(Path(f), unfinished.get(f, "")) for f in folders]
        return [offer for offer in found if offer]

    def take_over(self, offered: Offer) -> None:
        if self.running:
            raise NightProblem("The night shift is still at work. Stop it first.")
        copies.take_over(offered)
