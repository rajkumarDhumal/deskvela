"""When the daily review happens, and sending on what she prepared for Claude Code."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from app.config import PROJECT_ROOT, Settings
from app.desktop import win32
from app.desktop.win32 import is_plugged_in
from app.providers.base import ChatMessage, ChatRequest, Completed, ProviderError, TextDelta
from app.tools.coding import TELL_TOOL
from app.tools.improving import in_short
from app.tools.runner import ToolService, ToolSession

if TYPE_CHECKING:
    from app.chat import ChatService
    from app.cloud.claude_cli import ClaudeCli

log = logging.getLogger(__name__)
LOOK_SECONDS = 120
IDLE_SECONDS = 600
SEND_SECONDS = 90
MODEL = "sonnet"


class Daily:
    def __init__(
        self,
        tools: ToolService,
        chat: ChatService,
        claude: ClaudeCli,
        settings: Callable[[], Settings],
    ) -> None:
        self._tools = tools
        self._chat = chat
        self._claude = claude
        self._settings = settings
        self._job: asyncio.Task[None] | None = None
        chat.give_way = self.give_way

    async def run(self) -> None:
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            try:
                if self.may_begin():
                    self._job = asyncio.create_task(self.review())
                    await asyncio.wait({self._job})
                    if not self._job.cancelled():
                        self._job.result()
            except Exception:
                log.exception("The daily review failed")

    async def give_way(self) -> None:
        """The user wants something."""
        if self._job and not self._job.done():
            self._job.cancel()
            await asyncio.wait({self._job})

    def may_begin(self) -> bool:
        return (
            win32.quiet_seconds() > IDLE_SECONDS
            and is_plugged_in()
            and not self._chat.busy
            and self._tools.learning.due(self._settings(), self._claude.allowance)
        )

    async def review(self) -> None:
        learning = self._tools.learning
        try:
            prompts = await learning.review(self._ask, self._tools.watcher.state != "off")
        except asyncio.CancelledError:
            learning.try_again()
            raise
        except ProviderError as exc:
            log.info("The daily review has to wait until tomorrow: %s", exc)
            return
        for number, prompt in prompts:
            if not self._settings().tools.self_improvement:
                return  # it waits on the page for the user
            if await self._send(prompt):
                learning.sent(number)
                self._tools.tell(f"Self-improvement: asked {in_short(prompt)}")

    async def _ask(self, instructions: str, material: str) -> str:
        self._claude.check_allowed()
        request = ChatRequest(
            MODEL, [ChatMessage("system", instructions), ChatMessage("user", material)]
        )
        written = []
        async for event in self._claude.stream_chat(request):
            if isinstance(event, TextDelta):
                written.append(event.text)
            elif isinstance(event, Completed):
                self._chat.record_usage(self._claude.name, event.model or MODEL, event)
        return "".join(written)

    async def _send(self, prompt: str) -> bool:
        """With all rules of the tool. If one of them wants a question, it is not sent, because
        nobody is there to answer."""
        session: ToolSession

        def emit(event: dict[str, Any]) -> None:
            for action in list(self._tools.waiting):
                if action not in before:
                    self._tools.decide(action, "decline")

        before = set(self._tools.waiting)
        session = ToolSession(
            self._tools, conversation_id="", question_id="", reader="Claude", max_chars=4000,
            emit=emit,
        )  # fmt: skip
        project = {"prompt": prompt, "kind": "build", "project": PROJECT_ROOT.name}
        try:
            result = await asyncio.wait_for(session.call(TELL_TOOL, project), SEND_SECONDS)
            return result.ok
        except TimeoutError:
            return False
        finally:
            await session.close()
