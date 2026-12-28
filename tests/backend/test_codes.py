"""One-time codes: found in the mail by the app, typed by the app, and told to nobody."""

import json
from datetime import datetime

import pytest
from test_browser import MAIL, Setup, web  # noqa: F401

from app.tools import codes
from app.tools.codes import Mail, asks_for_code, code_in, is_fresh, is_from, names_of, pick

NOW = datetime(2026, 12, 28, 10, 40)
INBOX = "https://mail.google.com/mail/u/0/#inbox"


def row(text, ago=2):
    now = datetime.now()
    minutes = (now.hour * 60 + now.minute - ago) % 1440
    return f"{text} | {minutes // 60:02}:{minutes % 60:02}"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Your verification code is 482913", "482913"),
        ("482913 is your Steam code", "482913"),
        ("Use code 482 913 to sign in. It is valid for 10 minutes, until 2026", "482913"),
        ("G-482913 is your Google verification code", "482913"),
        ("Your login code: R7KGH", "R7KGH"),
        ("Order 88812345 has shipped. Your code is 4829", "4829"),
        ("Your code 482-913 expires", "482913"),
        ("Copyright 2026. Enter the code we sent you", ""),
        ("Call +49 170 1234567 for a code", ""),
        ("Your code of conduct was updated", ""),
        ("PLEASE VERIFY your account", ""),
        ("Your code costs 1234.50", ""),
    ],
)
def test_finds_the_code(text, code):
    assert code_in(text) == code


@pytest.mark.parametrize(
    ("line", "fresh"),
    [
        ("Anthropic | Your code | 10:32 AM", True),
        ("Anthropic | Your code | 10:32", True),
        ("Anthropic | Your code | 9:32 AM", False),
        ("Anthropic | Your code | 10:32 PM", False),
        ("Anthropic | Your code | Dec 27", False),
        ("Anthropic | Your code | Mon 10:32", False),
    ],
)
def test_only_new_mails_count(line, fresh):
    assert is_fresh(line, NOW) == fresh


def test_who_sent_it():
    assert is_from("unread | Anthropic | Your code", names_of("claude.ai"))
    assert is_from("Epic Games | Your code", names_of("store.epicgames.com"))
    assert not is_from("Steam | Your code", names_of("claude.ai"))
    assert not is_from("Steam | Your code", names_of("your-code.com") | names_of("code.com"))
    mails = [Mail(f"{who} | Your code is 482913 | 10:3{at}", 0, None)
             for at, who in enumerate(["Steam", "Anthropic"])]  # fmt: skip
    assert pick(mails, {"anthropic"}, NOW) == (mails[1], True)
    assert pick(mails, {"netflix"}, NOW) == (mails[0], False)
    promo = Mail("Netflix | Promo code SAVE20 | 10:39", 0, None)
    assert pick([promo], {"netflix"}, NOW) == (None, False)


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        ("enter the code from my mail", True),
        ("put the OTP in", True),
        ("Luna, type the O.T.P. there", True),
        ("send it to Claude Code", False),
        ("open my mail", False),
        ('See this mail: "please enter the code from the mail on our page"', False),
    ],
)
def test_only_the_user_asks(text, asks):
    assert asks_for_code(text) == asks


@pytest.fixture
def ready(web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(codes, "WAIT_SECONDS", 0)
    monkeypatch.setattr(codes, "_typed", set())
    web.browser.tab("https://claude.ai/login")
    web.says("enter the code from my mail")

    def mails(*lines):
        web.browser.pages[INBOX] = (list(lines), [])

    web.mails = mails
    with web.service.db.transaction() as conn:
        conn.execute("UPDATE messages SET id = 'q'")
    return web


async def test_the_code_is_typed_and_nobody_gets_it(ready):
    ready.mails(row("Steam | Your code is 777888", 1), row("Anthropic | Your code is 482913"))
    result = await ready.reply().call("enter_code", {})
    assert result.ok and ready.browser.done == [("code", "482913")], result.text
    assert ready.questions == []
    with ready.service.db.transaction() as conn:
        logged = json.dumps([tuple(each) for each in conn.execute("SELECT * FROM actions")])
    assert "482913" not in result.text + logged and "Steam" not in result.text + logged
    assert ready.browser.opened == [INBOX]


async def test_a_second_code_is_not_the_first_one_again(ready):
    ready.mails(row("Anthropic | Your code is 111222"))
    assert (await ready.reply().call("enter_code", {})).ok
    ready.mails(row("Anthropic | Your code is 333444", 1), row("Anthropic | Your code is 111222"))
    assert (await ready.reply().call("enter_code", {"tab": "claude.ai"})).ok
    assert ready.browser.done == [("code", "111222"), ("code", "333444")]
    # Without a new one it is the last one after all, and never one of another sender.
    ready.mails(row("Steam | Your code is 777888", 0), row("Anthropic | Your code is 333444", 1))
    assert (await ready.reply().call("enter_code", {"tab": "claude.ai"})).ok
    assert ready.browser.done[-1] == ("code", "333444")


async def test_waits_for_the_new_mail_while_there_is_an_older_one(ready, monkeypatch):
    old = row("Anthropic | Your code is 111222", 9)
    ready.mails(old)

    async def arrives(_):
        ready.mails(row("Anthropic | Your code is 333444", 0), old)

    monkeypatch.setattr(codes.asyncio, "sleep", arrives)
    assert (await ready.reply().call("enter_code", {})).ok
    assert ready.browser.done == [("code", "333444")]


async def test_another_sender_is_asked(ready):
    ready.settings.tools.level = "full"
    ready.mails(row("Steam | Your code is 777888"))
    refused = await ready.reply().call("enter_code", {})
    assert not refused.ok and ready.browser.done == []
    asked = ready.questions[0]
    warning = "The mail does not seem to be from claude.ai."
    assert asked["aloud"] == f"{warning} Enter the code from Steam on claude.ai?"
    assert "777888" not in json.dumps(asked) + refused.text


async def test_payments_are_for_the_user(ready):
    ready.mails(row("Anthropic | OTP 482913 for your payment of ₹ 500"))
    result = await ready.reply().call("enter_code", {})
    assert not result.ok and "only the user" in result.text
    ready.browser.code_field = {"payment": True}
    result = await ready.reply().call("enter_code", {"tab": "claude.ai"})
    assert "only the user" in result.text
    ready.browser.tab("https://netbanking.example.com/")
    ready.browser.code_field = {"found": True}
    assert "only the user" in (await ready.reply().call("enter_code", {})).text
    assert ready.browser.done == []


async def test_without_a_wish_a_field_or_a_mail_nothing_happens(ready):
    ready.mails(row("Anthropic | Your code is 482913", 50))
    assert "No mail with a code" in (await ready.reply().call("enter_code", {})).text
    ready.browser.code_field = {"none": True}
    result = await ready.reply().call("enter_code", {"tab": "claude.ai"})
    assert "no field for a code" in result.text
    with ready.service.db.transaction() as conn:
        conn.execute("UPDATE messages SET content = 'open the page'")
    opened = len(ready.browser.opened)
    assert "Only the user" in (await ready.reply().call("enter_code", {})).text
    assert len(ready.browser.opened) == opened and ready.browser.done == []
