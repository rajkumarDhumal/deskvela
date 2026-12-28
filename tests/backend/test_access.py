import pytest
from starlette.websockets import WebSocketDisconnect

from app.auth import AccessPolicy

TOKEN = "t" * 43
LOCAL = {"Host": "127.0.0.1"}  # the test client ignores base_url for WebSockets


@pytest.mark.parametrize("path", ["/health", "/settings", "/does-not-exist"])
@pytest.mark.parametrize("value", [None, "Bearer wrong", f"Basic {TOKEN}", "Bearer ", "Bearer é"])
def test_every_route_needs_the_token(client, path, value):
    headers = {} if value is None else {"Authorization": value.encode("latin-1")}
    assert client.get(path, headers=headers).status_code == 401


def test_valid_token(client, auth):
    body = client.get("/health", headers=auth).json()
    assert body["status"] == "ok"
    assert body["warnings"] == []


@pytest.mark.parametrize("extra", [{"Origin": "https://evil.example"}, {"Host": "evil.example"}])
def test_foreign_origin_and_host_are_rejected(client, auth, extra):
    assert client.get("/health", headers=auth | extra).status_code == 403


def test_dev_origin_only_in_dev_mode():
    assert not AccessPolicy(TOKEN).origin_ok("http://localhost:5173")
    assert AccessPolicy(TOKEN, dev=True).origin_ok("http://localhost:5173")


def test_short_tokens_are_refused():
    with pytest.raises(ValueError, match="32"):
        AccessPolicy("short")


def test_preflight_from_the_app(client):
    headers = {
        "Origin": "http://tauri.localhost",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }
    response = client.options("/health", headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://tauri.localhost"


def test_events_deliver_metrics(client):
    with client.websocket_connect("/events", headers=LOCAL) as socket:
        socket.send_json({"token": TOKEN})
        assert socket.receive_json()["type"] == "ready"
        metrics = socket.receive_json()
        assert metrics["type"] == "metrics"
        assert 0 < metrics["ram_used_mb"] < metrics["ram_total_mb"]


@pytest.mark.parametrize("first", ['{"token": "wrong"}', "{}", "[]", "not json", '{"token": 5}'])
def test_events_reject_bad_first_message(client, first):
    with client.websocket_connect("/events", headers=LOCAL) as socket:
        socket.send_text(first)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


def test_events_reject_foreign_origin(client):
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/events", headers=LOCAL | {"Origin": "https://evil.example"}),
    ):
        pass
