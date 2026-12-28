"""Tells the browser where our relay is. Brave looks for it in Chrome's part of the registry."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import winreg
from pathlib import Path

import psutil

from app.browser.link import EXTENSION
from app.config import PROJECT_ROOT

NAME = "com.personalai.relay"
KEY = rf"Software\Google\Chrome\NativeMessagingHosts\{NAME}"
_BRAVE = r"Software\Microsoft\Windows\CurrentVersion\App Paths\brave.exe"


class SetupError(Exception):
    pass


def extension_id() -> str:
    """Follows from the public key in the manifest, so it is the same on every computer."""
    manifest = json.loads((EXTENSION / "manifest.json").read_text("utf-8"))
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def _built_relay() -> Path | None:
    given = os.environ.get("PAI_RELAY")
    places = [Path(given)] if given else []
    places.append(PROJECT_ROOT / "desktop" / "target" / "debug" / "personal-ai-relay.exe")
    return next((place for place in places if place.is_file()), None)


def _registered() -> str | None:
    try:
        return winreg.QueryValue(winreg.HKEY_CURRENT_USER, KEY)
    except OSError:
        return None


def is_set_up(folder: Path) -> bool:
    """Whether the user connected the browser. Only disconnecting removes this file, so if the
    registry says something else, another program or a broken test changed it."""
    return (folder / "host.json").is_file()


def register(folder: Path) -> None:
    """The browser runs a copy, because Windows locks a program while it runs. The name of the
    copy follows from its content, so a new version does not have to replace a running one."""
    built = _built_relay()
    if built is None:
        raise SetupError("The relay program is missing. Build the desktop app first.")
    folder.mkdir(parents=True, exist_ok=True)
    version = hashlib.sha256(built.read_bytes()).hexdigest()[:12]
    relay = folder / f"relay-{version}.exe"
    if not relay.exists():
        shutil.copyfile(built, relay)
    host = {
        "name": NAME,
        "description": "Connects the browser to the Personal AI app",
        "path": str(relay),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id()}/"],
    }
    (folder / "host.json").write_text(json.dumps(host, indent=2), "utf-8")
    winreg.SetValue(winreg.HKEY_CURRENT_USER, KEY, winreg.REG_SZ, str(folder / "host.json"))
    _remove_relays(folder, keep=relay)


def unregister(folder: Path) -> None:
    if _registered() is not None:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
    (folder / "host.json").unlink(missing_ok=True)
    _remove_relays(folder)


def _remove_relays(folder: Path, keep: Path | None = None) -> None:
    for old in folder.glob("relay-*.exe"):
        if old != keep:
            with contextlib.suppress(OSError):  # still running; the next start removes it
                old.unlink()


def start_brave() -> bool:
    """Explorer starts it, so it is not a part of this app and stays open when the app closes.
    False if it is running already, or cannot be found."""
    if any(process.info["name"] == "brave.exe" for process in psutil.process_iter(["name"])):
        return False
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        with contextlib.suppress(OSError):
            brave = winreg.QueryValue(root, _BRAVE)
            explorer = Path(os.environ["SYSTEMROOT"], "explorer.exe")
            subprocess.Popen([explorer, brave.strip('"')])  # noqa: S603
            return True
    return False
