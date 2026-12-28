"""Help with software projects: a first look, searching, and a real bug that is fixed."""

import shutil
import subprocess
import sys

import pytest

from app.desktop.session import DesktopSession
from app.tools.paths import Workspace
from app.tools.registry import Context, ToolError
from app.tools.runner import TOOLS


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    (root / "tests").mkdir(parents=True)
    (root / "node_modules/x").mkdir(parents=True)
    (root / "node_modules/x/index.js").write_text("total", "utf-8")
    (root / "prices.py").write_text(
        "def total(prices, percent):\n    return sum(prices) - percent\n", "utf-8"
    )
    (root / "tests/test_prices.py").write_text(
        "from prices import total\n\n\ndef test_total():\n    assert total([50, 50], 10) == 90\n"
        "    assert total([200], 10) == 180\n",
        "utf-8",
    )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "shop"\ndependencies = ["flask"]\n[tool.pytest]\n', "utf-8"
    )
    (root / ".env").write_text("TOTAL_KEY=hunter2", "utf-8")
    (root / "README.md").write_text("# Shop\nSells things.", "utf-8")
    return root


@pytest.fixture
def use(project):
    space = Workspace([str(project)])
    context = Context(space, 8000, DesktopSession(), None, None, None, "", "", None)

    async def call(name, **arguments):
        tool = TOOLS[name]
        return await tool.prepare(context, tool.arguments(**arguments)).run()

    return call


async def test_the_first_look(use):
    text = await use("look_at_project", folder="shop")
    assert "Python project. Uses: flask. Tests: python -m pytest" in text
    assert "Not in Git" in text
    assert "Sells things." in text
    assert "tests/: test_prices.py" in text
    assert "node_modules" not in text


async def test_node_and_damaged_projects(use, project):
    (project / "package.json").write_text('{"scripts": {"test": "vitest run"}}', "utf-8")
    (project / "pyproject.toml").write_text("[[", "utf-8")
    text = await use("look_at_project", folder="shop")
    assert "runs with npm. Scripts: test = vitest run" in text
    assert "pyproject.toml is damaged" in text


@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
async def test_git_is_only_read_and_starts_nothing(use, project, tmp_path):
    def git(*arguments):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *who, *arguments], cwd=project, check=True, capture_output=True)

    git("init", "-b", "main")
    git("add", "prices.py")
    git("commit", "-m", "First")
    trap = tmp_path / "trap.txt"
    git("config", "core.fsmonitor", f"echo x > '{trap.as_posix()}'")
    (project / "prices.py").write_text("changed", "utf-8")
    text = await use("look_at_project", folder="shop")
    assert "Git: main" in text
    assert "M prices.py" in text
    assert "First" in text
    assert not trap.exists()


async def test_searching(use):
    text = await use("search_text", text="TOTAL(")
    assert "shop/prices.py:1: def total(prices, percent):" in text
    assert "shop/tests/test_prices.py:5:" in text
    assert "hunter2" not in await use("search_text", text="hunter2")
    assert "node_modules" not in await use("search_text", text="total")
    assert "2 lines in 1 files" in await use("search_text", text=r"^(def|    return)", regex=True,
                                             files="PRICES.py")  # fmt: skip
    assert "Nothing was found." in await use("search_text", text="unicorn")
    for bad in ("(", "(a+)+$"):
        with pytest.raises(ToolError):
            await use("search_text", text=bad, regex=True)
    with pytest.raises(ToolError):
        await use("search_text", text="x", folder="C:/Windows")


async def test_a_bug_is_seen_fixed_and_checked(use):
    """The way config/prompts/project.md describes, with real commands."""
    test = f"& '{sys.executable}' -m pytest -q -p no:cacheprovider"
    with pytest.raises(ToolError, match="assert 190 == 180"):
        await use("run_command", command=test, folder="shop", minutes=1)
    await use("edit_file", path="shop/prices.py", old_text="sum(prices) - percent",
              new_text="sum(prices) * (100 - percent) / 100")  # fmt: skip
    assert "1 passed" in await use("run_command", command=test, folder="shop", minutes=1)
