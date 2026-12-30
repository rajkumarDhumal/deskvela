"""Measures how well the app understands speech, with its own code and the installed models.

Run from the backend folder, with nothing else heavy running:
    uv run python ../tools/hearing.py                      the check part, a few minutes
    uv run python ../tools/hearing.py --part tune          to try something. Never tune on "check"
    uv run python ../tools/hearing.py --hear quick both    which models listen
    uv run python ../tools/hearing.py --sound headset      in another sound
    uv run python ../tools/hearing.py --some 20            only so many of each kind
    uv run python ../tools/hearing.py --save before.json   and later --against before.json

What is spoken:
- talk: people from all over India on their phones, talking freely
- questions: people from India who read questions, many with a name
- names, ordinary, short, calls: sentences.json, in the voices of the app

The first run downloads 90 MB of recordings into PersonalAI/hearing, each with a checksum. They are
not a part of this repository. Sources and licences are in hearing/recordings.json. It also takes a
few minutes longer, because the app's voices have to say their sentences.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import statistics
import sys
import tempfile
import time
import urllib.request
import wave
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np  # noqa: E402

from app.config import EXPECTED_WORDS, app_home  # noqa: E402
from app.voice.answers import after_name, is_stop, understand_answer, words  # noqa: E402
from app.voice.engine import RATE, SpeechEngine  # noqa: E402
from app.voice.listener import Listener, VoicePrint  # noqa: E402
from app.voice.speaking import KINDS, Voice  # noqa: E402

HERE = Path(__file__).parent / "hearing"
KEPT = app_home() / "hearing"
NAME = "Deskvela"
HEAR = {"quick": (False, False), "both": (True, False), "best": (False, True)}  # precise, best
SILENCE = np.zeros(RATE * 12 // 10, dtype=np.float32)  # so that the end is noticed
# Speakers of the app's voice models: Kokoro's Hindi ones speak English with an accent.
SPEAKERS = {
    "tune": {
        "hindi woman": ("speak_kokoro", 31),
        "hindi man": ("speak_kokoro", 33),
        "bella": ("speak_kokoro", 2),
    },
    "check": {
        "hindi woman 2": ("speak_kokoro", 32),
        "hindi man 2": ("speak_kokoro", 34),
        "ava": ("speak", 0),
    },
}


@dataclass(frozen=True)
class Clip:
    kind: str
    text: str
    speaker: str
    sound: Callable[[], np.ndarray]
    names: tuple[str, ...] = ()


# Recordings --------------------------------------------------------------------------------------


def fetch(url: str, start: int | None = None, stop: int | None = None) -> bytes:
    head = {"User-Agent": "deskvela-hearing"}
    if start is not None:
        head["Range"] = f"bytes={start}-{stop - 1}"
    for wait in (1, 3, 9, 0):
        try:
            asked = urllib.request.Request(url, headers=head)  # noqa: S310
            with urllib.request.urlopen(asked, timeout=60) as answer:  # noqa: S310
                if start is not None and answer.status != 206:
                    raise OSError("The server does not send parts of a file")
                return answer.read()
        except OSError:
            if not wait:
                raise
            time.sleep(wait)
    raise AssertionError


def unsnap(packed: bytes) -> bytes:
    """One talk is a part of a large file: some blocks packed with Snappy, which need no others."""
    out, at = bytearray(), 0
    while at < len(packed):
        tag = packed[at]
        if tag & 3 == 0:  # as it is
            size, at = tag >> 2, at + 1
            if size >= 60:
                size, at = int.from_bytes(packed[at : at + size - 59], "little"), at + size - 59
            out += packed[at : at + size + 1]
            at += size + 1
            continue
        if tag & 3 == 1:  # the same as something before
            size, back, at = ((tag >> 2) & 7) + 4, (tag >> 5) << 8 | packed[at + 1], at + 2
        else:
            wide = 2 if tag & 3 == 2 else 4
            size, back = (tag >> 2) + 1, int.from_bytes(packed[at + 1 : at + 1 + wide], "little")
            at += 1 + wide
        begin = len(out) - back
        out += (
            out[begin : begin + size] if back >= size else (out[begin:] * (size // back + 1))[:size]
        )
    return bytes(out)


def recording(clip: dict, base: str) -> Path:
    file = KEPT / f"{clip['sha256'][:20]}.wav"
    if not file.exists():
        data = fetch(base + clip["file"], clip.get("start"), clip.get("stop"))
        if "start" in clip:
            data = unsnap(data)[clip["skip"] : clip["skip"] + clip["size"]]
        if hashlib.sha256(data).hexdigest() != clip["sha256"]:
            raise SystemExit(f"This is not the recording that was chosen: {clip['file']}")
        unfinished = file.with_suffix(".tmp")
        unfinished.write_bytes(data)
        unfinished.replace(file)
    return file


def read(data: Path | bytes) -> np.ndarray:
    """16,000 values a second, between -1 and 1."""
    with wave.open(str(data) if isinstance(data, Path) else io.BytesIO(data)) as file:
        rate = file.getframerate()
        sound = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(np.float64) / 32768
    return at_rate(sound, rate)


def at_rate(sound: np.ndarray, rate: int) -> np.ndarray:
    """Without what is too high for the new rate, which would come back as noise."""
    if rate == RATE:
        return sound.astype(np.float32)
    edge, wanted = rate // 10, round(len(sound) * RATE / rate)  # or the end flows into the start
    sound = np.pad(sound, (edge, edge + -(len(sound) + 2 * edge) % rate))
    size = len(sound) * RATE // rate
    found = np.fft.irfft(np.fft.rfft(sound)[: size // 2 + 1], size) * (RATE / rate)
    return found[edge * RATE // rate :][:wanted].astype(np.float32)


# Other sound -------------------------------------------------------------------------------------


def loudness(sound: np.ndarray) -> float:
    loud = np.abs(sound) > 0.05 * max(float(np.abs(sound).max(initial=0)), 1e-6)
    return float(np.sqrt(np.mean(sound[loud] ** 2))) if loud.any() else 1e-6


def chance(text: str) -> np.random.Generator:
    """The same noise for the same sentence each time."""
    return np.random.default_rng(int(hashlib.sha256(text.encode()).hexdigest()[:8], 16))


def headset(clip: Clip, sound: np.ndarray, _others: list[Clip]) -> np.ndarray:
    """A Bluetooth headset in telephone quality: narrow, coarse, with a soft hiss."""
    hiss = chance(clip.text).normal(0, loudness(sound) * 10 ** (-25 / 20), len(sound))
    parts, hertz = np.fft.rfft(sound + hiss), np.fft.rfftfreq(len(sound), 1 / RATE)
    parts *= np.clip((hertz - 240) / 120, 0, 1) * np.clip((3570 - hertz) / 340, 0, 1)
    narrow = np.fft.irfft(parts, len(sound))
    loudest = max(float(np.abs(narrow).max(initial=0)), 1e-6)
    coarse = np.sign(narrow) * np.log1p(255 * np.abs(narrow) / loudest) / np.log(256)
    coarse = np.round(coarse * 127) / 127
    return (np.sign(coarse) * (256 ** np.abs(coarse) - 1) / 255 * loudest).astype(np.float32)


def second_voice(clip: Clip, sound: np.ndarray, others: list[Clip]) -> np.ndarray:
    """Somebody else talks in the same room, 10 decibels quieter."""
    rest = [other for other in others if other.speaker != clip.speaker] or others
    voice = np.resize(rest[int(chance(clip.text).integers(len(rest)))].sound(), len(sound))
    return (sound + voice * loudness(sound) / loudness(voice) * 10 ** (-10 / 20)).astype(np.float32)


SOUNDS = {"clean": lambda _clip, sound, _others: sound, "headset": headset, "voice": second_voice}


# What is said ------------------------------------------------------------------------------------


def recorded(part: str) -> Iterator[Clip]:
    given = json.loads((HERE / "recordings.json").read_text("utf-8"))
    clips = [clip for clip in given["clips"] if clip["part"] == part]
    KEPT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        files = pool.map(lambda c: recording(c, given["sources"][c["source"]]["base"]), clips)
        for clip, file in zip(clips, files, strict=True):
            names = tuple(name for name in given["own_words"][part] if said(name, clip["text"]))
            kind = "talk" if clip["source"] == "monsoon" else "questions"
            quiet = np.zeros(RATE * 4 // 10 if kind == "talk" else 0, dtype=np.float32)
            yield Clip(
                kind,
                clip["text"],
                clip["speaker"],
                lambda f=file, q=quiet: np.concatenate([q, read(f)]),
                names,
            )


def spoken(engine: SpeechEngine, part: str) -> Iterator[Clip]:
    """In the app's own voices. Each sentence is said when it is needed, and kept: that is slow."""
    given, models = json.loads((HERE / "sentences.json").read_text("utf-8")), {}
    folder = KEPT / "spoken"
    folder.mkdir(parents=True, exist_ok=True)
    kinds = given["parts"][part] | {"short": [[text] for text in given["short"]]}
    kinds["calls"] = [[text.replace("{name}", NAME)] for text in given["calls"]]

    def say(speaker: str, text: str) -> np.ndarray:
        file = folder / f"{hashlib.sha256(f'{speaker} {text}'.encode()).hexdigest()[:20]}.wav"
        if not file.exists():
            model, number = SPEAKERS[part][speaker]
            style = Voice(
                speaker, "", "kokoro" if "kokoro" in model else "supertonic", model, number
            )
            if model not in models:
                models[model] = KINDS[style.kind](engine._path(model))
            sound, rate = models[model].say(text, style, 0.95)
            pause = np.zeros(RATE // 4)
            sound = np.concatenate([pause, at_rate(sound.astype(np.float64), rate) * 0.6, pause])
            with wave.open(str(file), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
        return read(file)

    for speaker, (model, _) in SPEAKERS[part].items():
        if not engine._path(model).exists():
            print(f"Without {speaker}: this voice is not installed")
            continue
        for kind, sentences in kinds.items():
            for text, *names in sentences:
                yield Clip(kind, text, speaker, partial(say, speaker, text), tuple(names))


# Counting ----------------------------------------------------------------------------------------

_ONES = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
    fifteen sixteen seventeen eighteen nineteen""".split()  # noqa: SIM905
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SAME = {
    "ok": "okay", "mr": "mister", "dr": "doctor", "til": "till", "cannot": "can not",
    "colour": "color", "grey": "gray", "favourite": "favorite", "centre": "center",
    "neighbour": "neighbor", "neighbourhood": "neighborhood", "travelled": "traveled",
    "theatre": "theater", "organisation": "organization", "realise": "realize",
}  # fmt: skip
_FILLERS = {"uh", "um", "hmm", "hm", "mm", "ah", "ahh", "er", "erm"}


def number(n: int) -> str:
    if n < 100:
        return _ONES[n] if n < 20 else _TENS[n // 10 - 2] + (f" {_ONES[n % 10]}" if n % 10 else "")
    for size, name in ((1_000_000, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{number(n // size)} {name}" + (f" {number(n % size)}" if n % size else "")
    raise AssertionError


def figures(match: re.Match[str]) -> str:
    n = int(match[0].replace(",", ""))
    if "," not in match[0] and (1100 <= n < 2000 or 2010 <= n < 2100) and n % 100 >= 10:
        return f"{number(n // 100)} {number(n % 100)}"  # a year
    return number(min(n, 999_999_999))


def letters(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def said(name: str, text: str) -> bool:
    """However its parts are put together: "fast API" is FastAPI."""
    pattern = r"[^a-z0-9]*".join(letters(name))
    return re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", text.lower()) is not None


def plain(text: str, names: tuple[str, ...]) -> list[str]:
    """The words to compare. Numbers as words, each name as one word, without fillers."""
    text = text.lower().replace("’", "'").replace("%", " percent").replace("&", " and ")
    for name in sorted(names, key=len, reverse=True):
        pattern = r"[^a-z0-9]*".join(letters(name))
        text = re.sub(
            rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", re.sub(r"\d", "x", letters(name)), text
        )
    text = re.sub(r"\d{1,3}(?:,\d{3})+|\d+", figures, text)
    found = [_SAME.get(word, word) for word in words(text) if word not in _FILLERS]
    return " ".join(found).replace("'", "").split()


def wrong_words(wanted: list[str], heard: list[str]) -> int:
    row = list(range(len(heard) + 1))
    for i, word in enumerate(wanted, 1):
        last, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (word != other))
    return row[-1]


def difference(
    before: list[int], now: list[int], all_words: list[int]
) -> tuple[float, float, float]:
    """In wrong words per 100, and between which numbers it is in 95 of 100 draws of these clips."""
    rng = np.random.default_rng(1)
    pick = rng.integers(0, len(now), (4000, len(now)))
    change, size = np.array(now) - np.array(before), np.array(all_words)
    drawn = 100 * change[pick].sum(1) / size[pick].sum(1)
    return 100 * change.sum() / size.sum(), *np.percentile(drawn, [2.5, 97.5])


# Listening ---------------------------------------------------------------------------------------


def understand(engine: SpeechEngine, clip: Clip, sound: np.ndarray) -> dict:
    """What the app makes of it, what the models wrote, and how long that took. The sound goes
    through the same steps as that of the microphone, so it is also cut into sentences."""
    nobody = VoicePrint(Path(tempfile.gettempdir()) / "nobody.json")
    listener = Listener(engine, nobody)
    listener.asking = clip.kind == "short"
    pcm = (np.clip(np.concatenate([sound, SILENCE]), -1, 1) * 32767).astype("<i2").tobytes()
    started = time.perf_counter()
    found = listener.feed(pcm)
    took = time.perf_counter() - started
    return {
        "said": clip.text,
        "text": " ".join(engine.names.repair(one.text, one.second or one.plain) for one in found),
        "raw": " ".join(one.text for one in found),
        "other": " ".join(one.second or one.plain for one in found),
        "seconds": took,
    }


def right(clip: Clip, one: dict) -> bool:
    """Whether the app would do what was meant."""
    if (
        clip.kind == "short"
    ):  # the answer to a question is taken as it was heard, and only the quick model listens
        phrases = {"allow": "do it", "delete": "delete it"}
        same = understand_answer(one["raw"], phrases) == understand_answer(clip.text, phrases)
        return same and is_stop(one["raw"], NAME) == is_stop(clip.text, NAME)
    if clip.kind == "calls":  # it is enough that one of the two models understood the name
        return (
            after_name(one["text"], NAME) is not None
            or after_name(one["other"], NAME, clearly=True) is not None
        )
    return not wrong_words(plain(clip.text, clip.names), plain(one["text"], clip.names))


def show(
    title: str, clips: list[Clip], results: list[dict], names: list[str], old: list[dict] | None
) -> None:
    all_names = tuple({name for clip in clips for name in clip.names})
    for clip, one in zip(clips, results, strict=True):
        wanted = plain(clip.text, all_names)
        one["wrong"], one["words"] = wrong_words(wanted, plain(one["text"], all_names)), len(wanted)
    there = sum(
        said(name, one["text"])
        for clip, one in zip(clips, results, strict=True)
        for name in clip.names
    )
    invented = sum(
        said(name, one["text"]) and not said(name, clip.text)
        for clip, one in zip(clips, results, strict=True)
        for name in names
        if len(name) > 3
    )
    wrong, size = [one["wrong"] for one in results], [one["words"] for one in results]
    good = sum(right(clip, one) for clip, one in zip(clips, results, strict=True))
    row = [title, f"{len(clips)}", f"{100 * sum(wrong) / max(1, sum(size)):.1f}"]
    row += [
        f"{there} of {all_}" if (all_ := sum(len(clip.names) for clip in clips)) else "",
        f"{invented}",
    ]
    row += [f"{good}", f"{statistics.median(one['seconds'] for one in results):.2f} s"]
    if old:
        change, low, high = difference([one["wrong"] for one in old], wrong, size)
        row.append(f"{change:+.1f} ({low:+.1f} to {high:+.1f})")
    print("| " + " | ".join(row) + " |", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--part", choices=["tune", "check"], default="check")
    parser.add_argument("--hear", nargs="+", choices=list(HEAR), default=["both"])
    parser.add_argument("--sound", nargs="+", choices=list(SOUNDS), default=["clean"])
    parser.add_argument(
        "--kind", nargs="+", help="talk, questions, names, ordinary, short or calls"
    )
    parser.add_argument("--some", type=int, help="only so many of each kind")
    parser.add_argument("--save", type=Path, help="keep every text in this file")
    parser.add_argument("--against", type=Path, help="compare with such a file")
    parser.add_argument("--show", action="store_true", help="print what was not understood")
    args = parser.parse_args()

    engine = SpeechEngine(app_home() / "voice")
    if not engine.installed:
        raise SystemExit("The speech models are missing. Run tools/setup_voice.ps1 first.")
    given = json.loads((HERE / "recordings.json").read_text("utf-8"))
    sentences = json.loads((HERE / "sentences.json").read_text("utf-8"))
    kinds: dict[str, list[Clip]] = {}
    for clip in [*recorded(args.part), *spoken(engine, args.part)]:
        if not args.kind or clip.kind in args.kind:
            kinds.setdefault(clip.kind, []).append(clip)
    for kind, clips in kinds.items():  # spread over all speakers
        if args.some and args.some < len(clips):
            kinds[kind] = [clips[at * len(clips) // args.some] for at in range(args.some)]
    old = json.loads(args.against.read_text("utf-8")) if args.against else {}
    kept: dict[str, list[dict]] = {}

    titles = ["Listening, sound, kind", "Clips", "Wrong words in 100", "Names right"]
    titles += ["Names nobody said", "Right", "Time", *(["Change"] if old else [])]
    print("| " + " | ".join(titles) + " |\n|---|" + "--:|" * (len(titles) - 1))
    for how in args.hear:
        precise, best = HEAR[how]
        engine.unload()
        engine.load("", precise, best)
        for sound in args.sound:
            for kind, clips in kinds.items():
                # Her name, the words that are there from the start, the user's own, then programs.
                own = (
                    given["own_words"][args.part]
                    if kind in ("talk", "questions")
                    else sentences["own_words"][args.part]
                )
                names = [NAME, *EXPECTED_WORDS, *own, *sentences["programs"]]
                engine.expect(names, 1 + len(EXPECTED_WORDS) + len(own))
                results = []
                for clip in clips:
                    results.append(
                        understand(engine, clip, SOUNDS[sound](clip, clip.sound(), clips))
                    )
                title = f"{how}, {sound}, {kind}"
                before = old.get(title)
                if before and [one["said"] for one in before] != [clip.text for clip in clips]:
                    before = None  # other clips
                show(title, clips, results, names, before)
                kept[title] = results
                if args.show:
                    for clip, one in zip(clips, results, strict=True):
                        if not right(clip, one):
                            print(f"    {clip.text}\n      {one['text']}")
    engine.unload()
    if args.save:
        args.save.write_text(json.dumps(kept, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
