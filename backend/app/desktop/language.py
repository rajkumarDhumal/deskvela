"""Whether a label is English, according to the spell checker that is a part of Windows. The words
that warn about consequences are English, so other labels cannot be judged by them."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
# Words that mean something harmless in English, and to order, pay, install, publish, accept, sell,
# delete or yes in another language.
_AMBIGUOUS = {"commander", "payer", "installer", "poster", "accepter", "vender", "remover", "sim",
              "ja", "si", "da"}  # fmt: skip


@lru_cache(maxsize=1)
def _checkers() -> list[Any]:
    """American and British English, as far as this Windows has them. Runs on the worker thread,
    like all COM calls."""
    from ctypes import POINTER, c_void_p, wintypes

    import comtypes.client
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    def method(name: str, takes: Any, gives: Any) -> Any:
        given = [(["in"], takes, "given")] if takes else []
        return COMMETHOD([], HRESULT, name, *given, (["out"], POINTER(gives), "result"))

    text = wintypes.LPCWSTR

    class SpellingErrors(IUnknown):
        _iid_ = GUID("{803E3BD4-2828-4410-8290-418D1D73C762}")
        _methods_ = [method("Next", None, c_void_p)]  # noqa: RUF012

    class SpellChecker(IUnknown):
        _iid_ = GUID("{B6FD0B71-E2BC-4653-8D05-F197E412770B}")
        _methods_ = [  # noqa: RUF012
            method("LanguageTag", None, wintypes.LPWSTR),
            method("Check", text, POINTER(SpellingErrors)),
        ]

    class SpellCheckerFactory(IUnknown):
        _iid_ = GUID("{8E018A9D-2415-4677-BF08-794EA61F94BB}")
        _methods_ = [  # noqa: RUF012
            method("SupportedLanguages", None, c_void_p),
            method("IsSupported", text, wintypes.BOOL),
            method("CreateSpellChecker", text, POINTER(SpellChecker)),
        ]

    try:
        factory = comtypes.client.CreateObject(
            GUID("{7AB36653-1796-484B-BDFA-E74F1DB7C1DC}"), interface=SpellCheckerFactory
        )
        languages = filter(factory.IsSupported, ("en-US", "en-GB"))
        return list(map(factory.CreateSpellChecker, languages))
    except (comtypes.COMError, OSError):
        return []


@lru_cache(maxsize=4096)
def is_english(text: str) -> bool:
    """False if in doubt."""
    words = [word.lower() for word in _WORD.findall(text)]
    if any(not word.replace("’", "'").isascii() or word in _AMBIGUOUS for word in words):
        return False
    words = [word for word in words if len(word) > 1]
    if not words:
        return True  # symbols, digits and single letters

    def known(word: str) -> bool:
        spellings = (word, word.capitalize())  # names such as Monday need their capital letter
        return any(not c.Check(spelling).Next() for c in _checkers() for spelling in spellings)

    return all(map(known, words))
