from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketState

from app.auth import authenticate
from app.config import Correction, VoiceSettings
from app.desktop import programs, uia, win32
from app.tools import ToolService
from app.voice import topic
from app.voice.answers import SEND, after_name, ask_again, is_stop, understand_answer, words
from app.voice.compare import Comparison
from app.voice.corrections import correct
from app.voice.engine import RATE, SpeechEngine
from app.voice.listener import (
    LEARN_NAMES,
    LEARN_SENTENCES,
    OWN_VOICE,
    Lessons,
    Listener,
    NameLessons,
    Sentence,
    VoicePrint,
)
from app.voice.practice import Practice
from app.voice.speakable import speakable
from app.voice.speaking import VOICES

log = logging.getLogger(__name__)
voice_router = APIRouter()
# A message is less risky than an approval: whatever matters is asked, and the answer is checked
# strictly. Short sentences of the user reached only 0.29 to 0.46 (25 December 2026).
OWN_VOICE_MESSAGE = 0.35
OWN_VOICE_SHORT = 0.25
# "Yes" is half a second, too short to know a voice well. Measured with ten artificial voices: at
# 0.2, 2 of 3 are recognised, and 1 of 15 others. So a second yes to a question needs less.
OWN_VOICE_ANSWER = 0.2
OWN_VOICE_AGAIN = 0.1
# Compared with earlier answers as well. Measured with ten artificial voices and telephone sound:
# 75% of the right people pass at once instead of 52%, and 16% of others, as before.
OWN_VOICE_LEARNT = 0.28
# Whoever was clearly recognised a moment ago, and answers about as loudly into the same microphone,
# is most likely the same person. 4 of the user's 19 real answers were refused at first until
# 27 December 2026. With this, all of them pass.
CLEAR_SECONDS = 120
CLEAR_LENGTH = 1.5  # seconds of speech
AS_LOUD = 0.5
# Who answers while the last word fades has heard the question.
EARLY = RATE * 4 // 10
AGAIN_SECONDS = 30
NAMES_SECONDS = 120
WORDS_SECONDS = 2
KEPT_SECONDS = 30  # a voice that only read something, in case it reads more
SHORT = 2.0  # seconds
MAX_WAITING_SOUND = 200  # packets of 0.1 seconds, while the models load or work
SAMPLE = "Hello, this is how I sound. Shall I open your calendar, or play some music?"
SEND_QUESTION = "send"  # the preview before a message goes to a company


class VoiceService:
    def __init__(self, folder: Path, data: Path) -> None:
        self.engine = SpeechEngine(folder)
        self.print = VoicePrint(data / "voice_print.json")
        self.comparison = Comparison(data / "voice_samples")
        self.practice = Practice(data / "voice_practice.json")
        self.listening = 0
        self.ready = 0  # how many of them have their models
        self.workers = ThreadPoolExecutor(1, "voice")  # one after another, for all microphones
        self.speakers = ThreadPoolExecutor(1, "speak")
        self._leaving: threading.Timer | None = None

    @property
    def hearing(self) -> Literal["on", "starting", "off"]:
        return "on" if self.ready else "starting" if self.listening else "off"

    async def work(self, function: Any, *arguments: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self.workers, function, *arguments)

    async def speak(self, text: str, voice: str, speed: float) -> bytes:
        """Nothing if voice was turned off meanwhile, because the model would stay in memory."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.speakers, self._speak, text, voice, speed)

    def _speak(self, text: str, voice: str, speed: float) -> bytes:
        return self.engine.speak(text, voice, speed) if self.listening else b""

    async def read(self, text: str, voice: str, speed: float) -> bytes:
        """What the user asked to hear, also while voice is off."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.speakers, self._read, text, voice, speed)

    def _read(self, text: str, voice: str, speed: float) -> bytes:
        if self._leaving:
            self._leaving.cancel()
        try:
            return self.engine.speak(text, voice, speed)
        finally:
            self._leaving = threading.Timer(KEPT_SECONDS, self._leave)
            self._leaving.daemon = True
            self._leaving.start()

    def _leave(self) -> None:
        def free() -> None:
            if not self.listening:
                self.engine.unload()

        with contextlib.suppress(RuntimeError):  # the app is closing
            self.speakers.submit(free)

    async def sample(self, voice: str, speed: float) -> bytes:
        """Works without listening too. Then the model is only loaded for this."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.speakers, self._sample, voice, speed)

    def _sample(self, voice: str, speed: float) -> bytes:
        try:
            return self.engine.speak(SAMPLE, voice, speed)
        finally:
            if not self.listening:
                self.engine.unload()

    def close(self) -> None:
        if self._leaving:
            self._leaving.cancel()
        self.workers.shutdown(wait=True, cancel_futures=True)
        self.speakers.shutdown(wait=True, cancel_futures=True)


def _voice(request: Request) -> VoiceService:
    return request.app.state.voice


class SpeakBody(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    wanted: bool = False  # the user asked for it, so it is read while voice is off too


class SampleBody(BaseModel):
    voice: str = Field(max_length=40)
    speed: float = Field(ge=0.5, le=2)


@voice_router.get("/voice")
def status(request: Request) -> dict[str, Any]:
    voice, settings = _voice(request), request.app.state.settings.current.voice
    known = {"installed": voice.engine.installed, "learned": voice.print.known}
    known["precise_installed"] = voice.engine.exact_installed
    known["best_installed"] = voice.engine.best_installed
    known["recordings"] = voice.comparison.folder.exists()
    voices = [
        {
            "id": key,
            "name": VOICES[key].name,
            "about": VOICES[key].about,
            "slow": VOICES[key].slow,
        }
        for key in voice.engine.voices
    ]
    chosen = settings.model_dump()
    if voices and chosen["voice"] not in voice.engine.voices:
        chosen["voice"] = voices[0]["id"]  # what is really heard
    return known | chosen | {"voices": voices}


@voice_router.post("/voice/speak")
async def speak(request: Request, body: SpeakBody) -> Response:
    voice, settings = _voice(request), request.app.state.settings.current.voice
    if not voice.engine.installed:
        raise HTTPException(409, "The speech models are not installed")
    text = speakable(body.text)
    if not text:
        return Response(status_code=204)
    say = voice.read if body.wanted else voice.speak
    if not (sound := await say(text, settings.voice, settings.own_speed)):
        raise HTTPException(409, "Voice is turned off")
    return Response(sound, media_type="audio/wav")


@voice_router.post("/voice/sample")
async def sample(request: Request, body: SampleBody) -> Response:
    voice = _voice(request)
    if not voice.engine.installed:
        raise HTTPException(409, "The speech models are not installed")
    if body.voice not in voice.engine.voices:
        raise HTTPException(422, "There is no such voice")
    return Response(await voice.sample(body.voice, body.speed), media_type="audio/wav")


@voice_router.delete("/voice/print", status_code=204)
def forget(request: Request) -> None:
    _voice(request).print.forget()


class Conversation:
    """What was said into one microphone, and which question is open."""

    def __init__(
        self, voice: VoiceService, tools: ToolService, settings: Callable[[], VoiceSettings]
    ) -> None:
        self._voice = voice
        self._tools = tools
        self._settings = settings
        self._name = settings().name
        self._listener = Listener(voice.engine, voice.print, early=True)
        self._lessons: Lessons | NameLessons | None = None
        self._question: str | None = None
        self._asked_at = 0
        self._doubted = ("", 0.0)  # the question with a yes in an unclear voice, and when
        self._clear = (0.0, -float(CLEAR_SECONDS))  # how loud the user was, and when

    def instruct(self, message: dict[str, Any]) -> None:
        match message.get("type"):
            case "question":  # it was read aloud; what was said before does not count
                self._question = str(message.get("id"))
                self._asked_at = self._listener.position
            case "no_question":
                self._question = None
            case "learn":
                self._lessons = Lessons()
            case "learn_name":
                self._lessons = NameLessons(self._name)
            case "stop_learning":
                self._lessons = None

    @property
    def speaking(self) -> bool:
        return self._listener.speaking

    def close(self) -> None:
        self._listener.close()

    def feed(self, pcm: bytes) -> list[Sentence]:
        self._listener.asking = self._question is not None
        return self._listener.feed(pcm)

    def understand(self, sentence: Sentence) -> dict[str, Any]:
        if isinstance(self._lessons, NameLessons):
            return self._learn_name(self._lessons, sentence)
        if self._lessons:
            return self._learn(self._lessons, sentence)
        self._note_clear(sentence)
        fixes, known = self._settings().corrections, self._voice.engine.names
        names = self._voice.print.names | _called(self._name, fixes)

        def stops(text: str, *others: str) -> bool:
            """Taken as it was heard, like the answer to a question. One of the two models is
            enough, because it only ever stops."""
            return is_stop(text, self._name, names) or any(
                is_stop(other, self._name, names, clearly=True) for other in others
            )

        stop = stops(sentence.text, sentence.second, sentence.plain)
        # Everything else may be put right: what the user corrected, and names by their sound.
        first, second = (
            correct(text, fixes) for text in (sentence.text, sentence.second or sentence.plain)
        )
        together, too = (correct(text, fixes) for text in (sentence.joined, sentence.joined_second))
        alone = text = known.repair(first, second)
        message, way = after_name(text, self._name, names), "yes"  # empty if only the name was said
        heard_as, other = first, second
        needed = OWN_VOICE_SHORT if sentence.seconds < SHORT else OWN_VOICE_MESSAGE
        own = self._voice.print.known and sentence.similarity >= needed
        # "Luna", a pause, and the rest. Together they are understood better, even if the name alone
        # was understood too: "Open Work Under" became "Luna, open War Thunder". Or only the model
        # understood the name whose text does not count, which then has to be clear.
        ways = (
            ("joined", together, too, False),
            ("joined", too, together, True),
            ("other model", second, first, True),
        )
        for how, reading, opinion, clearly in ways if message is None and not stop else ():
            right = known.repair(reading, opinion)
            called = after_name(right, self._name, names, clearly)
            if called or (called == "" and how != "joined"):
                text, message, way, heard_as, other = right, called, how, reading, opinion
                if how == "joined":
                    stop = stops(sentence.joined, sentence.joined_second)
                break
        free = own and not self._question and not self._settings().name_needed
        if message is None and free and len(words(text)) > 1:
            message, way = text, "not needed"
        heard = {"type": "heard", "text": text, "own": own, "stop": stop, "message": message}
        heard["ended"] = sentence.ended
        # Helps to guess what was really said: the other reading, or this one as it was before a
        # name was put right.
        heard["other"] = _differs(text, other, heard_as)
        # If the interface sent the piece before already, it only takes the rest.
        heard |= {"start": sentence.start, "alone": alone}
        heard["alone_other"] = _differs(alone, second, first)
        # The name takes a third of a second, too short to know a voice. This only says that it is
        # not clearly somebody else, and only lets the app listen for a sentence.
        heard["maybe"] = self._voice.print.known and sentence.similarity >= OWN_VOICE_AGAIN
        heard["joined"] = sentence.joined_start if way == "joined" else None
        # Helps to find out why something was not understood. The words are never kept.
        log.info(
            "Heard %.1f s, level %.3f, voice %.2f, name %s, question %s",
            sentence.seconds,
            sentence.level,
            sentence.similarity,
            way if message is not None else "no",
            "open" if self._question else "none",
        )
        if self._question and sentence.start >= self._asked_at - EARLY:
            heard |= self._answer(self._question, sentence)
            result = heard.get("decision") or f"not counted because of the {heard.get('unclear')}"
            log.info("As an answer: %s%s", result, ", heard twice" if sentence.twice else "")
        return heard

    def _note_clear(self, sentence: Sentence) -> None:
        if (
            self._voice.print.known
            and sentence.similarity >= OWN_VOICE
            and sentence.seconds >= CLEAR_LENGTH
        ):
            self._clear = (sentence.level, time.monotonic())

    def _goes_on(self, sentence: Sentence) -> bool:
        """Whether the user was clearly heard just before, and this is about as loud."""
        level, when = self._clear
        recent = time.monotonic() - when < CLEAR_SECONDS
        return recent and sentence.level >= level * AS_LOUD > 0

    def _learn(self, lessons: Lessons, sentence: Sentence) -> dict[str, Any]:
        problem = lessons.add(sentence)
        if (result := lessons.result) is not None:
            self._voice.print.save(result)
            self._lessons = None
        return {
            "type": "lesson",
            "done": min(lessons.done, LEARN_SENTENCES),
            "learned": result is not None,
            "problem": problem,
            "text": sentence.text,
        }

    def _learn_name(self, lessons: NameLessons, sentence: Sentence) -> dict[str, Any]:
        problem = lessons.add(sentence)
        if lessons.over:
            self._voice.print.save_names(lessons.names)
            self._lessons = None
        return {
            "type": "name_lesson",
            "done": lessons.understood,
            "over": lessons.over,
            "learned": lessons.understood >= LEARN_NAMES,
            "problem": problem,
        }

    def _answer(self, question_id: str, sentence: Sentence) -> dict[str, Any]:
        if question_id == SEND_QUESTION:
            phrases = {"allow": SEND}
        else:
            question = self._tools.waiting.get(question_id)
            if question is None:
                self._question = None
                return {}
            phrases = question.phrases
        said = sentence.text
        if (decision := understand_answer(said, phrases)) is None and sentence.twice:
            said, decision = sentence.twice, understand_answer(sentence.twice, phrases)
        answer = {"question": question_id, "decision": decision, "unclear": None}
        if decision is None:
            return answer | {"unclear": "words", "aloud": ask_again("words")}
        # Anybody may say no, but only the user can allow something.
        doubted, when = self._doubted
        again = doubted == question_id and time.monotonic() - when < AGAIN_SECONDS
        is_short, prints = sentence.seconds < SHORT, self._voice.print
        learnt = prints.answer_similarity(sentence.vector) if is_short else None
        if is_short:
            enough = OWN_VOICE_AGAIN if again or self._goes_on(sentence) else OWN_VOICE_ANSWER
            own = sentence.similarity >= enough
            own = own or (learnt is not None and learnt >= OWN_VOICE_LEARNT)
        else:
            own = sentence.similarity >= OWN_VOICE
        if decision != "decline" and not own:
            self._doubted = (question_id, time.monotonic())
            return answer | {"decision": None, "unclear": "voice", "aloud": ask_again("voice")}
        if decision != "decline" and is_short:
            prints.save_answer(sentence.vector)
        self._question, self._doubted = None, ("", 0.0)
        if question_id != SEND_QUESTION:
            # A sentence that declines can be anybody's, about anything, so it is not kept.
            spoken = "no" if decision == "decline" else said
            self._tools.decide(question_id, decision, spoken)
        return answer


def _differs(text: str, *readings: str) -> str | None:
    """The first reading that has other words than the text."""
    return next((each for each in readings if each and words(each) != words(text)), None)


def _called(name: str, fixes: list[Correction]) -> set[str]:
    """What the user corrected into the name, in the form of the names that were taught."""
    heard = (words(fix.heard) for fix in fixes if words(fix.meant) == words(name))
    return {"".join(said).replace("oo", "u") for said in heard if len(said) <= 2}


@voice_router.websocket("/voice")
async def listen(socket: WebSocket) -> None:
    state = socket.app.state
    if not await authenticate(socket, state.policy):
        return
    voice: VoiceService = state.voice
    if not voice.engine.installed:
        await socket.send_json({"type": "problem", "message": "The speech models are missing."})
        await socket.close()
        return
    incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    reader = asyncio.create_task(_read(socket, incoming))
    naming: asyncio.Task[None] | None = None
    conversation: Conversation | None = None
    ready = False
    voice.listening += 1
    try:
        started = time.monotonic()
        chosen = state.settings.current.voice
        await voice.work(voice.engine.load, chosen.voice, chosen.precise, chosen.best)
        log.info("The speech models were loaded in %.1f s", time.monotonic() - started)
        conversation = await voice.work(
            Conversation, voice, state.tools, lambda: state.settings.current.voice
        )
        naming = asyncio.create_task(
            _expect_names(voice, lambda: state.settings.current.voice, state.chat.lately)
        )
        await socket.send_json({"type": "ready", "learned": voice.print.known})
        ready = True
        voice.ready += 1
        speaking = False
        pending: list[Sentence] = []

        async def tell(more: bool) -> None:
            for sentence in pending:
                await socket.send_json(conversation.understand(sentence) | {"more": more})
            pending.clear()

        while (message := await incoming.get()).get("type") != "closed":
            if "bytes" not in message:
                conversation.instruct(message)
                continue
            sentences = await voice.work(conversation.feed, message["bytes"])
            # Understanding a sentence takes a second or two. What the microphone heard meanwhile
            # is looked at first: whoever talks again already has not finished.
            if pending and (sentences or conversation.speaking):
                await tell(more=True)
            if conversation.speaking != speaking:
                speaking = conversation.speaking
                if speaking:
                    state.cloud.wake()
                await socket.send_json({"type": "speaking", "on": speaking})
            pending += sentences
            if pending and incoming.empty():
                await tell(more=speaking)
    except WebSocketDisconnect:
        pass
    except Exception:
        # The speech models and a closed socket both report a RuntimeError.
        if socket.client_state is not WebSocketState.DISCONNECTED:
            log.exception("Listening failed")
            message = "Listening failed. See the log."
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await socket.send_json({"type": "problem", "message": message})
    finally:
        reader.cancel()
        if naming:
            naming.cancel()
        voice.listening -= 1
        voice.ready -= ready
        if conversation:  # before the models go
            await voice.work(conversation.close)
        if not voice.listening:
            await voice.work(voice.engine.unload)  # frees 1 to 2.5 GB


async def _expect_names(
    voice: VoiceService,
    settings: Callable[[], VoiceSettings],
    lately: Callable[[], list[str]],
) -> None:
    """Keeps telling the speech recognition the user's words, which count at once when they are
    changed, names from the newest answers, and which programs there are. All of it stays on this
    laptop."""

    def look() -> list[str]:
        open_now = [window.app for window in win32.windows()]
        return programs.spoken_names(programs.catalogue(), open_now)

    names: list[str] = []
    looked, told = -float(NAMES_SECONDS), None
    while True:
        own = [*settings().expected, *topic.names(lately())]
        if (now := [*own, *names]) != told:
            await asyncio.to_thread(voice.engine.expect, now, len(own))
            told = now
        # Her name and the user's words do not wait until all programs are found.
        if time.monotonic() - looked >= NAMES_SECONDS:
            looked = time.monotonic()
            try:
                names = await uia.on_worker(look)
            except (uia.Gone, OSError):
                pass
            except Exception:  # or nothing new would be expected any more
                log.exception("The names of the programs could not be read")
            continue
        await asyncio.sleep(WORDS_SECONDS)


async def _read(socket: WebSocket, incoming: asyncio.Queue[dict[str, Any]]) -> None:
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if sound := message.get("bytes"):
                if incoming.qsize() < MAX_WAITING_SOUND:
                    incoming.put_nowait({"bytes": sound})
            elif text := message.get("text"):
                incoming.put_nowait(dict(json.loads(text)))
    except (RuntimeError, ValueError, TypeError):
        pass
    finally:
        incoming.put_nowait({"type": "closed"})
