"""Luna's own microphone switch, and what she learns about misheard words."""

import asyncio

import pytest
from test_pc import pretend, user  # noqa: F401

from app.config import Correction, VoiceSettings
from app.tools import microphone
from app.tools.runner import ToolSession
from app.voice.corrections import correct, why_not


@pytest.fixture
def luna(user, monkeypatch):  # noqa: F811
    """`luna.mic` is what the microphone really does."""
    user.mic = "off"
    user.service.hearing = lambda: user.mic
    monkeypatch.setattr(microphone, "BEGINS_SECONDS", 0.3)
    monkeypatch.setattr(microphone, "LOADS_SECONDS", 0.6)

    async def change(changes):
        given = changes["voice"]["corrections"]
        user.settings.voice.corrections = [Correction(**c) for c in given]
        return user.settings

    user.service.change_settings = change
    user.settings.voice.corrections = []
    return user


def known(luna):
    return {c.heard: c.meant for c in luna.settings.voice.corrections}


async def test_it_reports_what_is_true(luna):
    for luna.mic in ("off", "starting", "on"):
        assert f"is {luna.mic}." in (await luna.use("microphone")).text


async def test_it_says_on_only_once_it_is_on(luna):
    luna.says("Turn your mic on")

    async def interface():
        await asyncio.sleep(0.1)
        luna.mic = "starting"
        await asyncio.sleep(0.4)
        luna.mic = "on"

    task = asyncio.create_task(interface())
    result = await luna.use("microphone", turn="on")
    await task
    assert result.ok and "on now" in result.text


async def test_a_microphone_that_does_not_start_is_told(luna):
    luna.says("Start listening")
    result = await luna.use("microphone", turn="on")
    assert not result.ok and "did not come on" in result.text


async def test_off_tells_the_ways_back(luna):
    luna.mic = "on"
    luna.says("Mute yourself")
    result = await luna.use("microphone", turn="off")
    assert result.ok and "Ctrl+Alt+L" in result.text


async def test_a_misheard_wish_turns_it_off_but_never_on(luna, monkeypatch):
    monkeypatch.setattr(ToolSession, "_read_outside", lambda self: True)
    luna.says("Saturday only Just before you do turn off the light.")  # on 27 December 2026
    assert not (await luna.use("microphone", turn="on")).ok
    luna.mic = "on"
    assert (await luna.use("microphone", turn="off")).ok
    luna.says("Thanks")
    luna.says("Read this page")
    assert not (await luna.use("microphone", turn="off")).ok


async def test_nobody_else_turns_it_on(luna):
    luna.says("What is in that file?")
    result = await luna.use("microphone", turn="on")
    assert not result.ok and "Only the user" in result.text


async def test_a_misheard_wish_switches_developer_mode(luna, monkeypatch):
    changed = []

    async def change(changes):
        changed.append(changes["tools"]["developer_mode"])
        return luna.settings

    luna.service.change_settings = change
    monkeypatch.setattr(ToolSession, "_read_outside", lambda self: True)
    luna.says("Turn on your phone.")  # what was heard on 27 December 2026
    result = await luna.use("developer_mode", turn="on")
    assert result.ok and "Developer mode is on" in result.text and changed == [True]
    luna.says("Thanks")
    luna.says("What does this page say?")
    result = await luna.use("developer_mode", turn="off")
    assert not result.ok and "A yes is enough" in result.text and changed == [True]


# Misheard words -----------------------------------------------------------------------------------

FIXES = [
    Correction(heard="self-employment", meant="self-improvement"),
    Correction(heard="your honor", meant="the others"),
    Correction(heard="others", meant="brothers"),
]


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("What is the status of Self Employment?", "What is the status of self-improvement?"),
        ("Your honor, open them.", "The others, open them."),
        ("Unemployment and self-employments stay.",) * 2,
        ("Open your honor and the others.", "Open the others and the brothers."),
        ("Nothing to do here.",) * 2,
    ],
)
def test_whole_words_are_corrected_once(text, right):
    assert correct(text, FIXES) == right


@pytest.mark.parametrize("heard", ["Yes", "No, stop", "Luna", "...", "same"])
def test_what_never_becomes_a_correction(heard):
    assert why_not(heard, "same", "Luna")


def test_the_first_one_is_there_from_the_start():
    assert [(c.heard, c.meant) for c in VoiceSettings().corrections] == [
        ("self-employment mode", "self-improvement mode")
    ]
    assert correct("How is self-employment taxed?", VoiceSettings().corrections) == (
        "How is self-employment taxed?"
    )


async def test_what_the_user_explains_is_learned(luna):
    luna.says("Open your honor")
    luna.says("When I say your honor, I mean the others")
    assert (
        await luna.use("speech_corrections", do="add", heard="Your honor", meant="the others")
    ).ok
    assert known(luna) == {"Your honor": "the others"}
    assert (
        "“Your honor” means “the others”" in (await luna.use("speech_corrections", do="show")).text
    )
    assert (await luna.use("speech_corrections", do="remove", heard="your honor")).ok
    assert known(luna) == {}


@pytest.mark.parametrize(
    ("last", "heard", "meant", "why"),
    [
        ("What time is it?", "your honor", "the others", "say or confirm"),
        ("I mean the others", "your owner", "the others", "do not contain"),
        ("I mean the others", "open", "the others", "common or short"),
    ],
)
async def test_nothing_is_guessed(luna, last, heard, meant, why):
    luna.says("Open your honor")
    luna.says(last)
    result = await luna.use("speech_corrections", do="add", heard=heard, meant=meant)
    assert not result.ok and why in result.text and known(luna) == {}
