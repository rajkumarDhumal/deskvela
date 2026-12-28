"""Misheard names of programs are learned from what the user says next, and only from that."""

import pytest
from test_pc import PROGRAMS, pretend, user  # noqa: F401

from app.desktop import programs

CODE, GAME = "Visual Studio Code", "War Thunder"


@pytest.fixture
def names(user):  # noqa: F811
    return user.service.names


async def miss(user, heard):  # noqa: F811
    user.says(f"Luna, open {heard}")
    return (await user.use("open", what=heard)).text


def test_what_is_close():
    for heard in ("VSCO", "score", "VS Cote"):
        assert programs.similar(heard, PROGRAMS)[0] == CODE
    assert programs.similar("War Under", PROGRAMS)[0] == GAME
    assert programs.similar("Zzyzx", PROGRAMS) == []


async def test_after_a_yes_the_name_is_understood(user, pretend, names):  # noqa: F811
    text = await miss(user, "VSCO")
    assert f"Similar: {CODE}" in text and "Ask in one short question" in text
    assert pretend.log == []
    user.says("Yes")
    assert (await user.use("open", what=CODE)).ok
    assert names.all() == [{"id": "vsco", "shown": "VSCO", "meant": CODE}]

    pretend.log.clear()
    user.new_conversation()
    user.says("Open VSCO")
    assert (await user.use("open", what="VSCO")).ok
    assert pretend.log[0] == ("start", CODE)
    names.forget("vsco")
    assert not (await user.use("open", what="VSCO")).ok


@pytest.mark.parametrize("answer", ["No, I meant War Thunder", "War Thunder", "Luna, War Thunder."])
async def test_the_user_can_name_it(user, names, answer):  # noqa: F811
    assert "Ask which program" in await miss(user, "World Game he")
    user.says(answer)
    await user.use("open", what=GAME)
    assert [n["meant"] for n in names.all()] == [GAME]


@pytest.mark.parametrize(
    ("answer", "opened"),
    [
        ("Open Spotify", "Spotify"),  # a new wish
        ("No, never mind", CODE),
        ("What time is it?", CODE),
        ("Yes", "Spotify"),  # not what was offered
    ],
)
async def test_nothing_is_learned_without_a_clear_answer(user, names, answer, opened):  # noqa: F811
    await miss(user, "VSCO")
    user.says(answer)
    await user.use("open", what=opened)
    assert names.all() == []


async def test_the_model_cannot_teach_a_name(user, names):  # noqa: F811
    user.says("Open my editor")
    await user.use("open", what="VSCO")  # the user never said it
    user.says("Yes")
    await user.use("open", what=CODE)
    assert names.all() == []
    user.says("Open VSCO")
    await user.use("open", what="VSCO")
    await user.use("open", what=CODE)  # it just tried, and the user has not answered yet
    assert names.all() == []


async def test_a_real_name_always_wins(user, pretend, names):  # noqa: F811
    with user.service.db.transaction() as conn:
        conn.execute("INSERT INTO heard_names VALUES ('spotify', 'Spotify', ?, 'x')", (GAME,))
    user.says("Open Spotify")
    await user.use("open", what="Spotify")
    assert pretend.log[0] == ("start", "Spotify")
