"""Fewer pictures: direct ways into programs, text recognition on the laptop, and window events."""

import json
import subprocess
import sys
import time

import pytest
from PIL import Image, ImageDraw, ImageFont
from test_app_safety import Program as Pretended
from test_app_safety import desk, program, read  # noqa: F401
from test_apps import desk_number
from test_pc import PROGRAMS, pretend, user  # noqa: F401

from app.desktop import ocr, programs, win32
from app.desktop import session as desktop
from app.desktop.events import Changes
from app.desktop.programs import Program
from app.tools import direct

STEAM = Program("Steam", "shell:AppsFolder\\steam", exe="c:\\steam\\steam.exe")
CLAUDE = Program("Claude", "shell:AppsFolder\\Claude_x!Claude")
ALL = (*PROGRAMS, STEAM, CLAUDE)


@pytest.mark.parametrize(("what", "address"), [
    ("Steam downloads", "steam://open/downloads"),
    ("my downloads in Steam", "steam://open/downloads"),
    ("the Steam library", "steam://open/games"),
    ("War Thunder page in Steam", "steam://nav/games/details/236390"),
    ("the Steam page of War Thunder", "steam://nav/games/details/236390"),
    ("Claude new chat", "claude://claude.ai/new?surface=chat"),
    ("Brave settings", "c:\\brave\\brave.exe"),
])  # fmt: skip
def test_places_in_programs(what, address):
    assert direct.spot(what, ALL).address == address


@pytest.mark.parametrize("what", [
    "Steam", "War Thunder", "War Thunder from Steam", "Claude", "Downloads", "Spotify", "Brave",
    "Counter-Strike page in Steam", "Claude settings", "https://steam.com/downloads",
])  # fmt: skip
def test_everything_else_is_opened_as_before(what):
    assert direct.spot(what, ALL) is None


def test_a_program_that_is_missing_has_no_places():
    assert direct.spot("Steam downloads", PROGRAMS) is None


@pytest.mark.parametrize(("what", "found"), [
    ("runner.py:120", ("runner.py", 120, 1)), ("app/chat.py line 7", ("app/chat.py", 7, 1)),
    ("a.py:3:9", ("a.py", 3, 9)), ("Chapter:3", None), ("notes.txt", None),
])  # fmt: skip
def test_lines_of_files(what, found):
    assert direct.line_of(what) == found


async def test_a_place_is_opened_with_the_link_of_the_program(user, pretend, monkeypatch):  # noqa: F811
    monkeypatch.setattr(programs, "catalogue", lambda: ALL)
    pretend.window(5, "c:\\steam\\steam.exe", "Steam")
    result = await user.use("open", what="Steam downloads")
    assert ("shell_open", "steam://open/downloads") in pretend.log
    assert "told to show downloads" in result.text
    assert not user.asked


async def test_a_line_opens_in_the_editor(user, pretend, monkeypatch):  # noqa: F811
    from app.tools import pc

    file = pretend.downloads / "my file.py"
    file.write_text("x")
    monkeypatch.setattr(pc, "_path", lambda workspace, text: file if "my file" in text else None)
    await user.use("open", what="Downloads/my file.py:12")
    [address] = [entry[1] for entry in pretend.log if entry[0] == "shell_open"]
    assert address.startswith("vscode://file/")
    assert address.endswith("my%20file.py:12:1")


# Starting so that the window is described ---------------------------------------------------------


def test_programs_are_started_so_that_they_describe_their_window(monkeypatch):
    log = []
    monkeypatch.setattr(programs.uia, "checked", lambda work: work())
    monkeypatch.setattr(programs, "shell_open", lambda *given: log.append(given))
    monkeypatch.setattr(programs, "_activate", lambda *a, **k: log.append((*a, k)))
    programs.start(Program("Visual Studio Code", "shell:AppsFolder\\x", exe="c:\\vs\\code.exe"))
    programs.start(CLAUDE)
    programs.start(STEAM)
    switch = "--force-renderer-accessibility"
    assert log == [
        ("c:\\vs\\code.exe", switch, "c:\\vs"),
        ("Claude_x!Claude", {"arguments": switch}),
        ("shell:AppsFolder\\steam", "", ""),
    ]


# Spotify ------------------------------------------------------------------------------------------

TRACK, ALBUM = "spotify:track:4iV5W9uYEdYUVa79Axb7Rh", "spotify:album:1iV5W9uYEdYUVa79Axb7Rh"


def test_results_are_found_in_any_form():
    data = {"tracks": {"items": [{"uri": TRACK, "name": "Yellow"}]}, "x": [{"uri": ALBUM}]}
    assert direct.results(json.dumps(data), "track") == [(TRACK, "Yellow")]
    assert direct.results(f"Yellow  Coldplay {TRACK}\nother", "track") == [
        (TRACK, "Yellow Coldplay")
    ]
    assert direct.results(json.dumps(data), "artist") == []


async def test_music_is_found_played_and_checked(user, monkeypatch):  # noqa: F811
    log = []

    async def command(*arguments):
        log.append(arguments)
        answers = {"search": json.dumps([{"uri": TRACK, "name": "Yellow"}]),
                   "now-playing": "Yellow by Coldplay"}  # fmt: skip
        return answers.get(arguments[0], "")

    async def at_once(_seconds):
        pass

    monkeypatch.setattr(direct, "_spotify", command)
    monkeypatch.setattr(direct.asyncio, "sleep", at_once)
    result = await user.use("spotify", do="play", what="yellow coldplay")
    assert [entry[0] for entry in log] == ["search", "play", "now-playing"]
    assert log[1] == ("play", TRACK)
    assert "it plays now: Yellow by Coldplay" in result.text
    assert not (await user.use("spotify", do="play", what="--device x")).ok


async def test_an_old_spotify_is_told_plainly(user, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    result = await user.use("spotify", do="pause")
    assert not result.ok
    assert "cannot be controlled directly" in result.text


# Text in pictures ---------------------------------------------------------------------------------


def drawn(*texts):
    image = Image.new("RGB", (900, 500), "#1e1e1e")
    draw = ImageDraw.Draw(image)
    for text, place in texts:
        draw.text(place, text, "#dddddd", font=ImageFont.truetype("segoeui.ttf", 16))
    return image


def test_text_is_recognised_with_its_place():
    try:
        lines = ocr.read(drawn(("Search for apps", (400, 60)), ("Install update", (60, 300))))
    except ocr.NoRecognition:
        pytest.skip("this Windows has no text recognition")
    assert [line.text for line in lines] == ["Search for apps", "Install update"]
    x, y = lines[1].middle
    assert 60 < x < 180 and 295 < y < 330


@pytest.fixture
def silent(program, monkeypatch):  # noqa: F811
    """A program that describes nothing, with a picture of what it shows."""
    monkeypatch.setattr(win32, "area", lambda handle: (100, 100, 1000, 600))
    image = drawn(("Start scan", (60, 60)), ("secret123", (60, 200)))
    monkeypatch.setattr(win32, "picture", lambda window: (image.copy(), (100, 100)))
    return program


async def test_a_window_that_says_nothing_is_read_from_its_picture(desk, silent):  # noqa: F811
    text = await read(desk)
    assert "“Start scan”" in text
    assert "with positions for click_at" in text
    assert desk.session._desktop.pictures[silent.window.handle] == 1.0


async def test_only_what_was_asked_for_is_listed(desk, silent):  # noqa: F811
    result = await desk.use("read_window", window="Contacts", contains="scan")
    assert "“Start scan”" in result.text
    assert "secret123" not in result.text


async def test_a_password_in_the_picture_is_covered(desk, silent, monkeypatch):  # noqa: F811
    silent.parts = [("field", "Password", None, {"password": True, "read_only": False})]
    monkeypatch.setattr(desktop.uia, "area", lambda node: (150, 290, 400, 340))
    text = await read(desk)
    assert "“Start scan”" in text
    assert "secret123" not in text
    result = await desk.use("read_window", window="Contacts", contains="secret")
    assert "secret123" not in result.text  # also if the field itself is not listed


async def test_a_window_that_describes_itself_needs_no_picture(desk, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win32, "picture", lambda window: pytest.fail("no picture is needed"))
    program.parts = [("button", f"Button {n}", None) for n in range(8)]
    assert "Button 7" in await read(desk)


async def test_a_program_that_wakes_up_is_given_a_moment(desk, silent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win32, "window_class", lambda window: "Chrome_WidgetWin_1")
    monkeypatch.setattr(win32, "picture", lambda window: pytest.fail("no picture is needed"))
    real, asked = desktop.uia.read, []

    def later(handle):
        asked.append(handle)
        if len(asked) == 2:
            silent.parts = [("button", f"Chat {n}", None) for n in range(8)]
        return real(handle)

    monkeypatch.setattr(desktop.uia, "read", later)
    assert "Chat 7" in await read(desk)


# Events -------------------------------------------------------------------------------------------

HIDDEN = """import ctypes, sys, time
sys.stdin.readline()
u = ctypes.windll.user32
u.CreateWindowExW.restype = ctypes.c_void_p
u.CreateWindowExW(0, "STATIC", "hidden", 0, 0, 0, 1, 1, None, None, None, None)
time.sleep(1)
"""  # never visible


def test_a_new_window_is_told_at_once():
    process = subprocess.Popen([sys._base_executable, "-c", HIDDEN], stdin=subprocess.PIPE,
                               creationflags=subprocess.CREATE_NO_WINDOW)  # fmt: skip
    try:
        with Changes(process.pid) as changes:
            assert changes.listens
            assert not changes.wait(0.2)
            process.stdin.write(b"\n")
            process.stdin.close()
            started = time.monotonic()
            assert changes.wait(5)
            assert time.monotonic() - started < 3
    finally:
        process.kill()
        process.wait()


def test_the_listener_ends():
    with Changes() as changes:
        thread = changes._thread
        assert thread.is_alive()
    assert not thread.is_alive()


async def test_nothing_is_read_again_while_nothing_happens(desk, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(desktop.Changes, "wait", lambda self, s, q=0: bool(time.sleep(s)))
    program.parts = [("button", "Quiet", lambda: None)]
    reads, real = [], desktop.uia.read
    monkeypatch.setattr(desktop.uia, "read", lambda handle: (reads.append(1), real(handle))[1])
    number = desk_number(await read(desk), "Quiet")
    reads.clear()
    result = await desk.use("click", label="Quiet", control=number)
    assert "Nothing visible changed" in result.text
    assert len(reads) <= 6  # it was about twelve before


assert Pretended  # the made-up program that the fixtures use
