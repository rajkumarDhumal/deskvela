"""Brightness, common Windows settings, known folders, and turning the laptop off."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
import subprocess
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Any, Literal

from app.desktop.screens import Screen
from app.desktop.uia import checked
from app.desktop.win32 import HANDLE, InputRefused, declare, user32

Power = Literal["lock", "sleep", "sign_out", "restart", "shut_down"]
dxva2 = ctypes.WinDLL("dxva2")


class _PhysicalMonitor(ctypes.Structure):
    _fields_ = [("handle", HANDLE), ("name", wintypes.WCHAR * 128)]


_number = ctypes.POINTER(wintypes.DWORD)
for _name, *_arguments in [
    ("GetNumberOfPhysicalMonitorsFromHMONITOR", HANDLE, _number),
    ("GetPhysicalMonitorsFromHMONITOR", HANDLE, wintypes.DWORD, ctypes.POINTER(_PhysicalMonitor)),
    ("GetMonitorBrightness", HANDLE, _number, _number, _number),
    ("SetMonitorBrightness", HANDLE, wintypes.DWORD),
    ("DestroyPhysicalMonitors", wintypes.DWORD, ctypes.POINTER(_PhysicalMonitor)),
]:
    declare(dxva2, _name, wintypes.BOOL, *_arguments)


# Brightness ---------------------------------------------------------------------------------------


def _panels(kind: str) -> list[Any]:
    import comtypes.client

    service = comtypes.client.CoGetObject(r"winmgmts:\\.\root\wmi", dynamic=True)
    return list(service.ExecQuery(f"SELECT * FROM {kind}"))  # noqa: S608


@contextlib.contextmanager
def _monitor(screen: Screen):
    count = wintypes.DWORD()
    dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(screen.handle, ctypes.byref(count))
    monitors = (_PhysicalMonitor * max(count.value, 1))()
    if not count.value or not dxva2.GetPhysicalMonitorsFromHMONITOR(
        screen.handle, count.value, monitors
    ):
        raise InputRefused(f"The brightness of {screen.title} cannot be reached.")
    try:
        yield monitors[0].handle
    finally:
        dxva2.DestroyPhysicalMonitors(count.value, monitors)


def _range(handle: int, screen: Screen) -> tuple[int, int, int]:
    low, now, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    if (
        not dxva2.GetMonitorBrightness(handle, *map(ctypes.byref, (low, now, high)))
        or high.value <= low.value
    ):
        raise InputRefused(
            f"{screen.title.capitalize()} does not let Windows change its brightness. "
            "Use the buttons on it."
        )
    return low.value, now.value, high.value


def brightness(screen: Screen) -> int:
    """In percent."""
    if screen.built_in:
        panels = checked(
            lambda: [
                p.Properties_("CurrentBrightness").Value for p in _panels("WmiMonitorBrightness")
            ]
        )
        if not panels:
            raise InputRefused("The brightness of the laptop screen cannot be reached.")
        return panels[0]
    with _monitor(screen) as handle:
        low, now, high = _range(handle, screen)
        return round((now - low) * 100 / (high - low))


def set_brightness(screen: Screen, percent: int) -> None:
    if screen.built_in:

        def change() -> None:
            for panel in _panels("WmiMonitorBrightnessMethods"):
                given = panel.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
                given.Properties_("Timeout").Value = 1
                given.Properties_("Brightness").Value = percent
                panel.ExecMethod_("WmiSetBrightness", given)

        checked(change)
        return
    with _monitor(screen) as handle:
        low, _, high = _range(handle, screen)
        if not dxva2.SetMonitorBrightness(handle, low + round((high - low) * percent / 100)):
            raise InputRefused(f"{screen.title.capitalize()} did not accept this.")


# Settings -----------------------------------------------------------------------------------------

_COLOURS = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_COLOUR_VALUES = ("AppsUseLightTheme", "SystemUsesLightTheme")


def is_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _COLOURS) as key:
            return winreg.QueryValueEx(key, _COLOUR_VALUES[0])[0] == 0
    except OSError:
        return False


def set_dark(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _COLOURS, 0, winreg.KEY_SET_VALUE) as key:
        for name in _COLOUR_VALUES:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if on else 1)
    # Tells all programs, but does not wait long for one that hangs.
    changed, answer = ctypes.create_unicode_buffer("ImmersiveColorSet"), ctypes.c_size_t()
    user32.SendMessageTimeoutW(
        0xFFFF, 0x001A, 0, ctypes.addressof(changed), 2, 500, ctypes.byref(answer)
    )


async def _radio(name: Literal["bluetooth", "wifi"]) -> Any:
    from winrt.windows.devices.radios import Radio, RadioKind

    kind = {"bluetooth": RadioKind.BLUETOOTH, "wifi": RadioKind.WI_FI}[name]
    radio = next((r for r in await Radio.get_radios_async() if r.kind == kind), None)
    if radio is None:
        raise InputRefused("This laptop has none, or it is switched off by a key or in the BIOS.")
    return radio


async def is_radio_on(name: Literal["bluetooth", "wifi"]) -> bool:
    from winrt.windows.devices.radios import RadioState

    return (await _radio(name)).state == RadioState.ON


async def set_radio(name: Literal["bluetooth", "wifi"], on: bool) -> None:
    from winrt.windows.devices.radios import Radio, RadioAccessStatus, RadioState

    if await Radio.request_access_async() != RadioAccessStatus.ALLOWED:
        raise InputRefused("Windows does not let this app switch it.")
    radio, wanted = await _radio(name), RadioState.ON if on else RadioState.OFF
    if await radio.set_state_async(wanted) != RadioAccessStatus.ALLOWED:
        raise InputRefused("Windows refused.")
    for _ in range(30):
        if (await _radio(name)).state == wanted:
            return
        await asyncio.sleep(0.1)
    raise InputRefused("Windows accepted it, but nothing changed.")


# Pages of the Windows settings. Opening one changes nothing.
SETTINGS_PAGES = {
    "home": "", "accounts": "yourinfo", "activation": "activation", "apps": "appsfeatures",
    "background": "personalization-background", "battery": "batterysaver", "bluetooth": "bluetooth",
    "camera privacy": "privacy-webcam", "clipboard": "clipboard", "colors": "colors",
    "date and time": "dateandtime", "default apps": "defaultapps", "display": "display",
    "do not disturb": "notifications", "focus": "focus", "game mode": "gaming-gamemode",
    "keyboard": "easeofaccess-keyboard", "language": "regionlanguage", "lock screen": "lockscreen",
    "microphone privacy": "privacy-microphone", "mouse": "mousetouchpad",
    "multitasking": "multitasking", "network": "network", "night light": "nightlight",
    "notifications": "notifications", "personalization": "personalization", "power": "powersleep",
    "printers": "printers", "privacy": "privacy", "sound": "sound", "startup apps": "startupapps",
    "storage": "storagesense", "taskbar": "taskbar", "themes": "themes", "touchpad":
    "devices-touchpad", "volume mixer": "apps-volume", "vpn": "network-vpn", "wifi": "network-wifi",
    "windows update": "windowsupdate",
}  # fmt: skip


# Folders ------------------------------------------------------------------------------------------

_FOLDER_IDS = {
    "desktop": "Desktop", "documents": "Personal", "pictures": "My Pictures", "music": "My Music",
    "videos": "My Video", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
}  # fmt: skip


def known_folders() -> dict[str, Path]:
    """The user's own folders by the names people use, also if OneDrive or the user moved them."""
    found = {}
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    for name, value in _FOLDER_IDS.items():
        path = Path.home() / name.capitalize()
        with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            path = Path(os.path.expandvars(winreg.QueryValueEx(opened, value)[0]))
        if path.is_dir():
            found[name] = path
    return found


# Power --------------------------------------------------------------------------------------------


def power(what: Power) -> None:
    """Never by force: a program with unsaved work can still hold up Windows and ask."""
    if what == "lock":
        done = user32.LockWorkStation()
    elif what == "sleep":
        done = ctypes.WinDLL("powrprof").SetSuspendState(False, False, False)
    else:
        switches = {
            "sign_out": ["/l"],
            "restart": ["/r", "/t", "0"],
            "shut_down": ["/s", "/t", "0"],
        }
        program = Path(os.environ["SYSTEMROOT"], "System32", "shutdown.exe")
        done = not subprocess.run(  # noqa: S603
            [program, *switches[what]], creationflags=subprocess.CREATE_NO_WINDOW, timeout=20
        ).returncode
    if not done:
        raise InputRefused("Windows refused.")
