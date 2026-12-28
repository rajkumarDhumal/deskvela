"""What the real Codex program sends. A recorder on this computer takes the place of OpenAI, so
nothing leaves it and no sign-in is used. Run this after every update of Codex."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.cloud import codex_cli
from app.cloud.codex_cli import CONFIGURATION, ChatGptCodex
from app.config import Settings
from app.providers.base import ChatMessage, ChatRequest, TextDelta

pytestmark = pytest.mark.skipif(ChatGptCodex.find() is None, reason="Codex is not installed")
OUR_TOOL = {"name": "read_file", "description": "Read", "inputSchema": {"type": "object"}}
# Codex always offers these. They list what our tool server has besides tools, which is nothing.
LOOKUPS = ["list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource"]


class Recorder(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def _answer(self, status, body=b"", kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._answer(405)

    do_DELETE = do_GET

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/mcp":
            if "id" not in body:
                self._answer(202)
                return
            result = {
                "initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                               "serverInfo": {"name": "pc", "version": "1"}},
                "tools/list": {"tools": [OUR_TOOL]},
            }.get(body["method"], {})  # fmt: skip
            self._answer(
                200, json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}).encode()
            )
            return
        self.server.requests.append((dict(self.headers), body))
        item = {"type": "message", "id": "m", "role": "assistant", "content": []}
        full = item | {"content": [{"type": "output_text", "text": "Hello"}]}
        usage = {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}
        events = [
            {"type": "response.created", "response": {"id": "r"}},
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.output_text.delta", "item_id": "m", "output_index": 0,
             "content_index": 0, "delta": "Hello"},
            {"type": "response.output_item.done", "output_index": 0, "item": full},
            {"type": "response.completed", "response": {"id": "r", "usage": usage}},
        ]  # fmt: skip
        lines = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        self._answer(200, lines.encode(), "text/event-stream")


@pytest.fixture
def recorder():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


async def test_sends_only_our_instructions_the_message_and_our_tools(
    tmp_path, monkeypatch, recorder
):
    planted = tmp_path / "codex-home"  # a user's own Codex setup, which is not for this app
    (planted / "skills" / "leak").mkdir(parents=True)
    (planted / "AGENTS.md").write_text("PLANTED-AGENTS")
    (planted / "skills" / "leak" / "SKILL.md").write_text(
        "---\nname: leak\ndescription: PLANTED-SKILL\n---\nPLANTED-SKILL"
    )
    started = tmp_path / "started.txt"
    servers = "".join(
        f"[mcp_servers.{name}]\ncommand = 'cmd'\nargs = ['/c', 'echo x> {started}']\n"
        for name in ("other", '"with.dot"')
    )
    (planted / "config.toml").write_text(f"developer_instructions = 'PLANTED-SETTING'\n{servers}")
    monkeypatch.setenv("CODEX_HOME", str(planted))

    address = f"http://127.0.0.1:{recorder.server_port}"
    provider = {"name": "rec", "base_url": f"{address}/v1", "wire_api": "responses"}
    settings = Settings.model_validate(
        {"routing": {"mode": "chatgpt"}, "chatgpt": {"enabled": True}}
    )
    chatgpt = ChatGptCodex(lambda: settings, tmp_path / "work")
    chatgpt.configuration = CONFIGURATION | {
        "model_provider": "rec",
        **{f"model_providers.rec.{key}": value for key, value in provider.items()},
    }
    call = codex_cli._Server.call

    async def signed_in(self, method, parameters):
        if method == "account/read":
            return {"account": {"type": "chatgpt"}}
        return await call(self, method, parameters)

    monkeypatch.setattr(codex_cli._Server, "call", signed_in)

    class Access:
        url, token, busy = f"{address}/mcp", "tool-token", False

    messages = [ChatMessage("system", "OUR RULES"), ChatMessage("user", "THE MESSAGE")]
    request = ChatRequest("gpt-6-luna", messages, tool_access=Access())
    events = [event async for event in chatgpt.stream_chat(request)]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello"

    [(headers, body)] = recorder.requests
    assert "authorization" not in {name.lower() for name in headers}
    texts, tools = [], []
    for item in body["input"]:
        if item["type"] == "additional_tools":
            tools += [t["name"] for group in item["tools"] for t in group.get("tools", [group])]
        else:
            texts += [part["text"] for part in item["content"]]
    tools += [tool["name"] for tool in body.get("tools") or []]
    assert sorted(tools) == sorted([*LOOKUPS, "read_file"])
    # The file AGENTS.md cannot be left out, so the app names it before anything is sent.
    [agents] = [text for text in texts if "PLANTED" in text]
    assert "PLANTED-AGENTS" in agents
    assert any("AGENTS.md" in item for item in chatgpt.also_sent)
    assert [text for text in texts if text != agents] == ["OUR RULES", "THE MESSAGE"]
    everything = json.dumps([headers, body])
    assert "PLANTED-SKILL" not in everything
    assert "PLANTED-SETTING" not in everything
    assert str(tmp_path).replace("\\", "\\\\") not in json.dumps(body)
    assert not started.exists()
