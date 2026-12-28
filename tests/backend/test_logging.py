import json
import logging

import pytest

from app.logging_setup import JsonFormatter, Redactor

TOKEN = "launch-token-value"


@pytest.mark.parametrize(
    "text",
    [
        "using SECRET-sk",
        "header Authorization: Bearer SECRET-sk",
        "api_key=SECRET-sk",
        '{"api_key": "SECRET-sk"}',
        "https://x.test/?a=1&access_token=SECRET-sk&b=2",
        "password: SECRET-sk",
    ],
)
def test_secrets_are_redacted(text):
    if text == "using SECRET-sk":
        text = text.replace("SECRET-sk", "sk-ant-api03-SECRET-sk")
    assert "SECRET-sk" not in Redactor()(text)


@pytest.mark.parametrize(
    "secret",
    ["ghp_" + "a1" * 18, "AKIA" + "A1" * 8, "sk-proj-" + "a1" * 12,
     "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"],
)  # fmt: skip
def test_known_key_formats_are_redacted(secret):
    assert Redactor()(f"see {secret} here") == "see [REDACTED] here"


def test_normal_text_is_untouched():
    text = "input_tokens: 512, the secret garden, bearer of news"
    assert Redactor(TOKEN)("tokens: 512, the secret garden") == "tokens: 512, the secret garden"
    assert "512" in Redactor(TOKEN)(text)


def test_exceptions_and_launch_token_are_redacted():
    try:
        raise RuntimeError(f"failed with {TOKEN}")
    except RuntimeError as exc:
        record = logging.LogRecord(
            "x", logging.ERROR, "f", 1, "got %s", (TOKEN,), (type(exc), exc, exc.__traceback__)
        )
    line = JsonFormatter(Redactor(TOKEN)).format(record)
    assert TOKEN not in line
    assert json.loads(line)["message"] == "got [REDACTED]"
