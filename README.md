```text
╔═════════╤═════════╤═════════╤═════════╤═════════╤═════════╤═════════╤═════════╤═════════╤══════╗
║                                                                                                ║
║                                                                          ┌─────────────┐       ║
║   ██████╗ ███████╗███████╗██╗  ██╗██╗   ██╗███████╗██╗      █████╗     ┌─┘             └─┐     ║
║   ██╔══██╗██╔════╝██╔════╝██║ ██╔╝██║   ██║██╔════╝██║     ██╔══██╗  ┌─┤    ▄▄     ▄▄    ├─┐   ║
║   ██║  ██║█████╗  ███████╗█████╔╝ ██║   ██║█████╗  ██║     ███████║  │█│   ▀  ▀   ▀  ▀   │█│   ║
║   ██║  ██║██╔══╝  ╚════██║██╔═██╗ ╚██╗ ██╔╝██╔══╝  ██║     ██╔══██║  └─┤      └───┘      ├─┘   ║
║   ██████╔╝███████╗███████║██║  ██╗ ╚████╔╝ ███████╗███████╗██║  ██║    └─┐             ┌─┘     ║
║   ╚═════╝ ╚══════╝╚══════╝╚═╝  ╚═╝  ╚═══╝  ╚══════╝╚══════╝╚═╝  ╚═╝      └─────────────┘       ║
║                                                                            ░▒▒▓▓▓▓▓▒▒░         ║
║                                                                                                ║
║           ▄   ▄ █ ▄   ▄       ▄       ▄   ▄ █ ▄   ▄                                            ║
║   you ──▄─█─▄─█─█─█─▄─█─▄───▄─█─▄───▄─█─▄─█─█─█─▄─█─▄──── deskvela                             ║
║         ▀ █ ▀ █ █ █ ▀ █ ▀   ▀ █ ▀   ▀ █ ▀ █ █ █ ▀ █ ▀                                          ║
║           ▀   ▀ █ ▀   ▀       ▀       ▀   ▀ █ ▀   ▀                                            ║
║                                                                                                ║
║   A VOICE ASSISTANT THAT RUNS YOUR WINDOWS LAPTOP                                              ║
║   she does the work, and asks before anything that matters                                     ║
║                                                                                                ║
╚═════════╧═════════╧═════════╧═════════╧═════════╧═════════╧═════════╧═════════╧═════════╧══════╝
```

<div align="center">

<img alt="Windows: 11" src="https://img.shields.io/badge/Windows-11-0078D4?style=flat-square">
<img alt="Python: 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="React: 19" src="https://img.shields.io/badge/React-19-20232A?style=flat-square&logo=react&logoColor=white">
<img alt="Tauri: 2" src="https://img.shields.io/badge/Tauri-2-24C8DB?style=flat-square&logo=tauri&logoColor=white">
<img alt="speech: on the laptop" src="https://img.shields.io/badge/speech-on_the_laptop-6E56CF?style=flat-square">
<img alt="tests: 1,970 automated" src="https://img.shields.io/badge/tests-1,970_automated-2E8B57?style=flat-square">
<img alt="status: in development" src="https://img.shields.io/badge/status-in_development-C77D1E?style=flat-square">

**[Watch her](#watch-her)** &nbsp;·&nbsp; **[What she does](#what-she-does)** &nbsp;·&nbsp; **[Her modes](#her-modes)** &nbsp;·&nbsp; **[Architecture](#architecture)** &nbsp;·&nbsp; **[Safety](#safety-and-privacy)** &nbsp;·&nbsp; **[Installation](#installation)** &nbsp;·&nbsp; **[Status](#status)**

</div>

Deskvela is a voice assistant that runs your Windows laptop (Windows 11). She floats over your other windows as a small face. You speak or type, and she
answers aloud, opens programs, reads windows and files, uses websites, works through bigger jobs, and keeps an eye on Claude
Code while you do something else.

Speech is understood on the laptop. The thinking is done by Claude or ChatGPT through a subscription you already have, so no
API key is needed.

> [!NOTE]
> A personal project in active development, not a released product. Read [Status](#status) before you rely on anything.

## Watch her

<div align="center">

<a href="docs/video/deskvela.mp4"><img src="docs/images/preview.webp" alt="Deskvela prepares a call, writes a mail and finds the cause of a failing test" width="100%"></a>

**[Watch the whole video with sound](docs/video/deskvela.mp4)** (2:28, 1080p, 40 fps)

</div>

| In the video | What you see |
|:--|:--|
| 0:04 | Before a call: she reads the calendar, finds and reads the spreadsheet, puts both side by side and points at two open invoices |
| 0:38 | A mail: she writes the reminder, asks before sending, and makes it shorter first because you say so |
| 1:10 | A bug, in [Developer mode](#developer-mode): she finds the two lines behind a failing test, and has Claude Code fix it after your yes |
| 1:55 | [Research](#research): she reads three pages, saves a report and shows the best result |

<sub>The video and all pictures show her real interface with made-up data, taken in a test browser. The windows behind her are
drawn, both voices are synthetic, and waiting times are shortened.</sub>

## What she does

<table>
<tr>
<td width="33%" valign="top"><h3>Listens and answers</h3>Say her name and talk. Your voice is understood on the laptop, and she reads her answer aloud.</td>
<td width="33%" valign="top"><h3>Uses your programs</h3>Opens, reads, clicks and types in Windows programs, and checks what really happened.</td>
<td width="33%" valign="top"><h3>Works in the browser</h3>Finds tabs, reads pages and fills in forms in Brave, on the sites you allow.</td>
</tr>
<tr>
<td valign="top"><h3>Handles files</h3>Finds, reads, writes and moves them, also PDF and Office. Deleted files go to the Recycle Bin.</td>
<td valign="top"><h3>Runs Claude Code</h3>Tells you how far it is, writes prompts with you, and checks the result.</td>
<td valign="top"><h3>Asks first</h3>What is important or cannot be undone needs your yes. The app decides that, not the AI.</td>
</tr>
</table>

### Sentences to try

| Say | What happens |
|:--|:--|
| "Deskvela, open Steam downloads and tell me if anything is running." | The page opens directly, she reads it and answers |
| "Find my newest report and tell me what is still open." | She searches the approved folders, reads the file and sums it up |
| "Put the browser on the left and VS Code on the right." | Both windows are arranged |
| "Remind me at ten to call back." | A reminder with sound, also when the screen is locked |
| "Every time I open Spotify, set the volume to 30." | Saved as a preference and done from then on |
| "Go to the other screen." / "A bit higher." / "Hide." | She moves, or disappears until you call her |

<details>
<summary><b>All 81 tools by area</b></summary>

| Area | What | Tools |
|:--|:--|:--|
| Programs and windows | Open, close and arrange programs; read a window, click, scroll, type; sound, screens, Windows settings, power | `open` `arrange_window` `close_window` `list_windows` `read_window` `click` `click_at` `scroll` `type_text` `press_keys` `sound` `screens` `windows_setting` `power` `laptop_status` |
| Seeing and showing | Look at a window or the screen, point at something, guide you | `look_at_window` `look_at_screen` `show_on_screen` `guide_step` |
| Direct ways | Music in Spotify. Steam pages, Claude chats, Brave pages and files in VS Code open through `open` | `spotify` |
| Files | Find, read (also PDF and Office), create, change, move, delete, undo | `list_folder` `find_files` `read_file` `write_file` `edit_file` `move_file` `delete_file` `undo_files` |
| Websites | List and show tabs, open, read, click, fill in, enter a code from your mail | `list_tabs` `show_tab` `open_page` `read_page` `click_in_page` `fill_in_page` `move_in_page` `enter_code` |
| Research | Read pages together, save a report with sources | `read_together` `save_report` |
| Software projects | Look at a project, search its text, run commands, exact sums | `look_at_project` `search_text` `run_command` `calculate` |
| Claude Code | Progress, prompts, checks, one thing afterwards, night shift | `claude_code_progress` `tell_claude_code` `babysit_claude_code` `after_claude_code` `night_shift` |
| Bigger jobs | Plans with steps; hand a hard task from ChatGPT to Claude | `work_plan` `ask_claude` |
| Memory | Facts, preferences, tasks you showed her, earlier windows and pages | `remember` `recall` `forget_memory` `save_preference` `use_preference` `forget_preference` `shown_task` `save_shown_task` `perfect_memory` `search_history` `watch_mode` `recent_activity` |
| Every day | Reminders and timers, what today holds, what went wrong lately | `remind_me` `change_reminder` `day_overview` `weekly_check` |
| Herself | Where she is, microphone, manner, corrections, access level, restart | `move_yourself` `show_yourself` `microphone` `conversation_style` `custom_instructions` `story_notes` `speech_corrections` `learn_from_mistake` `speaking_up` `held_back` `access_level` `assistant_settings` `developer_mode` `self_improvement` `undo_self_change` `restart_app` |

</details>

## Deskvela in action

### Her faces

Her face always tells what is going on. The label below it says the same in words.

| | | |
|:-:|:-:|:-:|
| ![Listening](docs/images/listening.webp) | ![Thinking](docs/images/thinking.webp) | ![Speaking](docs/images/talking.webp) |
| **Listening**<br>The light around her moves with your voice | **Thinking**<br>She shows what she understood | **Speaking**<br>Her mouth follows the sound, and each word lights up |
| ![Done](docs/images/done.webp) | ![Not understood](docs/images/unclear.webp) | ![Problem](docs/images/problem.webp) |
| **Done** | **Did not catch that**<br>She asks instead of guessing | **Problem**<br>She says what is wrong |
| ![Stopped](docs/images/stopped.webp) | ![Impressed](docs/images/impressed.webp) | ![Laughing](docs/images/laughing.webp) |
| **Stopped**<br>After "stop" or a click | **Impressed**<br>Her mood follows what she says | **Laughing** |
| ![Waking up](docs/images/waking.webp) | ![Resting](docs/images/resting.webp) | ![Microphone off](docs/images/mic-off.webp) |
| **Waking up**<br>While the app starts | **Resting**<br>The microphone is on | **Microphone off** |

When she has nothing to do, she can float around by herself, look about, and rest in a corner. **Settings > General** turns
that off; she then stays in her place with closed eyes.

### She goes where she works

When she clicks something, she flies there as a ball of light, so you see what she is about to do. "Stop" is always beside
her. Sending a mail needs your yes first.

![Deskvela flies to a Send button](docs/images/flying.webp)

### She asks before what cannot be undone

Answer with a click, or say "yes" or "no". Only your answer counts: a text on a website or in a file cannot approve
anything.

![Deskvela asks before deleting a file](docs/images/asking.webp)

### One click on her

Her controls open, with the use of both AI plans on one side and the laptop on the other.

![Deskvela's controls, with plan use and laptop load](docs/images/controls.webp)

### The chat window

Everything she says is also there in writing, with every step she took for it. Each step can be opened to see what exactly
happened.

![The chat window with the steps of one answer](docs/images/chat.webp)

### Two looks

The face is one of two looks. The other is a wave, for those who want less of a character:

![The wave look](docs/images/wave.webp)

## Her modes

| Mode | Say | At first |
|:--|:--|:--|
| [Developer mode](#developer-mode) | "Turn on Developer mode" | Off |
| [Research](#research) | "Research quiet keyboards and compare three" | When asked |
| [Screen guide](#screen-guide) | "Show me how to turn on the night light" | When asked |
| [Watch mode](#watch-mode) | "Watch me" | Off |
| [Watch me once](#watch-me-once) | "Watch me once, I will show you how" | When asked |
| [Self-improvement mode](#self-improvement-mode) | Only in Settings | Off |
| [Babysitting](#babysitting-claude-code) | "Keep an eye on Claude Code, I want the tests to pass" | When asked |
| [Night shift](#night-shift) | "Do this while I sleep" | When asked |
| [Speaking up first](#speaking-up-first) | "Don't tell me anything for an hour" | On |
| [Memory of what was open](#memory-of-what-was-open) | "Which page about microphones was that yesterday?" | Off |

### Developer mode

For working with Claude Code in VS Code. Deskvela adds a column between your code and the Claude Code panel.

![Developer mode: progress of the work beside the code](docs/images/dev-progress.webp)

**Progress.** The upper card shows what Claude Code is doing: the finished, current and waiting prompts, its list of steps,
and the newest change. The data comes from Claude Code's own files. A percentage appears only if Claude Code keeps a list of
steps; otherwise the line just flows, because a made-up number would help nobody.

![Developer mode: the whole answer, with the spoken word highlighted](docs/images/dev-answer.webp)

**Whole answers.** The lower card holds the newest answer in one line. Say "show it" and it opens completely, with code you
can copy, while the word she is reading lights up. Say "close it" and it is small again. Both work at once and cost nothing,
because the app understands them without an AI.

![Developer mode: a prompt waits for a yes](docs/images/dev-prompt.webp)

**Prompts.** Say what you want built, and Deskvela writes the prompt. It waits in the column until you say yes. "Read aloud" lets
you hear it first.

Try: "How is the development going?", "Ask Claude Code to connect the panel to the menu", "What is still open?"

### Research

She opens up to four pages at once and reads them. Each page is a small window that shows the lines she is going through
and marks what belongs to your question. The windows close when she starts to answer.

![Two pages are being read](docs/images/dev-research.webp)

The list of sources comes from the app, not from the AI, so it only holds pages that were really read. "Save it as a report"
puts the result into your Documents folder.

### Screen guide

She shows you how something is done instead of doing it. A frame marks one control, she waits beside it, and after your click
she goes on to the next.

![Deskvela marks the control to click](docs/images/guide.webp)

She clicks nothing herself, so this works at the lowest access level too.

### Watch mode

With watch mode on, she knows which programs and pages you used in the last ten minutes, so "what was I just doing?" and "do
that again" make sense. A sign stays on the screen the whole time, with a button to pause.

![The sign that watch mode is on](docs/images/watch.webp)

- What she notices is stored on the laptop only, for at most 30 days. The last ten minutes go along with your messages.
- **Never seen:** keys you press, private browser windows, games and password programs. Banks and sign-in pages are recognised by
  words, so an unusual one can slip through; you can exclude sites.

### Watch me once

You show her a task one time, she writes down the steps in words, and you confirm them. Later you say its name and she repeats
it. Because she works with the names of buttons and not with positions, a moved button does not matter.

### Self-improvement mode

Deskvela can ask Claude Code to improve Deskvela. In this mode, prompts about her own code are sent without a yes. Each one shows a
pop-up and is written to a log, and she still asks before she restarts herself.

![The pop-up of a prompt that was sent](docs/images/self-improvement.webp)

This is the most far-reaching switch in the app, so she cannot turn it on herself. The risk is described in
[SECURITY.md](SECURITY.md).

### Babysitting Claude Code

Tell her what the result should be. Each time Claude Code stops, she compares the result with that, tells you, and suggests a
follow-up prompt. It ends after 6 checks or 8 hours, so two programs cannot talk to each other for ever. What Claude Code wrote
never counts as your wish.

### Night shift

A list of tasks that Claude Code works through while you sleep. Each project is copied first, so your own files change only when
you take the work over in the morning. The app runs the tests itself; what fails twice is set aside on a branch of its own. It
cannot push or delete.

### Speaking up first

Short notices without being asked: Claude Code is finished or waits for you, the battery is low, a plan was left unfinished.
At most 6 in an hour, and none in games, in full screen, on the lock screen or from 23:00 to 07:00.

### Memory of what was open

Remembers titles of windows and pages, so you can find "that page about microphones" again. It has the same privacy rules as
watch mode and a switch of its own.

## Architecture

Four diagrams, each answering a different question. A fifth, for the approval gate, is under
[Safety and privacy](#safety-and-privacy).

### 1. The parts

```mermaid
flowchart TB
    you(["You: voice, keyboard, mouse"])

    subgraph laptop["Your laptop"]
        subgraph shell["Desktop shell (Tauri)"]
            chat["Chat window<br/>React"]
            her["Deskvela's own window<br/>over all others"]
        end
        subgraph backend["Backend (FastAPI)"]
            orchestrator["Conversation<br/>context, prompts, memory"]
            tools["Tools<br/>permission, approval, checks, log"]
            voice["Voice<br/>speech to text, text to speech"]
            db[("SQLite")]
        end
        ext["Brave extension"]
        windows["Windows programs<br/>and files"]
    end

    cloud["Claude or ChatGPT<br/>through their own programs"]

    you --> chat & her
    chat <-->|"HTTP and WebSocket, with a token"| orchestrator
    chat <-->|"sound"| voice
    chat -->|"what she shows"| her
    orchestrator <--> cloud
    cloud -->|"asks for a tool"| tools
    tools --> windows
    tools <-->|"native messaging"| ext
    orchestrator --- db
    tools --- db
```

How to read it:

- Everything inside the box runs on the laptop. Only the text of a request, and what is needed to answer it, goes to the AI
  service.
- Deskvela's own window decides nothing. It draws what the chat window tells it and passes your clicks back.
- The AI has no access to the laptop. It can only ask the backend for a tool.

### 2. From a sentence to the result

```mermaid
sequenceDiagram
    participant Y as You
    participant V as Voice (laptop)
    participant C as Conversation
    participant A as Claude or ChatGPT
    participant T as Tools

    Y->>V: "Deskvela, delete the old report"
    V->>C: text
    C->>A: text, fitting context, list of tools
    A->>T: delete_file(...)
    T->>T: check the path and the access level
    T-->>Y: "Delete Reports/old.txt?"
    Y-->>T: "Yes"
    T->>T: do it, check the result, write the log
    T-->>A: what really happened
    A-->>C: answer
    C-->>Y: spoken and shown
```

If a step fails, she gets the reason and tries another way, up to a limit. For bigger requests she first makes a plan
(`work_plan`) and ticks off its steps.

### 3. Hearing and speaking

```mermaid
flowchart LR
    mic["Microphone"] --> cut["Find sentences<br/>Silero VAD, begins<br/>during the pause"]
    cut --> quick["Quick recognition<br/>Parakeet"]
    cut --> exact["Exact recognition<br/>Cohere Transcribe 2 Nano"]
    quick --> name{"For Deskvela?"}
    exact --> name
    name -->|"yes"| fix["Your words, corrections,<br/>names by their sound"]
    name -->|"no"| forget["Thrown away"]
    fix --> model["Claude or ChatGPT"]
    model --> split["Split into<br/>speakable pieces"]
    split --> say["Voice<br/>Kokoro or Piper"]
    say --> out["Headphones or<br/>speakers"]
```

- All of these models run on the processor of the laptop. Recordings are not kept, except sentences you read aloud on purpose to
  compare microphones or to practise.
- She starts to understand during the pause after your sentence and begins to speak with the first short piece of the answer.
- Hard cases go to the AI in both versions, so it can judge which one was meant.
- A name that she knows (your words, your programs, names from her last answers) is recognised by its sound: "clawed code" is
  Claude Code. Ordinary words are left alone.
- A spoken "yes" to a question is compared with fixed phrases on the laptop. The AI does not decide whether you agreed.

### 4. How she sees a window

She takes the first way that works:

```mermaid
flowchart TB
    want["Something in a program"] --> direct{"Is there a<br/>direct way?"}
    direct -->|"yes"| a["First: link or command<br/>Steam, Spotify, VS Code, Brave, Claude"]
    direct -->|"no"| controls{"Does the window<br/>tell its controls?"}
    controls -->|"yes"| b["Second: Windows accessibility<br/>numbered controls, clicked by name"]
    controls -->|"no"| words{"Can its text<br/>be recognised?"}
    words -->|"yes"| c["Third: text recognition<br/>on the laptop, with positions"]
    words -->|"no"| d["Last: a picture<br/>goes to the AI, passwords covered"]
```

- After each click she compares the window with how it was before, so she knows whether something happened.
- A click needs the number *and* the name of the control. If they do not fit, nothing is clicked.
- Games are not part of this. They are never read or clicked.

### The parts in detail

| Part | Role | Built with |
|:--|:--|:--|
| [`desktop/`](desktop) | Both windows, tray icon, `Ctrl+Alt+L` to talk, starts and stops the backend, the relay for the browser | Rust, Tauri 2 |
| [`frontend/`](frontend) | Chat, settings, and Deskvela herself in `src/overlay/`: what she shows, how she moves, both looks, the Developer mode column | React, TypeScript, Vite |
| [`backend/`](backend) | Everything that decides and acts | Python 3.12, FastAPI, SQLite |
| [`extension/`](extension) | Reads and uses pages in Brave | Plain JavaScript |
| [`config/`](config) | Defaults, instructions for the AI, pinned versions of all downloads | TOML, Markdown, JSON |
| [`tests/`](tests) | Backend, end-to-end, and "did she understand it?" | pytest, Node |
| [`tools/`](tools) | Setup and check scripts | PowerShell, Python |

<details>
<summary><b>Inside the backend</b></summary>

```text
backend/app
  chat.py, conversation.py    conversations, context, instructions with versions
  cloud/                      Claude Code and Codex as programs, without tools of their own
  tools/                      the 81 tools, and the rules for them:
    runner.py                   every call goes through here: rules, question, action, log
    levels.py                   the only place that decides: do it, ask, or refuse
    paths.py                    which folders may be used
  desktop/                    windows, controls, text recognition, screens, sound
  browser/                    connection to the extension, which addresses may be used
  voice/                      sentences, recognition, spoken answers, voices
  watch/                      watch mode, what may be kept, learning
  night/                      night shift in a copy of the project
  developer.py                data for Developer mode
  db/                         SQLite with numbered migrations
```

</details>

### Choices that shape it

- **The AI asks, the app decides.** Rules are ordinary code. No answer of a model can change them.
- **Structure before pictures.** Names of controls are more exact, faster and more private than screenshots.
- **Speech stays local.** The sound of your voice never goes to an AI service.
- **No API key.** Claude is reached through Claude Code, ChatGPT through Codex, both with their own tools switched off.
- **Manner and permission are separate.** Changing how she talks can never change what she may do.
- **Nothing stays behind.** Quitting the app also ends its backend and all of its helper programs.

The reasons are in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md), with 142 numbered decisions.

## Safety and privacy

### Three access levels

| Level | What she does without asking |
|:--|:--|
| **Look only** | Reads and answers. Changes nothing. |
| **Everyday** (standard) | Opens programs, clicks and types. Asks before files change, before commands, and before anything with consequences. |
| **Full** | Also changes files and runs commands. Asks only before what is important or cannot be undone. |

By voice the level can only be lowered.

### The approval gate

Every tool call takes this way, whoever asked for it:

```mermaid
flowchart TB
    call["A tool is asked for"] --> off{"Password, payment,<br/>game, or a folder<br/>that is not approved?"}
    off -->|"yes"| no["Refused, with the reason"]
    off -->|"no"| level{"Access level"}
    level -->|"not allowed here"| no
    level -->|"harmless"| run["Do it"]
    level -->|"has consequences"| ask["The app writes the question:<br/>exactly what will happen"]
    ask -->|"no"| no
    ask -->|"yes"| same{"Still the same<br/>as in the question?"}
    same -->|"no"| no
    same -->|"yes"| run
    run --> check["Check the result, write the log"]
```

How to read it: the question is written by the app from what will really happen, not by the AI. If the file or window changed
between question and answer, the yes no longer counts.

### What leaves the laptop

| | Goes to Claude or ChatGPT | Stays on the laptop |
|:--|:-:|:-:|
| What you write, and what she understood | Yes | |
| The sound of your voice | | Yes |
| Files, windows and pages she reads for your request | Yes | |
| Names of open windows and selected text, with "She sees what I see" | Yes | |
| Memories that fit your message | Yes | |
| All other memories, chats, settings and logs | | Yes |
| Passwords in password fields | Not read | Not read |

### Good to know

- **Always left to you:** passwords, payments, Windows' administrator questions, and everything inside games.
- **Files:** deleted and replaced files go to the Recycle Bin.
- **Closed to others:** the backend listens on `127.0.0.1` only and needs a new token at every start.
- **Git ignores your data:** chats, memories, settings and logs are in `data/`.

> [!WARNING]
> No such assistant is without risk: a misheard sentence or a trick text on a website can lead to a wrong step. "Important"
> steps are recognised by fixed rules and wording, so an unusual one can slip through. The known limits are in
> [SECURITY.md](SECURITY.md).

<details>
<summary><b>Pictures of the settings</b></summary>

![Settings, Permissions: three access levels](docs/images/permissions.webp)

![Settings, Voice](docs/images/voice.webp)

</details>

## Installation

There is no installer yet. You run Deskvela from this folder.

**You need**
- Windows 11 with WebView2 (it is part of Windows 11)
- [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/), and [Rust](https://rustup.rs/) with the
  Microsoft C++ build tools
- [Claude Code](https://code.claude.com/docs/en/overview), signed in with a Claude subscription, or a ChatGPT
  subscription
- For voice: about 2.5 GB of disk space, and 1 to 2.5 GB of free memory while it is on

**Steps** (PowerShell, in the project folder)

```powershell
# 1. Install what the parts need
cd backend;     uv sync;      cd ..
cd frontend;    npm install;  cd ..
cd desktop;     npm install;  cd ..

# 2. Speech models (for voice)
powershell -ExecutionPolicy RemoteSigned -File tools/setup_voice.ps1

# 3. Only if ChatGPT should answer
powershell -ExecutionPolicy RemoteSigned -File tools/setup_codex.ps1

# 4. Build and start
cd desktop
npm run build:debug
.\target\debug\personal-ai-desktop.exe
```

> [!TIP]
> She listens to "Deskvela". To call her something else, set `name` in the `[voice]` part of `config/default.toml`, or in your own
> `data/settings.json`. In the source code her working title was `luna`.

**First start**
1. Choose Claude or ChatGPT at the top, and read what is sent.
2. In **Settings > Permissions**, choose the access level and the folders she may use.
3. In **Settings > Voice**, press **Turn on voice**.
4. To use websites, follow the steps for the Brave extension in **Settings > Permissions**.

## Development

| Task | Folder | Command |
|:--|:--|:--|
| All checks | root | `powershell -ExecutionPolicy RemoteSigned -File tools/check.ps1` |
| Desktop app with live reload | `desktop` | `npm run dev` |
| Interface in a browser | root | `powershell -ExecutionPolicy RemoteSigned -File tools/dev.ps1` |
| Backend tests | `backend` | `uv run pytest` |
| Interface tests | `frontend` | `npm test` |
| Shell tests | `desktop` | `cargo test` |
| End-to-end test of the built program | root | `node tests/shell/lifecycle.mjs --chat` |

- **Tests:** about 1,700 for the backend and 270 for the interface. Some backend tests open real windows, so leave the keyboard and
  mouse alone while they run.
- **Does she understand?** [`tests/understanding`](tests/understanding) asks Claude what it would do in fixed situations, many of them
  taken from real mistakes. Nothing is carried out, but it uses some of your Claude plan.
- **A new tool:** write a `Tool` in `backend/app/tools/` and list it in `TOOLS` in `runner.py`. The rules, the question and the log
  then apply to it as well.
- **A new model provider:** implement `ChatProvider` in `backend/app/providers/base.py`.
- **A change of the database:** add the next numbered file in `backend/app/db/migrations/`. Never edit an old one.

## Status

As of 28 December 2026.

**Works, used or tested in the running program**
- Chat with Claude and ChatGPT, files, commands, approvals and the action log
- Opening and controlling Windows programs
- Voice, in daily use. Short sentences are still misheard at times, above all with Bluetooth earbuds

**Built and covered by automated tests, little or no real use so far**
- Research, screen guide, watch mode, watch me once, night shift, babysitting, memory of what was open
- Developer mode: tested with pictures and made-up data, less with the real VS Code
- Websites: tested in a separate Brave, not on sites with a sign-in

**Newest, measured but not yet tried in daily use**

| Step | Before | Now |
|:--|--:|--:|
| Understanding a sentence after its last word | 2.2 s | 1.8 s |
| First word from Claude, from the second message on | 1.9 s | 1.1 s |
| First sound of her voice | 1.05 s | 0.67 s |

Measured one by one on one laptop (Ryzen 5 7235HS, 24 GB of memory), with recordings instead of a live microphone.

**Known limits**
- English only, and Windows only
- The text inside the VS Code editor cannot be read directly; files are read instead
- Programs that run as administrator cannot be controlled
- There is no installer yet, and the installation was not tried on a fresh computer
- The program calls itself "Personal AI" in its window and folders
- How well the name "Deskvela" is heard has only been tried with artificial voices (23 of 24 calls)

## Docs

- [ARCHITECTURE.md](ARCHITECTURE.md): how the parts work together, in detail
- [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md): every decision with its reason
- [SECURITY.md](SECURITY.md): protections and known risks
- [docs/design/WINDOWS_CONTROL.md](docs/design/WINDOWS_CONTROL.md) and [docs/design/BROWSER.md](docs/design/BROWSER.md): the complete
  rules for programs and websites
- [docs/RESEARCH.md](docs/RESEARCH.md): what was looked up and tried, including what did not help
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): measurements

<div align="center"><sub><a href="#watch-her">Back to the video</a></sub></div>
