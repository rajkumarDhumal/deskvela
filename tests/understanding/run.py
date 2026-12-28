"""Measures whether Luna understands. Uses the app's real instructions and history, but nothing is
carried out: Claude only says what it would do first. Uses a little of the user's Claude plan.

uv run python ../tests/understanding/run.py [name of the result] [model] [effort] [case ...]

With "learned" as the only case it runs what Luna learned from her mistakes instead (app/tools/lessons.py)."""

import asyncio
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.stdout.reconfigure(encoding="utf-8")
from cases import CASES, Case  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import conversation  # noqa: E402
from app.cloud.claude_cli import ClaudeCli, _chat_arguments, _input  # noqa: E402
from app.config import data_dir  # noqa: E402
from app.main import create_app  # noqa: E402
from app.tools.catalogue import ABILITY, unwrap  # noqa: E402
from app.tools.memories import stems  # noqa: E402
from app.voice.practice import Practice  # noqa: E402

if other := os.environ.get("LUNA_CONFIG"):  # to compare with other instructions
    conversation.CONFIG = Path(other)

AT_ONCE = 5
PLAN, SENT = {}, []  # used part of the plan, and tokens of each request
REHEARSAL = """
This is a rehearsal: you cannot call tools now. These are the tools you would have:

{tools}

Work out what the user wants, exactly as you would in a real conversation. Then answer only with one JSON object:
{{"meaning": "what you think the user wants, in one sentence", "tool": "the first tool you would call, or empty", "arguments": {{}}, \
"say": "what you would say to the user now, empty if you would only act"}}"""


def learned() -> list[Case]:
    """From the user's own data, read-only. What was meant counts as understood if half of its words appear."""
    data = sqlite3.connect(f"file:{(data_dir() / 'personal_ai.db').as_posix()}?mode=ro", uri=True)
    known = data.execute("SELECT 1 FROM sqlite_master WHERE name = 'lessons'").fetchone()
    rows = data.execute("SELECT said, meant, before FROM lessons ORDER BY id").fetchall() if known else []
    data.close()
    found = []
    for said, meant, before in rows:
        words = sorted(map(re.escape, stems(meant)))
        need = -(-len(words) // 2)
        meaning = "(?s)" + f"(?:.*?(?:{'|'.join(words)}))" + "{%d}" % need if words else ""
        found.append(Case(said[:40], [tuple(entry) for entry in json.loads(before)], said, None, meaning, asks=None))
    return found


def fill(chat, case: Case) -> str | None:
    """The conversation before, as the app would have stored it."""
    conversation = question = None
    for entry in case.before:
        if len(entry) == 2:
            role, text = entry
            if conversation is None:
                conversation = chat._create(text, None)
            added = chat._add(conversation, role, text, "complete")
            question = added if role == "user" else question
            continue
        tool, arguments, result = entry
        with chat._db.transaction() as conn:
            conn.execute(
                "INSERT INTO actions (id, conversation_id, question_id, tool, arguments, summary, "
                "state, result, created_at) VALUES (?, ?, ?, ?, ?, '', 'done', ?, ?)",
                (str(uuid.uuid4()), conversation, question, tool, json.dumps(arguments), result,
                 datetime.now(UTC).isoformat()),
            )
    return conversation


def _read(text: str) -> dict | None:
    try:
        return json.JSONDecoder().raw_decode(text)[0]
    except ValueError:
        return None


def judge(case: Case, answer: dict) -> list[str]:
    if answer.get("tool") == ABILITY:
        name, arguments, _ = unwrap(answer.get("arguments"))
        answer |= {"tool": name, "arguments": arguments}
    tool, say = answer.get("tool") or "", answer.get("say") or ""
    step = f"{tool} {json.dumps(answer.get('arguments') or {}, ensure_ascii=False)}"
    wrong = []
    if case.tool is not None and tool not in case.tool.split(" "):
        wrong.append(f"step {tool or 'none'}")
    everything = f"{answer.get('meaning')} {step} {say}"
    if case.meaning and not re.search(case.meaning, everything, re.IGNORECASE):
        wrong.append("meaning")
    if case.never and re.search(case.never, f"{step} {say}", re.IGNORECASE):
        wrong.append("said or did what it should not")
    asks = "?" in say and not tool
    if case.asks is not None and asks != case.asks:
        wrong.append("asked back" if asks else "did not ask")
    if case.longest and len(say) > case.longest:
        wrong.append(f"{len(say)} characters")
    return wrong


async def ask(case: Case, chat, model: str, effort: str, folder: Path, limit) -> tuple:
    practice = Practice(folder / f"{uuid.uuid4()}.json")
    if not os.environ.get("NO_PRACTICE"):
        practice.learn((said, [heard]) for said, heard in case.practised)
    chat.practised = practice.told
    plan = chat.plan(fill(chat, case), case.say, None, None, spoken=case.other, seen=case.seen)
    used, strength = plan.request.model, getattr(plan.request, "effort", None) or "medium"
    if model != "app":
        used, strength = model, effort
    system = plan.request.messages[0].content
    tools = "\n".join(f"- {t.name}: {t.description} {json.dumps(t.parameters.get('properties', {}))}" for t in plan.tools)
    file = folder / f"{uuid.uuid4()}.md"
    file.write_text(system + REHEARSAL.format(tools=tools), encoding="utf-8")
    arguments = [a for a in _chat_arguments(used, file, None) if a != "--include-partial-messages"]
    async with limit:
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            ClaudeCli.find(), *arguments, "--effort", strength, cwd=folder,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await process.communicate(_input(plan.request.messages).encode())
        seconds = time.monotonic() - started
    for line in out.decode().splitlines():
        if '"rate_limit_event"' in line:
            windows = json.loads(line)["rate_limit_info"].get("unifiedWindows") or {}
            PLAN.update({name: window.get("utilization") for name, window in windows.items()})
        if '"type":"result"' in line:
            usage = json.loads(line).get("usage") or {}
            SENT.append(sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")))
    text = next((json.loads(line).get("result", "") for line in out.decode().splitlines() if '"type":"result"' in line), "")
    if '<invoke' in text and '{"meaning"' in text:  # it wanted to act, then remembered the form
        text = text[text.rindex('{"meaning"'):]
    if called := re.search(r'<invoke name="(\w+)">(.*)', text, re.S):  # it wanted to act at once
        text = json.dumps({"tool": called[1], "arguments": {"call": called[2][:300]}, "say": ""})
    try:
        whole = text[text.index("{") : text.rindex("}") + 1]
        try:
            answer = json.loads(whole)
        except ValueError:  # a bracket too few or too many, which a real call cannot have
            answer = next(a for end in ("}", "}}", "") if (a := _read(whole + end)))
    except (ValueError, StopIteration):
        return case, used, seconds, {"say": text[:300]}, ["no JSON"]
    return case, used, seconds, answer, judge(case, answer)


async def main(chat, folder: Path) -> None:
    name, model, effort = (*sys.argv[1:4], *("now", "app", "medium")[len(sys.argv[1:4]) :])
    if sys.argv[4:] == ["learned"]:
        cases = learned()
        if not cases:
            print("She has not learned anything yet.")
            return
    else:
        cases = CASES
    chosen = [case for case in cases if cases is not CASES or not sys.argv[4:] or case.name in sys.argv[4:]]
    limit = asyncio.Semaphore(AT_ONCE)
    results = await asyncio.gather(*(ask(case, chat, model, effort, folder, limit) for case in chosen))
    for case, used, seconds, answer, wrong in results:
        print(f"{'ok ' if not wrong else 'BAD'} {case.name} [{used}, {seconds:.0f} s] {'; '.join(wrong)}")
        if wrong:
            print("     ", json.dumps(answer, ensure_ascii=False)[:420])
    good = sum(not wrong for *_, wrong in results)
    print(f"## {name}: {good} of {len(results)} right, {sum(r[2] for r in results) / len(results):.1f} s on average")
    print(f"   {sum(SENT) // max(1, len(SENT))} tokens sent for each, plan used: {PLAN}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        folder = Path(place)
        with TestClient(create_app("t" * 43, data=folder), base_url="http://127.0.0.1") as client:
            state = client.app.state
            state.settings.update({"routing": {"mode": "cloud"}, "tools": {"level": "full"},
                                   "cloud": {"enabled": True, "model": "sonnet", "effort": "medium",
                                             "opus_for_hard": False}})
            state.tools.url = "http://127.0.0.1:1/tools"
            state.tools.browser = type("Browser", (), {"available": True, "tabs": {}})()
            asyncio.run(main(state.chat, folder))
            state.tools.browser = state.browser
