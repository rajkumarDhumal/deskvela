# Task: better voice

## Goal

Make talking to the assistant feel good:

1. **Hear better**: fewer wrong words, above all for Indian English and for names (people, programs, projects, products).
2. **Answer faster**: less time between the last spoken word and the first sound of the answer.
3. **Sound more natural**: smoother speech, better pauses, no awkward silence while she works.

Speech stays on the laptop. Recordings are never stored or sent, except the ones the user deliberately makes in the microphone
comparison and practice screens.

## Read first

- `ARCHITECTURE.md`, the parts about voice and about a reply
- `TECHNICAL_DECISIONS.md`: D33, D46, D48, D49, D77, D83, D91, D92, D118, D126 onwards, D131, D134, D135, and everything near
  them about listening. It records what was measured and what did **not** help. Do not repeat a failed experiment without a
  new reason.
- `docs/RESEARCH.md` and `docs/BENCHMARKS.md`
- `SECURITY.md`

## How the voice works today

The interface records the microphone and sends it to the backend over the `/voice` WebSocket
(`backend/app/voice/routes.py`, classes `VoiceService` and `Conversation`).

| Step | Where |
|:--|:--|
| Cut the sound into sentences (Silero voice detector) | `voice/listener.py`, `Listener.feed` |
| Start understanding before it is certain the sentence ended | `voice/early.py` |
| Speech to text | `voice/engine.py`, `SpeechEngine.transcribe`, `hear`, `early` |
| Choose between the two models' texts | `voice/engine.py`, `choose` and `sensible` |
| Names the models should expect | `SpeechEngine.expect`, `voice/topic.py`, `_expect_names` in `routes.py` |
| The user's own corrections and practice | `voice/corrections.py`, `voice/practice.py` |
| Whose voice it is | `VoicePrint` in `voice/listener.py`, thresholds at the top of `voice/routes.py` |
| What the sentence means (message, stop, yes or no) | `voice/answers.py` |
| Written text to speakable text | `voice/speakable.py` |
| Text to speech | `voice/speaking.py`, `voice/kokoro.py` |
| Microphone comparison | `voice/compare.py` |
| The interface side: when a sentence is over, when to send, interrupting | `frontend/src/voice.ts`, `voiceSession.ts`, `reader.ts` |
| The language model | `backend/app/cloud/claude_cli.py` (also `codex_cli.py`), `chat.py`, `routing.py` |

Models are pinned with checksums in `config/runtime.json` and installed by `tools/setup_voice.ps1` into
`%LOCALAPPDATA%\PersonalAI\voice`. Settings are in `[voice]` of `config/default.toml`.

- **Quick model:** Parakeet Unified 0.6B, int8. It always listens and also tells whether a sentence sounds finished.
- **Exact model:** Qwen3-ASR 0.6B, for some sentences, told which names to expect. Since D118 its text counts only if it adds
  an expected name.
- **Voices:** Kokoro (most natural, slowest), Piper and Supertonic.
- A sentence is over after 0.7 s of silence; an unfinished-sounding one waits longer (D91).
- One Claude process is started ahead and waits for the next message (D134).

## What is already known

- On recorded Indian English, wrong words per 100 were about 5.8 clean, 10.9 as through a headset and 22.7 with a second
  voice (D118). A larger model did far better (about 1.9, 6.5 and 13.8) but needs about 3.6 GB of memory and half a second per
  second of speech, so it was not chosen. It may be offered as an option, never as a silent default.
- Hotwords in the recogniser did not help and were much slower. Two noise-removal models did not help either.
- Short sentences and Bluetooth earbuds are the weakest cases.
- On the maintainer's laptop, a simple spoken question took roughly 6.5 s from the end of speech to the first sound. About
  2.3 s of that was the model thinking before its first word. A message that found no waiting Claude process lost about
  3 s more. While tools run there is silence. These are measurements from one machine; measure your own.
- The default name, "Deskvela", has not been tried with a real voice.

## Requirements

### Part A: measure first

- A repeatable accuracy benchmark that anyone can run: a script, a manifest of clips, and a table of word errors, names
  heard correctly and time per clip, for each model and setting. Use openly licensed recordings of Indian English (check the
  licence and name it) and synthetic voices. Download them in the script; do not commit audio.
- A list of hard names and sentences (made-up people, common programs, developer words).
- Timing lines in the log for one spoken message: end of speech, text ready, message received, first word from the model,
  first sound ready, and whether a waiting process was used. **Times, counts and fixed reasons only, never words.**
  The maintainer has an implementation of this that is not published yet: ask before writing your own.

### Part B: accuracy

Try, measure, and keep only what wins on the benchmark:

- better handling of names: which names are passed to the models, their order and number, and spelling correction of the
  result against known names, without turning ordinary words into names
- other local models that fit (state size, memory, speed on a laptop processor, and licence)
- audio handling: levels, resampling, the start of a sentence being cut off, very short sentences
- the name said at the start of a message ("Deskvela, ..."), including how often other talk wrongly triggers it
- learning from the practice screen and the user's corrections

### Part C: speed

Fix the slowest part first. Candidates:

- less thinking by the model on easy chat, while harder requests and tool tasks keep theirs. Keep this only if the
  understanding tests do not get worse.
- make sure a ready process is there more often (ask first, see above)
- a short spoken acknowledgement or a soft sound when tools will take a while
- start speaking at a comma if the first sentence is long, if it still sounds natural
- shorten the wait after speech for sentences that are clearly complete, without cutting people off

Not recommended without new evidence: sending half sentences to the model, or turning off the second model just for speed.

### Part D: natural replies

- pauses and emphasis in `speakable.py` and `speaking.py`: numbers, dates, times, file names, lists, code
- correct reading of Indian names and words where the voice allows it
- replies written for the ear, short when spoken (the prompts are in `config/prompts/`)
- interrupting her works at once, and a cough or "yeah" does not stop her

## Constraints and security rules

- Speech stays local. No cloud speech service, unless the maintainer agrees in an issue first, and then only as an option that
  is off.
- Do not weaken approvals. A "yes" or "no" is decided by what was really heard, never by corrected or guessed text, and the
  checks of whose voice it is stay at least as strict. Read `voice/answers.py` and the thresholds before touching anything
  near them. Add tests for any change there.
- Never log or store what was said, beyond what the program already does.
- New models must have a licence that allows this use, a pinned URL and a SHA-256 in `config/runtime.json`.
- Keep memory use reasonable: voice should not need much more than today (1 to 2.5 GB). Anything heavier is an option.
- It runs on the processor. Do not assume a graphics card.
- Do not loosen any permission rule to make something faster.

## Out of scope

- Languages other than English
- A wake word that listens while voice is turned off
- Cloning anybody's voice
- Redesigning the interface or the character
- The Android app

## Steps

1. Set up and run all checks. Note existing failures.
2. Read the code and documents above. Write a short plan: what you will measure, the ideas in order of expected gain and cost,
   and what could get worse. **Stop and get a yes from the person running you before changing code.**
3. Part A, as its own pull request, with a baseline table.
4. One improvement per pull request, each with before and after numbers.
5. Record each decision, including rejected experiments, in `TECHNICAL_DECISIONS.md`.

## How to test

```powershell
cd backend
uv run pytest ../tests/backend/test_voice.py ../tests/backend/test_hearing.py ../tests/backend/test_early.py
uv run ruff check . ../tests/backend
cd ../frontend
npm run typecheck; npm run lint; npm test
```

- Look also at `test_compare.py`, `test_practice.py`, `test_learning.py`, `test_waiting.py` and `tests/shell/voice_clips.py`.
- Live voice test: `node tests/shell/lifecycle.mjs --voice` (uses a little of a ChatGPT plan; see the file).
- `tests/understanding` asks Claude many fixed cases and uses your plan. Run it before and after any change to prompts, effort
  or what the model is given.
- By hand, with a real microphone: a quiet room, a noisy room and Bluetooth earbuds; long and very short sentences; names;
  interrupting her; "yes" and "no" to a question card.

## Done when

- The benchmark runs from a clean clone with one command and its table is in the pull request.
- Word errors on Indian English and on names are clearly lower than the baseline, and no other measured case is clearly worse.
- The median time from the last word to the first sound is clearly lower, measured over at least 20 real messages before and
  after.
- All tests pass apart from those that failed before your work.
- A real person has used it by voice, and the pull request says what was tried and what was not.
- Memory, speed and licence of every new part are written down.
