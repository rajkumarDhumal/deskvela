"""Runs the real backend process the way the desktop shell does."""

import json
import os
import subprocess
import sys

import httpx2 as httpx
import psutil
import pytest

from app.config import PROJECT_ROOT

TOKEN = "p" * 43


@pytest.fixture
def backend(tmp_path):
    env = os.environ | {
        "PAI_TOKEN": TOKEN,
        "PAI_STDIN_LIFELINE": "1",
        "PAI_DATA_DIR": str(tmp_path),
        "USERPROFILE": "C:\\Users\\nobody",  # the test home is inside AppData, never approved
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=PROJECT_ROOT / "backend",
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    yield process
    if process.poll() is None:
        process.kill()
    process.wait(5)


def test_ready_line_local_only_and_exit_when_the_shell_goes_away(backend, tmp_path):
    marker, _, payload = backend.stdout.readline().partition(" ")
    assert marker == "PAI_READY"
    port = json.loads(payload)["port"]

    url = f"http://127.0.0.1:{port}/health"
    assert httpx.get(url).status_code == 401
    assert httpx.get(url, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200

    listening = {
        c.laddr.ip
        for c in psutil.net_connections("tcp")
        if c.laddr.port == port and c.status == psutil.CONN_LISTEN
    }
    assert listening == {"127.0.0.1"}

    backend.stdin.close()
    assert backend.wait(8) == 0
    log = (tmp_path / "logs" / "backend.log").read_text(encoding="utf-8")
    assert "Backend stopped" in log
    assert TOKEN not in log


def test_refuses_to_start_without_a_token():
    env = {k: v for k, v in os.environ.items() if k != "PAI_TOKEN"}
    result = subprocess.run(
        [sys.executable, "-m", "app"],
        cwd=PROJECT_ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1
    assert "PAI_TOKEN" in result.stderr
