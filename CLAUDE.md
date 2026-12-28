# Personal AI: instructions for Claude Code

`PROJECT_MASTER.md` is the authoritative specification. Never move, rename, duplicate or edit it.

## Start of a session
1. Read `PROJECT_MASTER.md` and your working notes, if you have them. Assume no earlier chat history.
2. Run `git status` and `git log --oneline -10`.
3. Read `ARCHITECTURE.md` and the code you are about to change before changing it.

## Rules
- Follow `ARCHITECTURE.md`. Record any change of technical direction in `TECHNICAL_DECISIONS.md`.
- A feature is implemented only after it was tested in the running app. Write "untested" otherwise.
- The finished app must work without Claude Code. It may use it as an optional provider (D13).
- Conversational policy (prompts, personality) and operational policy (permissions) stay separate.
- Never commit secrets, `data/` or model weights. Never print an API key.
- Ask first: administrator rights, deleting user files, firewall or driver changes, sending private
  data out, and anything in spec section 16.2. Ordinary edits, installs and tests need no question.
- Never push to a remote unless asked.

## Commands
`python` on PATH is only the Microsoft Store stub. Always go through `uv`.

| Task | Folder | Command |
|---|---|---|
| Everything below, in parallel | root | `powershell -ExecutionPolicy RemoteSigned -File tools/check.ps1` |
| Backend tests | `backend` | `uv run pytest` |
| Backend lint | `backend` | `uv run ruff check . ../tests/backend` |
| Interface checks | `frontend` | `npm run typecheck`, `npm run lint`, `npm test` |
| Shell tests | `desktop` | `cargo test` |
| End-to-end test of the built program | root | `node tests/shell/lifecycle.mjs --chat` |
| Live test of files and commands | root | `node tests/shell/lifecycle.mjs --tools` |
| Tests with real typing and clicks | `backend` | `uv run pytest -m foreground` |
| Live test of controlling programs | root | `node tests/shell/lifecycle.mjs --apps` |
| Live Claude tests, use a little plan allowance | root | the same with `--claude`, `--claude-tools` or `--claude-apps` |
| Live test of ChatGPT with Claude, uses a little of both plans | root | `node tests/shell/lifecycle.mjs --chatgpt` |
| Live test of voice with ChatGPT, uses a little of its plan | root | `node tests/shell/lifecycle.mjs --voice` |
| Tests in a Brave of their own, without a window | `backend` | `uv run pytest -m brave` |
| Live test of Windows control and preferences with ChatGPT, needs the monitor | root | `node tests/shell/lifecycle.mjs --windows` |
| Live test of websites with ChatGPT, uses a little of its plan | root | `node tests/shell/lifecycle.mjs --browser` |
| Does she understand what is meant? Asks Claude 46 times | `backend` | `PYTHONPATH=. uv run python ../tests/understanding/run.py now app medium` (Bash) |
| Install the speech models | root | `powershell -ExecutionPolicy RemoteSigned -File tools/setup_voice.ps1` |
| Install Codex, the pinned version | root | `powershell -ExecutionPolicy RemoteSigned -File tools/setup_codex.ps1` |
| Run in development | `desktop` | `npm run dev` |
| Interface in a browser | root | `powershell -ExecutionPolicy RemoteSigned -File tools/dev.ps1` |
| Build a runnable exe | `desktop` | `npm run build:debug` |

Run the live tests one after another: the app allows only one running copy. Nobody should type or
click during the tests that control programs. Never test with Notepad: it holds the user's notes.

## End of a substantial session
Update your working notes and, if needed, `TECHNICAL_DECISIONS.md`. Then commit.
