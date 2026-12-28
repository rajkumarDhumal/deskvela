"""What she is told about the user's screen, and what she never sees of it."""

import asyncio
import dataclasses

import pytest
from test_apps import Desk, practice, program  # noqa: F401

from app.desktop import sight, uia, win32
from app.desktop.screens import Screen
from app.desktop.sight import Shown, View, uncovered
from app.desktop.win32 import Window
from app.tools import sight as shared
from app.tools.levels import verdict
from app.tools.registry import Action
from app.tools.runner import TOOLS

LAPTOP = Screen(1, "", True, True, (0, 0, 1000, 800), (0, 0, 1000, 760))
MONITOR = Screen(2, "LG", False, False, (1000, 0, 3000, 1000), (1000, 0, 3000, 960))


def window(number, app, title, exe=None):
    exe = rf"c:\x\{app.lower()}.exe" if exe is None else exe
    return Window(number, title, 900 + number, exe, app)


CODE = window(1, "Code", "chat.py - ai_ass")
VAULT = window(2, "Bitwarden", "My bank login")
BRAVE = window(3, "Brave", "Inbox (3) - Brave")


@pytest.fixture
def look(monkeypatch):
    monkeypatch.setattr(sight, "under", lambda point: "button “Run”")
    monkeypatch.setattr(sight, "selected", lambda: (901, "def broken():"))
    monkeypatch.setattr(win32, "front_window", lambda: CODE)
    monkeypatch.setattr(win32, "window_class", lambda window: "")

    def told(*shown, pages=None, full=True, pointer=(10, 10)):
        placed = [Shown(w, screen.area, screen, part) for w, screen, part in shown]
        view = View([LAPTOP, MONITOR], placed, pointer)
        return shared.described(view, pages or {}, full)

    return told


def test_a_covered_window_is_not_visible():
    screens = [LAPTOP.area]
    assert uncovered((0, 0, 500, 500), [], screens) == 1
    assert uncovered((0, 0, 500, 500), [(0, 0, 500, 250)], screens) == 0.5
    assert uncovered((0, 0, 500, 500), [(0, 0, 900, 700)], screens) == 0
    assert uncovered((-500, 0, 500, 500), [], screens) == 0.5  # half of it is off the screen


def test_says_what_is_where_and_what_this_can_mean(look):
    text = look((CODE, LAPTOP, 1), (BRAVE, MONITOR, 1), pages={3: {"title": "Luna", "site": "x.y"}})
    assert "In front: Code, “chat.py - ai_ass”" in text
    assert "On the laptop screen: Code" in text
    assert "On the monitor LG: Brave, “Luna” on x.y" in text
    assert "The mouse is on: button “Run” in Code" in text
    assert "Selected in Code: “def broken():”" in text


def test_what_is_hardly_visible_is_left_out(look):
    assert "Brave" not in look((CODE, LAPTOP, 1), (BRAVE, LAPTOP, 0.05))
    assert "no window" in look()


def test_never_tells_what_is_only_for_the_user(look, monkeypatch):
    # The browser did not say what the page is: a private window, or one for signing in.
    text = look((VAULT, LAPTOP, 1), (BRAVE, MONITOR, 1))
    assert "Bitwarden" in text and "bank" not in text
    assert "Inbox" not in text
    assert "The mouse is" not in text
    monkeypatch.setattr(win32, "front_window", lambda: dataclasses.replace(VAULT, pid=901))
    assert "Selected" not in look((VAULT, LAPTOP, 1))


def test_below_full_access_only_the_programs_are_named(look):
    text = look((CODE, LAPTOP, 1), full=False)
    assert "Code" in text and "chat.py" not in text and "Selected" not in text


def test_a_title_cannot_break_out_of_its_line(look):
    text = look((window(5, "Code", "a\u202eb" + "x" * 500), LAPTOP, 1))
    assert "\u202e" not in text and len(text) < 700


def test_a_slow_program_does_not_hold_up_the_message(monkeypatch):
    async def never(work):
        await asyncio.sleep(5)

    monkeypatch.setattr(uia, "on_worker", never)
    monkeypatch.setattr(shared, "LOOK_SECONDS", 0.05)
    assert asyncio.run(shared.glance(None, True)) == ""


def test_looking_and_pointing_change_nothing_so_nobody_is_asked():
    for name in ("look_at_screen", "show_on_screen"):
        for level in ("look", "everyday", "full"):
            assert verdict(TOOLS[name], Action("x", None), level) == "do"


def test_hidden_windows_are_black_in_the_picture(monkeypatch):
    from PIL import Image

    white = lambda bbox, all_screens: Image.new("RGB", (1000, 800), "white")  # noqa: E731
    monkeypatch.setattr(sight.ImageGrab, "grab", white)
    image = sight.picture(LAPTOP, [(100, 100, 400, 400), (900, 700, 1500, 1200)], (500, 500))
    assert image.getpixel((300, 300)) == image.getpixel((999, 799)) == (0, 0, 0)
    assert image.getpixel((600, 600)) == (255, 255, 255)
    assert image.getpixel((484, 500)) == (255, 0, 0)  # around the mouse


async def test_points_at_a_real_control_without_clicking(practice, tmp_path):  # noqa: F811
    desk = Desk(tmp_path, cloud=True)
    desk.settings.tools.level = "full"
    shown = []
    desk.session._emit = shown.append
    text = (await desk.use("read_window", window="Practice Window")).text
    line = next(line for line in text.splitlines() if "button" in line and "[" in line)
    number = int(line[line.index("[") + 1 : line.index("]")])
    result = await desk.use("show_on_screen", what="the button", number=number)
    assert result.ok and "Nothing was clicked" in result.text
    left, top, right, bottom = shown[-1]["area"]
    assert right > left and bottom > top
    assert practice.read_text() == ""
    refused = await desk.use("show_on_screen", what="x", x=5, y=5)
    assert "look_at_screen first" in refused.text
