# Windows control and preferences

Asked for by the user on 25 December 2026. It works for any program, window or setting; nothing is
built for a single program.

## What needs a question
The table is for the access level "everyday" (D70). "Look only" refuses all of it. "Full" asks only for
reasons that are `Important`, and refuses a preference that the user did not ask for.

The rules are code in `backend/app/tools/pc_rules.py`. A model cannot influence them, and at "everyday" a
step that no rule knows asks. `tools/levels.py` turns these reasons into: do it, ask, or refuse.

| Without a question | Always with a question |
|---|---|
| Opening installed programs and games | Entries that install, remove, repair or reset something, or run a script |
| Opening folders and files that only show something (PDF, pictures, sound, video, text, Office files without macros) | All other types of files, because they can run code or are unknown; a file or folder with a program of the same name next to it |
| Opening a website that the user named, a plain search, or a simple address while the conversation holds nothing private | Addresses that the model wrote after it saw private content, or with a query, a fragment or a long path; downloads; addresses that already do something; any browser the app does not know |
| Moving, resizing, snapping, minimizing, showing windows | |
| Closing a window that clearly holds no work | Closing any other window, and every terminal |
| Volume, mute, sound output, media, brightness, which screens are used | |
| Dark mode, Bluetooth on, opening a page of the Settings | Bluetooth off, Wi-Fi, everything clicked inside Settings |
| Commands that only tell something, such as `git status`, if nothing follows them | All other commands |
| Saving a preference that is completely in the user's own words | Every other preference, and deleting one |
| Lock | Sleep, sign out, restart, shut down |

Files, programs and windows are opened without being read. What a model learns is that something was
opened and where its window is. Titles of windows and names of files it did not know are not told.
Reading a program or a file needs no question either. Clicking and typing ask if they may have consequences.

## Games
Games are opened, moved and closed like other programs, but never read, clicked or typed in, because
of protection against cheating. A game is recognised by its launcher, by Windows' own list of games, by
the folder it is in, or by such a protection next to it. Its window is moved with the same calls that
Windows' own shortcuts use. Bringing it to the front never joins its input.

## How it works
- `desktop/programs.py` lists what is installed: Start menu, Steam, Epic, GOG, Ubisoft, icons on the
  desktop, and games that Windows noticed. Explorer starts them, so they stay open without this app.
- `desktop/laptop.py` waits up to 12 seconds for the window. After that the reply ends, and the app
  watches in the background (15 minutes for games) and puts each new window in place once.
- `desktop/screens.py` knows the screens by name. If one is missing, another is used, and the user is told.
- `desktop/sound.py` and `desktop/system.py` use the interfaces of Windows. No keys are sent.
- Night light and Do not disturb have no interface for programs, so only their page is opened.

## Preferences
Two kinds, in the table `preferences`:
- **When something is opened:** one `open` step. `open` adds it by itself; what is said now counts more.
- **When certain words are said:** up to 15 steps, done by `use_preference`.

Rules:
1. Each step goes through `ToolSession` like any other call. A saved preference can therefore not skip
   a question. Only the tools in `STEPS` can be steps: no commands, files or clicks.
2. Saving needs no question only if the newest message asks for it ("always", "remember", "when I say")
   and every name and value is in the user's own messages of this conversation. Otherwise the question
   shows what the user did not say. Messages of more than 600 characters always ask, because a part
   may be pasted. A change that would lose something of the older preference asks too.
3. The user sees, adds, changes and deletes them in Settings under "Memory". The tokens that models use
   cannot reach these routes.
4. The list is part of the instructions, up to 3000 characters, so ChatGPT or Claude receives it.

## Known limits
- A game may choose its screen itself. Then it has to be set in the game, and the app says so.
- Programs that run as administrator cannot be moved or closed.
- A file that opens in a window that was there already is not arranged.
- Whether a window holds unsaved work is judged by its title and its English labels. If that is
  unclear, it asks, which is often.
- Text that the user pastes into a short message counts as the user's own words.
