"""Stands in for `codex`. Run as a script it is the program, imported it is a provider that starts
that script, so arguments, environment, stdin and killing are all real."""

import json
import sys
import time
from pathlib import Path

ACCOUNT = {"type": "chatgpt", "email": "someone@example.com", "planType": "go"}
MODELS = [{"slug": "gpt-6-luna", "apply_patch_tool_type": "freeform", "shell_type": "unified_exec",
           "tool_mode": "code_mode_only", "experimental_supported_tools": ["clock"]}]  # fmt: skip


def event(method, **data):
    return {"method": method, "params": data}


def delta(text, item="m1"):
    return event("item/agentMessage/delta", itemId=item, delta=text)


def limits(used=3, **extra):
    window = {"usedPercent": used, "windowDurationMins": 43200, "resetsAt": 9}
    return event("account/rateLimits/updated", rateLimits={"primary": window, **extra})


TOKENS = event("thread/tokenUsage/updated",
               tokenUsage={"total": {"inputTokens": 7, "outputTokens": 2}})  # fmt: skip
DONE = event("turn/completed", turn={"status": "completed"})
ANSWER = [delta("Hel"), delta("lo"), limits(), TOKENS, DONE]


def main():
    import os

    folder, arguments = Path(sys.argv[1]), sys.argv[2:]
    scenario = json.loads((folder / "scenario.json").read_text("utf-8"))
    if arguments[:2] == ["debug", "models"]:
        print(json.dumps({"models": MODELS}))
        return
    log = {"arguments": arguments, "environment": dict(os.environ), "folder": os.getcwd()}
    received = []

    def save():
        (folder / "call.json").write_text(json.dumps(log | {"received": received}), "utf-8")

    def show(message):
        print(json.dumps(message), flush=True)

    answers = {
        "account/read": {"account": scenario["account"]},
        "config/read": {"config": {"mcp_servers": scenario["servers"]}},
        "thread/start": {"thread": {"id": "t1"}},
        "account/rateLimits/read": {"rateLimits": scenario["limits"]},
    }
    for line in sys.stdin:
        message = json.loads(line)
        received.append(message)
        save()
        if "method" not in message or "id" not in message:
            continue
        show({"id": message["id"], "result": answers.get(message["method"], {})})
        if message["method"] == "turn/start":
            for item in scenario["events"]:
                show(item)
                if "id" in item:  # a question to the app, which is answered before going on
                    received.append(json.loads(sys.stdin.readline()))
                    save()
            if scenario["hang"]:
                time.sleep(60)


if __name__ == "__main__":
    main()
else:
    from app.cloud.codex_cli import ChatGptCodex
    from app.config import Settings

    def chatgpt_settings(mode="chatgpt", claude=True, **chatgpt):
        return Settings.model_validate(
            {
                "routing": {"mode": mode},
                "chatgpt": {"enabled": True, **chatgpt},
                "cloud": {"enabled": claude},
                "tools": {"level": "everyday"},
            }
        )

    class FakeCodex(ChatGptCodex):
        def __init__(
            self, folder, events=ANSWER, *, hang=False, account=ACCOUNT, servers=(), limits=None
        ):
            folder.mkdir(exist_ok=True)
            self.folder = folder
            self.current = chatgpt_settings()
            scenario = {"events": list(events), "hang": hang, "account": account,
                        "limits": limits or {},
                        "servers": {name: {} for name in servers}}  # fmt: skip
            (folder / "scenario.json").write_text(json.dumps(scenario), "utf-8")
            super().__init__(lambda: self.current, folder / "work")

        @staticmethod
        def find():
            return "codex.exe"

        async def _spawn(self, program, *arguments, **variables):
            script = [__file__, str(self.folder), *arguments]
            return await super()._spawn(sys.executable, *script, **variables)

        @property
        def call(self):
            return json.loads((self.folder / "call.json").read_text("utf-8"))

        def sent(self, method):
            return next(m["params"] for m in self.call["received"] if m.get("method") == method)
