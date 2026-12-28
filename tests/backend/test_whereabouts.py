"""Luna goes to another screen when she is told to."""

from types import SimpleNamespace

import pytest
from test_pc import pretend, user  # noqa: F401

from app.desktop import screens
from app.tools import whereabouts

LAPTOP = screens.Screen(1, "", True, True, (0, 0, 1920, 1080), (0, 0, 1920, 1032))
MONITOR = screens.Screen(
    2, "LG ULTRAGEAR", False, False, (1920, 0, 4480, 1440), (1920, 0, 4480, 1392)
)


@pytest.fixture
def luna(user, monkeypatch):  # noqa: F811
    user.there, user.on = [LAPTOP, MONITOR], LAPTOP
    monkeypatch.setattr(screens, "screens", lambda: user.there)
    monkeypatch.setattr(whereabouts, "_is_on", lambda there: user.on)
    return user


@pytest.mark.parametrize(
    ("said", "on", "goes"),
    [("other", LAPTOP, MONITOR), ("other", MONITOR, LAPTOP), ("laptop", MONITOR, LAPTOP),
     ("monitor", LAPTOP, MONITOR), ("lg", LAPTOP, MONITOR), ("", LAPTOP, MONITOR)],
)  # fmt: skip
async def test_she_goes_to_the_screen_that_is_meant(luna, said, on, goes):
    luna.on = on
    action = whereabouts.move_yourself(
        SimpleNamespace(settings=None), whereabouts.MoveYourself(screen=said)
    )
    assert action.area_after() == goes.area and action.to == {}
    result = await luna.use("move_yourself", screen=said)
    assert result.ok and goes.title in result.text


async def test_a_screen_that_is_not_there_is_told(luna):
    refused = await luna.use("move_yourself", screen="tv set")
    assert not refused.ok and "the monitor LG ULTRAGEAR" in refused.text
    luna.there = [LAPTOP]
    assert "Only one screen" in (await luna.use("move_yourself")).text


async def test_in_developer_mode_she_says_where_she_rests(luna):
    luna.settings.tools.developer_mode = True
    assert "screen with the code" in (await luna.use("move_yourself")).text


@pytest.mark.parametrize(
    ("given", "area", "to"),
    [
        ({"place": "top_left"}, LAPTOP.area, {"place": "top_left"}),
        ({"place": "bottom_right", "screen": "monitor"}, MONITOR.area, {"place": "bottom_right"}),
        ({"step": "up"}, None, {"step": "up", "far": False}),
        ({"step": "left", "far": True}, None, {"step": "left", "far": True}),
        ({"place": "mouse"}, (86, 186, 114, 214), {"near": True}),
        ({"place": "anywhere"}, None, {"free": True}),
    ],
)
async def test_she_goes_to_a_place(luna, monkeypatch, given, area, to):
    monkeypatch.setattr(whereabouts.sight, "pointer", lambda: (100, 200))
    context = SimpleNamespace(settings=None)
    action = whereabouts.move_yourself(context, whereabouts.MoveYourself(**given))
    assert action.to == to
    assert (action.area_after() if action.area_after else None) == area
    luna.there = [LAPTOP]  # one screen is enough for that
    if given.get("screen") is None:
        assert (await luna.use("move_yourself", **given)).ok


async def test_she_goes_beside_a_point_she_saw(luna):
    seen = SimpleNamespace(
        settings=None, desktop=SimpleNamespace(screen=(1920, 0, 2.0, (800, 600)))
    )
    action = whereabouts.move_yourself(seen, whereabouts.MoveYourself(x=100, y=50))
    assert action.area_after() == (2080, 76, 2160, 124) and action.to == {"near": True}


async def test_she_hides_and_comes_back(luna):
    hidden = await luna.use("show_yourself", figure="hide", window="hide")
    assert hidden.ok and "come back" in hidden.text
    assert (await luna.use("show_yourself", figure="show")).text.startswith("Done: show yourself.")
    assert not (await luna.use("show_yourself")).ok
