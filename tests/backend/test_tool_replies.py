"""Tool use inside a reply: approval, the action log, stopping, and the endpoint for Claude."""

import asyncio
import json

import pytest
from fake_claude import FakeClaude, confirm_all, make_chat, settings
from fake_ollama import FakeOllama
from fastapi.testclient import TestClient

from app.config import Settings, ToolSettings
from app.main import create_app
from app.tools import ToolSession
from app.tools.runner import DECLINED

WRITE = ("write_file", {"path": "todo.txt", "content": "milk"})


@pytest.fixture
def folder(home):
    path = home / "Documents" / "PersonalAI"
    path.mkdir(parents=True)
    (path / "notes.txt").write_text("teal", "utf-8")
    return path


def local(tmp_path, *script):
    ollama = FakeOllama(script=script)
    claude = FakeClaude(tmp_path / "claude", current=settings("local"))
    return make_chat(tmp_path, ollama, claude), ollama, claude


async def reply(chat, text="Go", answer=None, conversation=None):
    """Runs one reply and answers every question with `answer`."""
    events = []
    async for event in chat.reply(chat.plan(conversation, text, None, None)):
        events.append(event)
        if event["type"] == "action" and event["action"]["state"] == "waiting":
            assert answer, "nothing should have been asked"
            assert chat._tools.decide(event["action"]["id"], answer)
    return events


def states(events):
    return [e["action"]["state"] for e in events if e["type"] == "action"]


async def test_reading_locally_needs_no_question_and_reaches_the_model(tmp_path, folder):
    chat, ollama, _ = local(tmp_path, [("read_file", {"path": "notes.txt"})])
    events = await reply(chat)
    assert states(events) == ["running", "done"]
    assert events[-1]["type"] == "done"
    first, second = [body for path, body in ollama.requests if path == "/api/chat"]
    assert {t["function"]["name"] for t in first["tools"]} >= {"read_file", "run_command"}
    assert "PersonalAI" in first["messages"][0]["content"]
    assert str(folder.parent) not in json.dumps(first)
    assert second["messages"][-1] == {"role": "tool", "content": "teal", "tool_name": "read_file"}

    conversation = events[0]["conversation_id"]
    await reply(chat, "And now?", conversation=conversation)
    roles = [m["role"] for m in ollama.requests[-1][1]["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert chat.messages(conversation)[0]["actions"][0]["summary"] == "Read PersonalAI/notes.txt"


async def test_a_change_happens_only_after_approval(tmp_path, folder):
    chat, *_ = local(tmp_path, [WRITE])
    stream = chat.reply(chat.plan(None, "Go", None, None))
    asked = [await anext(stream), await anext(stream)][1]["action"]
    assert (asked["state"], asked["detail"]) == ("waiting", "milk")
    await asyncio.sleep(0.05)
    assert not (folder / "todo.txt").exists()
    assert not chat._tools.decide(asked["id"], "allow_reads")  # not offered for changes
    assert chat._tools.decide(asked["id"], "allow")
    rest = [event async for event in stream]
    assert states(rest) == ["running", "done"]
    assert (folder / "todo.txt").read_text() == "milk"
    [row] = chat._tools.recent(5)
    assert (row["approved"], row["state"]) == (1, "done")


async def test_declining_does_nothing_and_the_same_call_is_not_asked_again(tmp_path, folder):
    chat, ollama, _ = local(tmp_path, [WRITE], [WRITE])
    events = await reply(chat, answer="decline")
    assert states(events) == ["waiting", "declined"]
    assert not (folder / "todo.txt").exists()
    assert ollama.requests[-1][1]["messages"][-1]["content"] == DECLINED


async def test_a_file_that_changed_during_the_question_is_not_overwritten(tmp_path, folder):
    chat, *_ = local(tmp_path, [("write_file", {"path": "notes.txt", "content": "new"})])
    async for event in chat.reply(chat.plan(None, "Go", None, None)):
        if event["type"] == "action" and event["action"]["state"] == "waiting":
            (folder / "notes.txt").write_text("edited by the user")
            chat._tools.decide(event["action"]["id"], "allow")
    assert (folder / "notes.txt").read_text() == "edited by the user"
    assert "changed after the approval" in chat._tools.recent(1)[0]["result"]


async def test_mistakes_are_explained_to_the_model(tmp_path, folder):
    chat, ollama, _ = local(
        tmp_path, [("fly", {}), ("read_file", {"file": "x"}), ("read_file", {"path": "../../x"})]
    )
    events = await reply(chat)
    assert states(events) == ["failed"] * 3
    results = [m["content"] for m in ollama.requests[-1][1]["messages"][-3:]]
    assert "no tool called fly" in results[0]
    assert "path: Field required" in results[1]
    assert "outside" in results[2]


async def test_stopping_while_a_question_is_open(tmp_path, folder):
    chat, *_ = local(tmp_path, [WRITE])
    stream = chat.reply(chat.plan(None, "Go", None, None))
    await anext(stream)
    await anext(stream)
    await stream.aclose()
    assert not chat.busy
    assert chat._tools.waiting == {}
    [row] = chat._tools.recent(1)
    assert (row["state"], row["result"]) == ("stopped", "Nothing was done.")
    assert not (folder / "todo.txt").exists()


async def test_stopping_ends_a_running_command(tmp_path, folder):
    command = "Start-Sleep 1; 'x' > late.txt; Start-Sleep 30"
    chat, *_ = local(tmp_path, [("run_command", {"command": command})])
    stream = chat.reply(chat.plan(None, "Go", None, None))
    async for event in stream:
        if event["type"] == "action":
            if event["action"]["state"] == "running":
                break
            chat._tools.decide(event["action"]["id"], "allow")
    await stream.aclose()
    assert chat._tools.recent(1)[0]["state"] == "stopped"
    await asyncio.sleep(1.5)
    assert not (folder / "late.txt").exists()


async def test_endless_tool_use_is_limited(tmp_path, folder):
    chat, ollama, _ = local(tmp_path, *[[("list_folder", {})]] * 29)
    events = await reply(chat)
    assert events[-1]["type"] == "done"
    assert "tools" not in ollama.requests[-1][1]


async def test_tools_can_be_turned_off(tmp_path, folder):
    chat, ollama, claude = local(tmp_path, [("read_file", {"path": "notes.txt"})])
    claude.current.tools.enabled = False
    events = await reply(chat)
    assert states(events) == []
    assert "tools" not in ollama.requests[-1][1]
    assert "cannot open files" in ollama.requests[-1][1]["messages"][0]["content"]


async def test_deleting_a_conversation_clears_contents_but_keeps_the_log(tmp_path, folder):
    chat, *_ = local(tmp_path, [("read_file", {"path": "notes.txt"})])
    chat.delete((await reply(chat))[0]["conversation_id"])
    [row] = chat._tools.recent(5)
    assert (row["summary"], row["result"]) == ("Read PersonalAI/notes.txt", "")


async def test_local_tool_results_need_approval_before_they_go_to_claude(tmp_path, folder):
    chat, _, claude = local(tmp_path, [("read_file", {"path": "notes.txt"})])
    conversation = (await reply(chat))[0]["conversation_id"]
    claude.current = settings("cloud")
    chat.plan(conversation, "Hi", None, None)  # by default this needs no question
    confirm_all(claude.current)
    with pytest.raises(Exception, match="approval") as caught:
        chat.plan(conversation, "Hi", None, None)
    shown = caught.value.preview
    assert ("tool", "teal") in [(m["role"], m["content"]) for m in shown["messages"]]
    await_plan = chat.plan(conversation, "Hi", None, shown["approval"])
    _ = [e async for e in chat.reply(await_plan)]
    assert chat._tools.recent(1)[0]["sent_to_cloud"] == 1
    assert '"content": "teal"' in claude.calls[0]["stdin"]
    chat.plan(conversation, "Again", None, None)  # nothing new to approve


@pytest.fixture
def for_claude(tmp_path, folder):
    """A session as Claude uses it, with everything it reports."""
    chat, _, claude = local(tmp_path)
    confirm_all(claude.current)
    shown = []
    session = ToolSession(
        chat._tools, conversation_id="", question_id="", reader="Claude", max_chars=2000,
        emit=shown.append,
    )  # fmt: skip

    async def ask(decision, name, **arguments):
        task = session.start(name, arguments)
        while not task.done():
            await asyncio.sleep(0.01)
            for action_id in list(chat._tools.waiting):
                chat._tools.decide(action_id, decision)
        return task.result()

    return session, shown, ask


async def test_claude_must_ask_to_read_and_can_be_trusted_for_one_reply(for_claude):
    session, shown, ask = for_claude
    assert (await ask("allow", "read_file", path="notes.txt")).text == "teal"
    assert "sent to Claude" in shown[0]["notes"][0]
    assert "look_at_window" in [t.name for t in session._service.specs("Claude")]
    assert "look_at_window" not in [t.name for t in session._service.specs(None)]
    assert shown[0]["choices"] == ["allow", "allow_reads", "decline"]
    await ask("allow_reads", "list_folder")
    shown.clear()
    await ask(None, "read_file", path="notes.txt")
    assert [s["state"] for s in shown] == ["running", "done"]


async def test_a_secret_is_only_sent_after_a_second_question(for_claude, folder):
    _, shown, ask = for_claude
    (folder / "login.txt").write_text("password: hunter2")
    await ask("allow_reads", "list_folder")
    shown.clear()
    result = await ask("decline", "read_file", path="login.txt")
    assert "hunter2" not in result.text
    assert "hunter2" in next(s for s in shown if s["state"] == "waiting")["detail"]
    assert "hunter2" in (await ask("allow", "read_file", path="login.txt")).text


@pytest.fixture
def usual(for_claude):
    """Without confirming every message, which is how the app comes."""
    session, shown, ask = for_claude
    object.__setattr__(session._service.settings(), "__class__", Settings)
    return session, shown, ask


async def test_everyday_reads_at_once_and_asks_before_files_change(usual, folder):
    assert ToolSettings().level == "everyday"
    session, shown, ask = usual
    assert (await ask(None, "read_file", path="notes.txt")).text == "teal"
    assert [s["state"] for s in shown] == ["running", "done"]
    assert (await ask(None, "run_command", command="get-date")).ok
    shown.clear()
    await ask("decline", "run_command", command="echo hello")
    assert shown[0]["state"] == "waiting"
    shown.clear()
    await ask("decline", *WRITE[:1], **WRITE[1])
    assert shown[0]["state"] == "waiting" and not (folder / "todo.txt").exists()


async def test_look_only_changes_nothing_and_does_not_ask(usual, folder):
    session, shown, ask = usual
    session._service.settings().tools.level = "look"
    assert (await ask(None, "read_file", path="notes.txt")).text == "teal"
    for call in (("write_file", {"path": "a.txt", "content": "x"}),
                 ("move_file", {"source": "notes.txt", "destination": "b.txt"}),
                 ("delete_file", {"path": "notes.txt"}), ("run_command", {"command": "get-date"}),
                 ("open", {"what": "Calculator"}), ("sound", {"volume": 5}),
                 ("power", {"what": "lock"})):  # fmt: skip
        result = await ask(None, call[0], **call[1])
        assert not result.ok, call
    assert "waiting" not in [s["state"] for s in shown]
    assert [f.name for f in folder.iterdir()] == ["notes.txt"]


async def test_full_asks_only_before_what_is_important(usual, folder):
    session, shown, ask = usual
    session._service.settings().tools.level = "full"
    (folder / "login.txt").write_text("password: hunter2")
    assert "hunter2" in (await ask(None, "read_file", path="login.txt")).text
    assert (await ask(None, *WRITE[:1], **WRITE[1])).ok
    assert (await ask(None, "move_file", source="todo.txt", destination="done.txt")).ok
    assert "hello" in (await ask(None, "run_command", command="echo hello")).text
    assert "waiting" not in [s["state"] for s in shown]
    await ask("decline", "delete_file", path="done.txt")
    assert (folder / "done.txt").exists()
    await ask("decline", "run_command", command="Remove-Item done.txt")
    assert (folder / "done.txt").exists()
    assert [s["state"] for s in shown].count("waiting") == 2


async def test_a_session_ends_with_its_reply(for_claude):
    session, _, _ = for_claude
    task = session.start("read_file", {"path": "notes.txt"})
    await asyncio.sleep(0.05)
    assert session.busy
    await session.close()
    assert task.cancelled()
    assert session._service.sessions == {}


def test_actions_left_over_from_a_crash_are_marked(tmp_path, folder):
    chat, *_ = local(tmp_path)
    with chat._db.transaction() as conn:
        for state in ("running", "waiting"):
            conn.execute(
                "INSERT INTO actions (id, created_at, tool, arguments, summary, state) "
                "VALUES (?, '', 't', '{}', '', ?)", (state, state),
            )  # fmt: skip
    after = {
        row["id"]: row["state"] for row in make_chat(tmp_path, FakeOllama(), None)._tools.recent(5)
    }
    assert after == {"running": "interrupted", "waiting": "stopped"}


TOKEN = "t" * 43


def test_the_tool_endpoint_only_accepts_the_token_of_a_running_reply(tmp_path, folder, auth):
    app = create_app(TOKEN, data=tmp_path, port=9)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        service = app.state.tools
        service.settings().tools.enabled = True
        session = ToolSession(
            service, conversation_id="", question_id="", reader=None, max_chars=500,
            emit=lambda _: None,
        )  # fmt: skip
        mine = {"Authorization": f"Bearer {session.token}"}

        def call(method, headers=mine, **parameters):
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": parameters}
            return client.post("/mcp", headers=headers, json=body)

        assert call("tools/list", headers=auth).status_code == 401
        assert client.get("/settings", headers=mine).status_code == 401
        names = [t["name"] for t in call("tools/list").json()["result"]["tools"]]
        assert "run_command" in names
        assert call("server/discover").json()["error"]["code"] == -32601
        answer = call("tools/call", name="read_file", arguments={"path": "notes.txt"}).text
        assert json.loads(answer.split("data: ")[1])["result"] == {
            "content": [{"type": "text", "text": "teal"}], "isError": False,
        }  # fmt: skip
        del service.sessions[session.token]
        assert call("tools/list").status_code == 401


def test_folder_settings_and_log_routes(client, auth, folder):
    status = client.get("/tools", headers=auth).json()
    assert status["enabled"]
    assert status["folders"][0]["usable"]
    refused = client.patch("/settings", headers=auth, json={"tools": {"folders": ["C:\\"]}})
    assert "too broad" in refused.json()["detail"][0]["problem"]
    assert client.get("/actions", headers=auth).json() == []
    decision = {"decision": "allow"}
    assert client.post("/actions/x/decision", headers=auth, json=decision).status_code == 409
