import json

import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, SettingsStore

DEFAULTS = PROJECT_ROOT / "config" / "default.toml"


def test_changes_persist_and_only_overrides_are_saved(tmp_path):
    file = tmp_path / "settings.json"
    SettingsStore(DEFAULTS, file).update({"logging": {"level": "DEBUG"}})
    assert json.loads(file.read_text()) == {"logging": {"level": "DEBUG"}}
    reloaded = SettingsStore(DEFAULTS, file)
    assert reloaded.current.logging.level == "DEBUG"
    assert reloaded.current.logging.backup_files == 3


@pytest.mark.parametrize("bad", [{"nope": 1}, {"monitoring": {"interval_seconds": 0}}])
def test_invalid_change_is_refused_and_not_saved(tmp_path, bad):
    file = tmp_path / "settings.json"
    store = SettingsStore(DEFAULTS, file)
    with pytest.raises(ValidationError):
        store.update(bad)
    assert not file.exists()


@pytest.mark.parametrize("content", ["{broken", "[]", '{"logging": {"level": "LOUD"}}'])
def test_broken_file_is_reported_and_preserved(tmp_path, content):
    file = tmp_path / "settings.json"
    file.write_text(content)
    store = SettingsStore(DEFAULTS, file)
    assert store.current.logging.level == "INFO"
    assert len(store.warnings) == 1
    assert file.read_text() == content
    store.update({"logging": {"level": "ERROR"}})
    assert (tmp_path / "settings.invalid.json").read_text() == content


def test_settings_api(client, auth):
    changed = client.patch("/settings", headers=auth, json={"monitoring": {"interval_seconds": 5}})
    assert changed.json()["monitoring"]["interval_seconds"] == 5
    refused = client.patch("/settings", headers=auth, json={"logging": {"level": "LOUD"}})
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["field"] == "logging.level"
