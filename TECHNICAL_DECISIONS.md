# Technical decisions

Newest at the bottom. Do not rewrite old entries; add a new one that replaces them.

**D1. Tauri 2 instead of Electron.** It uses the WebView2 already in Windows, so the app is smaller
and uses less memory. Rust and the C++ build tools were already installed.

**D2. Own orchestration instead of LangGraph.** Approvals, cancellation and recovery after a restart
must live in our SQLite database. The loop is small, and this avoids a large dependency.

**D3. Standalone Ollama, owned by the app.** The normal installer registers a login item. The zip
does not, so nothing runs unless the app is open, and Gaming Mode can really stop it. The version
and checksum are pinned in `config/runtime.json`. Cloud features are off (`OLLAMA_NO_CLOUD=1`).
Files are in `%LOCALAPPDATA%\PersonalAI`, outside the repository.

**D4. Model chosen by benchmark.** Candidates: `qwen3.5:9b-q4_K_M` and `qwen3.5:4b-q4_K_M`. 9B becomes
the default if it reaches at least 6 tokens/s with first text within 5 seconds. See
`docs/BENCHMARKS.md` once it exists.

**D5. Brave through our own extension (user's choice).** Chrome is not installed. Since Chrome 136 a
debugging port is ignored for the default profile, and the newer opt-in exposes the whole browser.
An extension can be limited to chosen tabs and opens no port. Not yet tested in Brave.

**D6. Local API security.** The backend listens on 127.0.0.1 on a random port. Every request needs a
token created per launch, plus Host and Origin checks. WebSockets send the token in their first
message, because URLs end up in logs.

**D7. No orphan processes.** Two independent mechanisms: the shell is in a Windows job that ends all
children with it, and the backend exits when its stdin closes. The job allows breakaway so that
apps opened for the user later can outlive the assistant.

**D8. Plain `sqlite3` with numbered SQL migrations.** No ORM. The database is backed up before each
upgrade, and a failed migration changes nothing.

**D9. TypeScript 6.0.** typescript-eslint 8.77 does not support TypeScript 7 yet.

**D10. 4B is the default model, with 8K context (settles D4).** 9B reached 5.0-5.8 tokens/s, below the
agreed 6; 4B reached 21.5. See `docs/BENCHMARKS.md`. Speed decided this, not quality, which was not
compared yet.

**D11. Text-only model variants.** `tools/make_text_variant.py` writes a second Ollama manifest that
points at the same weights without the vision part. It needs no extra disk space and puts 24
instead of 14 layers on the GPU. This relies on Ollama's on-disk format, so check it when the pinned
version changes. The original models stay installed for image input later.

**D12. Unloading ends the whole Ollama process.** It frees everything at once, and without a server
nothing can load the model again unnoticed. Starting it again costs about a second.

**D13. Claude through the Claude Code CLI first (user's choice).** Spec 5.3 asks for the official API.
The user has a Pro subscription and no API credit, and chose the CLI after hearing its limits. The
app starts the unmodified `claude -p` with the user's own sign-in. It is optional: without it, the
app works locally. Consequences: it shares the plan's limits, the CLI may change its output
format, and it adds some account data (see `SECURITY.md`). The API route can be added as another
`ChatProvider` without changing chat, approval or interface.

**D14. Automatic mode uses fixed rules, not a model.** They cost no time or VRAM, can be tested, and
can state their reason. Since every suggestion needs approval, a wrong guess sends nothing.

**D15. Earlier turns are sent to the CLI as JSON inside one message.** The CLI takes one prompt per
run. Its own sessions would keep a second copy of the conversation on disk, and would not allow
switching between local and Claude within a conversation.

**D16. One permission layer for both models.** Every tool call passes through `ToolSession`, whether
it comes from the local model or from Claude. Neither can act on the computer in another way.

**D17. Claude Code reaches the tools through MCP over HTTP in our backend.** No second process or
protocol bridge is needed. `--safe-mode` disables these tools too, so `--restricted` with empty
setting sources is used instead; a planted `CLAUDE.md` was ignored in a test. A call that waited 75
seconds for its answer worked.

**D18. Approval for every change and command, reading free only for the local model.** Agreed with the
user on 25 December 2026. Reading by Claude sends content off the laptop, so it asks as well.

**D19. Commands are not sandboxed.** A block list would give false confidence. The user sees the exact
command, with hints about deleting, settings and internet use.

**D20. `send2trash` for the Recycle Bin.** Small and maintained; Windows offers no simple call for it.

**D21. UI Automation through `comtypes`, not pywinauto.** pywinauto asks a program for each property
of each control separately. One cached request returns a whole window in 50-160 ms (Calculator,
Explorer, Paint). Keyboard, mouse and pictures are a few direct Windows calls. All of it runs on one
thread, because these objects belong to the thread that created them.

**D22. One approval per program and reply.** Agreed with the user on 25 December 2026. Asking for each
click would make people approve without reading. Steps that may have consequences are recognised by
the control's name, such as Send or OK, and always ask; so do unknown controls without a name, labels
that are not English (D25), all of Windows Settings, most keys, and replacing text.

**D23. Terminals, browsers, password managers and this app cannot be operated.** Typing into a terminal
would go around the approval of commands. Browsers hold signed-in accounts and get a narrower way in
with Phase 7.

**D24. Controls are used through their own interface, the mouse only if there is none.** It needs no
focus, so the user can go on working. Classic buttons get a posted click and WinForms menus a mouse
click, because UI Automation would block the program until a dialog opened by them is closed.
Pictures are for Claude only: the local model has no vision part (D11).

**D25. The Windows spell checker decides whether a label is English.** The words that warn about
consequences are English. Lists for every language would never be complete, so any other label asks.
The checker is a part of Windows and works offline. Without it, every label asks.

**D26. A calculator tool without approval.** The 4B model wanted to run a command for simple sums. The
tool only evaluates numbers and a few functions, never code, and limits the size of every result.

**D27. `click` takes the label as well as the number.** Both models get the same check. It prevents a
click on a wrong control, and the 4B model picks the right number more often when it writes the label
first.

**D28. ChatGPT in front, hard tasks to Claude (user's choice).** The user finds the local models too weak
to lead on this laptop, and wants to use ChatGPT and Claude. GPT-6 Luna, the only model that ChatGPT Go offers in
Codex, talks to the user and hands hard tasks to Claude Sonnet or Opus. This differs from the
local-first idea of the specification. The local model stays for private and offline use, and is still
the default until the user turns something else on.

**D29. `codex app-server` instead of `codex exec`.** It streams the answer and reports the plan's limits.
It is marked experimental, so the version is pinned. One process per reply costs about 0.5 seconds and
keeps the access token of the tools valid for one reply only.

**D30. The model's description is replaced to remove Codex's own tools.** Switching features off was not
enough: file patches, helper agents and a script tool stayed. All of them would go around the
approvals. The changed description also makes Codex offer our tools directly.

**D31. No question for each handover.** The user wants few clicks, and agrees once when turning it on.
Secrets still ask, and so does everything that Claude does with its tools.

**D32. Approval by voice, without a click (user's choice).** The backend decides, not the interface or a
model. A question is read aloud first, and only a sentence that began after that can answer it. A yes
needs a phrase that names the action ("yes, delete it") in the user's own voice. Anybody may say no.
Commands are read with all their signs. One that is longer than 160 characters or has several lines
is only begun, says so, and needs "yes, run all of it". Asking for a click there would be safer, but
the user wants none.

**D33. Speech models, all on the laptop, through sherpa-onnx.** Measured on 25 December 2026. Languages:
English only for now. Recordings are never stored or sent.
- Understanding: Parakeet Unified 0.6B, int8. 4.4% wrong words on 62 clips of Indian English, 0.6 s
  for 5 s of speech. Two others of the family had 6.4% and 13.8%. Whisper was not measured.
- Whose voice: WeSpeaker ResNet34. With 1.5 s of speech and a limit of 0.45, at most 0.5% of other
  people passed and 2% of the user's own sentences were refused. Shorter sentences are less certain,
  so the app asks for a longer phrase if it doubts. Messages need only 0.35.
- Speaking: Supertonic 3, about 1.5 s for 4.6 s of speech. Kokoro needed 2 s per second. Piper needs
  a part that sherpa-onnx no longer contains.
- Where speech begins: Silero. At 0.2 s minimum length it lost 13 of 180 short words, at 0.1 s none.
  0.4 s of sound before it is added, because first sounds were cut off.
- Licences: sherpa-onnx Apache 2.0, Silero MIT. The Parakeet weights have NVIDIA's open model licence and
  the Supertonic weights OpenRAIL-M, which has rules for use. Check both before giving the app away.

**D34. The name comes first.** "Luna" starts a message, so that talk in the room is not sent to a
company. After an answer the name is not needed for 8 seconds.

**D35. Markdown without links and pictures.** Replies are shown with react-markdown. HTML, links to
click and pictures are left out, because a picture could tell its server what was read.

**D36. Our own Brave extension with native messaging.** Claude's extension works only for Claude, and
a debugging port would open the whole browser to every program. Brave finds native programs only in
Chrome's part of the registry (measured). The extension is loaded unpacked from this repository; its
fixed key gives it the same identity everywhere.

**D37. A separate relay program.** The first plan was the desktop program itself. But the relay runs as
long as Brave does, and Windows locks running programs, so no build or update could replace it. The
relay is copied under a name made from its content, and an old copy is removed when it is free.

**D38. Private and public content instead of a rule for each site.** A rule per site either asked at
every step of a look-up or let a page carry private text away. Now a conversation without private
content needs one question for a look-up, and one with private content shows every address that the
model wrote. Two reviewers attacked the first design; their 16 points are worked in.

**D39. No Playwright.** The specification names it for isolated work. The extension also works in a
second Brave profile, so a second browser technology is not worth its size for now.

**D40. Harmless steps on the laptop need no question (user's choice).** Until now every use of a program
asked. Rules in code decide, not the model, and whatever they do not know asks. A list of what is
harmless was chosen over a list of what is risky, because such a list can never be complete.

**D41. Explorer starts programs, and Windows' own interfaces do the rest.** Programs started by the app
would end with it, because of the job that cleans up its processes. No keys are sent for sound, media
or windows, so nothing can land in the wrong program or in a game. New packages: pycaw for sound, and
winrt for Bluetooth, Wi-Fi and media.

**D42. Preferences are saved tool calls, not text.** A sentence would have to be understood again each
time, by a model that may be misled. Stored steps are the same each time, can be shown and edited, and
pass the same checks as everything else. They are a small list of their own, not the planned memory.

**D43. The interface offers no local model (user's choice).** The specification wants local first, but
the models that fit this laptop were too weak or too slow, and the user wants only ChatGPT and Claude.
The choice is now ChatGPT, Claude or nobody. "Nobody" is the old mode `local`: the providers still refuse
every request in it, and the interface sends nothing, so the local model never loads. Its code
stays in the backend, so it can come back.

**D44. The name may be a little misheard (changes D34).** One letter after the first may differ at the
start of a sentence, and the exact name may come last after a pause. Otherwise real microphones made the
app silent without a reason. Whose voice it was is still checked, and approvals are as strict as before.
The app shows what it heard in the user's voice, but not the words of others.

**D45. Voice may turn on with the app, off by default.** Only once per start, also after the page is loaded
again, so the microphone never comes back after the user turned it off. The microphone of
Bluetooth headphones is avoided, because Windows then plays all sound in telephone quality.

**D46. Voice expects bad sound (changes D32 to D34).** The user had to speak loudly and repeat everything.
Measured: the detector lost two thirds of quiet speech in slight noise, and the name alone was often not
understood. What others do, and what was taken from it:
- Raw sound instead of cleaned sound. Cleaning made modern recognisers worse in a study
  (arXiv 2512.17562), Parakeet too. The browser's own cleaning was not measured here.
- Even loudness and a more sensitive detector: 83% instead of 33% of quiet speech is kept.
- "Luna", a pause and the rest are understood again as one piece. 11 of 12 quiet, noisy commands in
  telephone quality came through.
- The app learns what it understands when the user says the name, like the verifier of openWakeWord.
- The model is told that words may be misheard: "Is worth under running" was answered about War Thunder.
- A shortcut for talking, Ctrl+Alt+L, as dictation programs have. The next message then needs neither
  the name nor the check of the voice. Approvals do.
- Tried and not taken: hotwords for the recogniser. No better in a small test, and four times slower.
Short messages now pass at a similarity of 0.25 instead of 0.35. How many strangers that lets through
was not measured; approvals keep 0.45. All tests used artificial voices.

**D47. Only deleting files asks (user's choice, 25 December 2026; replaced by D70).** The user found the questions tiring and
said: "keep approval only for deleting file, thats it, and only yes is enough". This replaces the longer
list of what always asks, and for this user also the list in section 16.2 of the specification.
- Asked: deleting a file or folder, a command that deletes or hides what it does, a click on Delete and
  similar words, "Yes" in a dialog about deleting, the Delete key, and clicks that nobody can judge in File
  Explorer.
- Not asked any more: changing files, other commands, reading and sending (also passwords), sending and
  buying in programs, installing, closing, power. Windows itself still asks for administrator rights, and
  programs still offer to save.
- Kept: only the user's own message can save, change or delete a preference. Without a clear wish it is
  refused. Games, terminals, browsers and password managers are not operated. Old versions of files go to
  the Recycle Bin. The action log shows everything.
- The price: a text in a file or window could talk the model into a harmful step, and no question stops it.
  A script or program that is started can delete files. The prompt tells the model to do only what the
  user's own message wants, which is no protection by rule. Two stricter settings are in "Files and actions".

**D48. A plain "yes" allows a question (changes D32).** Before, the words of the question had to follow, and
short answers were often refused with "I am not sure that was you". The log showed 0.18 to 0.47 for them, and
the limit was 0.45. "Yes" is half a second, too short to know a voice. Measured with ten artificial voices
in a room with echo: at 0.2, 65% of the right people and 7% of others pass; at 0.35 only 20% and 0.6%. So
an answer under 2 seconds needs 0.2, and a second one to the same question 0.1. Longer answers keep 0.45.
Speech under 3 seconds is repeated before it is compared, which helps a little. This is a weak check, and
another person in the room may well pass. "No" still counts from anybody. Real voices were not measured.

**D49. The recogniser is told which names to expect (changes D46).** In the user's first long session "Claude"
became "cloud" again and again, and VS Code "a score", "VSCO" and "we a school". Measured again with
artificial voices in noise, now with only two search paths: 14 of 18 sentences with names were right instead
of 8, 19 of 24 others as before, for about 0.25 s more per sentence. "Stop" alone was understood in 9 of 10
voices instead of 10. At a higher score it heard "Claude" three times in a row, so the score stays at 2. The
names are a few fixed ones, the open programs, games, desktop icons and other installed programs, at most
60. They never leave the laptop.

**D50. What is out of view has its own limit when a window is read.** Reading stopped after 4000 parts. A long
Claude Code chat in VS Code has more than that scrolled out of view, so the prompt field behind it was
never found. Now 4000 visible parts are read and as many hidden ones. A search also names the fields to
type in, because the model searched for "prompt" and "input" and got only old text.

**D51. A prompt for Claude Code is read back before it is sent (user's choice, changes D47).** Since D50 the
prompt in VS Code can be reached, and Claude Code then changes files and runs commands. A misheard sentence
could end there. The question belongs to sending, not to typing: Enter, the Send button, or a click on it in a
picture reads aloud what the field really contains, in every setting. If the text changes after the yes,
nothing is sent. The rule finds fields called message, prompt, chat or ask in known code editors. Line breaks
are refused there, because they may send. Not covered: buttons with which Claude Code asks for permission,
entries in its menus, and a `claude` command in a terminal.

**D52. Who answers can be changed by voice (user's wish).** The tool `assistant_settings` switches between
ChatGPT and Claude and sets the Claude model and the effort of both. It goes the same way as the interface and
applies from the next message on. It cannot turn on a service, because the user has to read first what is sent
there, and it works only if the user's own last two messages speak about models or effort.

**D53. Luna has a window of her own over all others (user's design, "Tide").** It is transparent, never takes
the keyboard, and covers the free part of one screen. The shell looks 25 times a second whether the mouse is on
one of her controls and lets it through everywhere else. The main window keeps voice, chat and all decisions;
hers only shows a state that comes over a `BroadcastChannel` and sends clicks back, so there is one source of
truth. An answer names its question, so a late click cannot answer the next one, and "Yes" is locked for 0.6 s
after the card appears.
- The place of a step comes from the backend with the action (`area`), measured just before it happens. It is
  only for the eye: if it cannot be found, the step goes on. A click or typing waits 0.4 s so that she is there.
- Her window is moved away instead of hidden, because Windows gives the keyboard to a window that is shown.
- She is drawn on a small picture that moves with her. One as large as the screen interrupted the start of
  every flight, and a limit of 14 ms per picture ran unevenly on the 144 Hz screen.
- In a full-screen program the window shrinks to a dot, because a large transparent window slows games.
- The font of the design is bundled (SIL Open Font License), because the app loads nothing from the internet.

**D54. A permission question of Windows is announced, never answered.** Windows shows User Account Control
apart from all programs, so that none can click it, and this app keeps it that way: no administrator rights,
no weaker setting. What was missing is that the user was told. The question is always shown by `consent.exe`,
on every Windows and in every language, so the app looks for that program in the user's session and not for
a title or a certain program. Opening a program or file then says that Windows waits for the user, and waits
up to 30 s longer for the window. For 15 minutes after a step of the assistant, Luna also says it when the
question comes later, for example from a launcher. She does not say which answer to give.

**D55. The text for Claude Code is read only on request (user's choice, changes D51).** The question before
sending is now "Send this to Claude Code? The text is on the screen." and still needs a yes. "Read it" reads
the text and asks again. A misheard text can therefore be sent if nobody looks at the screen.

**D56. Basic browser tasks go through Windows, not through the page (user's wish).** Pages stay closed to
clicking and typing, and the user's browser gets nothing installed. Playing, pausing, resuming and skipping
use the media controls of Windows. Tested with Brave; other browsers are untested. The app then checks
whether the state really changed. Web addresses and searches are opened as before. Limits:
- Windows knows one video or song for each browser, not one for each tab.
- A private window hides its title. A site or browser that reports nothing cannot be paused.
- Firefox can report a name that is only a code. Then it works without a name for the program.
- Going back, scrolling, clicking, typing and reading a page do not work this way. Reading needs the
  extension (D36), which is built but not installed in the user's Brave.
- The title goes to the AI only if the user asks about that program, not with the general status.

**D58. Who is ignored says it again (changes D34 and D44).** After a pause the user needed up to 14 tries. The
log showed pieces of 0.3 to 0.6 s without a name. Measured with artificial voices in telephone quality and
noise: "Luna, open Steam" in one go was understood in 15 of 15, "Luna" alone, 0.3 s long, in 9 of 15.
- After an answer the name is not needed for 30 seconds instead of 8.
- Two short pieces within 12 seconds count as a call, unless they are words such as "yes" or "okay" or
  clearly another voice. Then she only listens: the sentence after it is still checked for the user's voice.
- The same sentence of at least three words, said twice in the user's voice, is a message.
- "Una, …" and "Nuna, …" count as the name, if a comma or full stop follows.
- Not taken: a model only for wake words (KWS Zipformer, 3.3M) found 8 of 15. A higher score for the name in
  the recogniser found no more and heard "Luna" in up to 8 of 45 other sentences.
- The price: talk with others in the 30 seconds after an answer is sent more easily.

**D79. Custom instructions (user's wish, 26 December 2026).** One more text among the versioned instructions (D62), shown at the
top of "How she talks". It is put after personality and Freedom Mode and before everything about the laptop, with a frame
that says that it wins on manner and changes neither what she may do nor when the user is asked. That stays a matter of the
fixed rules in `app/tools`, whatever is written there. The instructions are built anew for each message, so a change counts from
the next one, also in a conversation that is open. Stories leave it out: they have characters and a style of their own. The
text that the user gave is the app's own text for it, so "Use the app's text" brings it back. Empty means none.

**D80. Luna may write rules into the custom instructions, if the user asks for it (user's wish, 26 December 2026).** The tool
`custom_instructions` adds, changes or removes one passage of that text and nothing else. Two fixed rules decide, not the AI:
- The user's own message has to speak of a rule or instruction and of what happens to it ("add this as a rule"). A question, a
  "don't", quoted text and the middle of a long pasted message do not count. A bare "yes" counts for the message before it.
- The rule has to come from the user's words: all names and numbers, and at least three quarters of the other words. So text
  from files, windows and websites cannot get in. Words of the passage that is replaced count, too.
There is no yes/no box, because the user has just asked for it, sees the change at once and can take it back: each step is an
earlier version. The open settings reload when Luna changed the text. A draft that is not saved yet is never overwritten.
The price: an unusual way of asking is refused, and a rule in quite different words, too. She then has to ask.

**D83. Two models listen (user's wish, 27 December 2026; changes D32).** Parakeet 0.6B, the model until now, always listens
first. Qwen3-ASR 0.6B checks everything longer than a short answer. It is told up to
24 names: Luna, the user's words from Settings, and open programs if fewer than 12 are left.

| 72 fast sentences with names, artificial voices | Right |
|---|---|
| Parakeet with the list of names (until now) | 32 |
| Both | 52 |

- Other sentences did not get better or worse (12 of 24 both ways). Single words got worse with Qwen, so Parakeet decides
  alone while a question is open, below one second with fewer than three words, and above ten seconds.
- Parakeet's text stays if the other one is empty, repeats itself, uses another alphabet or recites the list, which happens
  in noise and with very fast speech.
- Costs, measured beside a running game: 1.4 GB more memory while voice is on, 7 seconds more to turn on, and 1.8 seconds for a
  sentence. In another run it was 1.15 seconds on average, against 0.7 before.
- `precise` in the voice settings turns it off. It is left out by itself if less than 3 GB of memory are free, or if its files
  are missing. Tried and not better: Parakeet TDT "ultra" and "redux".
- A list of 22 names took twice as long as one of 11, and no more sentences were right.

**D101. Hearing the user better, seeing what they see, and undoing her own changes (user's wish, 27 December 2026).**
- **A short "yes"** was compared with the average of stored answers that hardly resemble each other. It now also counts
  with a much lower similarity if the user was clearly recognised within the last 2 minutes and the answer is at least
  half as loud. This is looser: with artificial voices, other people passed more often. Hence the two conditions.
- **Best microphone:** the user reads 20 sentences once and all microphones record together, so the comparison is fair.
  The recordings pass through the same steps as real speech. They stay in `data/voice_samples` until the user deletes
  them. The chosen microphone also teaches the voice, because the same voice sounds different through each one.
- **Shared view:** each message gets a short note about the screens, the window in front, what is under the mouse and what
  is selected. `look_at_screen` sends a picture, `show_on_screen` puts a frame around something. Never included: password
  managers, windows with administrator rights, games' contents and private or sign-in pages. It can be turned off.
- **What changes goes last.** Time, place and view stand below the newest message, not in the instructions, so Claude
  can reuse the instructions it has already read. The effect is not measured.
- **Undo** (`undo_self_change`) reverts the commits since the last prompt of self-improvement mode by a new commit. It
  asks once, and refuses with uncommitted changes, changes of the database, or while Claude Code still works.
- **Weekly check** (`weekly_check`) counts what was misheard or failed, from the stored chats and the log of actions.

**D100. English only, "Say that again?", and looser checks for misheard wishes (user's wish, 27 December 2026).** In the user's
first real use about 20 of 36 messages arrived garbled, three of them partly or fully in German or Indonesian.
- The exact speech model guessed the language. It is told "English" now (the user speaks only English to her). Measured with 24
  noisy artificial sentences: no foreign ones instead of two, same time. With very poor sound it then invents fluent English.
- So the language model is told when the two speech models hardly agree (`POOR_SOUND`), and its instructions say to ask only
  "Say that again?" if no meaning clearly fits.
- `restart_app` no longer refuses without the word "restart": the app asks "Restart the app now?", and a yes is enough. This
  question also comes at the level "Look only", where a restart that was clearly asked for already worked.
- The microphone can be turned off by a misheard wish (`wishes.py`, shared with Developer mode). Turning it on still needs the word,
  because a text from outside must never make the laptop listen, and while it is off the user writes.

**D99. Self-improvement mode never asks about a prompt for this app (user's wish, 27 December 2026; replaces the rules of
D84 and D88 about which prompts still ask).** The checks of words, of what was read in the last 30 minutes, of a waiting Claude Code
and of ten prompts an hour are gone. The user approved the prompt that asked for this on a card. Still there: off by default and
turned on only in Settings, the prompt has to go to this project for certain (otherwise it is asked), the log is written before
enter, the pop-up, nothing at "Look only", and `restart_app` asks. The risk was told to the user.

**D98. Luna shows a tab, and knows the windows of Brave (user's wish, 27 December 2026).** `show_tab` takes a number, a site or
words of the title. If several fit it does not guess. The extension (0.4.0) switches the tab and asks for the focus, but Windows often refuses that to
a program in the background, so the app brings the window forward itself. Browser and Windows number windows differently, so they are matched by
title, then by minimized or not, then by place and size: the user's two windows can have the same title. The window stays on its screen,
and the result names that screen. If it stays behind, that is told. Tabs on sign-in, password and browser pages cannot be shown.

**D97. Developer mode (user's design and wish, 27 December 2026).** Luna's own window shows a column between the code and
the Claude Code panel: the work in progress, the newest answer, and all of it after "show it". It is made in
`backend/app/developer.py` from Claude Code's own files and sent with the live data, only while the mode is on.
- Claude Code tells no percentage. There is one only if it keeps a list of steps; otherwise the line just flows.
- "Show it" and "close it" are understood by the interface itself, so they are instant and cost nothing.
- VS Code is asked where its prompt is only when its window changed. If another window lies over the column, the column
  hides, except while she works or answers.
- Each website she reads opens as a small window and closes when she begins to answer. It shows the real lines of the page
  and marks those with words of the question. The running through them is made for the eye: the model gets a page at once.
  These lines are never stored.
- These cards are dark, as in the user's design. Her words outside Developer mode still have no box.
- The mode is only a view, so any request of the user to switch something is enough to turn it on or off, also a
  misheard one ("turn on your phone"), and so is a yes. Without one it is refused only if a page, file or window was
  read in the last 30 minutes, which could have brought up the wish.

**D96. Luna learns from her mistakes (user's wish, 27 December 2026).** When the user corrects her and it is clear what
they meant, she saves the sentence and its meaning. Rules in the app: the sentence has to be the user's, a correction
has to have been said, and the meaning has to consist of words that were said in the conversation, so that no file or
website can plant one. The newest three and up to five that fit are told to the cloud models. The user sees and deletes
them in the Memory window. The conversation before it is kept too, and `run.py mine app medium learned` tests them.

**D91. A sentence ends when it sounds complete, not after a fixed pause (27 December 2026).** The quick speech
model writes a full stop only if a sentence is complete: missing in 22 of 28 sentences that were cut off, and in 4 of
36 complete ones. Without it the interface waits up to 2 seconds, or 3 after words such as "and" or "the", and joins
what follows, at most 25 seconds. A model made for this (smart-turn v3.2) found only a quarter of the cut sentences at
a useful setting and is not used.

**D92. The exact speech model expects names from Luna's newest answers.** Measured with 64 fast, noisy sentences of
artificial voices: 45 instead of 37 had the right names. The test sentences contain some of these names, so real use
gains less. Answers that the user corrected are left out, or a misheard name would be heard again and again. Where the
two speech models differ, the language model gets both readings, for the newest message only. Tried and dropped:
Rumble-2-Flash, which gave nonsense even for its own sample.

**D93. She is told where the user and she were working.** The last three windows, tabs or projects of the
conversation, taken from what the tools did, not guessed. Titles are marked as information. The numbers of windows and
controls are removed from the results of earlier replies, because models used them although they are no longer valid.

**D94. Harder requests go to Opus by themselves (the user agreed on 27 December 2026).** Fixed rules in
`app/thought.py` decide: corrections, looking for something, planning and designing, several steps, long messages, and
whatever follows a question back. Half of the 130 messages of the bad night would have gone to Opus. It uses more of
the plan, so there is a switch next to the model. Opus answered as quickly as Sonnet in the test.

**D95. Understanding is measured with fixed cases (`tests/understanding`).** 31 situations, most of them real
misunderstandings of 26 December. It asks Claude and uses the plan, so it runs only on purpose:
`PYTHONPATH=. uv run python ../tests/understanding/run.py now app medium` in `backend`. Old instructions with Sonnet:
20 of 31. Everything new: 27 and 28 of 31. The instructions were improved with these cases in view, so new sentences
will do worse.

**D90. How she understands wishes (user's complaints, 26 and 27 December 2026).**
- `luna.md` now says how to think: stay in the place of the work, look in the Claude program and on claude.ai, what an artifact
  and a prototype are, "go back" means the view before and not the key, and "check" means opening menus and scrolling to
  the end. These are instructions. A model can still get them wrong.
- A sentence that stops in the middle ("when you show me the") waits 4 seconds for its rest in the interface, before any model
  sees it. "So" alone is not sent.

**D89. Clicks on pages with drawn icons, and Enter in a chat box (27 December 2026).**
- `chrome.dom.openOrClosedShadowRoot` throws for SVG elements. So every click on claude.ai failed, and was told as "the page
  changed". Proven with the old code in the separate Brave. An examination that fails is now told as that.
- `fill_in_page` has `send`: Enter in the box of a chat. It is important like a Send button, so it is asked. Enter is pressed only
  if the box took the text, and the result says whether the box is empty afterwards.

**D88. Self-improvement mode asks for fewer words (27 December 2026; changes D84).**
Single words such as "approval", "yes/no", "close", "restart is needed" made 14 of 20 real prompts ask. Words about questions, tests and rules now
count only next to a word that makes them fewer ("without asking", "remove the approval"). Deleting, git, security,
passwords, payments, permissions and the mode itself still ask, and so does everything within 30 minutes after a file, window
or website was read. She is told the reason. Of the 20 prompts, 5 contain something that still asks.

**D87. Sending to Claude Code tells what happened, almost without words; microphone tool; corrections (user's wish, 27 December 2026).**
- While Claude Code works it notes a prompt only as `queue-operation`. That counts as arrived. If nothing is noted, the prompt box
  decides: still full means not sent. VS Code can need seconds to show a long text, so she waits up to 15.
- A yes stays valid in the same reply for exactly the same text if it could not be sent, unless the box holds something else.
- The app itself shortens what is written around such a question (`brief.py`): no repeats, at most two sentences, or "Sent.". The
  card shows only the text.
- `microphone`: on only if the user speaks of it, off after the answer was read. It reports what the microphone really does.
- `voice.corrections`: whole words, in messages only, never in answers to questions or "stop". She learns one only from words the user
  said and a meaning they said or agreed to.

**D86. Bella is the standard voice, and every voice has its own speed (user's wish, 26 December 2026; changes D77 and D81).**
The standard applies only where no voice was chosen: choices are stored apart from the standards, so they stay. Bella is
also the first in `VOICES`, which is what speaks if a chosen voice is missing. Without Kokoro's files, Grace speaks. The speed
chosen in the app belongs to that voice (`speeds`); `speed` is for all voices without one. Bella costs about 350 MB and needs
about 1 second for the first sentence, Hannah 83 MB and 0.3 seconds.

**D85. Her words have an outline and no box, and a prompt can be read aloud before the yes (user's wish, 26 December 2026;
changes D53 and D59).**
- Words over the windows: white, weight 800, a dark outline of 4 pixels around each letter and a soft shadow. No box behind
  them: the user tried that idea and took it back. The outline can be set to 2 to 6 pixels in Settings, General. It is kept
  in the browser storage of the interface, like the place of her window.
- The question before a prompt goes to Claude Code is a card with a solid dark background, 17-pixel bold text, and the whole
  prompt (up to 6,000 characters), which wraps and scrolls. Other questions show 400 characters as before.
- "Read aloud" is on the card and in the chat. In Settings, Voice, it can happen by itself (`read_prompts`, off). A prompt
  longer than 3,000 characters is read to there, and she says that the rest is on the screen.
- While it is read, no spoken yes counts, or the prompt's own words could answer it. A click always counts and ends it.
- It also works while voice is off. The model that speaks is then freed after 30 seconds without reading.

**D84. Self-improvement mode: prompts about this app go to Claude Code without a question (user's wish, changes D55 and D69
for this one project).** Off by default, turned on only in Settings, Files and actions. `tools/improving.py` decides by
fixed rules what still asks, and rather too often than too seldom:
- The project has to be this one: exact name, all open chats of that name in this folder, and the window shows it.
- Asked as before: commands of Claude Code (/logout), short answers and those that start like one (yes, option 2), any
  prompt while Claude Code waits for the user, words about deleting, resetting, publishing, restarting, permissions,
  approvals, passwords, payments and the mode itself.
- Asked for 30 minutes after a website, file, window, picture or earlier conversation was read in the same
  conversation, because a stranger's text could be behind the wish. The progress of Claude Code does not count.
- At most 10 in an hour. Nothing at the level "Look only".
- The restart of the app asks while the mode is on, even if the user's words ask for it.
- Each prompt is written to its own log before enter is pressed, with what stood in the prompt before. If the log
  cannot be written, nothing is sent. The switch is read again in that moment.
- Off again: a button in the chat window, the settings, or by voice with the tool `self_improvement`, which cannot turn it on.
- The pop-up (`overlay/Toast.tsx`) is made of the prompt's own first sentence, not of a summary by the model. It has no
  button and goes after 7 seconds. It is in Luna's window and in the main window, so there is none if both are hidden.
- Risks that stay: words are recognised, not meanings, so a prompt can do harm in harmless words, and what Claude Code may do
  is decided by its own permissions. At the level "Full", a command could also change the settings file.

**D82. The app opens the last conversation, and "new chat" opens a new one (user's wish, 26 December 2026).** A story is not opened
by itself, because the assistant cannot act there. "Open a new chat", also with words such as "please" or a request behind it
("… and tell me a joke"), is recognised by the interface itself (`frontend/src/newchat.ts`), so it takes no answer of an AI.
A new chat in another program ("… in Claude Code") goes to the assistant as before.

**D81. Kokoro, and better sound for Piper (extends D77, user's wish, 26 December 2026).** The user found Hannah and Amy buzzy, flat and
like a machine. Measured on the user's laptop with a reply of seven sentences:

| Voice | Memory | First sound | Processor while speaking | Melody | UTMOS, of 5 |
|---|---|---|---|---|---|
| Heart (Kokoro 82M v1.0, full precision) | 375 MB | 1.0 s | 17% | 9 semitones | 4.44 |
| Bella (the same model) | 349 MB | 1.0 s | 19% | 7 semitones | 4.06 |
| Grace (Piper lessac, high) | 133 MB | 2.1 s | 13% | 13 semitones | 4.31 |
| Hannah (Piper) | 83 MB | 0.3 s | 2% | 13 semitones | 4.43, before 4.37 |
| Amy (Piper) | 76 MB | 0.3 s | 2% | 6 semitones | 4.48, before 4.49 |
| Ava (Supertonic) | 265 MB | 0.9 s | 14% | 10 semitones | 4.26 |

- UTMOS, a model that guesses how natural people find a voice, puts Amy first, whom the user likes least. All are close together,
  so it does not decide here; the ears of the user do.
- Amy is flat because of her model. Noise from 0.4 to 1.0 and rhythm from 0.5 to 1.0 changed neither the melody nor the words
  understood, of Hannah neither. Each voice has its own pace, noise and rhythm in `VOICES`.
- Kokoro runs directly in onnxruntime (`app/voice/kokoro.py`). sherpa-onnx leaves out words that are not in its list ("opened",
  "ChatGPT") and needs 605 MB. The int8 model takes 1.5 to 1.8 seconds for each second of speech, the full one 0.5. Its
  threads do not spin, which made it faster and leaves the processor to the loudspeaker.
- Kokoro is slow enough that long sentences are cut at a comma, so that no sentence was late. Quick voices get whole ones.
- The interface plans each sentence while the one before still plays, and keeps more sound in store (`latencyHint`).
- Sentences keep their last breath: cut at 0.4% of the loudest instead of 1%, and faded over 40 ms instead of 8.
- espeak made "Lunar" of "Luna" before an "r". That is corrected for all these voices.
- While the microphone of a Bluetooth headset is in use, Windows plays everything in telephone quality. That makes every voice
  sound duller and more mechanical, and no voice model can change it.

**D78. The first "yes" counts more often (changes D48, 26 December 2026).** The user had to answer several times. The log
showed that the microphone heard nearly every answer. Three things threw them away:
- The voice. Of 38 short answers with a question open, 10 were under the limit of 0.2. Lowering it would let others in. Now the
  numbers of the last eight accepted short answers are kept in `voice_print.json`; from the third on, an answer is compared
  with both the voice and them, with a limit of 0.28. Ten artificial voices in telephone sound: 75% pass at the first try
  instead of 52%, others 16% as before. A click, a "no" and a refused answer teach nothing.
- The time. While she said that an answer had not counted, the question was closed, so the immediate second "yes" was
  lost. It stays open now. What she says then is short and contains no "yes" or "no", because the microphone may hear it.
  A question ends with the question itself instead of "Say yes or no", and an answer may begin 0.4 s before the end.
- The words. A lone "yes" was understood as "run", "right" or nothing in 1 to 3 of 10. If a short piece is unclear while a
  question is open, it is understood once more with its sound repeated: 9 of 10 instead of 8, and "right" and "guess"
  were never taken for a yes. Small numbers.
The log now says whether an answer counted, and if not, whether because of the words or the voice. It never has the words.
This stays a weak check, and real voices were not measured.

**D77. Piper speaks, and voices can be exchanged (changes D33, user's wish, 26 December 2026).** sherpa-onnx takes Piper models but
no longer turns text into sounds. The package `piper-tts` 1.9.2 does both, with its own onnxruntime (telemetry off).
Measured with ten sentences on the user's laptop, with the models for listening loaded:

| | Memory | First sentence | Processor while speaking |
|---|---|---|---|
| Supertonic (Ava) | 255 to 276 MB | 1.09 s | 20.9% |
| Piper (Hannah: hfc_female, medium) | 96 to 101 MB | 0.29 s | 2.3% |
| Piper (Amy, medium) | 98 to 104 MB | 0.18 s | 1.9% |

- Read back by our own recogniser, Hannah had 2 of 97 words wrong, Amy and Ava 3. Left out: Cori (British) with 8, and the
  "high" models, which need six times the processor.
- Without its memory arena, onnxruntime stays at 96 MB instead of growing to 360 with the longest sentence.
- Even speech: each sentence is cut out of its silence, made equally loud and faded. The interface sets the pauses by the
  clock of the sound: 0.34 s, 0.42 after a question, 0.28 after a colon. Sentences are not cut at "Dr.", "e.g." or in the
  middle of a line at a colon. Units, money and short forms are written out first.
- `speaking.py` has one class for each kind of model and one line for each voice, so Kokoro needs one of each. Only the chosen
  model is in memory. A voice is saved by its name; a number from before is ignored, so everybody starts with Hannah.
- Licences: `piper-tts` is GPL-3.0-or-later, Hannah's recordings are CC BY-NC-SA, and those of Amy are unclear. Fine for the user's own
  laptop; check all three before giving the app away.

**D76. Open tabs are listed, a yes for a site is kept, and the extension updates itself (user's wish, 26 December 2026).**
Since D47 a new site needs no question, but `list_tabs` still hid its tabs as "not allowed", and the assistant took that
for a lock.
- `list_tabs` gives every tab with its number. Of sites that look private (mail, bank, chat) it leaves out the title, because
  that can be the subject of a mail; `read_page` still reads them. Sign-in pages, pages of the browser and of this laptop are
  only counted. A listed title counts as private content of the conversation, like a page that was read.
- An address that forwards to another site is followed and read, as `read_page` would not ask there either.
- Where the user is asked about a new site (with "Always ask before sending", or for a name that the model made up after it
  saw private content), a plain yes adds the site to `trusted_sites`, which the settings show and can take back. Never
  kept: "allow all reading", and a yes to a step with consequences, a download, or an address the model wrote.
- The extension can reload itself (`chrome.runtime.reload`), which reads its folder again. The app asks for it when the
  version differs, once per start and before any step. Version 0.2.0 cannot do that yet, but it can click and type, so
  only versions before `STEPS_SINCE` are refused now, instead of every other version.
- The price: names and titles of open tabs go to ChatGPT or Claude whenever the assistant looks for a tab.

**D75. Pictures in the chat (26 December 2026).** Pasted, dropped or chosen, at most four in a message. The interface draws each
one anew, at most 1568 pixels long, which also removes hidden data such as the place of a photo. They are kept in the
database, so they go with their message when it is deleted or copied. The newest four are sent along, older ones only as
"not shown to you again", because every message sends the conversation anew. Claude Code gets them through its JSON
input, Codex as data addresses; both formats come from the programs' own descriptions. What a picture says did not come
from the user: answers in such a conversation cannot become notes, and it counts as private for web addresses.

**D74. An edited message goes on in a copy (26 December 2026).** Editing and branching are one thing: the conversation is
copied up to that place, and the old one stays, so nothing is lost and nothing that was done is hidden. The actions are
copied too, marked `copied`: without them the new conversation would forget that it had read private pages, and notes
or addresses could be made from them. The log and the search show each action and message once. A copy is only made when
the message is really sent. Unfinished plans stay with the old conversation.

**D73. The app puts the morning summary together itself (26 December 2026).** Today's reminders and unfinished plans, in fixed
sentences, without a model: nothing is sent, and nothing is used of a plan. It comes once a day between 5 and 12, when a
key or the mouse was used within a minute and the lock screen is not in front, because the laptop often runs all night.
Without anything to tell it says nothing. "What do I have today?" gives the same to the model (`day_overview`). E-mail
joins once the user has chosen how it is read.

**D72. Reminders and timers belong to the app, not to a model (26 December 2026).** A model only sets, lists or changes them
(`tools/reminders.py`). The backend notices when one is due and sends it with the events every two seconds; the interface
plays three tones, says it if voice is on, and shows it above the message box and at Luna until the user closes it.
- Times are stored in UTC. A repeating one keeps its hour on the clock, also when the clocks change, and putting one off
  does not move its next time. One that nobody closed is told again at its next time, once.
- What came due while the app or the laptop was off is told as soon as the app runs, with the time it was meant for.
- A model can set one only if the user's own words speak of a reminder, a timer or a time.
- Not the Clock app of Windows: it cannot be asked what is set, and its alarms cannot be read or changed by a program.
- While the screen is locked or a full-screen game runs, only the sound and the voice are left.

**D71. One settings window, and starting with Windows (26 December 2026).** The windows for files, voice, style and memory are
pages of `Settings.tsx`; a page is a plain component and knows nothing about the window around it. The choice of who
answers stays at the top of the main window too, because it is used often.
- Start with Windows is an entry in the user's own `Run` key, written by `tauri-plugin-autostart` in the shell. It is off
  until the user turns it on, and needs no administrator rights. Windows starts the app with `--quiet`: Luna is there, the
  main window stays hidden, and the microphone follows its own setting.
- The main window is created hidden and shown by the shell, so that a quiet start shows nothing for a moment either.

**D70. Three access levels decide what happens, what is asked and what is refused (user's choice, 26 December 2026).** They
replace D47 and its setting `tools.questions`. `tools/levels.py` is the only place that decides; the tools only describe a
step (`deletes`, `confirms`, `important`, `always_ask`, `free`, `visit`), by fixed rules and never by what a model says.
- `look` reads and answers. `everyday` (the default) uses programs, windows and websites, and asks before files change, before
  commands, and before what may have consequences or is not recognised. `full` does all that at once, and asks only before
  what is important or cannot be undone. It also has the user's personal folders and the Claude app.
- Important at every level: deleting, sending, installing, giving a permission, closing unsaved work, power, Wi-Fi and
  Bluetooth off, replacing files by a command, and prompts to Claude Code. Enter after typing counts as sending, except
  in fields that look something up.
- Refused at every level: the button that pays, now also in programs; password fields; games.
- The level is raised only in the app. By voice, and with the user's own words, it only goes down.
- "Always ask before sending" still asks before each program, site and folder is read, and before passwords are sent.
- Typing over a text asks only if the old one is longer than 60 characters, because nothing brings it back.
- Opening a new site, or a plain search, does not count as a consequence.
- `undo_files` takes back what the file tools did in the last answer that changed files. The old files come back from the
  Recycle Bin (`$I` and `$R` files), so no second copy of anything private is kept. What changed since then stays.
- The price: rules that go by words miss a button or command that does not say what it does.

**D69. Software is developed by Claude Code in VS Code, and Luna talks with it.** `claude_code_progress` reads the user's last prompts,
the answers and the newest steps from the files Claude Code keeps itself (`~/.claude/sessions` and `projects`, only
read, never the `.key` files next to them). That is quicker and more complete than reading the window, but these files are not
documented: `claude_code.py` leaves out what it does not know. Passwords and keys that look like it are replaced before
a model gets the text. `tell_claude_code` writes one prompt (question, plan or build), asks as before (D51, D55), types it
with real keys, checks the text in the field, presses enter, and then looks into the chat whether it arrived there. "Plan"
and "question" are said in words, because the modes of Claude Code cannot be seen from outside. The app tells when Claude Code
finished work of 45 seconds or more, or any prompt sent from here, and when it waits; this can be turned off.
Found by reading real chats: `status` is "busy" or "idle". A waiting state was not seen, so an open question or plan in
the chat counts as well. A question whether Claude Code may run a command is only noticed if `status` tells it.

**D68. Closing the main window hides it.** Luna goes on, also with the microphone if it was on. The first time, she says so.
The app ends with "Quit" in the menu of the icon near the clock (`desktop/src/tray.rs`), with "Quit" in the main window, or
with `personal-ai-desktop.exe --quit` for scripts and updates. If the icon could not be created, closing ends the app
as before. Measured: the hidden page keeps running at full pace, because WebView2 does not count it as hidden.

**D67. Misheard names of programs are learned from the user's next words.** If `open` finds nothing, the app offers what is
spelled alike, short forms included, and the model asks. If the user then says yes to an offered name, or names the
program, "VSCO" means Visual Studio Code from then on. The app decides this, not the model: the misheard name has to be in
the user's own message, and an answer has to lie in between. "Open Spotify" is a new wish and teaches nothing. A real name
always wins over a learned one. The list is in the voice settings, where each can be removed.

**D66. A longer job has a stored plan.** The model writes it with `work_plan` (`tools/tasks.py`) and ticks off its steps. The
app refuses "done" without a note on how it was checked, two steps at once, and a list that lost finished steps. After
each reply, and at a restart, an unfinished plan is `paused`; the next reply in that conversation is told what is open and that a
started step may be partly done. Nothing goes on by itself: the user says "go on" or clicks it. With a plan, a reply
may use 200 tools instead of 60. Commands may take up to 30 minutes if the model asks for it. Not for the local model.
`look_at_project` and `search_text` (`tools/project.py`) only read. Git is started with its hooks and monitors off.

**D65. PDF, Word, Excel and PowerPoint are read as text by `tools/documents.py`.** `pypdf` and `openpyxl` do PDF and Excel;
Word and PowerPoint are XML that Python reads itself. Macros and links are never run or followed. Limits against files that
unpack to something enormous or take too long. Reading only: text is never written into such a file, because that
would break it. Not read: scans, old formats (.doc, .xls, .ppt), files with a password, comments, headers and speaker notes.

**D64. Long conversations get a running summary.** Before, the oldest messages were left out silently. Now, once 70% of the
room is used, the newest 40% stay word for word and the model writes a summary of the rest in the background, 8
seconds after a reply, never while the user goes on. Claude uses Haiku for it. Each company sums up only what it has
received, so switching sends nothing new. Results of tools are left out of it, because strangers may have written them. If
there is no summary, the model is told that the beginning is missing and can search it with `recall`. Price: one
more short request to the plan for about every 10,000 tokens of conversation. None if every message has to be confirmed.

**D63. Clicking and typing on websites: three fixed rules instead of questions (follows D47).** With "deleting", only
what deletes asks. The button that pays is never pressed, because money cannot be taken back and saved cards need
no further step. Something is sent only if the user's own words ask for it, because a page can fool the model but
cannot write the user's message. The stricter settings keep all questions of `docs/design/BROWSER.md`. "Back" uses the page's
own history: Brave skips pages that were left without a real click. The local model does not get these tools.

**D62. Conversation features: the user can read and change every text she is given.**
- Personalities come from `config/profiles.toml` and can be changed, added and taken back. Humour, directness
  and formality add one sentence each. Conversational Freedom Mode adds `freedom.md`. None of them reaches the
  permission layer, and none can lift the rules of ChatGPT and Claude themselves. The interface says so.
- Changed instructions are stored in the database with every version. An update of the app never replaces them, but
  the interface tells when the app's own text is newer. Text such as {memories} must stay in.
- A story (roleplay) has its own characters, setting and notes. In it only `story_notes` is offered, so it cannot act on
  the laptop, and nothing said in it becomes a note about the user. Deleting it deletes its conversations.
- "Answer again" exists only for the last question, and only if nothing was done for it. The old answer stays
  if no new one comes.
- The local model gets none of this: its context has no room left.

**D61. Memory: short notes in SQLite, chosen by words, only from what the user said.**
- `remember` accepts a note only if its names and numbers, and more than half of its other words, are in the user's own
  messages. So a file or a website cannot put something in. Secrets are refused.
- Three kinds: facts; guesses, which fade if not used for 90 days; temporary ones, which end on a day.
- With each message at most 2400 characters are sent: up to 1200 of notes that always count, then those that share
  words with the message. No embeddings: with at most 500 short notes, words are enough so far. `recall` finds the rest,
  also in earlier conversations and in the action log.
- The app records which company got which note, and shows it. Memory can be off, or only on request.
- Risk: a note she words wrongly stays wrong until the user sees it. The list shows and corrects every note.

**D60. Luna knows what she is, joins what the user says in pieces, and can restart herself.** From her first long
chat about herself: she took "your text overlay" for another program, asked again for wording she had been
given, and could not restart. Now:
- `config/prompts/luna.md` and `change_luna.md` tell ChatGPT and Claude that the app is her, that changes to
  her go through Claude Code in VS Code, and to answer briefly. The local model does not get them: with
  them there was no room left for earlier messages.
- A sentence in the user's voice that begins within 4 seconds after a message was sent ends that reply and
  is sent as the next message. So does one of three words or more while she speaks. Never while a question
  is open, never in another voice, and not for "yeah, thanks". Risk: a remark to somebody else can stop her.
- `restart_app` works only if the user's own words ask for it, and after her answer was read. Explorer starts the new
  copy, because a child of the app would end with it. The microphone comes back if it was on.
- Text added to a prompt gets a space before it.

**D59. Luna's words have no box, are 30% larger, and light up as she says them (user's wish, changes D53).** Only
a dark edge around the letters keeps them readable, tried on dark, white and striped backgrounds. The speech
model does not tell when it says which word, so the words share the time in which something can be heard, by
their length. It can be about a word off. Signs such as ** are left out. The card for questions keeps its
box, because its buttons need one.

**D57. The use of each program comes from the performance counters of Windows, not from Task Manager.** Task
Manager runs with administrator rights, so this app cannot read it. The counters need none and work in every
language. All processes of a program count together. Limits: the network use of single programs would need
administrator rights and is not told; "disk" can include data over the network; memory is only what a
program does not share, so other tools can show more.

**D102. Watch mode and learning (user's wish).** Package `backend/app/watch`.
- `private.py` is the only place that decides what may be kept. It runs before anything is stored, so nothing
  private has to be removed later. Browsers are seen only through the extension: without it, or in a private
  window, only the program's name is kept. Banks and sign-in pages are recognised by words, so not all of them;
  Settings says so and lets the user exclude sites.
- Clicks come from asking Windows for the state of the left mouse button, not from a hook: a hook would see
  every key and slow down the mouse. So keys are never seen at all. Not in games and not inside web pages.
- With each message only the last 10 minutes (12 lines) go along. `watch_mode` "on" needs the user's own words.
- Learning from talks uses fixed rules (corrected, repeated, stopped, done by hand after a failure), so the
  score costs nothing. Once a day, on power, away for 10 minutes and below 80% of the plan, Sonnet gets up to
  12 shortened examples. It can only save lessons, habits and prompts for missing abilities.
- A prompt goes out alone only in self-improvement mode, never if it touches rules, approvals or passwords, and
  through a tool session that declines every question.
- Cost: 0.6% of the processor and no measurable memory while on, measured for 20 seconds; nothing while off.

**D103. Research reads up to four pages at once (user's wish).** `backend/app/tools/research.py`.
- `read_together` opens the pages at the same time, because loading takes the time, and reads them one after the
  other, so that the numbers of links stay unique. Four, because the extension keeps five tabs of its own.
- The rules are those of `open_page`, applied to every address. One that would need a question of its own
  (carries private content, has consequences, downloads) stops the whole call before anything is opened.
- `save_report` takes the list of sources from the app, not from the model: only pages that were really read in
  this conversation since the app started, and only the cited ones. The file goes to Documents, "Luna reports".
- Pop-ups for research appear without Developer mode too; for single pages only in Developer mode.
- Found on the way: an address with consequences that the model wrote itself opened without a question at full
  access once private content was known. It asks now.

**D104. The screen guide waits inside one step.** `guide_step` (`backend/app/tools/guide.py`) puts the frame around a
control and returns only after the user's own click on it, so the model does not have to ask again and again.
- It also ends when the control is gone, after three clicks elsewhere, and after three minutes. The model looks
  again then. Clicks on Luna do not count. It clicks nothing, so it works at "Look only" too.
- While it waits, everything the user says is meant for her and replaces the reply; otherwise she would say that
  she is still working.
- Luna rests beside what she points at, not on it. On web pages the place comes from a picture of the screen,
  because browsers do not tell their controls, so the frame can be a little off.

**D105. Watch me once keeps steps in words, and the model repeats them.** `backend/app/watch/showing.py`, tools
`shown_task` and `save_shown_task`.
- The recorder is watch mode with a list of its own in memory, so the same privacy rules apply. It works while watch
  mode is off, has its own sign, and ends after 15 minutes if it is forgotten. It also notes which fields were used,
  never what was typed, and pages without what stands behind the path.
- The steps are always shown for a yes before they are kept. The model may leave out and add notes in words, but a
  click, field, program or page that nobody showed is refused.
- Repeating gives the steps to the model, which does them with the ordinary tools by the names of the controls. So
  nothing gets around a question, and a moved button does not matter. It costs a few model calls; replaying clicks
  without a model would be cheaper but would break with every small change of a window.
- Limits: clicks inside web pages are not seen, so she asks about them. Games are not watched.

**D106. The night shift works in a copy, with the Claude Code program, and asks nothing.** `backend/app/night/`, tool
`night_shift`, page "Night shift".
- Not through the VS Code window: a window can be closed, moved or waiting for a yes. The installed `claude` runs without
  a window, on the user's subscription, with the model `opus`.
- **A copy.** Each project gets a Git worktree under `%LOCALAPPDATA%\\PersonalAI\\night` on the branch `luna/night`.
  The user's files change only when they take the work over, by a merge that is refused if they have open changes, and
  undone if it does not fit. An item whose tests fail twice goes to a branch `luna/night-failed-N`, so nothing is lost.
- **The app decides whether it works, not Claude.** It runs the tests of the changed parts itself. After a failure
  Claude gets one more try.
- **No questions.** `dontAsk` with a fixed list of commands: no push, no internet tools, no deleting, no new packages.
  What was refused, and what Claude says needs the user, is in the morning report. Changed files about safety,
  permissions or secrets are named before the work is taken over.
- **Pauses.** At 97 % of a plan limit, or when the CLI says that it would cost extra, it waits for the reset and goes on
  in the same chat; also after a restart of the app. On battery it waits. It ends after 12 hours.
- Starting needs the user's words, and shows the list for a yes, except for this app in self-improvement mode (D99).
- Limits: the list of commands is no wall. Tests run code that Claude wrote, with the user's rights, so a night shift is
  only for projects that the user trusts. A project has to be kept in Git.

**D107. Speaking up first works from what is true now, without a queue.** `backend/app/tools/speaks_up.py`, tools
`speaking_up` and `held_back`, page "Speaks up first". Migration number 0023 stays unused.
- Kinds: Claude Code is finished or waits, battery at 20 % and 10 %, a paused plan, a prompt that waits for a yes. On
  every look the rules work out what is true and not yet told, so nothing outdated is said later.
- Silent in games, full screen, presentations, on the lock screen, in the quiet hours (23:00 to 07:00) and when the user
  asked for quiet. At most 6 in an hour; only a low battery ignores that number. Reminders and timers are exempt,
  because the user chose their time.
- It counts as told only after the interface said so. On by default, because news of Claude Code and reminders already
  were; news of Claude Code now has this one channel and is silent at night.
- Cost: about 0.05 to 0.1 % of one processor core, inside the loop that existed before.

**D108. Perfect memory is a second store behind the same look.** `backend/app/watch/recall.py`, tools `perfect_memory`
and `search_history`, page "Perfect memory", migration 0024.
- The watcher looks once a second for both, with the same privacy rules, but each has its own switch. With only perfect
  memory on, clicks are not looked at and nothing goes along with messages; the sign says "Remembering".
- Pausing and forgetting always cover both. Deleted text is really gone (`secure_delete`, index rebuilt, WAL emptied),
  and copies made before a migration do not hold it.
- Addresses lose what stands behind "?" and "#", except search words and known ids. Of mail, documents and addresses
  that look like a key only the start page is kept.
- The model gets at most 8 hits, without mail addresses and long numbers, and a number to open a page again, which
  passes the usual rules for links. The action log keeps only how many were found; the same now for `recent_activity`.
- Search is SQLite FTS5: 9 to 38 ms in 20,000 entries. Watching costs up to 0.35 % of one core.
- Limits: browsers are kept only with the extension. Banks and sign-in pages are recognised by words, so an unknown one
  can slip through. Excluding a site later does not delete what was kept before.

**D109. 48,000 instead of 32,000 tokens for each request to ChatGPT and Claude.** Measured after the seven features:
the instructions take 7,200 and the descriptions of 64 tools 10,600 tokens. Of the 24,000 that may be filled, only about
6,000 were left for the conversation, so older messages were shortened too early. Now it is about 18,000, which holds a
usual conversation of a day (130 messages, 6,500 tokens). Only long conversations cost more of the plan. The next tools
should make others shorter, or be offered only when they can be used.

**D110. Tools that are needed seldom share one tool, and the instructions are shorter.** `backend/app/tools/catalogue.py`.
Each message carried 7,400 tokens of instructions and 11,700 of tool descriptions (72 tools, with the browser).
- 36 of the tools are now one line each in the description of the tool `ability`: name, fields and what it is for. The
  others keep their full description. The model gives the name and the arguments; with only the name, or after a mistake,
  it gets all details.
- `ability` does nothing itself. The runner replaces it by the real tool before any rule is applied, so questions,
  levels, the check of the user's own words and the action log do not change. Tests check that.
- What no model needs is left out of all schemas: lengths, empty defaults, references, null. The app still checks the
  arguments with the full schema.
- The same list for every message, instead of choosing tools by the words of the user: a changing list would lose the
  services' cache, and a misheard wish would lose its tool.
- Result: 12,900 instead of 19,100 tokens. The understanding test: 49 of 55 right instead of 48, 4.5 instead of 5.7
  seconds. A new tool that is needed seldom belongs in `SELDOM`; a test keeps the whole below 6,500 tokens.
- Misheard sentences: what was talked about last now goes before what sounds alike.

**D111. A second look: a face (user's designs "Luna's face" and "Luna in use").** The wave stays and is still the default.
- `figure.ts` has what both looks share (flight, paper, drops); `tide.ts` and `face.ts` only draw. The choice is kept like
  the outline: in the main window, told to her window at once. Settings > General > "How she looks".
- The artwork is the user's own (`overlay/face/*.webp`): one helmet, and eyes, brows, mouth and blush as pieces of light.
- Her size depends on the state, her place does not. At work she sits beside the control and taps it, because a face
  would cover it. In a window that fills the screen she sits in its lower right corner.
- The mouth follows the real loudness of her voice. Laughing, love, wow and playful come from a few words in the sentence
  (`mood.ts`), not from the model: it costs nothing and cannot delay her.
- Different from the design on purpose, because the user had asked for it earlier: no box behind her words, and she does
  not float up and down. The light is drawn at full size, because the enlarged version showed a grid.
- She faces the front (the user's wish on the same day). The design's helmet is turned to the side, so `shell.webp` is its
  left half, mirrored, with one reflection on the glass; the right eye and left brow are the mirrored other ones. Only
  "thinking" and the wink keep two different eyes. The design's own artwork is in commit b4c216c. Idle glances aside are
  short and small, and she does not sway her eyes while she listens or speaks.
- Found on the way: after a game, or after she was hidden, React made a new canvas and she stayed invisible. The canvas has
  a key now, and a test.

## D112: After a prompt only "Typed." or "Sent." (27 December 2026)
The user was annoyed that she explained every prompt, although a custom instruction forbids it. So the app does it.
- The step itself says that its text is a prompt (`Action.prompt`) and what certainly happened (`Output.said`: typed or
  sent). Before, `chat.py` guessed it from the name of the tool, so boxes on websites were missed. It covers
  `tell_claude_code`, chat boxes with `fill_in_page`, sending with `click_in_page`, and the prompts in a code editor or the
  Claude app. The body of a mail and forms are not prompts.
- `brief.only` leaves the one word and at most one sentence about a problem. That sentence is found by words such as
  "error" or "limit" and must not be about the prompt. Everything else is dropped and the number of characters is logged.
  Words after a prompt are held back until the reply ends, so nothing is spoken that is dropped later.
- If it is not certain that it went out, or it failed, she explains it, at most without repeating the prompt. If the reply
  also did other work, only sentences that repeat the prompt are dropped. That is a comparison of words: a free
  description with other words can still slip through there, and in later replies about the same prompt.
- In self-improvement mode she says "Sent." too, instead of a sentence about it. The pop-up and the log show what it was.
- claude.ai does not say that it took the Enter key and empties the box a moment later. The app reported "not sent" and
  she sent again. Now it looks at the box for up to four seconds; the box decides. No answer means "not certain".

## D113: She goes to the screen where a website is (27 December 2026)
- Steps on websites did not tell where they happen, so she stayed on the laptop while she worked in Brave on the monitor.
  Now reading, clicking, filling in and showing a tab name the browser window (`windows.area_of`). A tab behind another one
  has no place, because nobody can see it. She sits at the window, not at the exact button: the page would have to tell
  its place on the screen, which the extension does not do yet.
- Her window covers one screen. When the mouse leaves it during a drag, the window follows to the other screen, and she is
  dropped where the mouse is. Before, she stuck to the edge and appeared at the mirrored edge of the other screen.
- In Developer mode she still lives on the screen with the code, wherever she was dragged.

## D114: Which screen she is on (27 December 2026)
The user's wish: on the laptop by default, on the screen where she works while she works, and by voice elsewhere.
- She rests on the main screen of Windows, which is the laptop here, after every start of the app. Being sent or dragged to
  another screen counts until then. Her place on the screen (left, right, top) is still kept for ever.
- While a reply goes on she stays on the screen where she last did something, also while she thinks and speaks. Before, she
  flew back to rest for every sentence. Afterwards she goes back.
- `go_to_screen` moves only herself. Its step carries the area of the screen and her window acts on it once. It is among the
  seldom abilities and free of rules, because it changes nothing on the laptop. In Developer mode she rests with the code.

## D115: Her face as a hologram (27 December 2026)
After the user's new design "Luna in use". It replaces the drawing behind the look Face; Wave is unchanged.
- A new helmet with rows, drifting colour, a passing band of light, a short slip of the picture and a beam below her. Blue
  and rose in every state, so her mood shows in her face and no longer in the colour of the light.
- 165 px at rest and 231 px while speaking: 70 % of the design, which the user found too large on the screen. Only the middle 60 % takes clicks, so
  that she blocks less of what is below her.
- For a journey and for work she gathers into a ball of light (`orb.ts`), and a moon in it means done. She folds faster than
  in the design and flies off before she is quite closed, because the step does not wait for her. While she points at
  something for the user she stays a small face.
- The colours of the eyes are baked into `atlas.webp`; the design computes them in the page.
- Different from the design, by earlier wishes of the user: no box behind her words, and no movement up and down.
- Processor time of her window in a test browser: 6 to 9 % of one core, the same as Wave (5 to 10 %).

## D116: Claude's newest models by their full names (27 December 2026)
Claude Code 2.1.337 still takes "sonnet" and "opus" for version 5.5. `VERSIONS` in `backend/app/cloud/claude_cli.py` turns the
short names of the settings into `claude-sonnet-5-6` and `claude-opus-5-6`, for chats and the night shift. Both answered through
the user's plan. Claude Code notes on stderr that it does not know the names, which has no effect. "haiku" stays short: it
already is the newest one. When Claude Code offers something newer by itself, the line there can go.

## D117: She glides to a new place (27 December 2026)
The springs crossed the screen in about a third of a second, which looked like a jump. `frontend/src/overlay/journey.ts` now leads the
face along a path: a soft start and stop, a slight arc, 0.75 to 1.9 seconds depending on the way. The ball closes first and
opens when she has arrived.
- The real click never waits for her. If it is over before she arrives, she shows the tap when she is there.
- A flight is finished before the next one begins, unless the user wants something (speaks, is asked, a problem, stop).
- To another screen she flies out over the edge that lies between the two, and comes in over the same edge. Her window can only
  be on one screen at a time, so it moves while she is out of sight, after 5 seconds at the latest.
- Measured in a test browser: 1,100 pixels in 1.2 seconds. With Windows' "no animations" she still changes at once. The wave is unchanged.

## D118: The quick model's text counts unless the exact one brings a name (27 December 2026)
Until now the exact model (Qwen3-ASR) replaced the quick one's (Parakeet) text for every longer sentence.
Measured on 40 recordings of Indian English from 40 or so speakers and 32 sentences in artificial voices,
each clean, as through a headset, and with a second voice: with the old rule 151 of 216 sentences were
right, with the quick model alone 158, and with "exact only if it adds an expected name" 165. On the real
recordings, words wrong fell from 9.4 to 5.8 in 100 when clean, from 15.9 to 10.9 through the headset and
from 26.8 to 22.7 with a second voice. In artificial voices with a second voice it rose from 4.7 to 8.6.
The other model's text still goes along as a second opinion. Cohere Transcribe was far better still
(1.9, 6.5 and 13.8 in 100) but needs 3.6 GB of memory and half a second per second of speech, so it is
not used; that would be the user's choice.

Also measured the same evening, with the quick model and the same recordings: noise removal before it
(DPDFNet, GTCRN) did not help (right sentences 74 and 77 of 120, without it 82), and Whisper large v3 turbo
was worse (67) at twice the time of the speech. Neither is used.

## D119: she floats around while there is nothing to do

With nothing to do (ready, or the microphone off) she glides to a new place every 12 to 30 seconds,
and with the microphone off she stays awake. The screen with the mouse pointer counts as the one in
use: there she keeps to the left, right and bottom sides, 320 pixels from the pointer
(`frontend/src/overlay/roam.ts`). On the other screen she goes anywhere. She stays on the screen she
is on; "go to the monitor" moves her as before.

## D120: idle life (changes D119)

While idle she drifts slowly as her face, not as the ball, anywhere on her screen except on top of
the pointer. Her eyes are open with the microphone off too, follow the pointer while it moves, and
now and then she winks, laughs or looks surprised. All of this is decided in the interface from the
pointer's position alone. She does not read what is on the screen: that would mean sending pictures
to Claude without being asked (watch mode does it, and only when the user turns it on).

## D121: moves with a reason, and an optional remark

Her eyes went 22 units of a 708 wide head, too little to see; now 62 across and 42 down, and without
a moving pointer she looks left, right, up and down by herself. A move has a reason (watch beside the
pointer, rest in a corner, explore), and she looks there before she goes. Settings > General has
"Let her move around on her own" (on) and "Let her remark on what I am doing" (off). The second sends
only the title of the window in front to Claude Haiku (`backend/app/idle.py`), at most every four
minutes, not for the same window twice, not in local mode, and not in a game or full screen.

## D122: "Best hearing" with Cohere Transcribe

A switch in Voice settings (`voice.best`, off unless chosen) replaces Qwen3-ASR by Cohere Transcribe
as the model whose text counts, for sentences of 1 to 10 seconds. On recorded Indian-English speech
it had 1.9 / 6.5 / 13.8 wrong words in 100 (clean, headset, second voice), against 5.8 / 10.9 / 22.7.
It needs about 3.6 GB of memory and 0.5 s for a second of speech. It is loaded only with 4.3 GB free.
The files lie in the voice folder; `tools/setup_voice.ps1` does not download them yet.

## D123: babysitting Claude Code

`babysit_claude_code` turns it on when the user asks. When Claude Code then finishes or waits, the
metrics carry `check`, the interface sends it back, and the backend writes the message for that reply
itself (`backend/app/tools/babysit.py`). That message never counts as the user's words, and the reply
cannot start babysitting. What she sends follows the usual rules: a question first, except in
self-improvement mode. It ends after 6 checks, after 8 hours, when the user says so, or with the app.

## D124: long files are read whole, and remembered as read

In the chat of 27 December every reply had received all five parts of a file of 3,762 lines. The next
message carried only the first 1,500 characters of each, marked "Cut off here", so the model believed
it had never seen the rest, took back its answer and read everything again. `backend/app/earlier.py`
now says that the result was received whole and only shortened afterwards, and adds up which lines of
a file were read in the conversation. `read_file` names the lines at the beginning of each part and
says where the file ends. A line longer than one part, whose end was lost before, goes on with
`start_char`. For details from an earlier part she still has to read that part again.

## D125: closed eyes while she stays in her place (changes D120)

With "Let her move around on her own" off and nothing to do she closes her eyes, with the microphone
on or off, and does not look around or react to the pointer. Listening, thinking, speaking, working,
a question or a click on her opens them. With the switch on nothing has changed.

## D126: she goes anywhere, hides, and does one thing after Claude Code

- `move_yourself` replaces `go_to_screen`: nine places on a screen, beside the mouse or a control, a
  step from where she is, or floating freely again. The backend sends what is meant (`Action.to`),
  because only her window knows where she is and how large. Sent to a place she stays there, with
  closed eyes when there is nothing to do, until she is sent to a screen or told to float around.
- `show_yourself` hides her figure and the chat window once the answer was read. Until the app starts
  again, “come back” or the icon near the clock brings her back. If both are hidden and the app needs
  a yes or no, she appears for that question.
- `after_claude_code` keeps one wish for the moment Claude Code has finished. The app writes that
  message, but the user's own words from then count as the wish. So a restart that was asked for in
  advance needs no second yes, also in self-improvement mode. It is forgotten after 12 hours or with
  the app. A check of babysitting mode cannot plan anything.
- The extension is version 0.5.0, so that Brave loads the buttons without a name (D118 and before).

## D127: Settings has seven pages, and folded parts

- The user found 13 pages with long texts too complicated. Now: General, Voice, Personality, Memory,
  Permissions, Claude Code, Activity. What most people set once is in sight; the rest is a line with a
  title (`Fold`) that opens in place. Texts that say what is sent or what can go wrong stay in sight in
  short, and in full one click away.
- Nothing was removed. The one switch that was there twice, news of Claude Code, is now only under
  General, "When she speaks up first".
- A folded part with a list of its own loads it when it is opened, and keeps what was typed when it is
  closed again.

## D128: A question is one short sentence

The user found the yes/no questions far too long, on the card and read aloud. Now both say only what
she will do, such as "Run a command to keep the screen on?". At most one short warning comes before
it, written by the app from fixed rules: something may be deleted, sent, installed or changed, or an
address or text could carry something private. Everything else (the exact command, the address, the
notes) is behind **Details**. A prompt for Claude Code shows its first 140 characters and **Show all**.

The price: for a command, the short sentence comes from the model (`purpose`), so it could be wrong.
Therefore the warning never depends on it, signs are removed from it, and the exact command is one
click away. What needs a question has not changed.

## D129: One-time codes go from the mail to the page without any model seeing them

"Enter the code from my mail" uses `enter_code`. The app opens the list of mails (Gmail or Outlook,
in the user's own Brave) in a tab in the background, takes the newest mail with a code from the last
30 minutes, types the code into the field and reports only that it is in. The code is in no message to
Claude or ChatGPT, in no log and in no question. The extension marks the field, so a later reading of
the page does not tell it either. A field of a program works too, but whoever reads that window
afterwards can see what is in it.

- Only the user's own words start it, never a mail, a page or a message of the app.
- If the sender does not fit the site, or the code goes into a program, she asks first. That is the
  protection against a page that wants the code of another service.
- Codes for payments and banks are left to the user: recognised by the mail, the site and the page.
- She does not press the button of the page unless the user wants that.

## D130: What went wrong in a day of real use is fixed in code, not with another rule

Found in the chat of 27 December 2026, counted over all her steps so far:

- **Sending to Claude Code failed 11 of 48 times.** The panel in VS Code had not taken the keyboard, or
  lost keys while it was busy. Now she waits for the keyboard, then clicks into the prompt, and types
  the text again, at most three times, if the prompt shows only a part of it. If it shows anything
  else, somebody wrote there: it stays, and nothing is sent.
- **86 of 219 answers ended with the same emoji**, and the same few pet names came back all the time.
  The app counts both in her last six answers and names what is worn out in the note below the newest
  message (`varied.py`). The note costs nothing when there is nothing to say.
- **"Open YouTube" found no program.** Well-known sites open by their name, if no program has it.
- **"Luna" or "Personal AI" as a window** led to a page about her, and once Brave was minimized. Both
  names now point to `show_yourself`.
- **A wish that was only talked about was sent.** "I want to …" and "could we …" start a talk; only an
  order such as "build it" sends.
- A reply that fails is now noted in the log with its reason, without the text of the conversation.
- **A rule in the user's own words was refused twice**, because they did not say "rule". Now such a wish
  becomes the question "Keep this as a rule?", and their yes makes it one (this extends D80). Only their own
  short message can lead to it, never a page, a file or a long pasted text.
- **"It is saved already" was not true**: something similar was there. The instructions now ask for a
  comparison word for word, and for the click on Save. This one is only a rule, not checked by the app.

Not chosen: official access to Gmail (the user has not decided about mail yet), and giving the code
to the model, which is simpler but would send it to Anthropic or OpenAI.

## D131: practising with the user's own microphone

The user sits too far from the laptop for its microphone, so the earbuds have to do. Windows runs their
microphone at 16,000 Hz, which is what the models take, so the sound is better than the telephone quality
that was simulated before.

- Sentences under a second with one or two words were only heard by the quick model. "Best hearing" now
  gives a second opinion there too. Its text does not replace the other one: on 44 pieces cut from real
  Indian-English recordings the quick model had 17 right, the best one 13, and one of the two 18. For 60 short
  replies in artificial voices it was 54, 56 and 57. It takes about 0.4 seconds.
- **Practise** (Settings, Voice, "If she mishears you"): 30 sentences, ten of them short replies, with only
  the microphone in use. The places that come out wrong are kept in `data/voice_practice.json`. If a spoken
  message looks like one of them, the note below it says so (`voice/practice.py`). Only these fixed
  sentences are kept, nothing the user says at other times.
- The comparison never loaded the best model, so its results were wrong for this user. Fixed.

Not proven: with five invented examples Claude found the meaning with and without the note. Whether it
helps shows only with the user's recordings, which also allow measuring every later change on their voice.

## D132: she keeps trying, checks, plans, and thinks harder only where needed, all with Sonnet

- **Another way** (`tools/persist.py`): below a failed step stands what else can be tried, and after the second
  failure that she can look it up on the web. After four failures in a row or eight in all she is told to stop
  and to say what is in the way; after twelve nothing more is carried out in that reply. The same step fails at
  most three times. A plan that moves on starts the count again. A no of the user, a protection or a rule is
  final: there is no hint, so she looks for no way around it.
- **Going on** (`chat.py`, `_in_rounds`): if a reply ends with open steps in its plan, or after a failed last
  step, the app asks the model once more, with what was done so far. At most four times, only while the plan
  gets shorter, and not if she has asked the user something. The note says that it is from the app and allows
  nothing: what may be done still depends on the user's own words. If it fails, what was said stays.
- **Checks**: a step of a plan is only "done" if a tool worked since the last change of the plan.
- **Effort** (`thought.is_hard`): Sonnet goes from medium to high only for hard requests: corrections, a plan in
  progress, very long texts, or several signs together. That is about one in five of the real messages.
- **No Opus**: `cloud.strongest` is Opus only if the user chose it. The night shift used Opus in any case, and
  ChatGPT could hand over to it. Both now follow the setting.

Looked at first: of 726 answers none claimed a step that had not happened, so there is no check for that. Of 365
replies with steps 39 ended on a failure, and `work_plan` was never used. One real job with Sonnet (bills in a
folder with a misspelled name, two files to write, then check): a plan, the folder found, both files read again,
the sum right, 18 seconds.

## D133: fewer pictures: direct ways, text recognition on the laptop, and window events

- **Direct ways** (`tools/direct.py`), only where the program offers them itself. `open` takes "Steam downloads",
  library, friends, store and the page of an installed game, "Claude new chat", "Claude new code session",
  Brave settings, and a line of a file in VS Code ("runner.py:120"). `spotify` uses `spotify_cli.exe`, the
  command-line program that comes with Spotify: play, search, queue, what is playing, pause, next.
- **Text recognition** (`desktop/ocr.py`): the one in Windows. No picture leaves the laptop, only the recognised
  text goes to the model, like the rest of `read_window`. It runs if `picture` is asked for, if `contains` finds
  nothing, or if a large window describes fewer than six things. The positions work with `click_at`. Password
  fields that Windows knows about are covered first, also those that are not listed. A password in a program that
  describes nothing cannot be recognised as one, if it is shown in plain letters.
- **Full accessibility mode**: VS Code and the Claude app get `--force-renderer-accessibility` if Luna starts them.
  If they are open already, nothing changes until their next start by her. A window built on Chromium gets up
  to 2.5 seconds to begin describing itself. Spotify does not get the switch: whether it takes it is unknown.
- **Window events** (`desktop/events.py`): after a step, and while waiting for a new window, the app reads again
  when Windows tells of a change, not five times a second. Without news it still looks after 0.4 or 1 second.
- The rules stay: games are never read, also not by text recognition, and every click goes through the same
  checks as before.

Left out: VS Code's setting for screen readers (`editor.accessibilitySupport`), which would show the text of the
editor but changes the user's own settings and can add sounds. Files are read with `read_file`. Brave's downloads
and history, and other commands of VS Code, have no link or command from outside that is known here.

Measured on a drawn picture only: 0.1 to 0.24 seconds, positions right, one of the texts ("71%") missed.

## D134: one Claude is started ahead and waits for the next message

Starting `claude` takes most of a second, and the user felt that at every answer. After a reply the app now
starts the next one already (`cloud/claude_cli.py`). It has the instructions and the list of tools, but gets no message,
so nothing is sent and nothing of the plan is used until the user says something.

- It is only used if everything that was fixed at its start still fits: model, effort, instructions, tools. Otherwise
  the reply starts one as before. If the waiting one fails before it began, the same happens, without a word.
- While it waits, its key to the tools shows the list and can call nothing. The key works only for the one
  reply that takes it over, and is worthless afterwards.
- It ends after ten minutes, when Claude is turned off, and with the app. None waits with less than 3 GB of free
  memory, for example beside a game. It takes about 177 MB. If the user begins to speak and none waits, one starts then.
- For this the instructions must stay the same from message to message. What fits only one message (notes from
  the memory, lessons, reminders, open plans, the summary of a long conversation) now stands below that message, marked as
  coming from the app. That also lets Claude reuse more of what it has read before.

Measured with real Sonnet: first word after 1.94 s for the first message and 1.08 s for a later one with the real tools;
1.34 and 1.53 s against 0.97 to 1.06 s without tools. A message right after the start of the app is as slow as before.

## D135: Bella begins sooner

The first sound took 1 to 1.6 seconds of work, the longest wait after the model's own. Same model, same voice:

- onnxruntime keeps its memory while Kokoro works and gives it back afterwards, and it uses six threads instead of
  four. Pieces of 32, 59 and 116 letters: 0.67, 1.03 and 1.97 s instead of 1.05, 1.56 and 2.89. Memory 435 instead of 418 MB,
  and about the same work for the processor in all. The two other threads stay free. The arena was off for Piper (D77),
  where it grew to 360 MB; giving the memory back avoids that.
- A slow voice gets at most about 35 letters first, then 75, then 110, cut only where the sentence has a sign. So each piece is made
  while the ones before it are heard.

Together a sentence of 60 letters with a comma can be heard after about 0.7 s instead of 1.6. Measured without playing it, so by
ear it is untested. Smaller versions of the model (163 and 92 MB) exist and were not tried: they may sound worse.

## D136: a sentence is understood while it is still open whether it is over

She waits 0.7 seconds after the last word, in case the user goes on, and only then began to understand, which takes 0.7 to 2 seconds
more. Now a second detector (`voice/early.py`) notices a pause of 0.25 seconds and starts the work. If nothing more was said, the
result is used; if the user went on, it is thrown away.

- Measured with nine recordings of Indian English that came in as fast as they were spoken, with "Best hearing": from the last word to
  the text 1.79 instead of 2.16 seconds on average, and all nine texts are the same. Processor time rose by an eighth.
- The large model only starts if the quick one finds the end of a sentence, so most pauses in the middle cost little. If it finds none
  although the sentence is over, everything takes as long as before.
- A pause of 0.15 seconds saved nothing more and threw away more work.
- The large model now uses 6 of 8 threads, as Bella does (D135). It was about a tenth faster than with 4.
- Four recordings also went through the real voice connection of a backend with its own data: text after 0.9 to 2.5 seconds, and the
  models left the memory afterwards. Not tried with a real microphone.

## D137: her name is only a setting
- `[voice] name` was a setting before. Its default is Deskvela, and texts of the app and the instructions name nobody or use the
  setting. The user's own `data/settings.json` keeps "Luna", so nothing changes on their laptop until they want it.
- `luna` stays as the working title in the source: file names, the class `LunaLink`, keys in the browser storage and the title of her
  window, which the backend looks for. Renaming those would lose saved places and gain nothing. "Personal AI" also stays as the name
  of the program, its data folder and the connection to Brave.
- Reports of a research are saved in "Research reports" instead of "Luna reports".
- The video for the README is recorded with a clock of its own: the page only moves on when a frame was photographed. A recording in
  real time showed about 15 pictures a second and stuttered.

## D138: a small model from Cohere is the second one that listens (30 December 2026, changes D83 and D118)
Cohere Transcribe 2 Nano (4 December 2026, 450 million parameters, Apache 2.0) takes the place of Qwen3-ASR. It is told no names; its
text counts unless it makes no sense, and the quick model's text goes along as the second opinion, as with "Best hearing" (D122).

- Together with D139, on 120 questions of 10 Indian speakers that nothing was tuned on (D141): 7.0 instead of 9.0 wrong words in 100,
  and 26 instead of 22 of 31 names, in half the time. All results are in `docs/plans/better-recognition.md`. When people talk freely there
  is no clear difference, and none in sentences over ten seconds (4.3 and 4.7 wrong words in 100), so these stay with the quick model.
- "Best hearing", the large model of the same makers, stays as it was. Whether the small one is as good is open: the Mac that this was
  measured on had memory for only 16 recordings with the large one, which is too few to tell (4.1 wrong words in 100, and 4.9 with the
  small one). By the makers' numbers the small one is better in all of their English tests.
- It takes about 1.2 GB of memory while it works, against 1.4 GB, and is loaded with 2.4 GB free.
- Its files take 0.9 GB, as those of Qwen3-ASR do. The setup leaves these where they are, so whoever has them needs 0.9 GB more until
  they delete the folder `sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25`.
- It runs directly in onnxruntime (`voice/cohere.py`), as Kokoro does. sherpa-onnx 2.0.4 opens its files without an error and then
  returns an empty text for every sentence, so it must never get them. The next version should be able to do it.
- `setup_voice.ps1` downloads it instead of Qwen3-ASR. Who has only Qwen3-ASR keeps it until the setup runs again.
- A sentence under a second, an answer to a question, and everything above ten seconds is left to the quick model, as before.

## D139: names are found by how they sound (30 December 2026, changes D49 and D92)
Nearly every wrong name was the right sound in another spelling: "Arav Deshmukh", "Radhunathan", "Tori" for Tauri, "Postgaz", "clawed
code", "hollow night". `voice/names.py` compares each stretch of words with all known names (the user's words, names from the newest
answers, up to 400 in all with the programs) and writes the name if the sounds are nearly the same. The sounds come from espeak-ng,
which the voices need anyway; v and w, t and th and other pairs that Indian English does not tell apart count as close.

- This is not the experiment of 28 December that was taken out again (`docs/RESEARCH.md`, 5a). There, such names were a hint for
  Claude, who understood without it. Here the text itself is put right, which the user sees and which the app compares with names of
  programs and with her own name before any model reads it.
- The shorter a name, the closer it has to sound: 10 % of its sounds may be different in a short one, 20 % in a long one. If two names
  fit about equally well, none is taken.
- Ordinary words are left alone. `config/ordinary_words.txt` has the 12,000 commonest words of Tatoeba (CC BY 2.0 FR). A name that is
  itself one of them (Weather, Teams) is not looked for, because the models know the word. Several ordinary words are only a name if
  they sound almost the same ("cloud code").
- If the other model wrote a name just where this one wrote something else, a rougher likeness is enough. Only there: a first version
  took the name as confirmed for the whole sentence, and "Tell Claude Code to close the tab" became "... to Claude the tab".
- A part of a name is never made longer: "Siddharth" may be another one than "Siddharth Rao".
- A name does not reach across a comma or a full stop ("Personally, I" is not Personal AI) and does not swallow a small word at its edge
  ("her valour and" is not Valorant).
- Of 20,000 everyday sentences (Tatoeba), with about 150 known names, two were changed: "pay Tom" to Paytm, and "Banh Mi" to the user's
  "Bahn Mi".
- A stretch with a yes, no or stop is never a name. Answers to questions and "stop" are judged by what was really heard, as before, and
  what was heard goes along with a message in which a name was put right.
- It takes about 5 ms for a sentence of six words and 25 ms for one of sixty, with 143 names (on a busy Mac).
- Names in lists ("- Priya Sharma: the invoice") are expected with their first word, too.
- "self-employment" became "self-improvement" for everybody, because of a correction made for one user. It now needs "mode" behind it.

## D140: a long name is known by its sound (30 December 2026, changes D44 and D58)
The rules for a misheard name were made for "Luna". "Deskvela" (D137) comes out as "Desquella", "Deskweller", "Deskwala" or "Desk
veller", so the quick model alone let 2 of 42 calls through in Indian English voices, and nobody was told why nothing happened. Only
Qwen3-ASR, which was told the name, saved most messages, but not above ten seconds, below one, or with little memory.

- A name of at least about six sounds is now compared by them, one to three words together, more strictly if ordinary words were
  understood. Short names such as "Luna" are compared by their letters as before.
- It is enough that one of the two models understood the name or a "stop". In the text that does not count otherwise, somebody has to be
  called clearly: "Luna at noon" may have been lunch. Whose voice it is is checked as before.
- "No, stop!", "Hey, stop!" and "Just stop." stop her. Until now a "no", "hey" or "just" before it kept her going. "No, cancel it" is
  still an answer and no stop.
- Her name and the user's words are expected at once, and no longer only after all programs were found.
- What the user corrected into her name counts as the name for "stop" as well, and so does what she learned, also at the end.
- 24 calls that nothing was tuned on, in three of the app's voices: with the quick model alone 21 instead of 11 are heard, and 14 instead
  of 0 in telephone sound. With both models it is 23 as before, and 22 instead of 20 in telephone sound.
- The limits were set on 42 other calls, also in artificial voices. Of those, 41 instead of 37 are heard with both models, and 41 instead
  of 2 with the quick one alone. That is how well the limits fit, not a result.
- None of 100,000 everyday sentences (Tatoeba) was taken for a call. No real person has called her yet.

## D141: hearing is measured with one command (30 December 2026)
`uv run python ../tools/hearing.py` in `backend`. It downloads 351 recordings of 142 Indian speakers (Monsoon en-IN by Voice Arena, CC BY
4.0: people talking freely on their phones; SD-QA, Apache 2.0: questions, many with a name), each with a checksum, and lets the app's
own voices say sentences with names, ordinary sentences that sound like names, short answers and calls. No audio is in the repository.
The recordings are in two parts without a common speaker: settings are chosen on `tune`, and `check` is for the result.

Tried on the way and not taken:
- The sound limit of the quick model. sherpa-onnx cuts at 7,600 instead of 8,000 Hz: with 8,000 the same (8.6 instead of 8.7 wrong
  words in 100 on 108 questions).
- The real sound of the room around a sentence instead of silence (9.0 instead of 8.7).
- 0.2 seconds more at the end of a sentence (8.5 instead of 8.7), because the quick model then left out more full stops.
- 0.4 or 0.6 seconds of the room after the last word, so that the quick model notices the end more often. It did not, and it ended more
  sentences that were only interrupted: 30 to 36 instead of 21 in 100.

## D142: typing and doors no longer hide quiet speech (30 December 2026, changes D46)
Everything is made equally loud for the detector, compared with the loudest sound lately, and that was forgotten by only 0.5 % each
32 ms. After some typing next to the microphone, quiet speech was silence beside it for many seconds. Now a sound fades ten times
faster while nobody speaks (`FADES_FAST` in `listener.py`).

- 12 recordings made quiet, after typing or a door: in 15 of 48 cases a part was lost, now in none. Of all 351 recordings (D141) as much
  speech is kept as before (98 %), and in telephone sound a little more (94.4 instead of 93.5 %).
- The price: in 212 seconds of nothing but typing, 6 instead of 1 pieces are taken for speech. They have no words, so nothing happens.
- Not taken: remembering only voices (19 such pieces), and fading faster while somebody speaks, because then others in the room keep the
  sentence open (6 instead of 1 of 7).
