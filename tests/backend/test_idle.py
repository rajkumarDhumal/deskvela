from types import SimpleNamespace

from app import idle
from app.idle import parse
from app.providers.base import Completed, TextDelta


def test_a_remark_is_short_and_has_a_known_mood():
    assert parse('wow| "That is a long file." ') == {"mood": "wow", "words": "That is a long file."}
    assert parse("sad|Hello") == {"mood": "playful", "words": "Hello"}
    assert parse("nothing") == {}
    assert parse("laugh|" + "long " * 30) == {}


async def test_only_the_title_is_sent_and_not_again_soon(monkeypatch):
    sent = []

    class Cloud:
        async def stream_chat(self, request):
            sent.append(request)
            yield TextDelta("laugh|Still at it?")
            yield Completed("end_turn", 100, 5)

    routing = SimpleNamespace(mode="cloud")
    state = SimpleNamespace(
        cloud=Cloud(), settings=SimpleNamespace(current=SimpleNamespace(routing=routing))
    )
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    monkeypatch.setattr(idle.win32, "front_window", lambda: SimpleNamespace(title="report.docx"))
    monkeypatch.setattr(idle.attention, "occupied", lambda: "")

    assert await idle.remark(request) == {"mood": "laugh", "words": "Still at it?"}
    assert await idle.remark(request) == {}
    assert [m.content for m in sent[0].messages][1:] == ["Window: report.docx"]
