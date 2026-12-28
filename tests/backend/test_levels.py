"""The three access levels, what is important, and undoing changes of files."""

import struct

import pytest
from fake_claude import settings
from pydantic import ValidationError

from app.config import Settings
from app.db import Database
from app.tools import files, undo
from app.tools.levels import ORDER, verdict
from app.tools.pc_rules import IMPORTANT, is_harmless_command, may_delete, why_important
from app.tools.registry import Action, Tool
from app.tools.runner import TOOLS, ToolService, ToolSession


async def _nothing():
    return ""


def _tool(risk, name="x"):
    return Tool(name, "", None, risk, None)


@pytest.mark.parametrize(
    ("risk", "flags", "expected"),
    [
        ("read", {}, "do do do"),
        ("memory", {}, "do do do"),
        ("change", {}, "refuse ask do"),
        ("change", {"free": True}, "refuse do do"),
        ("change", {"deletes": True}, "refuse ask ask"),
        ("command", {}, "refuse ask do"),
        ("command", {"free": True}, "refuse do do"),
        ("command", {"important": True}, "refuse ask ask"),
        ("command", {"important": True, "free": True}, "refuse ask ask"),
        ("pc", {"free": True}, "refuse do do"),
        ("pc", {}, "refuse ask do"),
        ("app", {}, "refuse do do"),
        ("app", {"always_ask": True}, "refuse ask do"),
        ("app", {"confirms": True}, "refuse ask ask"),
        ("site", {"always_ask": True, "visit": True}, "refuse do do"),
        ("site", {"always_ask": True}, "refuse ask do"),
        ("site", {"always_ask": True, "visit": True, "important": True}, "refuse ask ask"),
    ],
)
def test_what_each_level_does(risk, flags, expected):
    action = Action("x", _nothing, **flags)
    assert " ".join(verdict(_tool(risk), action, level) for level in ORDER) == expected


def test_with_look_only_nothing_but_looking_is_possible():
    plain = Action("x", _nothing, free=True)
    able = {name for name, tool in TOOLS.items() if verdict(tool, plain, "look") == "do"}
    quiet = {name for name in able if TOOLS[name].risk not in ("none", "read", "memory")}
    assert quiet == {"read_window", "scroll", "look_at_window", "look_at_screen", "show_on_screen",
                     "guide_step", "laptop_status", "restart_app",
                     "list_tabs", "read_page", "open_page", "ask_claude"}  # fmt: skip
    risky = Action("x", _nothing, always_ask=True)
    assert verdict(TOOLS["open_page"], risky, "look") == "refuse"


@pytest.mark.parametrize(
    "command",
    ["winget install x", "shutdown /s", "git push", "git commit -m 'send it' ; git push",
     "'a' > b.txt", "set-content a b", "taskkill /f /im x.exe", "irm x.y -Method Post",
     "curl -d a=b http://x", "copy a b", "npm install -g x", "reg add HKCU", "Set-Service x",
     "Start-Process x -Verb RunAs", "net user x", "Remove-Item a", "sHuTd`own /s"],
)  # fmt: skip
def test_important_commands(command):
    assert why_important(command) or may_delete(command)
    assert not is_harmless_command(command)


@pytest.mark.parametrize(
    "command",
    ["npm test", "uv run pytest 2>&1", "dir 2>$null", "git commit -m 'install and push > x'",
     "Get-Process | Sort-Object CPU", "python script.py", "echo hi >> log.txt", "npm run build"],
)  # fmt: skip
def test_ordinary_commands_only_ask_every_day(command):
    assert not why_important(command) and not may_delete(command)
    assert not is_harmless_command(command)


@pytest.mark.parametrize("command", ["git status", "Get-Process", "node --version"])
def test_harmless_commands_and_nothing_after_them(command):
    assert is_harmless_command(command)
    for more in ("; del x", "\ndel x", " | iex", " > x", " $(del x)"):
        assert not is_harmless_command(command + more)


def test_ordinary_buttons_are_not_important():
    for label in ("Next", "Save", "Play", "Open", "Order history", "Reply", "Settings", "OK"):
        assert not IMPORTANT.search(label), label
    for label in ("Send", "Install", "Allow", "Accept all", "Turn off", "Log out", "Join meeting"):
        assert IMPORTANT.search(label), label


def test_an_old_setting_does_not_throw_the_settings_away():
    assert Settings.model_validate({"tools": {"questions": "deleting"}}).tools.level == "everyday"
    with pytest.raises(ValidationError):
        Settings.model_validate({"tools": {"level": "administrator"}})


# A reply that uses the tools ----------------------------------------------------------------------


class Reply:
    def __init__(self, tmp_path, monkeypatch, level="full"):
        self.folder, self.bin = tmp_path / "Work", tmp_path / "bin"
        self.folder.mkdir()
        self.bin.mkdir()
        self.current = settings("cloud")
        self.current.tools.folders, self.current.tools.level = [str(self.folder)], level
        self.service = ToolService(Database(tmp_path / "a.db"), lambda: self.current)

        async def change(changes):
            self.current.tools.level = changes["tools"]["level"]
            return self.current

        self.service.change_settings = change
        self.asked, self.places = [], {}
        monkeypatch.setattr(files, "send2trash", self.trash)
        monkeypatch.setattr(files, "find_in_bin", lambda path: self.places.get(str(path), ""))
        with self.service.db.transaction() as conn:
            conn.execute("INSERT INTO conversations (id, title, created_at, updated_at) "
                         "VALUES ('c', 'x', '2026', '2026')")  # fmt: skip
        self.count = 0
        self.says("do it")

    def trash(self, path):
        kept = self.bin / f"$R{len(self.places)}"
        path.rename(kept)
        self.places[str(path)] = str(kept)

    def says(self, words):
        self.count += 1
        with self.service.db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, role, content, status, created_at, "
                "position) VALUES (?, 'c', 'user', ?, 'complete', '2026', ?)",
                (f"q{self.count}", words, self.count),
            )
        self.session = ToolSession(
            self.service, conversation_id="c", question_id=f"q{self.count}", reader="Claude",
            max_chars=6000, emit=self.emit,
        )  # fmt: skip

    def emit(self, action):
        if action["state"] == "waiting":
            self.asked.append(action["summary"])
            self.service.decide(action["id"], "decline")

    async def use(self, tool, **arguments):
        return await self.session.call(tool, arguments)

    def all(self):
        return sorted(str(p.relative_to(self.folder)) for p in self.folder.rglob("*"))


@pytest.fixture
def reply(tmp_path, monkeypatch):
    return Reply(tmp_path, monkeypatch)


async def test_a_whole_answer_is_undone(reply):
    (reply.folder / "a.txt").write_text("old")
    (reply.folder / "b.txt").write_text("b")
    assert (await reply.use("write_file", path="a.txt", content="new")).ok
    assert (await reply.use("write_file", path="made/c.txt", content="c")).ok
    assert (await reply.use("move_file", source="b.txt", destination="texts/b.txt")).ok
    assert reply.all() == ["a.txt", "made", "made\\c.txt", "texts", "texts\\b.txt"]
    reply.says("Luna, undo that")
    result = await reply.use("undo_files")
    assert result.ok and "3 of 3" in result.text and not reply.asked
    assert reply.all() == ["a.txt", "b.txt"]
    assert (reply.folder / "a.txt").read_text() == "old"
    assert "no change" in (await reply.use("undo_files")).text


async def test_a_deleted_folder_comes_back(reply):
    (reply.folder / "photos").mkdir()
    (reply.folder / "photos" / "x.jpg").write_text("x")
    reply.service.decide = lambda action, decision: ToolService.decide(
        reply.service, action, "allow"
    )
    reply.says("delete the photos")
    assert (await _answered(reply, "delete_file", path="photos")).ok
    assert reply.all() == []
    reply.says("bring them back")
    assert (await reply.use("undo_files")).ok
    assert reply.all() == ["photos", "photos\\x.jpg"]


async def _answered(reply, tool, **arguments):
    """The question is answered only once it is open."""
    import asyncio

    decide = reply.service.decide

    def emit(action):
        if action["state"] == "waiting":
            asyncio.get_running_loop().call_soon(decide, action["id"], "allow")

    reply.session._emit = emit
    return await reply.use(tool, **arguments)


async def test_what_changed_since_then_is_left_alone(reply):
    (reply.folder / "a.txt").write_text("old")
    await reply.use("write_file", path="a.txt", content="new")
    await reply.use("write_file", path="b.txt", content="b")
    (reply.folder / "a.txt").write_text("the user wrote more")
    reply.says("undo it")
    result = await reply.use("undo_files")
    assert "1 of 2" in result.text and "changed since" in result.text
    assert reply.all() == ["a.txt"]
    assert (reply.folder / "a.txt").read_text() == "the user wrote more"


async def test_nothing_is_replaced_by_undoing(reply):
    (reply.folder / "a.txt").write_text("a")
    await reply.use("move_file", source="a.txt", destination="b.txt")
    (reply.folder / "a.txt").write_text("another one")
    reply.says("undo it")
    assert "there again" in (await reply.use("undo_files")).text
    assert (reply.folder / "a.txt").read_text() == "another one"
    assert (reply.folder / "b.txt").read_text() == "a"


async def test_an_emptied_bin_is_told(reply):
    (reply.folder / "a.txt").write_text("old")
    await reply.use("write_file", path="a.txt", content="new")
    for kept in reply.bin.iterdir():
        kept.unlink()
    reply.says("undo it")
    assert "not in the Recycle Bin" in (await reply.use("undo_files")).text
    assert (reply.folder / "a.txt").read_text() == "new"


def test_notes_of_the_recycle_bin(tmp_path, monkeypatch):
    path = r"C:\Work\a.txt"
    note = tmp_path / "$IABC.txt"
    name = f"{path}\0".encode("utf-16-le")
    note.write_bytes(struct.pack("<qqqi", 2, 5, 0, len(path) + 1) + name)
    assert undo._old_path(note) == path.lower()
    note.write_bytes(struct.pack("<qqq", 1, 5, 0) + name.ljust(520, b"\0"))
    assert undo._old_path(note) == path.lower()
    note.write_bytes(b"x")
    assert undo._old_path(note) == ""


async def test_undoing_without_being_asked_needs_a_yes(reply):
    await reply.use("write_file", path="b.txt", content="b")
    reply.says("what is in it?")
    assert not (await reply.use("undo_files")).ok
    assert reply.asked == ["Undo the last change of files"]
    assert reply.all() == ["b.txt"]


async def test_by_voice_the_level_only_goes_down(reply):
    assert "“Full”" in (await reply.use("access_level")).text
    reply.says("what does the file say?")
    refused = await reply.use("access_level", lower_to="look")
    assert not refused.ok and reply.current.tools.level == "full"
    reply.says("only look, don't change anything")
    assert (await reply.use("access_level", lower_to="look")).ok
    assert reply.current.tools.level == "look"
    assert "Look only" in (await reply.use("write_file", path="a.txt", content="x")).text
    reply.says("give yourself full access")
    refused = await reply.use("access_level", lower_to="everyday")
    assert not refused.ok and "chosen by the user" in refused.text
    assert reply.current.tools.level == "look" and reply.all() == []


async def test_full_also_has_the_personal_folders(reply, tmp_path, monkeypatch):
    pictures = tmp_path / "Pictures"
    pictures.mkdir()
    monkeypatch.setattr("app.tools.runner.personal_folders", lambda: [str(pictures)])
    assert list(reply.service.workspace().roots) == ["Work", "Pictures"]
    reply.current.tools.level = "everyday"
    assert list(reply.service.workspace().roots) == ["Work"]


NONE = {
    "babysit_claude_code",  # switches the checks on and off. What a check sends has its own rules
    "night_shift", "watch_mode", "shown_task", "save_shown_task", "perfect_memory",
    "access_level", "assistant_settings", "calculate", "change_reminder", "conversation_style",
    "custom_instructions", "self_improvement", "developer_mode", "microphone", "speech_corrections",
    "learn_from_mistake", "speaking_up",
    "forget_memory", "remind_me", "move_yourself", "show_yourself", "after_claude_code",
    "list_windows", "remember", "story_notes", "work_plan",
}  # fmt: skip


def test_only_these_tools_are_free_of_all_rules():
    """Whoever adds one here has to be sure that it cannot change anything on the laptop."""
    assert {name for name, tool in TOOLS.items() if tool.risk == "none"} == NONE


@pytest.mark.parametrize(
    "command",
    [
        "Invoke-WebRequest http://a.example -OutFile notes.txt",
        "curl -o notes.txt http://a.example",
        "git branch -D old",
        "git log --output=notes.txt",
        "ipconfig /release",
        "New-Item notes.txt -Force",
        "Get-Process | Stop-Process",
    ],
)
def test_commands_that_replace_or_end_something_are_important(command):
    assert why_important(command) and not is_harmless_command(command)


@pytest.mark.parametrize("command", ["git status", "npm test", "git commit -m 'Remove -OutFile'"])
def test_ordinary_commands_are_not_important(command):
    assert not why_important(command)
