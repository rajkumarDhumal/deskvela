"""Cohere Transcribe 2 Nano, the model that understands whole sentences best.

It runs directly and not through sherpa-onnx: 2.0.4, the newest version, opens these files without
an error and then understands nothing. What happens here is what the version after it does (their
pull requests 4481 and 4535): the same numbers for the sound, the same first tokens, and the
likeliest token each time.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

_RATE = 16_000
_HOP, _WINDOW, _FFT, _BANDS = 160, 400, 512, 128  # 10 and 25 ms
_KIND = "cohere-transcribe-2"
_FIRST = ("▁", "<|startofcontext|>", "<|startoftranscript|>", "<|pnc|>", "<|verbatim|>", "<|en|>")
_END = "<|endoftext|>"
_SPECIAL = 255  # tokens below this are no text
_PER_SECOND, _AT_LEAST = 12, 32  # tokens. Nobody speaks faster, so more is a loop
_SILENT = 1.0  # no band ever leaves its mean by more: there is no sound at all


def _bands() -> np.ndarray:
    """How much each frequency counts for each band: triangles on Slaney's scale up to 8 kHz."""

    def hertz(mel: np.ndarray) -> np.ndarray:
        return np.where(mel <= 15, mel * 200 / 3, 1000 * np.exp((mel - 15) * np.log(6.4) / 27))

    highest = 15 + 27 * np.log(_RATE / 2 / 1000) / np.log(6.4)
    edges = hertz(np.linspace(0, highest, _BANDS + 2))
    left, middle, right = (edges[at : at + _BANDS, None] for at in range(3))
    places = np.arange(_FFT // 2 + 1) * _RATE / _FFT
    rising, falling = (places - left) / (middle - left), (right - places) / (right - middle)
    return (np.maximum(0, np.minimum(rising, falling)) * 2 / (right - left)).astype(np.float32).T


def _window() -> np.ndarray:
    padded = np.zeros(_FFT, dtype=np.float32)
    begin = (_FFT - _WINDOW) // 2
    padded[begin : begin + _WINDOW] = np.hanning(_WINDOW)
    return padded


_BAND, _FADE = _bands(), _window()


def features(sound: np.ndarray) -> np.ndarray | None:
    """What the model gets to see: (1, 128, one for each 10 ms). Nothing if there is no sound."""
    steps = len(sound) // _HOP
    if steps < 2:
        return None
    sound = np.asarray(sound, dtype=np.float32)
    sharper = np.concatenate([sound[:1], sound[1:] - np.float32(0.97) * sound[:-1]])
    pieces = np.lib.stride_tricks.sliding_window_view(np.pad(sharper, _FFT // 2), _FFT)
    spectrum = np.fft.rfft(pieces[::_HOP][:steps] * _FADE, axis=1)
    power = (spectrum.real**2 + spectrum.imag**2).astype(np.float32) @ _BAND
    loud = np.log(power + np.float32(2.0**-24)).astype(np.float64)
    even = (loud - loud.mean(0)) / (loud.std(0, ddof=1) + 1e-5)
    return even.T[None].astype(np.float32) if np.abs(even).max() > _SILENT else None


def spelled(tokens: list[int], pieces: list[str]) -> str:
    """The text of some tokens. A rare sign comes as its single bytes: <0xE2>."""
    found = bytearray()
    for token in tokens:
        if token < _SPECIAL:
            continue
        if byte := re.fullmatch(r"<0x([0-9A-F]{2})>", pieces[token]):
            found.append(int(byte[1], 16))
        else:
            found += pieces[token].replace("▁", " ").encode()
    return found.decode("utf-8", "replace").strip()


class Cohere:
    def __init__(self, folder: Path, threads: int) -> None:
        import onnxruntime

        onnxruntime.disable_telemetry_events()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
        options.log_severity_level = 3
        # Waiting threads would take the processor from everything else, as in kokoro.py.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")

        def load(part: str) -> Any:
            file = str(folder / f"cohere-{part}.int8.onnx")
            return onnxruntime.InferenceSession(file, options, providers=["CPUExecutionProvider"])

        self._encoder, self._decoder = load("encoder"), load("decoder")
        kind = self._encoder.get_modelmeta().custom_metadata_map.get("model_type", "")
        if not kind.startswith(_KIND):
            raise ValueError(f"This is another model: {kind!r}")
        lines = (folder / "tokens.txt").read_text("utf-8").splitlines()
        self._pieces = [line.rpartition(" ")[0] for line in lines]
        numbers = {piece: at for at, piece in enumerate(self._pieces)}
        self._first, self._end = [numbers[piece] for piece in _FIRST], numbers[_END]
        layers, _, *rest = self._decoder.get_inputs()[1].shape
        self._empty = np.zeros((layers, 1, *rest), dtype=np.float32)  # what was written so far

    def hear(self, sound: np.ndarray, stale: Callable[[], bool] = lambda: False) -> str:
        """The text of one sentence, or nothing if it is not wanted any more."""
        if (seen := features(sound)) is None:
            return ""
        cross = dict(
            zip(
                ("n_layer_cross_k", "n_layer_cross_v"),
                self._encoder.run(None, {"mel": seen}),
                strict=True,
            )
        )
        places = self._empty.shape[3] - len(self._first)
        most = min(max(_AT_LEAST, seen.shape[2] * _PER_SECOND // 100), places)
        keys = values = self._empty
        given, at = self._first, 0
        found: list[int] = []
        while len(found) < most and not stale():
            state: dict[str, Any] = {
                "tokens": np.array([given], dtype=np.int64),
                "in_n_layer_self_k_cache": keys,
                "in_n_layer_self_v_cache": values,
                "offset": np.array(at, dtype=np.int64),
            }
            scores, keys, values = self._decoder.run(None, state | cross)
            at += len(given)
            if (best := int(scores[0, -1].argmax())) == self._end:
                return spelled(found, self._pieces)
            found.append(best)
            given = [best]
        return "" if stale() else spelled(found, self._pieces)
