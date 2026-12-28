"""Long files: read in parts without gaps, and remembered as read in later replies."""

import re

from test_tools import folder, use  # noqa: F401 - fixtures

from app.earlier import KEPT_CHARS, Earlier


async def read_all(use, path):  # noqa: F811
    """Follows the notes, as the model does."""
    results, given = [], {}
    while True:
        text = await use("read_file", path=path, **given).run()
        results.append(text)
        found = re.search(r"\[Continue with start_line=(\d+)(?:, start_char=(\d+))?\.\]$", text)
        if not found:
            return results
        given = {"start_line": int(found[1]), "start_char": int(found[2] or 1)}


def inside(result):
    return result.split("\n", 1)[1].rsplit("\n", 1)[0]


async def test_every_line_of_a_long_file_arrives_and_is_remembered(use, folder):  # noqa: F811
    lines = [f"Line {i} " + "x" * (i % 90) for i in range(3762)]
    (folder / "season.txt").write_text("\n".join(lines), "utf-8")
    results = await read_all(use, "season.txt")
    assert len(results) > 2
    assert "\n".join(inside(r) for r in results).split("\n") == lines
    assert results[-1].endswith("[The file ends here.]")

    earlier = Earlier()
    kept = [earlier.kept("read_file", {"path": "season.txt"}, r) for r in results]
    assert "Not the rest" in kept[0]
    assert "the whole file, all 3762 lines" in kept[-1]
    assert all("You received all" in k and "Cut off" not in k for k in kept[:-1])
    assert "Continue with start_line=" in kept[0]
    assert len(kept[0]) < KEPT_CHARS + 600


async def test_a_very_long_line_is_read_to_its_end(use, folder):  # noqa: F811
    long = "".join(f"{i}," for i in range(20_000))
    (folder / "data.json").write_text(f"first\n{long}\nlast", "utf-8")
    results = await read_all(use, "data.json")
    pieces = [inside(r) for r in results if r.startswith("[Line 2 of 3, ")]
    assert "".join(pieces) == long
    assert inside(results[0]) == "first"
    assert inside(results[-1]) == "last"
    earlier = Earlier()
    kept = [earlier.kept("read_file", {"path": "data.json"}, r) for r in results]
    assert "the whole file" not in kept[-2 - 1]
    assert "the whole file, all 3 lines" in kept[-1]


def test_a_gap_or_a_changed_file_is_not_called_whole():
    earlier = Earlier()
    file = {"path": "a.txt"}
    earlier.kept("read_file", file, "[Lines 1-10 of 30.]\nx")
    assert "1-10, 21-30. Not the rest" in earlier.kept("read_file", file, "[Lines 21-30 of 30.]\nx")
    assert "of 31: 11-31. Not the rest" in earlier.kept(
        "read_file", file, "[Lines 11-31 of 31.]\nx"
    )


def test_short_results_stay_as_they_are():
    assert Earlier().kept("calculate", {}, "2") == "2"
