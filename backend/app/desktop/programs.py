"""Everything that is installed, from every place that Windows and game launchers know, and starting
it. Explorer does the starting, so a program is no part of this app and stays open without it."""

from __future__ import annotations

import ctypes
import difflib
import json
import os
import re
import time
import winreg
from collections.abc import Iterator
from ctypes import wintypes
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from app.desktop import uia, win32
from app.desktop.win32 import Window

CATALOGUE_SECONDS = 60


@dataclass(frozen=True)
class Program:
    """Something that can be started. `target` is what Explorer gets: an id of the Start menu, an
    address of a game launcher, or the path of a program."""

    name: str
    target: str
    source: str = "Start menu"
    exe: str = ""  # lower-case path of the program or script behind it, if known
    arguments: str = ""
    folder: str = ""  # lower-case, all windows of programs in it belong to this one
    game: bool = False

    @property
    def packaged(self) -> bool:
        return self.target.startswith("shell:") and not self.exe


def plain(name: str) -> str:
    """Names as people say them: without marks, signs and spaces."""
    name = re.sub(r"[™®©]|\((tm|r)\)", "", name, flags=re.IGNORECASE)
    return re.sub(r"[\W_]+", "", name).casefold()


def _path(text: str) -> str:
    """Parts of Windows itself, such as File Explorer, have an id instead of a path."""
    return "" if not text or "{" in text else os.path.normpath(text).lower()


# Where programs are listed. Each source may fail without spoiling the others. ---------------------


def _start_menu() -> Iterator[Program]:
    import comtypes.client

    shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
    items = shell.NameSpace("shell:AppsFolder").Items()
    for index in range(items.Count):
        item = items.Item(index)
        exe = item.ExtendedProperty("System.Link.TargetParsingPath") or ""
        package = item.ExtendedProperty("System.AppUserModel.PackageInstallPath") or ""
        if "://" in exe:
            yield Program(item.Name, exe)
            continue
        yield Program(
            item.Name,
            f"shell:AppsFolder\\{item.Path}",
            exe=_path(exe),
            arguments=item.ExtendedProperty("System.Link.Arguments") or "",
            folder=_path(package),
        )


def _desktop() -> Iterator[Program]:
    """Many games only have an icon on the desktop."""
    import comtypes.client

    shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    for place in ("Desktop", "AllUsersDesktop"):
        for path in Path(shell.SpecialFolders(place)).glob("*.*"):
            if path.suffix.lower() not in (".lnk", ".url"):
                continue
            link = shell.CreateShortcut(str(path))
            exe = link.TargetPath or ""
            name = re.sub(r"\s+-\s+(shortcut|copy)\b.*", "", path.stem, flags=re.IGNORECASE)
            if path.suffix.lower() == ".url":  # of a launcher. Others are bookmarks
                if not re.match(r"(https?|file):", exe, re.IGNORECASE):
                    yield Program(name, exe, "desktop")
            elif exe.lower().endswith((".exe", ".bat", ".cmd", ".com")):  # no private documents
                exe = os.path.normpath(exe).lower()
                yield Program(name, str(path), "desktop", exe, link.Arguments or "")


def _value(root: int, key: str, name: str) -> str:
    try:
        with winreg.OpenKey(root, key) as opened:
            return str(winreg.QueryValueEx(opened, name)[0])
    except OSError:
        return ""


def _keys(root: int, key: str) -> list[str]:
    try:
        with winreg.OpenKey(root, key) as opened:
            return [winreg.EnumKey(opened, i) for i in range(winreg.QueryInfoKey(opened)[0])]
    except OSError:
        return []


def _steam() -> Iterator[Program]:
    root = _value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
    if not root:
        return
    lists = Path(root, "steamapps", "libraryfolders.vdf").read_text("utf-8", "replace")
    for library in re.findall(r'"path"\s+"([^"]+)"', lists):
        apps = Path(library.replace("\\\\", "\\"), "steamapps")
        for manifest in apps.glob("appmanifest_*.acf"):
            found = dict(re.findall(r'"(\w+)"\s+"([^"]*)"', manifest.read_text("utf-8", "replace")))
            number = found.get("appid", "")
            if number.isdigit() and found.get("name") and number != "228980":  # shared libraries
                folder = str(apps / "common" / found.get("installdir", "?")).lower()
                target = f"steam://rungameid/{number}"
                yield Program(found["name"], target, "Steam", folder=folder, game=True)


def _epic() -> Iterator[Program]:
    data = Path(os.environ["PROGRAMDATA"], "Epic", "EpicGamesLauncher", "Data", "Manifests")
    for manifest in data.glob("*.item"):
        found = json.loads(manifest.read_text("utf-8", "replace"))
        parts = [found.get(name, "") for name in ("CatalogNamespace", "CatalogItemId", "AppName")]
        if not all(re.fullmatch(r"[\w.-]+", part) for part in parts):
            continue
        yield Program(
            found["DisplayName"],
            f"com.epicgames.launcher://apps/{'%3A'.join(parts)}?action=launch&silent=true",
            "Epic Games",
            folder=os.path.normpath(found.get("InstallLocation") or "?").lower(),
            game=True,
        )


def _gog() -> Iterator[Program]:
    root = r"SOFTWARE\WOW6432Node\GOG.com\Games"
    for key in _keys(winreg.HKEY_LOCAL_MACHINE, root):
        name, exe, folder = (
            _value(winreg.HKEY_LOCAL_MACHINE, rf"{root}\{key}", each)
            for each in ("gameName", "exe", "path")
        )
        if name and exe:
            exe = os.path.normpath(exe)
            yield Program(name, exe, "GOG", exe.lower(), folder=folder.lower(), game=True)


def _ubisoft() -> Iterator[Program]:
    root = r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"
    for key in _keys(winreg.HKEY_LOCAL_MACHINE, root):
        folder = _value(winreg.HKEY_LOCAL_MACHINE, rf"{root}\{key}", "InstallDir")
        if folder and key.isdigit():
            folder = os.path.normpath(folder)
            target = f"uplay://launch/{key}/0"
            yield Program(Path(folder).name, target, "Ubisoft", folder=folder.lower(), game=True)


def _recognised_games() -> Iterator[Program]:
    """Games that Windows itself noticed while they ran, wherever they are."""
    for exe in sorted(known_games()):
        if os.path.exists(exe) and Path(exe).stem not in ("java", "javaw"):
            yield Program(win32.app_name(exe), exe, "game", exe, game=True)


_GAMES = r"System\GameConfigStore\Children"


@lru_cache(maxsize=1)
def _known_games(_minute: int) -> frozenset[str]:
    found = (
        _value(winreg.HKEY_CURRENT_USER, rf"{_GAMES}\{key}", "MatchedExeFullPath").lower()
        for key in _keys(winreg.HKEY_CURRENT_USER, _GAMES)
    )
    return frozenset(filter(None, found))


def known_games() -> frozenset[str]:
    return _known_games(int(time.monotonic() // CATALOGUE_SECONDS))


# Folders in which launchers put games. Cheating protection may watch what happens to these.
_GAME_FOLDERS = re.compile(
    r"\\steamapps\\common\\|\\xboxgames\\|\\riot games\\(?!riot client)|\\epic games\\(?!launcher)|"
    r"\\gog games\\|\\gog galaxy\\games\\|\\ubisoft game launcher\\games\\|\\ea games\\|"
    r"\\origin games\\"
)


# Folders that hold many programs, so what lies in them says nothing about one of them.
_SHARED = {"program files", "program files (x86)", "programs", "local", "roaming", "appdata",
           "documents", "downloads", "desktop", "games", "users"}  # fmt: skip
_PROTECTIONS = ("easyanticheat", "easyanticheat_eos", "battleye", "gameguard", "punkbuster")


@lru_cache(maxsize=256)
def _has_protection(exe: str) -> bool:
    """Whether a protection against cheating is installed next to a program."""
    for folder in list(Path(exe).parents)[:3]:
        if len(folder.parts) < 3 or folder.name in _SHARED:
            break
        if any((folder / name).is_dir() for name in _PROTECTIONS):
            return True
    return False


def is_game_file(exe: str) -> bool:
    return bool(exe) and (
        exe in known_games() or bool(_GAME_FOLDERS.search(exe)) or _has_protection(exe)
    )


def is_game(window: Window) -> bool:
    return is_game_file(window.exe) or any(
        each.game and _is_in(window.exe, each.folder) for each in _catalogue[1]
    )


_SOURCES = (_steam, _epic, _gog, _ubisoft, _start_menu, _desktop, _recognised_games)
_catalogue: tuple[float, tuple[Program, ...]] = (0, ())


def catalogue() -> tuple[Program, ...]:
    """All programs, better known sources first. Runs on the worker thread, because of COM."""
    global _catalogue
    import comtypes

    if time.monotonic() < _catalogue[0]:
        return _catalogue[1]
    found: list[Program] = []
    for source in _SOURCES:
        try:
            found += source()
        except (OSError, ValueError, KeyError, AttributeError, comtypes.COMError):
            continue
    found = [replace(p, game=True) if is_game_file(p.exe) else p for p in found]
    if not found:
        raise uia.Gone("The list of installed programs could not be read.")
    _catalogue = (time.monotonic() + CATALOGUE_SECONDS, tuple(found))
    return _catalogue[1]


def known() -> tuple[Program, ...]:
    """What was found last, without looking again."""
    return _catalogue[1]


def matching(name: str, programs: tuple[Program, ...]) -> list[Program]:
    """The one program that is meant, or several to choose from. "War Thunder from Steam" only looks
    at that launcher."""
    if match := re.fullmatch(r"(.+?)\s+(?:from|on|in|via)\s+(.+)", name.strip(), re.IGNORECASE):
        source = plain(match[2])
        there = tuple(p for p in programs if plain(p.source).startswith(source[:4]))
        if found := matching(match[1], there):
            return found
    wanted = plain(name)
    if not wanted:
        return []
    found = [p for p in programs if plain(p.name) == wanted]
    if not found:
        words = name.casefold().split()
        found = [p for p in programs if all(word in p.name.casefold().split() for word in words)]
    if not found and len(wanted) > 2:
        found = [p for p in programs if wanted in plain(p.name)]
    if not found and len(wanted) > 1:  # "VS Code" is Visual Studio Code
        found = [p for p in programs if set(name.casefold().split()) <= short_forms(p.name)]
    if not found and len(wanted) > 2:
        found = [p for p in programs if p.exe and plain(Path(p.exe).stem) == wanted]
    if not found and len(wanted) > 4:  # an icon called Launcher in the folder of a game
        own = [p for p in programs if p.source in ("desktop", "game")]
        found = [p for p in own if wanted in plain(p.exe)]
    if len(found) > 1:  # "vlc" is the player itself, and not one of its entries for repairs
        exact = [p for p in found if plain(Path(p.exe).stem) == wanted and not p.arguments]
        shortest = min(exact, key=lambda p: len(p.name), default=None)
        found = [p for p in exact if p.name == shortest.name] if shortest else found
    unique: dict[str, Program] = {}
    for program in found:
        kept = unique.setdefault(plain(program.name), program)
        if kept is not program:  # the same thing in several places: put together what is known
            unique[plain(program.name)] = replace(
                kept,
                exe=kept.exe or ("" if kept.target.startswith("shell:") else program.exe),
                game=kept.game or program.game,
                folder=kept.folder or program.folder,
            )
    return list(unique.values())


@lru_cache(maxsize=2048)
def short_forms(name: str) -> frozenset[str]:
    """The words of a name, and the first letters of words that follow each other."""
    words = re.findall(r"\w+", name.casefold())
    return frozenset(words) | {
        "".join(word[0] for word in words[start:end])
        for start in range(len(words))
        for end in range(start + 2, len(words) + 1)
    }


_NOT_SPOKEN = re.compile(
    r"\b(uninstall|documentation|notes?|website|help|support|visit|readme|manual|new folder)\b",
    re.I,
)


def spoken_names(programs: tuple[Program, ...], open_now: list[str]) -> list[str]:
    """Names that the user may say, for the speech recognition. The ones used most come first."""
    likely = [*open_now, *(p.name for p in programs if p.game or p.source == "desktop")]
    names: dict[str, str] = {}
    for name in [*likely, *(p.name for p in programs)]:
        words = re.findall(r"[A-Za-z0-9]+", name)
        if _NOT_SPOKEN.search(name) or not 1 <= len(words) <= 4 or sum(map(len, words)) < 4:
            continue
        names.setdefault(" ".join(words).casefold(), " ".join(words))
        # "VS Code", but nobody says "Go War" for "God of War".
        if len(words) == 3 and all(word[0].isupper() for word in words):
            short = f"{words[0][0]}{words[1][0]} {words[2]}".strip()
            names.setdefault(short.casefold(), short)
    return list(names.values())


def similar(name: str, programs: tuple[Program, ...]) -> list[str]:
    """What sounds or looks like it, also in the short form that people say: "score" is close to
    "VS Code". The best comes first."""
    names: dict[str, str] = {}
    for program in programs:
        for form in [program.name, *spoken_names((program,), [])]:
            names.setdefault(plain(form), program.name)
    found = difflib.get_close_matches(plain(name), names, 8, 0.6)
    return list(dict.fromkeys(names[each] for each in found))[:5]


# Which windows belong to a program ----------------------------------------------------------------


def _is_in(exe: str, folder: str) -> bool:
    return bool(folder) and exe.startswith(folder.rstrip("\\") + "\\")


def _is_helper(program: Program, exe: str) -> bool:
    """steamwebhelper.exe below the folder of steam.exe shows the windows of Steam."""
    folder, name = os.path.split(program.exe)
    name = name.removesuffix(".exe")
    return (
        len(name) > 2
        and _is_in(exe, folder)
        and os.path.basename(exe).startswith(name)
        and not is_game_file(exe)
        and all(each.exe != exe for each in _catalogue[1])  # a program of its own
    )


def owns(program: Program, window: Window) -> bool:
    """Whether a window that was there before is certainly one of this program."""
    if not window.exe:
        return False
    if window.exe == program.exe or _is_in(window.exe, program.folder):
        return True
    if _is_helper(program, window.exe):
        return True
    return bool(plain(program.name)) and plain(window.app) == plain(program.name)


def may_own(program: Program, window: Window) -> bool:
    """The same for a window that appeared after the start. Some programs start another one."""
    if owns(program, window):
        return True
    name, app, title = plain(program.name), plain(window.app), window.title.casefold()
    windows = os.environ["SYSTEMROOT"].lower()
    folder = os.path.dirname(program.exe)
    return (
        (len(app) > 2 and (name in app or app in name))
        or title == program.name.casefold()
        or title.endswith(f"- {program.name.casefold()}")
        or (_is_in(window.exe, folder) and not program.exe.startswith(windows))
    )


# Starting -----------------------------------------------------------------------------------------


def shell_open(target: str, arguments: str = "", folder: str = "") -> None:
    """Asks Explorer to open something, as if the user had double-clicked it."""
    import comtypes.client
    from comtypes.client.dynamic import Dispatch

    module = comtypes.client.GetModule("shdocvw.dll")
    windows = comtypes.client.CreateObject(module.ShellWindows, interface=module.IShellWindows)
    _, desktop = windows.FindWindowSW(0, None, 8, 1)
    Dispatch(desktop).Document.Application.ShellExecute(target, arguments, folder, "open", 1)


# These are built on Chromium, which describes its window only if somebody asks or if it is started
# with this switch. Others may not know it.
_DESCRIBE = "--force-renderer-accessibility"
_DESCRIBES = {"code.exe"}
_DESCRIBES_PACKAGED = ("claude_",)


def start(program: Program) -> None:
    app_id = program.target.removeprefix("shell:AppsFolder\\")
    if os.path.basename(program.exe) in _DESCRIBES and not program.arguments:
        uia.checked(lambda: shell_open(program.exe, _DESCRIBE, os.path.dirname(program.exe)))
        return
    if program.packaged and app_id.lower().startswith(_DESCRIBES_PACKAGED):
        uia.checked(lambda: _activate(app_id, arguments=_DESCRIBE))
        return
    direct = not program.target.startswith("shell:") and program.target.lower() == program.exe
    # Games look for their files in the folder they start in.
    uia.checked(
        lambda: shell_open(program.target, "", os.path.dirname(program.exe) if direct else "")
    )


def open_with(program: Program, path: str) -> None:
    """Opens a file, a folder or an address in a certain program."""
    if program.packaged:
        uia.checked(lambda: _activate(program.target.removeprefix("shell:AppsFolder\\"), path))
    else:
        uia.checked(lambda: shell_open(program.exe, f'"{path}"', os.path.dirname(program.exe)))


def _activate(app_id: str, path: str = "", arguments: str = "") -> None:
    """Store apps are opened by their id and not by a path."""
    import comtypes.client
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IShellItem(IUnknown):
        _iid_ = GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")

    class IShellItemArray(IUnknown):
        _iid_ = GUID("{B63EA76D-1F85-456F-A19C-48159EFA858B}")

    number = ctypes.POINTER(wintypes.DWORD)
    items = ctypes.POINTER(IShellItemArray)

    class IApplicationActivationManager(IUnknown):
        _iid_ = GUID("{2E941141-7F97-4756-BA1D-9DECDE894A3D}")
        _methods_ = [  # noqa: RUF012
            COMMETHOD([], HRESULT, "ActivateApplication", (["in"], wintypes.LPCWSTR),
                      (["in"], wintypes.LPCWSTR), (["in"], ctypes.c_int), (["in"], number)),
            COMMETHOD([], HRESULT, "ActivateForFile", (["in"], wintypes.LPCWSTR),
                      (["in"], items), (["in"], wintypes.LPCWSTR), (["in"], number)),
        ]  # fmt: skip

    manager = comtypes.client.CreateObject(
        "{45BA127D-10A8-46EA-8AB7-56EA9078943C}", interface=IApplicationActivationManager
    )
    process = wintypes.DWORD()
    if not path:
        manager.ActivateApplication(app_id, arguments, 0, ctypes.byref(process))
        return
    shell32 = ctypes.OleDLL("shell32")
    item, array = ctypes.POINTER(IShellItem)(), items()
    shell32.SHCreateItemFromParsingName(
        path, None, ctypes.byref(IShellItem._iid_), ctypes.byref(item)
    )
    shell32.SHCreateShellItemArrayFromShellItem(
        item, ctypes.byref(IShellItemArray._iid_), ctypes.byref(array)
    )
    manager.ActivateForFile(app_id, array, "open", ctypes.byref(process))


@lru_cache(maxsize=256)
def is_console(exe: str) -> bool:
    """Whether it is a program for the command line, as most interpreters of scripts are."""
    try:
        with open(exe, "rb") as file:
            start = file.read(4096)
        header = int.from_bytes(start[0x3C:0x40], "little")
        return start[header + 0x5C : header + 0x5E] == b"\x03\x00"
    except OSError:
        return False


def program_for(suffix: str) -> str:
    """The program that Windows opens a type of file with, as a lower-case path."""
    size = wintypes.DWORD(1024)
    buffer = ctypes.create_unicode_buffer(size.value)
    failed = ctypes.windll.shlwapi.AssocQueryStringW(0, 2, suffix, None, buffer, ctypes.byref(size))
    return "" if failed else os.path.normpath(buffer.value).lower()
