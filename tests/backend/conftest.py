import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = "t" * 43


@pytest.fixture(autouse=True)
def home(tmp_path_factory, monkeypatch):
    """A user folder of its own, so no test can touch the real Documents folder. The folders that
    can never be approved are lifted, because Windows keeps temporary files inside one of them."""
    folder = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.setattr("app.config._protected_folders", list)
    return folder


@pytest.fixture(autouse=True)
def harmless(monkeypatch):
    """No test can turn off the laptop or its screens, or change its settings, by mistake."""

    def never(*arguments):
        raise AssertionError(f"A test tried to change the real laptop: {arguments}")

    for name in ("system.power", "system.set_dark", "system.set_radio", "system.set_brightness",
                 "screens.switch", "sound.set_volume", "sound.set_program_volume",
                 "sound.use_output", "sound.control_media", "programs.shell_open"):  # fmt: skip
        monkeypatch.setattr(f"app.desktop.{name}", never)


@pytest.fixture(autouse=True)
def no_personal_folders(monkeypatch):
    """Windows can keep them outside the user folder, where a test would meet the real ones."""
    monkeypatch.setattr("app.tools.runner.personal_folders", list)


@pytest.fixture(autouse=True)
def no_travel(monkeypatch):
    monkeypatch.setattr("app.tools.runner.ARRIVE_SECONDS", 0)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(TOKEN, data=tmp_path), base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {TOKEN}"}
