"""Which files the assistant may touch, and how their names are shown to a model."""

from __future__ import annotations

import contextlib
import os
import winreg
from pathlib import Path, PureWindowsPath

from app.config import DEFAULT_FOLDER, folder_problem
from app.tools.registry import ToolError

_SHELL = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
_PERSONAL = ("Desktop", "Personal", "{374DE290-123F-4565-9164-39C4925E467B}", "My Pictures",
             "My Music", "My Video")  # fmt: skip


class Workspace:
    """The approved folders. Models see `Label/file.txt`, never the full path, because that
    contains the Windows user name."""

    def __init__(self, folders: list[str]) -> None:
        self.roots: dict[str, Path] = {}
        for folder in folders:
            path = Path(folder).expanduser()
            if folder == DEFAULT_FOLDER:
                path.mkdir(parents=True, exist_ok=True)
            # Checked again after following links: a folder may have been replaced by one.
            if not path.is_dir() or folder_problem(str(path.resolve())):
                continue
            if path.resolve() in self.roots.values():
                continue
            label, number = path.name, 2
            while label.lower() in (known.lower() for known in self.roots):
                label, number = f"{path.name}-{number}", number + 1
            self.roots[label] = path.resolve()

    def resolve(self, text: str) -> Path:
        """The real path behind a name written by a model. Follows links before checking."""
        text = text.strip().strip("\"'").replace("/", "\\")
        given = PureWindowsPath(text)
        if not self.roots:
            raise ToolError("The user has not approved any folder that exists.")
        if text.startswith("\\") or (given.drive and not given.is_absolute()):
            raise ToolError(self._refusal(text))
        parts = [part for part in given.parts if part != given.anchor]
        # A colon would address a hidden stream of a file; names like NUL are devices.
        if any(":" in part for part in parts) or given.is_reserved():
            raise ToolError(f"{text} is not a valid file name.")
        if given.is_absolute():
            path = Path(given)
        else:
            labels = {label.lower(): root for label, root in self.roots.items()}
            root = labels.get(parts[0].lower()) if parts else None
            path = root.joinpath(*parts[1:]) if root else self._first().joinpath(*parts)
        path = path.resolve()
        if not any(path.is_relative_to(root) for root in self.roots.values()):
            raise ToolError(self._refusal(text))
        return path

    def show(self, path: Path) -> str:
        for label, root in self.roots.items():
            if path.is_relative_to(root):
                return "/".join([label, *path.relative_to(root).parts])
        return path.name

    def contains(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.roots.values())

    def refuse_root(self, path: Path) -> None:
        if path in self.roots.values():
            raise ToolError("An approved folder itself cannot be moved or deleted.")

    def _first(self) -> Path:
        return next(iter(self.roots.values()))

    def _refusal(self, text: str) -> str:
        return f"{text} is outside the approved folders: {', '.join(self.roots)}."


def personal_folders() -> list[str]:
    """Desktop, Documents and the others, wherever Windows keeps them, such as in OneDrive."""
    found = []
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, _SHELL) as key:
        for name in _PERSONAL:
            with contextlib.suppress(OSError):
                found.append(os.path.expandvars(winreg.QueryValueEx(key, name)[0]))
    return found


def walk(folder: Path):
    """Every file below a folder, without following links out of it. os.walk alone would enter
    Windows junctions."""
    for current, folders, files in os.walk(folder):
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".") and not os.path.isjunction(os.path.join(current, name))
        ]
        for name in files:
            path = Path(current, name)
            if not path.is_symlink():
                yield path
