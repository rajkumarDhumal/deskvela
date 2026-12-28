"""Stands in for the `claude` program. Run as a script it is the program, imported it is a provider
that starts that script, so arguments, environment, stdin and killing are all real."""

import json
import sys
import time
from pathlib import Path

INIT = {"type": "system", "subtype": "init", "model": "claude-test-1", "tools": [],
        "mcp_servers": [], "apiKeySource": "none"}  # fmt: skip
SIGNED_IN = {"loggedIn": True, "authMethod": "claude.ai", "email": "someone@example.com"}


def text(value):
    delta = {"type": "text_delta", "text": value}
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": delta}}


def limits(**extra):
    windows = {
        "five_hour": {"utilization": 0.13, "resetsAt": 1},
        "seven_day": {"utilization": 0.02},
    }
    return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows, **extra}}


RESULT = {"type": "result", "result": "Hello", "is_error": False, "stop_reason": "end_turn",
          "total_cost_usd": 0.01, "usage": {"input_tokens": 3, "cache_read_input_tokens": 4,
                                            "output_tokens": 2}}  # fmt: skip
ANSWER = [INIT, limits(), text("Hel"), text("lo"), RESULT]


def main():
    folder, arguments = Path(sys.argv[1]), sys.argv[2:]
    scenario = json.loads((folder / "scenario.json").read_text("utf-8"))
    if arguments == ["auth", "status"]:
        print(json.dumps(scenario["auth"]))
        return
    import os

    call = {
        "arguments": arguments,
        "stdin": sys.stdin.buffer.read().decode("utf-8"),
        "system": Path(arguments[arguments.index("--system-prompt-file") + 1]).read_text("utf-8"),
        "environment": dict(os.environ),
        "folder": os.getcwd(),
        "pid": os.getpid(),
    }
    with (folder / "calls.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(call) + "\n")
    for line in scenario["lines"]:
        print(line if isinstance(line, str) else json.dumps(line), flush=True)
    if scenario["hang"]:
        time.sleep(60)


if __name__ == "__main__":
    main()
else:
    from app.chat import ChatService
    from app.cloud.claude_cli import ClaudeCli
    from app.cloud.codex_cli import ChatGptCodex
    from app.config import Settings
    from app.db import Database
    from app.tools import ToolService

    class ConfirmsAll(Settings):
        """What it is like if the user confirms every message, without having to confirm them."""

        @property
        def asks_before_sending(self):
            return True

    def confirm_all(current):
        object.__setattr__(current, "__class__", ConfirmsAll)

    def confirm_important(current):
        """How the app comes."""
        object.__setattr__(current, "__class__", Settings)

    def settings(mode="cloud", enabled=True, **cloud):
        return Settings.model_validate(
            {
                "routing": {"mode": mode},
                "cloud": {"enabled": enabled, **cloud},
                "tools": {"level": "everyday"},
            }
        )

    def make_chat(folder, ollama, claude, url=None, chatgpt=None):
        db = Database(folder / "a.db")
        tools = ToolService(db, lambda: claude.current, url)
        chatgpt = chatgpt or ChatGptCodex(lambda: claude.current, folder / "none")
        return ChatService(db, ollama.provider, claude, chatgpt, lambda: claude.current, tools)

    class FakeClaude(ClaudeCli):
        def __init__(self, folder, lines=ANSWER, *, hang=False, auth=SIGNED_IN, current=None):
            folder.mkdir(exist_ok=True)
            self.folder = folder
            self.current = current or settings()
            scenario = {"lines": list(lines), "hang": hang, "auth": auth}
            (folder / "scenario.json").write_text(json.dumps(scenario), "utf-8")
            super().__init__(lambda: self.current, folder / "work")

        @staticmethod
        def find():
            return "claude.exe"

        async def _spawn(self, program, *arguments):
            return await super()._spawn(sys.executable, __file__, str(self.folder), *arguments)

        @property
        def calls(self):
            file = self.folder / "calls.jsonl"
            return (
                [json.loads(x) for x in file.read_text("utf-8").splitlines()]
                if file.exists()
                else []
            )
