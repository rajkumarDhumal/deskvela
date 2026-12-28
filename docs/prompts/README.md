# Task prompts

Each file in this folder is a complete task for one feature, written to be handed to
[Claude Code](https://code.claude.com/docs/en/overview).

| File | Feature |
|:--|:--|
| [01-better-voice.md](01-better-voice.md) | More accurate recognition, especially Indian English and names, and faster, more natural replies |
| [02-android-companion.md](02-android-companion.md) | An Android app that is a second window onto the assistant |
| [03-reliability.md](03-reliability.md) | Fewer fumbles: prompts for Claude Code arriving whole, browser mistakes, interrupting her |

Work on one feature at a time. They are mostly independent: the phone app uses the voice pipeline, and the interrupting part
of the reliability task touches the same files as the voice task.

## What you need

- Windows 11 (the program is Windows only)
- [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/), [Rust](https://rustup.rs/) with the Microsoft C++ build tools,
  Git and the [GitHub CLI](https://cli.github.com/)
- Claude Code, signed in with your own Claude subscription
- For voice: about 2.5 GB of disk space and 1 to 2.5 GB of free memory
- For the Android task: Android Studio or the command-line SDK, JDK 17 or newer, and a real phone with Android 16

## Fork and set up

```powershell
gh repo fork rajkumarDhumal/deskvela --clone
cd deskvela

cd backend;     uv sync;      cd ..
cd frontend;    npm install;  cd ..
cd desktop;     npm install;  cd ..
powershell -ExecutionPolicy RemoteSigned -File tools/setup_voice.ps1

cd desktop
npm run build:debug
.\target\debug\personal-ai-desktop.exe
```

`python` on PATH may only be the Microsoft Store stub. Always run Python through `uv`.

## Check that everything works before you change it

```powershell
powershell -ExecutionPolicy RemoteSigned -File tools/check.ps1
```

Some backend tests open real windows, so leave the keyboard and mouse alone while they run. When these prompts were
written, two tests in `tests/backend/test_apps.py` already failed
(`test_a_window_that_changes_during_the_question_is_not_clicked` and
`test_an_approved_key_does_not_go_to_another_window`). Note what fails on your machine before your first change, so you can
tell it apart from your own mistakes.

## Start Claude Code on a task

Open Claude Code in the project folder and write:

> Read docs/prompts/01-better-voice.md and follow it. Start with the plan and wait for my yes.

(or `02-android-companion.md` or `03-reliability.md`).

`CLAUDE.md` mentions `PROJECT_MASTER.md` and working notes. Those belong to the maintainer and are not in this repository.
Use `ARCHITECTURE.md`, `TECHNICAL_DECISIONS.md` and `SECURITY.md` instead.

## Send a pull request

1. Make a branch for each step: `git switch -c voice/measure-latency`.
2. Keep a pull request small: one step, with its tests.
3. Before you commit, set your own identity. To keep your email address private, use your GitHub no-reply address
   (GitHub, Settings, Emails).
4. Never commit `data/`, `.env`, keys, model files, recordings, logs or screenshots of your own screen. Read `git diff --staged`
   before every commit.
5. Push to your fork and open the pull request: `git push -u origin <branch>`, then `gh pr create`.
6. In the description, say what changes, why, how you tested it (commands and results), what you tried on a real machine, what
   is untested, and any new permission, port, dependency or data that leaves the computer.

Ask in an issue before you start anything large. The maintainer has newer changes that are not published here yet, mainly in
`backend/app/cloud/claude_cli.py`, `backend/app/tools/browser.py`, `backend/app/tools/runner.py`, `backend/app/chat.py` and
the browser extension. Ask before changing those files, to avoid doing the same work twice or making a conflict.

The repository has no licence file yet. Ask the maintainer about the terms before you use the code anywhere else.
