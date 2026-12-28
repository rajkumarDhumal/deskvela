# Task: fewer fumbles

## Goal

Three things go wrong often enough to spoil the trust in the assistant:

1. A prompt for Claude Code stops partway, or lands somewhere else, such as an untitled editor tab.
2. On web pages she clicks with numbers that are no longer valid, or uses the tools for windows where the tools for pages
   belong.
3. Interrupting her while she talks is slow and does not always work.

After this task, each action either works completely or fails cleanly, says what happened, and leaves nothing behind.

## Read first

`ARCHITECTURE.md`, `SECURITY.md`, `docs/design/BROWSER.md`, `docs/design/WINDOWS_CONTROL.md`, and in
`TECHNICAL_DECISIONS.md` everything about Claude Code, the browser tools, typing and interrupting (D60 among others).

## What real use shows

The app logs every action. The counts below are from a few days of one person's use, about 1,100 actions, 134 of them
failed. They show where to look; they are not a benchmark. No content of any action is given here.

| Area | Failed | The app's own reason |
|:--|--:|:--|
| `tell_claude_code` | 20 of 83 | The prompt showed only part of the text or other text (8); it did not get the keyboard focus (4); another window came to the front while typing (3); VS Code was minimized (2); other (3) |
| `click_in_page` | 10 of 62 | The page had changed, so the number was not valid (5); the number belonged to another label (3); other (2) |
| `fill_in_page` | 6 of 33 | Mostly a number that does not exist |
| Window tools on a browser | about 12 | `press_keys`, `click_at`, `read_window` and `look_at_window` were used on Brave and refused |
| `click`, `read_window` | about 9 each | Controls that do not exist or are gone, windows that do not answer |
| `read_page`, `open_page` | about 10 together | A part or a link number that does not exist, a timeout |
| `remember`, `custom_instructions`, `learn_from_mistake` | 16 together | Refused because the request did not meet the tool's rule. Check whether the model should have called them at all |

The same numbers can be seen in your own `data/personal_ai.db`, table `actions`, and through the weekly check
(`backend/app/tools/review.py`), which counts failed actions per tool and the messages that correct her.

## Part 1: prompts for Claude Code

### How it works today

`backend/app/tools/coding.py`, `tell`:

1. Finds the VS Code window (`_editor`) and the field named "message input" through UI Automation (`_find_field`,
   `backend/app/desktop/uia.py`).
2. Makes the prompt one line (`_clean`).
3. After the yes: brings the window forward, gives the field the focus (`_take_focus`), presses Ctrl+A and types the text as
   real key events, four characters at a time (`win32.type_text` in `backend/app/desktop/win32.py`).
4. Waits until the field shows exactly the text (`_shown`), tries up to three times if keys were lost (`_keys_were_lost`),
   presses Enter, and looks in Claude Code's own records whether the prompt arrived (`backend/app/claude_code.py`).

### The likely causes. Confirm each before fixing it

- `type_text` checks that the **window** is in front, not that the **field** still has the keyboard. If the focus moves inside
  VS Code (an editor, the terminal, a pop-up, a panel that redraws), the keys go there. Ctrl+A followed by typing can then
  **replace the content of an open file**. Treat this as the most serious bug in this task.
- Typing thousands of key events into a busy editor takes long, and keys get lost.
- The person using the laptop clicks or types meanwhile.
- A minimized window is only found out after the question was asked.

### Requirements

- The text arrives **completely or not at all**. Never send a partial prompt.
- **No key reaches anything but the prompt field.** Check the focused element right before Ctrl+A, during input and before
  Enter. If it is not the field, stop at once.
- Enter it **at once**, if that can be done safely. Compare the options in your plan:
  - paste through the clipboard with one Ctrl+V: the clipboard must be restored with all its formats, must not end up in
    clipboard history or cloud sync, and the focus and content checks still apply;
  - an official way of the Claude Code VS Code extension to fill in the prompt. Check the current documentation; do not rely
    on an undocumented interface;
  - typing, as a fallback only, with a focus check for every portion.
- Restore a minimized window yourself when the user has already said yes to sending, then check again.
- What the user had written in the field is never lost silently.
- On failure: say in one sentence what happened and where any text went, leave the field as it was if possible, and keep the
  yes for one retry of exactly the same text in the same reply, as today.
- The rules for asking stay as they are (`always_ask`, `confirms`, self-improvement mode). Do not widen what is sent without
  a question.

### Out of scope

Running Claude Code as a separate hidden process in place of the user's chat, and changing what she writes in prompts.

## Part 2: browser mistakes

### How it works today

- The extension (`extension/`, `background.js`, `page.js`, `act.js`) reads a page and numbers its links and controls.
- `backend/app/tools/browser.py` (`open_page`, `read_page`, `show_tab`) and `browser_steps.py` (`click_in_page`,
  `fill_in_page`, `move_in_page`). `_find` turns a number into a control, `_look` checks that it is still the same thing
  before acting, and `GONE` is the message when it is not. This check protects the user: **do not weaken it.**
- Numbers are kept per reply in `backend/app/browser/session.py`.
- Window tools are in `backend/app/tools/apps.py`, which refuses browsers. `backend/app/tools/persist.py` adds advice after a
  failure. The instructions for the model are in `config/prompts/browser.md` and `apps.md`.

### Requirements

- **Stale numbers:** when the page changed, do not just refuse. Read the page again in the same step and return the new list,
  so the model can choose again at once. Act by itself only if the same control can be identified beyond doubt (same site,
  frame, kind and name, and only one of them), and never for a step that asks a question.
- Say in each result whether the page changed after a click, so the model does not use old numbers.
- Find out why pages count as changed when nothing important did (animations, counters, adverts), and make the key that
  compares them ignore only what cannot matter.
- A number that does not exist: answer with the nearest real choices.
- **Window tools on pages:** make the right tool the easy one. For example, do not offer or describe window tools for browser
  windows, or have the refusal carry out the matching page read. Fix the descriptions and prompts. Measure how often it still
  happens.
- Sites that draw their controls late or inside frames: wait until the page rests, with a limit.

### Out of scope

Operating the browser with simulated mouse and keys, reading pages the site rules forbid, and any change to what needs a yes.

## Part 3: interrupting her

### How it works today

It is partly supported:

- "Stop" ends the reply and the speech (`frontend/src/voiceSession.ts`, `onHeard`).
- Talking over her ends the reply and sends what was said instead, if it is the user's own voice, at least three words, and
  not only words like "yeah, thanks" (`cutsIn`, `sendInstead`; D60).
- The backend tells the interface when speech begins (`speaking` events, `backend/app/voice/routes.py`), and the microphone
  uses the browser's echo cancellation (`frontend/src/voice.ts`).

**The gap:** she keeps talking until the whole sentence has ended (0.7 s of silence or more) and has been understood. That
feels like she cannot be interrupted. Short interruptions ("wait", "no, the other one") are ignored unless they are "stop".

### Requirements

- When the user starts to speak over her, lower or pause her voice within about 0.3 s. Resume where she was if it turns out
  to be a cough, noise, "mm-hm" or somebody else.
- "Stop", "wait" and similar stop her as soon as the word is understood, not at the end of a long silence.
- Her own voice from the speakers never interrupts her, with speakers, wired headphones and Bluetooth earbuds.
- After an interruption she knows what she had said so far, and does not repeat it.
- A running step that cannot be undone is not left half done: say what was already carried out.
- Interrupting never counts as a yes to a question. The checks of whose voice it is stay at least as strict
  (`backend/app/voice/answers.py`, thresholds in `voice/routes.py`).
- A setting turns interrupting off.

This part touches the same files as `01-better-voice.md`. Agree on the order first.

## Constraints and security rules

- What needs a yes stays the same (`backend/app/tools/levels.py`, `runner.py`). No fix may act where the app asks today.
- Never type into, or operate, password fields, password managers, Windows security prompts, terminals or payment screens.
- Never log the text of prompts, pages or speech beyond what the app already does. Put no real logs or database content in the
  repository; tests use made-up data.
- Never test with a program that holds real notes or files. Use a new, empty VS Code folder and test files you made.
- Keep the existing features working.

## Steps

1. Set up and run all checks (see `docs/prompts/README.md`). Note existing failures.
2. Reproduce each problem, ideally with a failing test, and write down the confirmed cause.
3. Write a plan with the options you compared. **Stop and get a yes from the person running you before changing code.**
4. One pull request per part, in this order: prompts for Claude Code, browser, interrupting.
5. Record decisions in `TECHNICAL_DECISIONS.md`, and new risks in `SECURITY.md`.

The maintainer has newer changes to the browser tools, the extension, `chat.py` and `runner.py` that are not published yet
(closing tabs, among others). Ask before you change those files.

## How to test

```powershell
cd backend
uv run pytest ../tests/backend/test_claude_code.py ../tests/backend/test_browser.py ../tests/backend/test_apps.py ../tests/backend/test_persist.py ../tests/backend/test_voice.py
uv run pytest -m brave          # a Brave of its own, without a window
uv run ruff check . ../tests/backend
cd ../frontend
npm run typecheck; npm run lint; npm test
```

- Add tests where the focus moves during input, where the window is minimized or loses the front, where the field already has
  text, and where keys get lost. In each, nothing may reach another field and nothing partial may be sent.
- Browser: pages that change between reading and clicking, repeated labels, late content, frames.
- Interrupting: the timing rules in `voiceSession.test.ts`, and recorded clips of noise, coughs and short words.
- By hand: 20 prompts in a row to Claude Code, short and very long, while VS Code is busy, with another tab focused, and
  minimized. Ten tasks on changing websites. Interrupting with speakers and with earbuds.

## Done when

- 20 of 20 prompts in a row arrive complete, or are refused cleanly; nothing was ever typed outside the prompt field.
- A changed page no longer ends a task: she reads again and goes on, and the protections are unchanged.
- Window tools are no longer used on browser pages in the ten test tasks.
- Her voice drops within about 0.3 s when the user speaks over her, and her own voice never triggers it.
- All tests pass apart from those that failed before your work, and the pull request says what was tried on a real machine.
