# Plan: better recognition

The accuracy part of [docs/prompts/01-better-voice.md](../prompts/01-better-voice.md): Part A (measure first) and Part B
(accuracy). Branch `better-recognition/faisal`, 30 December 2026. Speed (Part C) and natural replies (Part D) are not in it.

**Goal:** fewer wrong words, above all for Indian English and for names, and nothing else gets worse.

## 1. What went wrong before

Found by measuring and by reading the code, not guessed.

| Problem | How it shows | Size |
|:--|:--|:--|
| Names come out as the right sound in a wrong spelling | "Tori" for Tauri, "clawed code" for Claude Code, "Radhunathan" | 28 of 104 names in clean speech |
| "Deskvela" is only heard if the second model runs | "Desquella, open the door" is ignored without a word | the quick model alone: 2 of 42 calls |
| The second model is worse at ordinary words than the quick one | it counts only if it brings a name (D118) | 11.9 against 7.7 wrong words in 100, on 120 questions |
| Its whole text was taken because of her name alone | most messages with "Deskvela" have the text of the weaker model | 37 of 42 calls |
| A "stop" or a call counted only in one of the two texts | one model heard it, the other one's text won | seen in the code |
| "self-employment" always became "self-improvement" | a correction of one user was the default for everybody | every such message |
| No benchmark that others can run | every change was measured on recordings of one laptop | |

## 2. How it is measured

`uv run python ../tools/hearing.py` in `backend` downloads the recordings, runs the app's own code and prints a table (D141).

- **talk:** 123 people from all over India on their phones, talking freely (Monsoon en-IN, CC BY 4.0)
- **questions:** 228 questions read by 19 people from India, many with a name (SD-QA, Apache 2.0)
- **names, ordinary, short, calls:** made-up sentences in the app's own voices. "Ordinary" ones sound like the names on purpose

The recordings are in two parts without a common speaker. Settings are chosen on `tune`; `check` is only for the result. Each difference
comes with the range in which it lies in 95 of 100 draws, because 100 sentences are not many.

## 3. Steps, by expected gain and cost

| # | Step | Expected gain | Cost | What could get worse | How that is noticed |
|--:|:--|:--|:--|:--|:--|
| 1 | The benchmark | shows whether anything helps | none for the user | | |
| 2 | Names found by their sound | large for names | 5 to 25 ms, no new dependency | ordinary words become names | sentences that sound like names, 20,000 everyday ones |
| 3 | Her own name found the same way | she no longer ignores the user | none | talk with others counts as a call | 100,000 everyday sentences |
| 4 | A small, newer model as the second one | fewer wrong words everywhere | a download of 0.5 GB | short answers, time | short sentences, time for each clip |
| 5 | One reading is enough for a "stop" and for her name | fewer ignored calls | none | a stop that nobody said | tests; it only ever stops |
| 6 | Smaller faults found on the way | few messages, but always wrong | none | | tests |
| 7 | Sound: limits, silence, ends | small, not certain | none | the end of a sentence is missed | full stops counted |

## 4. What stays as it is

- **Approvals.** A yes, a no and a stop are decided by what was really heard, never by repaired text. No threshold for whose voice it
  is changes.
- **Speech stays on the laptop.** No recording is stored or sent, and no words are written to the log.
- **Memory.** Not more than before: about 1.2 GB for the second model instead of 1.4 GB.
- **Old installations.** Who does not run the setup again keeps the models that are there. Who does needs 0.9 GB more on the disk, until
  they delete the folder of Qwen3-ASR, which is then only used if the new model cannot be loaded. "Best hearing" stays as it is.

## 5. Not tried again

These failed before, and nothing new speaks for them: hotwords with a higher score, noise removal, Whisper turbo, Parakeet "ultra" and
"redux", Rumble-2-Flash, qwen3-asr-0.6b-hinglish, Smart Turn (D46, D58, D83, D91, D92, D118, `docs/RESEARCH.md` 5a).

## 6. Result

Both columns come from `tools/hearing.py`, once with the code before this work and once with the new one, each with both of its models. All
is from the part `check`: speakers, names and calls that nothing was tuned on. In brackets is where the change lies in 95 of 100 draws.

| What was said | Wrong words in 100 | Names right | Whole sentences right |
|:--|:--|:--|:--|
| 120 questions, 10 people from India | 9.0 → **7.0** (-4.2 to -0.2) | 22 → **26** of 31 | 86 → 92 |
| the same in telephone sound | 19.3 → 18.0 (-3.7 to +1.2) | 14 → 17 of 31 | 61 → 66 |
| 62 people from India talking freely | 2.5 → 2.2 (-1.6 to +0.8) | | 46 → 48 |
| 72 sentences with new names, artificial voices | 9.7 → **3.1** (-10.7 to -3.1) | 56 → **68** of 75 | 52 → 63 |
| the same in telephone sound | 19.1 → **9.9** (-14.2 to -4.5) | 43 → **58** of 75 | 37 → 49 |
| 72 ordinary sentences that sound like names, artificial voices | 1.5 → 2.2 (-0.2 to +1.9) | | 66 → 64 |
| 42 short answers, artificial voices | | | 42 → 42 |

| Calls with "Deskvela" that were heard, artificial voices | Clean | Telephone sound |
|:--|:--|:--|
| both models | 23 → 23 of 24 | 20 → 22 of 24 |
| the quick model alone (little memory, or the second one turned off) | 11 → **21** of 24 | 0 → **14** of 24 |

Where the range includes zero, there is no clear change: people who talk freely, questions in telephone sound, and ordinary sentences.
Four of the ordinary ones differ, none of them because of a name.

- **Names that nobody said:** none in the first table, before or now. In telephone sound the quick model alone takes 5 of the 24 calls for
  Discord or Valorant, also before and now.
- **The quick model alone** has 59 → **71** of the 75 new names, and 3.5 instead of 7.3 wrong words in 100.
- **False alarms:** of 100,000 everyday sentences none counts as a call, and of 20,000 two are changed by a name ("pay Tom" to Paytm,
  "Banh Mi" to the user's "Bahn Mi").
- **Quiet speech after typing or a door:** a part was lost in 15 of 48 cases, now in none (D142).
- **Time:** 0.5 instead of 1.1 seconds for a question of about five seconds, with both models (20 questions, on a Mac).

To be honest about these numbers:

- The limits for her name were set on 42 other calls in artificial voices. No real person has called her yet.
- "Names" and "ordinary" are made-up sentences in artificial voices. The people in "questions" and "talk" are real.
- A first run on ordinary sentences changed "valour and" to Valorant three times, and the first 20,000 everyday sentences had 7 changes,
  among them "Personally, I" to Personal AI. Three rules in `names.py` came from that, so the ordinary sentences and the everyday ones are
  no longer unseen.
- A review of the first version found that "Tell Claude Code to close the tab" became "... to Claude the tab", which none of these
  sentences had shown. The rules are stricter now, and there are tests for it.

**Not tried:** the running app, Windows, a real microphone, and the time on a laptop with Windows. All of this was measured on a Mac with
the app's own code. On an emulated Intel processor without the newest instructions the new model was as good (18 recordings).

## 7. Found on the way, not done

Each was shown with the real code. The first four would help most.

1. **Others in the room.** Three recordings of other people talking, 30 dB quieter than the user: all of them stand in front of the
   sentence, so the name is not first any more, and one kept the sentence open (7 of 7 cases, the other two in none). Silence for whatever
   is far below the user's usual loudness solved it in tests, but it needs that loudness, and must not apply while a question is open.
2. **Telephone sound.** The detector finds only a part of the speech in 37 of 120 questions, before and now. That costs 7 of the 18 wrong
   words in 100 there, and no other model can bring them back.
3. **Long dictation.** After 25 seconds without a pause the interface sends the beginning, and the rest needs her name again
   (`hold` in `voiceSession.ts`).
4. **Her name, a pause, a short word.** If the short word alone is not understood, both together are never tried. A knock in between pushes
   the name out as well (`Listener.feed`).
5. "Yes, Deskvela." is no yes. This touches approvals, so it was left alone.
6. "Good morning, Deskvela. What is on today?" is ignored, because something stands before the name.
7. Beside a fan, single words count as longer than a second, so the other model decides them. It was not worse in quiet (41 against 40 of
   42), but nobody measured it in noise.
8. For a short "yes" in a noisy room, half of what is compared with the user's voice is the room.
9. The last consonant of a sentence is cut off in 10 of 67 cases. More sound at the end repairs that, but then the quick model leaves out
   more full stops (69 instead of 85 of 108), and she waits longer.
10. People say "Chrome", and only "Google Chrome" is expected.
