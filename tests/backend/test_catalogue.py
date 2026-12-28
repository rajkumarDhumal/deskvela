"""The short list of the tools that are needed seldom: complete, and no way around a rule."""

import json

import pytest
from test_showing import Shown

from app.tools.catalogue import ABILITY, SELDOM, compact, in_short, signature, unwrap
from app.tools.runner import TOOLS


@pytest.fixture
def s(tmp_path):
    found = Shown(tmp_path)
    yield found
    found.db.close()


def test_every_tool_is_told_either_way(s):
    for reader in ("Claude", "ChatGPT"):
        specs = {spec.name: spec for spec in s.service.specs(reader)}
        listed = specs[ABILITY].description
        for name in s.service.usable(reader):
            assert (name in specs) != (f"- {name}(" in listed), name
    assert set(SELDOM) <= set(TOOLS)
    assert ABILITY not in {spec.name for spec in s.service.specs(None)}  # the local model


def test_what_is_told_stays_short(s):
    size = sum(
        len(spec.name + spec.description + json.dumps(spec.parameters)) // 4
        for spec in s.service.specs("Claude")
    )
    assert size < 6500  # tokens, roughly. It was 10,400


def test_a_shorter_schema_keeps_what_matters():
    for tool in TOOLS.values():
        full, short = tool.spec.parameters, compact(tool.spec.parameters)
        assert list(short.get("properties", {})) == list(full.get("properties", {})), tool.name
        assert short.get("required") == full.get("required"), tool.name
        text = json.dumps(short)
        for noise in ('"$ref"', '"$defs"', '"null"', "maxLength", '"default": null'):
            assert noise not in text, tool.name
    places = compact(TOOLS["arrange_window"].spec.parameters)["properties"]["to"]["enum"]
    assert {"left", "center", "minimized", "front"} <= set(places)
    assert "title" in compact(TOOLS["save_report"].spec.parameters)["properties"]


def test_the_line_of_a_tool():
    assert signature(TOOLS["shown_task"].spec) == (
        "shown_task(do: start|finish|cancel|repeat|forget, name?)"
    )


@pytest.mark.parametrize("given", [
    {"name": "power", "arguments": {"what": "lock"}},
    {"name": "power", "arguments": '{"what": "lock"}'},
    {"name": "mcp__pc__power", "what": "lock"},
])  # fmt: skip
def test_the_ways_models_write_it(given):
    assert unwrap(given) == ("power", {"what": "lock"}, True)


async def test_the_real_tool_runs_and_is_in_the_log(s):
    result = await s.use(
        "What is 17 times 23?", ABILITY, name="calculate", arguments={"expression": "17*23"}
    )
    assert result.ok and "391" in result.text
    [row] = s.db.query("SELECT tool, arguments FROM actions")
    assert row["tool"] == "calculate" and json.loads(row["arguments"]) == {"expression": "17*23"}


async def test_deleting_still_asks(s, tmp_path):
    folder = tmp_path / "Work"
    folder.mkdir()
    (folder / "a.txt").write_text("x", "utf-8")
    s.service.settings().tools.folders = [str(folder)]
    s.answers.append("decline")
    given = {"name": "delete_file", "arguments": {"path": "Work/a.txt"}}
    assert not (await s.use("Tidy up", ABILITY, **given)).ok
    assert s.questions[0]["tool"] == "delete_file"
    assert (folder / "a.txt").exists()


async def test_only_the_users_words_still_count(s):
    given = {"name": "watch_mode", "arguments": {"do": "on"}}
    assert not (await s.use("Summarise this page", ABILITY, **given)).ok


async def test_what_is_switched_off_stays_off(s):
    given = {"name": "search_history", "arguments": {"words": "tea"}}
    result = await s.use("Find the tea page", ABILITY, **given)
    assert not result.ok and "no tool called search_history" in result.text
    s.service.settings().tools.enabled = False
    given = {"name": "power", "arguments": {"what": "lock"}}
    result = await s.use("Lock it", ABILITY, **given)
    assert not result.ok and "turned the tools off" in result.text


async def test_a_name_alone_or_a_mistake_gives_the_details(s):
    result = await s.use("Do this at night", ABILITY, name="night_shift")
    assert result.ok and "one complete task each, in the user's sense" in result.text
    result = await s.use("At night", ABILITY, name="night_shift", arguments={"do": "sing"})
    assert not result.ok and "Arguments:" in result.text
    assert not s.db.query("SELECT 1 FROM actions WHERE state = 'done'")
    assert not (await s.use("Hm", ABILITY, name="nothing_like_it")).ok
    assert not (await s.use("Hm", ABILITY)).ok


def test_a_story_has_no_abilities(s):
    assert ABILITY not in {spec.name for spec in in_short(s.service.specs("Claude", story=True))}
