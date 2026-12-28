"""The tools themselves: what they can reach and what they do."""

import asyncio
import os
import subprocess
import time

import psutil
import pytest

from app import config
from app.config import ToolSettings, folder_problem
from app.desktop.session import DesktopSession
from app.tools import files, terminal
from app.tools.paths import Workspace
from app.tools.registry import Context, ToolError, visible
from app.tools.runner import TOOLS


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Work"
    (root / "Reports").mkdir(parents=True)
    (root / "notes.txt").write_text("one\ntwo\nthree\n", "utf-8")
    (tmp_path / "secret.txt").write_text("private", "utf-8")
    return root


@pytest.fixture
def use(folder):
    context = Context(
        Workspace([str(folder)]), 2000, DesktopSession(), None, None, None, "", "", None
    )

    def call(tool_name, /, **arguments):
        tool = TOOLS[tool_name]
        return tool.prepare(context, tool.arguments(**arguments))

    return call


@pytest.fixture
def bin(monkeypatch, tmp_path):
    """Stands in for the Recycle Bin."""
    trashed = []

    def trash(path):
        trashed.append(path.name)
        os.replace(path, tmp_path / f"trash-{len(trashed)}")

    monkeypatch.setattr(files, "send2trash", trash)
    return trashed


@pytest.mark.parametrize(
    "path",
    ["../secret.txt", "Work/../../secret.txt", "Reports/../../secret.txt", "C:/Windows/win.ini",
     "C:notes.txt", "\\\\server\\share\\x", "//server/share", "\\\\?\\C:\\Windows\\win.ini",
     "\\Windows\\win.ini", "notes.txt:hidden", "NUL", "Work/CON"],
)  # fmt: skip
def test_nothing_outside_the_folder_can_be_named(folder, path):
    with pytest.raises(ToolError):
        Workspace([str(folder)]).resolve(path)


@pytest.mark.parametrize(
    "path", ["notes.txt", "Work/notes.txt", "work\\NOTES.TXT", '"./notes.txt"']
)
def test_ways_to_name_a_file(folder, path):
    space = Workspace([str(folder)])
    assert space.resolve(path).samefile(folder / "notes.txt")
    assert space.resolve(str(folder / "notes.txt")) == folder / "notes.txt"


@pytest.fixture
def junction(folder, tmp_path):
    outside = tmp_path / "Outside"
    outside.mkdir()
    (outside / "private.txt").write_text("private", "utf-8")
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(folder / "link"), str(outside)], check=True,
        capture_output=True,
    )  # fmt: skip


async def test_a_junction_out_of_the_folder_is_not_followed(junction, use):
    with pytest.raises(ToolError, match="outside"):
        use("read_file", path="link/private.txt")
    with pytest.raises(ToolError, match="outside"):
        use("write_file", path="link/new.txt", content="x")
    assert "private.txt" not in await use("find_files", name="*.txt").run()


def test_models_never_see_the_full_path(folder):
    space = Workspace([str(folder), str(folder / "Reports"), str(folder.parent / "missing")])
    assert list(space.roots) == ["Work", "Reports"]
    assert space.show(folder / "notes.txt") == "Work/notes.txt"
    with pytest.raises(ToolError) as refused:
        space.resolve("../x")
    assert str(folder.parent) not in str(refused.value)


def test_dangerous_folders_cannot_be_approved(monkeypatch, tmp_path, home):
    monkeypatch.undo()  # the real list of protected folders
    monkeypatch.setenv("USERPROFILE", "C:\\Users\\someone")
    monkeypatch.setenv("APPDATA", "C:\\Users\\someone\\AppData\\Roaming")
    for bad in ["C:\\", "C:\\Users", "C:\\Users\\someone", "~", "~/.ssh", "~/AppData",
                "C:\\Windows",
                "C:\\Program Files\\x", "\\\\server\\share", "relative", "~/Documents/../.ssh",
                "~/AppData/Roaming/../Roaming/x",
                str(config.PROJECT_ROOT / "backend")]:  # fmt: skip
        assert folder_problem(bad), bad
        with pytest.raises(ValueError, match="."):
            ToolSettings(folders=[bad])
    assert folder_problem("~/Documents/PersonalAI") is None
    assert folder_problem("D:\\Work") is None


async def test_looking_around(use, folder):
    os.utime(folder / "notes.txt", (1, 1))
    (folder / "Reports" / "march report.md").write_text("Sales rose", "utf-8")
    listing = await use("list_folder").run()
    assert listing.splitlines()[1].startswith("Reports/")
    assert "notes.txt  (" in listing
    found = await use("find_files").run()
    assert found.index("march report") < found.index("notes.txt")  # newest first
    assert "1 files found" in await use("find_files", contains="SALES").run()
    assert "No files" in await use("find_files", name="*.pdf").run()


async def test_reading(use, folder):
    assert await use("read_file", path="notes.txt").run() == "one\ntwo\nthree"
    assert await use("read_file", path="notes.txt", start_line=3).run() == (
        "[Lines 3-3 of 3.]\nthree\n[The file ends here.]"
    )
    (folder / "long.txt").write_text("\n".join(f"line {i}" for i in range(1, 1000)), "utf-8")
    part = await use("read_file", path="long.txt").run()
    assert "Continue with start_line=" in part
    assert len(part) < 2200
    (folder / "photo.jpg").write_bytes(b"\xff\xd8\0\0")
    with pytest.raises(ToolError, match="not a text file"):
        await use("read_file", path="photo.jpg").run()
    (folder / "old.txt").write_bytes("café".encode("cp1252"))
    assert await use("read_file", path="old.txt").run() == "café"


async def test_writing_shows_the_change_and_keeps_the_old_version(use, folder, bin):
    action = use("write_file", path="New/todo.txt", content="milk\n")
    assert action.summary == "Create Work/New/todo.txt"
    assert not (folder / "New").exists()  # nothing happens before it runs
    await action.run()
    assert (folder / "New" / "todo.txt").read_text() == "milk\n"

    (folder / "notes.txt").write_bytes(b"one\r\ntwo\r\n")
    action = use("edit_file", path="notes.txt", old_text="two", new_text="2")
    assert "-two\n+2" in action.detail
    await action.run()
    assert (folder / "notes.txt").read_bytes() == b"one\r\n2\r\n"
    assert bin == ["notes.txt"]
    with pytest.raises(ToolError, match="0 times"):
        use("edit_file", path="notes.txt", old_text="two", new_text="2")
    assert not list(folder.rglob("*.tmp"))


async def test_moving_never_overwrites(use, folder):
    assert (
        "Reports/notes.txt"
        in await use("move_file", source="notes.txt", destination="Reports").run()
    )
    (folder / "notes.txt").write_text("new")
    with pytest.raises(ToolError, match="already exists"):
        use("move_file", source="notes.txt", destination="Reports")
    await use("move_file", source="notes.txt", destination="Archive/2026").run()
    assert (folder / "Archive" / "2026" / "notes.txt").read_text() == "new"
    with pytest.raises(ToolError, match="into itself"):
        use("move_file", source="Archive", destination="Archive/2026")
    for name, arguments in [("move_file", {"source": "Work", "destination": "x"}),
                            ("delete_file", {"path": "Work"}),
                            ("delete_file", {"path": "."})]:  # fmt: skip
        with pytest.raises(ToolError, match="itself"):
            use(name, **arguments)


async def test_deleting_lists_what_is_inside(use, folder, bin):
    (folder / "Reports" / "a.txt").write_text("a")
    action = use("delete_file", path="Reports")
    assert "1 files" in action.detail
    assert "Work/Reports/a.txt" in action.detail
    await action.run()
    assert not (folder / "Reports").exists()
    assert bin == ["Reports"]


def test_a_command_is_named_in_the_log(use):
    assert use("run_command", command="Get-Date").summary == "Run in Work: Get-Date"
    assert use("run_command", command="a\nb").summary == "Run in Work: a…"


def test_hidden_characters_are_shown(use):
    assert visible("a\u202eb\x1b[0m") == "a⟨U+202E⟩b⟨U+001B⟩[0m"
    assert "U+200B" in use("run_command", command="echo a\u200b").detail


async def test_commands_run_in_the_folder_without_secrets(use, folder, monkeypatch):
    monkeypatch.setenv("PAI_TOKEN", "launch-token")
    command = 'Write-Output "é $(Split-Path -Leaf (Get-Location)) [$env:PAI_TOKEN]"'
    assert await use("run_command", command=command).run() == "é Work []"
    with pytest.raises(ToolError, match="exit code 3"):
        await use("run_command", command="exit 3").run()


@pytest.mark.parametrize(
    ("command", "warning"),
    [("Remove-Item x", "deletes"), ("Start-Process x -Verb RunAs", "settings"),
     ("iwr https://x.test", "internet")],
)  # fmt: skip
def test_risky_commands_carry_a_warning(use, command, warning):
    assert any(warning in note for note in use("run_command", command=command).notes)
    assert len(use("run_command", command="Get-Date").notes) == 1


async def test_a_command_that_takes_too_long_is_ended_with_its_children(use, monkeypatch):
    monkeypatch.setattr(terminal, "MINUTE", 1)  # so two minutes are two seconds
    before = set(psutil.pids())
    started = time.monotonic()
    with pytest.raises(ToolError, match="stopped after"):
        await use("run_command", command="ping -n 60 127.0.0.1").run()
    assert time.monotonic() - started < 6
    await asyncio.sleep(0.2)
    names = [p.info for p in psutil.process_iter(["pid", "name"]) if p.info["pid"] not in before]
    assert not [n for n in names if (n["name"] or "").lower() == "ping.exe"]
