# Security

## In place
- Backend on 127.0.0.1 only, random port, per-launch token, Host and Origin checks (D6).
- The token is removed from the environment at startup, so child processes do not inherit it.
- Logs redact API keys, bearer tokens and passwords. Conversation text is not logged.
- The window can only call two shell commands: read the backend status, and restart the backend.
- "Nobody (off)", the mode `local`, is enforced in the cloud provider itself, before a process is started (D13).
- Text goes to Claude Code through stdin and a file, not the command line that other programs can read.
- Claude Code runs without tools of its own, in a neutral folder, without inherited keys or `CLAUDE*` variables.
  Replies are refused if it reports tools, an API key, or paid extra usage.
- Codex runs without tools of its own, in a neutral folder, without inherited keys, and with other tool
  servers of the user's Codex setup switched off. `tests/backend/test_codex_recording.py` starts the
  real program and records what it would send to OpenAI. Run it after every update of Codex.
- ChatGPT is only used with a ChatGPT sign-in, never with an API key, and stops before paid credits.
- What Anthropic and OpenAI received is recorded separately. Text that one of them already has still
  needs approval before the other one gets it, except for tasks handed over by ChatGPT.
- The app never reads or stores the Claude and ChatGPT sign-ins. It asks both programs whether a
  subscription is signed in and discards the rest.
- Ollama download pinned by version and SHA-256. Its cloud features are switched off.

- Files: only approved folders, checked after resolving `..`, links and junctions. Network paths,
  device names and hidden streams are refused.
- Folders with passwords, sign-ins, programs or this app itself can never be approved.
- By default only steps that delete files, or may do it, ask (D47, the user's choice), and sending a prompt
  to Claude Code or another assistant in a code editor (D51, D55). Only in self-improvement mode, which the user turns on
  in the settings, prompts about this app itself go out without it, whatever they say (D99, the user's choice).
  A text from a website or file, or a misheard sentence, can then lead to a prompt that nobody saw first. What is left: the prompt can only
  go to this project, the pop-up, the log, and the permissions of Claude Code itself. Everything called an
  approval below, except for deleting, applies to the stricter settings `risky` and `everything`.
- An approval is for the exact content. Hidden characters are made visible.
  Text in files, or a model, cannot approve anything; only the app's window can.
- Nothing is overwritten or deleted for good: old versions and deleted files go to the Recycle Bin.
- What the assistant reads in approved folders and windows goes to ChatGPT or Claude without a question,
  also passwords in it. With `risky`, a text that seems to contain a secret asks first.
- Questions of User Account Control are only announced. The app cannot and must not answer them (D54).
- `/mcp` accepts only the token of the running reply, and that token opens nothing else.
- Programs: one approval per program and reply before the first click or typing, and a new one for every step that may have
  consequences. A question that became outdated is refused.
- Websites are only reached through our extension, never by operating the browser's window. Names and
  titles of open tabs go to ChatGPT or Claude without a question; titles of private-looking sites do
  not (D76). Content from files, programs and private sites reaches another site only after a question
  that shows the complete address. The rules are in `docs/design/BROWSER.md`.
- Never opened or read: this laptop and the home network, sign-in and account pages, password managers.
  Password, code and card fields are not read. Cookies, passwords and Brave's files are never touched.
- Only the relay can connect to the app's port for the browser. Both sides prove that they know the keys
  of this start.
- Browsers, terminals, password managers, Windows security prompts and this app are never operated.
- Opening programs, windows, sound and harmless settings need no question. Fixed rules decide this, see
  `docs/design/WINDOWS_CONTROL.md`. Whatever no rule knows asks. Files that can run code, installers,
  shutting down, Wi-Fi, turning Bluetooth off, and closing a window that may hold work always ask.
- Games are never read, clicked or typed in.
- A preference is saved without a question only if all of it is in the user's own words. Its steps are
  checked each time it runs, so it cannot skip a question.
- Password fields are neither read nor filled in, also after they were made visible.
- Window titles are given to a model only for programs that it has read or may use in this reply.
- With `everything`, a cloud model gets a picture of a window only after the user has seen it and agreed.
- Voice: speech is understood on the laptop. Recordings are neither stored nor sent, except for the sentences read to
  compare microphones (D101): these stay in `data/voice_samples` until the user deletes them, and are never sent.
  A list of numbers
  that describes the user's voice, and since D78 of the last eight spoken approvals, is kept in
  `data/voice_print.json` and can be deleted in the app.
- Shared view (D101): with full access, names of open windows, the control under the mouse and selected text go to ChatGPT or
  Claude with each message; a picture of the screen only if she asks for one. What is hidden is listed in D101.
- Watch mode (D102), off at first: what she sees is stored only on this laptop, in `activity`, at most 30 days. The last
  10 minutes go to ChatGPT or Claude with each message. Keys are never seen. Banks and sign-in pages are recognised
  by words, so an unknown one can slip through. The daily review also works without watch mode and sends up to
  12 shortened examples of talks to Claude; it has its own switch.
- Allowing something by voice needs the question read completely, the exact words, and the user's
  voice (D32). The log shows the words. What other people say is not kept, also when it declines.
- Replies cannot load pictures, open links or run HTML.
- The window may use the microphone, and nothing else such as camera or location.
- Action log. Deleting a conversation clears the contents but keeps what was done.

## Required before the related feature ships
- API keys only in Windows Credential Manager (with the API key route).
- One-time codes: the app itself finds and types them, only when the user's own words ask. No model
  and no log gets the code. Another sender than the site is asked, payments are refused (D129).
- Emails and documents are untrusted data and can never approve an action (Phases 9-10).

## Known limits

- The night shift (D106) works in a copy and has a fixed list of commands, but its tests run code that Claude wrote, with
  the user's rights and without anybody watching. Use it only for projects you trust.
- An approved command is not confined to the approved folders.
- Which steps in a program have consequences is recognised by the label, with a list of English words.
  Labels that are not English ask. A misleading label is not recognised.
- An allowed program can show anything on its window, and the model reads it. It cannot approve steps.
- The checks for secrets and risky commands know common patterns only.
- Any program running as the same Windows user could read the app's memory or its data folder.
- Claude Code adds the account's email address, the Windows version and the date to every request.
  No option was found to prevent it. The app says so before Claude is turned on.
- Codex adds the account, the Windows version and an installation number, and the user's own
  `~/.codex/AGENTS.md` if it is not empty. No option was found to prevent it. The app says so.
- With handing over turned on, ChatGPT decides what Claude needs to know from the conversation. That
  goes to Anthropic without another question, and Claude's answer goes to ChatGPT. Passwords and keys
  ask in both directions. If the user refuses to send an answer, ChatGPT does not get it later either.
- The voice check is a filter, not a lock. A recording or a good imitation can pass, and about 1 in 200
  other voices did in tests with 1.5 s of speech.
- Names are put right by their sound (D139), so a message can contain a name that was not said. The user sees the text, and what was heard
  goes along as a second reading. Answers to questions and "stop" never use the text that was put right.
- For 8 seconds after an answer, what the user says to somebody else is taken as a message.
- With "all sites" allowed in Brave, only this app's own rules limit the extension.
- "Allow all reading" leaves out sites that look private or are open. That list cannot be complete.
- What happens without a question depends on the access level (D70). At every level the app asks before it deletes, sends,
  installs or closes unsaved work, and never presses a button that pays. It knows such buttons and commands by their words,
  so an unusual one can slip through. With "full", commands and changes of files happen at once: a text in a file or on a
  website could talk the model into a harmful step that no rule recognises.
- Notes about the user (D61) that fit a message are sent to ChatGPT or Claude with it. `recall` can also send parts of
  earlier conversations and of the action log. The Memory window shows which company got which note.
- The list of saved preferences is sent to ChatGPT or Claude with each message, and so are the names of
  programs and screens that a step used.
- After the shortcut Ctrl+Alt+L, the next message is accepted in any voice. Approvals still need the user's.
- Without the name, if the user chose that, everything said in their voice while voice is on is sent.
- Custom instructions change how the assistant talks, never what it may do. It writes a rule there only if the user's own message
  asks for one, and only in the user's words (D80).
- Text that the user pastes into a short message counts as the user's own words, also for preferences.
- `data/` is not encrypted. It is as private as the Windows account.
- The app runs without administrator rights and cannot control elevated windows.
