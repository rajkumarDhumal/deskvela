"""Kokoro, the voice model that sounds most human, and by far the slowest one here.

It runs directly and not through sherpa-onnx, which leaves out every word that is not in its list,
such as "opened" and "ChatGPT", without a word about it.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

import numpy as np

RATE = 24_000
# With two it cannot keep up with its own speech. Two are left for everything else.
THREADS = max(2, min(6, (os.cpu_count() or 4) - 2))
_LONGEST = 500  # sounds in one go. The model takes 510
_STYLES, _STYLE = 510, 256  # one for each length of a text, and its size
# What espeak writes, in the alphabet that Kokoro learnt. In this order (from misaki, its makers'
# own tool, Apache licence).
_ALPHABET = (
    ("ɚɹ", "əɹ"),
    ("ʔˌn\u0329", "tᵊn"), ("ʔn\u0329", "tᵊn"), ("ʔn", "tᵊn"), ("ʔ", "t"),
    ("aɪ", "I"), ("aʊ", "W"), ("eɪ", "A"), ("ɔɪ", "Y"), ("oʊ", "O"), ("əʊ", "O"),
    ("dʒ", "ʤ"), ("tʃ", "ʧ"), ("əl", "ᵊl"), ("ʲ", ""), ("ɚ", "əɹ"), ("r", "ɹ"), ("x", "k"),
    ("ç", "k"), ("ɐ", "ə"), ("ɬ", "l"), ("\u0303", ""), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"),
    ("ː", ""), ("e", "A"), ("o", "ɔ"), ("ɾ", "T"),
)  # fmt: skip


def her_name(sounds: str) -> str:
    """Before a word with an "r", espeak makes "Lunar" of "Luna", from it."""
    return sounds.replace("lˈuːnɚ ɹ", "lˈuːnə ɹ").replace("mˈoʊnɚ ɹ", "mˈoʊnə ɹ")


def in_its_alphabet(sounds: str) -> str:
    sounds = unicodedata.normalize("NFC", sounds)
    for espeak, own in _ALPHABET:
        sounds = sounds.replace(espeak, own)
    sounds = re.sub(r"(?<!\S)I(?!\S)", "ˌI", sounds)  # the word "I" could not be heard otherwise
    # A syllabic consonant, as at the end of "button".
    sounds = re.sub("(\\S)\u0329", r"ᵊ\1", sounds)
    return re.sub(r"\s+", " ", sounds).strip()


class Kokoro:
    def __init__(self, folder: Path) -> None:
        import onnxruntime
        from piper_tts.phonemize_espeak import ESPEAK_LOCK, EspeakPhonemizer

        onnxruntime.disable_telemetry_events()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = THREADS, 1
        options.enable_mem_pattern = False
        # Keeping its memory while it works makes it a third faster. It gives it back afterwards.
        self._tidy = onnxruntime.RunOptions()
        self._tidy.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        # Waiting threads would take the processor from everything else, also from the loudspeaker.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._model = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._phonemizer, self._alone = EspeakPhonemizer(), ESPEAK_LOCK
        lines = (folder / "tokens.txt").read_text("utf-8").splitlines()
        self._numbers = {line.rpartition(" ")[0]: int(line.rpartition(" ")[2]) for line in lines}
        self._styles = np.memmap(folder / "voices.bin", np.float32, "r").reshape(
            -1, _STYLES, 1, _STYLE
        )

    def sounds(self, sentence: str) -> str:
        with self._alone:  # names are compared by their sound while she speaks
            parts = self._phonemizer.phonemize("en-us", sentence)
        return in_its_alphabet(" ".join(her_name("".join(part)) for part in parts))

    def one(self, sentence: str, number: int, speed: float) -> np.ndarray:
        """The sound of one sentence."""
        known = [self._numbers[s] for s in self.sounds(sentence) if s in self._numbers]
        known = known[:_LONGEST]
        if not known:
            return np.zeros(0, dtype=np.float32)
        names = [given.name for given in self._model.get_inputs()]
        given = (
            np.array([[0, *known, 0]], dtype=np.int64),
            np.array(self._styles[number, min(len(known), _STYLES - 1)]),
            np.array([speed], dtype=np.float32),
        )
        found = self._model.run(None, dict(zip(names, given, strict=True)), self._tidy)
        return found[0].reshape(-1)
