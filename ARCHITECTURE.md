# Architecture

The assistant is called Deskvela by default (`[voice] name`). `luna` in the source is her working title (D137).

Parts marked *planned* do not exist yet.

```
desktop/   Tauri shell: window, starts and stops the backend, passes it a fresh token.
           src/overlay.rs: her own window over all others (D53): place, clicks, games
           src/bin/personal-ai-relay.rs: small program between Brave and the backend
extension/ our extension for Brave, plain JavaScript without a build step
frontend/  React interface, loaded inside the shell
  src/luna.ts        what the main window tells her window, and the clicks that come back
  src/overlay/       her window: director (what she shows now), figure (how she moves), Overlay (the rest),
                     two looks: tide (wave), face with light and mood (D111),
                     Board (Developer mode; its data comes from backend/app/developer.py)
backend/   FastAPI on 127.0.0.1, random port
  app/main.py        app factory, settings routes, /events WebSocket (metrics + model state)
  app/__main__.py    process entry: port, ready line, exits when stdin closes
  app/auth.py        token, Host and Origin checks for every request
  app/chat.py        conversations, context selection, streaming replies
  app/local/         Ollama process, load gate, local provider
  app/cloud/         cli (what both share), claude_cli (Claude Code), codex_cli (ChatGPT through Codex)
  app/routing.py     who answers, and why
  app/desktop/       other programs: win32 (windows, keyboard, mouse, pictures), uia (controls),
                     session (what one reply knows about windows), language (is a label English),
                     programs (what is installed), screens, sound, system (settings, power),
                     laptop (puts windows in place, also after the reply), ocr (text in a picture),
                     events (Windows tells what changes)
  app/browser/       link (connection to the extension), sites (which addresses may be used),
                     session (what one reply knows about sites), register (makes Brave find us)
  app/tools/         paths (approved folders), registry, levels (what happens, asks or is refused, D70), files, undo, reminders (D72), morning (D73), documents (D65), tasks (D66), project, coding (Claude Code, D69), terminal, apps, browser, calculator,
                     delegate (ChatGPT asks Claude), pc (opening, windows, sound, settings), pc_rules
                     (when those ask), preferences (what the user wants each time)
    runner.py        permission, approval, execution and log for every tool call
    routes.py        folders, log, decisions, and /mcp for Claude Code and Codex
  app/voice/         engine (speech models), cohere (the one for whole sentences), listener (sentences, whose voice), early (begins to
                     understand during a pause), names and sounds (names by their sound, D139), answers (what counts
                     as yes), speakable (text for reading aloud), speaking (the
                     voices: Kokoro, Piper and Supertonic), routes (/voice)
  app/providers/     the interface every model provider implements
  app/db/            SQLite and numbered migrations
  app/config.py      config/default.toml + data/settings.json
  app/summary.py     what is kept of long conversations (D64)
  app/conversation.py  prompts with versions, personalities, stories (D62)
  app/tools/memories.py  notes about the user, and which fit a message (D61)
config/    shipped defaults, default prompt, pinned versions of Ollama, Codex and the speech models
data/      database, logs, settings (never committed)
tools/     setup, model download, benchmark, check scripts
tests/     backend/ (pytest), shell/ (drives the real desktop program)
```

Runtime and models are in `%LOCALAPPDATA%\PersonalAI`, outside the repository.

## Startup
1. The shell joins a Windows job that ends all of its children when it goes away.
2. It creates a random token and starts `python -m app` with it.
3. The backend picks a free port and prints `PAI_READY {"port": ...}`.
4. The interface receives address and token from the shell, then opens `/events`.

Quitting the app closes the backend's stdin. Closing the window only hides it (D68). The backend stops Ollama, closes the database and exits.

## A chat message
`POST /chat` returns one JSON object per line: `start`, `text`, `thinking`, `action`, then `done` or
`error`. After `author`, another model goes on writing in a message of its own.
Closing the request stops generation. Text written so far is saved as `cancelled` or `failed`.
One reply is generated at a time. The newest messages that fit in three quarters of the context are
sent; older ones stay in the database.

## Local model control
The interface does not offer it any more (D43). The backend still can:
- Ollama runs only while a model is in use or idle within `keep_alive_minutes`.
- Unloading ends the whole Ollama process, which frees all of its RAM and VRAM.
- `allow_loading = false` blocks every path that could start it. Gaming Mode will build on this.
- Changing any `[local]` setting unloads the model, because most options need a fresh start.
- Loading is refused when too little RAM is free, unless the user chooses to load anyway.

## Cloud requests
- `routing.mode` is `local`, `auto`, `cloud` (Claude) or `chatgpt`. `cloud.enabled` and
  `chatgpt.enabled` stay false until the user accepts the explanation. `CliProvider.check_allowed`
  refuses unless both permit it, whatever the interface asks.
- `ChatService.plan` fixes the exact messages first. If approval is needed, `/chat` answers 409 with
  a preview, and nothing is stored or sent. The approval is a hash of the model and all messages, so
  it is only valid for what was shown.
- Approval is needed when Automatic chose Claude, when that company never got the earlier messages,
  when the text seems to contain a secret, or always with `confirm = "always"`.
- `sent_to_cloud` (Anthropic) and `sent_to_openai` record what each company got, for messages and
  actions. They are set before sending.
- Choosing "Nobody (off)", which is the mode `local`, ends the running `claude` and `codex` processes.
- `cloud_usage` stores tokens per reply. `api_equivalent_usd` is what the API would have charged; a
  subscription is not billed for it.

## ChatGPT and handing over to Claude
- `ChatGptCodex` starts `codex app-server` for each reply and talks JSON-RPC with it. Codex would offer
  tools of its own. They are switched off, the description of the model is changed so that it offers
  none, every request of Codex is refused, and a reply that uses one anyway is ended.
- ChatGPT gets the same tools as Claude and `ask_claude(model, task)`. It decides by difficulty, see
  `config/prompts/delegate.md`. The tool exists only if `chatgpt.delegate` and `cloud.enabled` are on.
- `ChatService._handover` adds the user's message word for word, then runs Claude with a `ToolSession`
  of its own, so Claude's tool calls ask like always. Claude's answer goes straight to the user as a
  message of its own (`Reply`), and to ChatGPT as the result of the tool.
- The handover asks nothing, because the user agreed to it when turning ChatGPT on. It does ask if the
  text seems to contain a secret or with `cloud.confirm = "always"`. Three handovers per reply at most.

## Tools
1. A model names a tool and arguments. `ToolSession` checks them and resolves paths. A model sees
   `Folder/file.txt`, never the full path.
2. The tool prepares an `Action`: a summary and the exact change, written by the app. Nothing ran yet.
3. Risk decides. The setting `tools.questions` decides how much is asked (D47). `deleting` (default): only
   actions marked `deletes`, which is the case for `delete_file`, for commands that `may_delete`, and for
   clicks and keys that `_deletes` in `apps.py` finds, and actions marked `confirms`, which send a prompt in a
   code editor (D51). `risky`: also what no rule calls harmless.
   `everything`, or `confirm = "always"`: also before anything is read or sent. For the last two:
   `none` (calculator, names of open programs) never asks. `read` asks in `everything`, and
   can be allowed for the rest of one reply. `change` and `command`: always
   ask, except for a few exact commands that only tell something. `app`: see below. `pc`: asks unless a
   rule in `pc_rules.py` marked the action as `free`.
   Tools that are needed seldom are one line each in the tool `ability` (D110). The session puts the real
   tool in its place first, so all of this counts for them in the same way.
4. After approval the action is prepared again. If it is no longer the same, it is refused.
5. It runs, the result is checked and logged in `actions`, and goes back to the model. If a
   cloud model is to get a result that seems to hold a secret, the user is asked again.

For the local model, `ChatService` runs the loop of model turns and tool calls. Claude Code and
Codex run their own loops and call the same `ToolSession` through `/mcp`, with a token valid for that
reply only.
A reply is a task of its own. Stopping cancels it, ends a running command and closes open questions.
A file operation that already started is finished, and logged as what it did.

## Controlling programs
- Looking at a program (`read_window`, `scroll`, `look_at_window`) follows the same setting as `read`.
  With `risky`, the first click or typing asks once per program and is valid until the reply ends. Steps that may have
  consequences set `always_ask` and ask every time (`_has_consequences` and `_HARMLESS_KEYS` in
  `apps.py`). A question shows the window's title, the text of a dialog, and what was typed before.
- `DesktopSession.outline` turns a window into numbered lines. A number belongs to one control with one
  name, in one menu. If that changes, the control gets a new number and the old one is refused.
- `click` needs the number and the label. If they do not fit, nothing is clicked. The small model
  picked wrong numbers before that.
- `act` reads the window before and after each step and reports the difference, so that a model does
  not have to assume success. New windows are reported first.
- After an approval, window, title and control must still be the same. A menu that closed meanwhile
  is opened again, but only through a control that was harmless to click.
- Everything runs on one worker thread, because UI Automation objects belong to their thread. If a
  program blocks it, it is given up and replaced. Stop is checked right before every input.

## Windows and preferences
`docs/design/WINDOWS_CONTROL.md` has the complete rules.
- `open` finds a program, file, folder or website, has Explorer open it, and arranges its window.
  `Laptop` goes on watching for windows that appear after the reply.
- A step of a saved preference runs through `ToolSession._call` like a call of a model, so the same rules
  ask. `Preferences.for_prompt` puts the list into the system prompt.

## Watching and learning
`backend/app/watch` (D102): `private.py` decides what may be kept, `watcher.py` notices, `store.py` keeps,
`learning.py` counts and remembers, `daily.py` runs the review. New features that need to know what the
user does take it from `Watcher`, never from the screen by themselves.

## Websites
`docs/design/BROWSER.md` has the complete rules. `tools/browser_steps.py` clicks and types.
- Brave starts the relay for the extension, and the relay connects to the port and keys in
  `%LOCALAPPDATA%\PersonalAI\browser.json`. Both sides use the framing of native messaging: four bytes
  with the length, then JSON. The app sends `{id, cmd, ...}` and gets `{id, ok}` or `{id, error}`.
- `BrowserLink.call` starts Brave if necessary, has a time limit, and tells the extension if the reply
  was stopped. If the connection is lost, all open steps end with an error.
- `page.js` turns a page into lines. Links are numbered, and `open_page` takes the number. Menus and
  footers come last. Frames are only read if their site is allowed.
- Tools for sites have the risk `site` and decide for themselves when to ask (`_question` in
  `tools/browser.py`). `ToolService.private_sources` tells what private content a conversation holds.
- Pages open in the background. The extension closes the assistant's oldest tab when it has more than
  five. A tab that the user looks at belongs to the user from then on.

## Voice
- The interface records and plays (`voice.ts`, `public/recorder.js`) and decides when to speak and what
  to do with a sentence (`voiceSession.ts`). The backend understands speech and approves actions.
- The `/voice` WebSocket gets 16 kHz sound in pieces of 0.1 s and returns `speaking`, `heard`, `lesson` or
  `problem`. `POST /voice/speak` returns a WAV file.
- A tool question carries `aloud`, the text to read. When it was read to the end, the interface sends
  `question` with its id. From then on `Conversation` compares each new sentence with the phrases of
  that question and calls `ToolService.decide` itself. The words are kept in `actions.spoken`.
- The preview before a message goes to a company has the id `send`. The backend judges the answer, and
  the interface sends the message.
- The quick model always listens. For sentences the small Cohere model does too, and its text counts (D138). Then names that only
  sound like a known one are put right (D139). A yes, a no and a stop are taken from what the models wrote, before that.
- The models take 1 to 2.5 GB. They are loaded when voice is turned on and removed when it is off.

## Extension points
- New tool: add a `Tool` in `app/tools/` and list it in `TOOLS` in `runner.py`.
- New model provider: implement `ChatProvider` in `app/providers/base.py`.
- Database change: add the next numbered file in `app/db/migrations/`. Never edit an old one.
- New setting: add it to `app/config.py` and `config/default.toml`.
