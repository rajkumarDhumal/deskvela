# Design brief: Luna, a voice assistant that lives on top of your screen

Design the complete interface of a personal AI assistant for Windows 11. It is an overlay: it floats over
whatever the user is doing instead of being a program window the user has to switch to. Start from a blank
page. There is no existing look to follow, and colours, shapes, type and style are open.

## The product
Luna is one person's assistant on their own laptop. The user talks to her or types, and she answers aloud
and in text. She also does things on the computer: opens programs and games, arranges windows, clicks and
types in programs, works with files, and changes sound, screens and Windows settings. She has a female
voice. Her name can be changed.

Most of the time the user is in the middle of something else: a game, a video, code, a document. Voice
is the main way to use her. Typing is the second.

## The central idea
Luna is a living presence on the screen, drawn as an animation and not as a face or a person. The user can
tell what she is doing from the corner of their eye, without reading.

1. **When she listens, the animation changes** and reacts to the user's voice.
2. **When she speaks, the animation changes** and moves with her own voice.
3. **When she does something, the animation changes and goes to where she is doing it.** If she clicks a
   button, she is at that button. If she moves a window, she is at that window. Afterwards she returns
   to her resting place.

These must be clearly different from each other in shape and motion, not only in colour.

## States to design
For each: the look, the motion, and the transition into and out of it.

| State | When | What the user must understand |
|---|---|---|
| Off | Voice is off, nothing is running | She is there if needed. The microphone is off |
| Starting | Voice is turning on, takes a few seconds | Not ready yet |
| Ready | Microphone on, she waits for her name | She is on, but only reacts to "Luna" |
| Open | After the shortcut, or a few seconds after an answer | Just talk, no name needed |
| Hearing | Somebody is speaking | She hears it now. Reacts to loudness |
| Not understood | Speech came in, but it was unclear or not the user's voice | What she heard, and what to do. Gentle, not an error |
| Thinking | The request was sent, no answer yet. From one second to a minute | She is working on it |
| Speaking | She reads her answer aloud | Moves with her voice. Can be interrupted |
| Acting | She does something on the computer | What she is doing, and where |
| Asking | She needs a yes or no | Everything else can wait. This needs the user |
| Done | A step or task worked | Short, then gone |
| Problem | Something failed, or there is no internet | What went wrong, in one sentence |
| Stopped | The user said "stop" | She stopped at once |

States can overlap. She can speak while she acts, and the user can talk while she speaks. Show how that looks.

## Acting: she goes where the work is
| What she does | Where the animation goes |
|---|---|
| Clicks a button or link | Onto that control, with a clear sign at the moment of the click |
| Types text | To the text field, while the text appears |
| Presses a key or shortcut | To the window that receives it |
| Scrolls or reads a window | Moves over the part she reads |
| Moves, resizes, snaps, minimises or closes a window | To that window's edge or title bar, and along with it |
| Moves something to another screen | Travels to the other screen |
| Opens a program, game, file or website | From her resting place to where the new window appears. It can take a minute, so also design the wait |
| Changes volume, mute, brightness, media | Has no place on the screen. Show the change itself, such as the level |
| Changes a Windows setting (dark mode, Bluetooth) | Has no place either. Show what was switched |
| Creates, changes, moves or finds files, runs a command | Usually not visible on the screen. Show it near her resting place, with the name of the file or a short description |
| Hands a hard task to a second, stronger AI | Show that somebody else is helping. It can take a minute |

Several steps often follow each other within seconds. The path between places should feel like one
movement. The user can always see what the current step is and can stop it.

## Asking for permission
Normally she asks only before deleting files and before sending a message to Claude Code, which she reads out first. "Yes" is enough. In stricter settings she also asks before other
risky steps.

The question shows:
- what will happen, in one line, such as "Delete Work/old.txt"
- details if there are any, such as a list of files, a long text or a picture, which may need scrolling
- two choices, yes and no. Rarely a third one, such as "allow for this task"
- that she is waiting for a spoken yes or no

It has to be noticed over any background, and it must not be possible to accept it by accident while typing or clicking
in another program.

## Text in the overlay
- What she understood the user to say, for a moment, so that mistakes are noticed.
- Her answer as text while she speaks. Some answers are long and contain lists, tables or code.
- A field to type in, with send and stop.
- Which AI wrote the answer: ChatGPT or Claude.
- The steps she did for a request, each with its result: done, declined, stopped, failed.

Short things appear and leave by themselves. Long answers can be kept open, scrolled and copied.

## Size levels
1. **Resting:** as small and calm as possible. Can be moved to any edge or corner, and hidden.
2. **Active:** listening, speaking or acting, with one or two lines of text.
3. **Conversation:** open for reading and typing, still over the current program.
4. **Full panel:** for the functions below, which are used seldom.

## Functions that need a place in the full panel
**Conversations:** list of earlier ones, start a new one, open, delete.

**AI service:** ChatGPT, Claude or nobody. The Claude model: fast, balanced, strongest. Whether ChatGPT may hand hard tasks to
Claude. How much of each plan is used. A first-time explanation of what is sent to whom. An option to
confirm every message before it is sent.

**Voice**
- Turn on or off. Turn on with the app.
- Teach her the user's voice: read five sentences aloud, one after another, then say her name three times.
  Shows progress and asks for a repeat if one was unclear. Can be repeated or deleted.
- Choose the microphone, with a warning when it is the one of Bluetooth headphones.
- Choose her voice (Ava, Emma, Maya, Zoe, Clara) and speed, and play a sample.
- Read answers aloud or not. Need the name first or not.

**What she may do**
- Allow use of the laptop at all, and of other programs.
- When she asks: only before deleting files and sending to Claude Code, before all risky steps, or before everything.
- Folders she may work in: add and remove.
- Log of everything she did: time, what, result, whether the user approved it, and who received the content.

**Saved wishes:** such as "always open Spotify on the laptop screen at 30% volume", or "when I say work mode, open
VS Code and the browser side by side". See, add, change, delete. Each has a name or trigger and one or more steps.

**Websites:** connect or disconnect the browser, and a list of trusted sites.

**System:** state of the connection, processor and memory use, a retry if her engine does not start.

## How it is used
- Say "Luna, …", or press `Ctrl+Alt+L` in any program and talk.
- Click her to open the conversation.
- "Stop", by voice or button, ends speech and work at once. It is always reachable.
- After an answer, the user can go on for a few seconds without the name.

## Limits to design for
- The overlay is transparent, always on top, and clicks pass through it everywhere except on her own controls.
- It never takes the keyboard away from the current program, unless the user clicks into the text field.
- It must be readable over any background: white documents, dark games, moving video.
- Two screens with different sizes and scaling are common.
- In a full-screen game: very small and quiet, or hidden. She does not click or type in games. Some
  games in exclusive full screen cover every overlay, so voice alone must be enough there.
- Animation must be light, because games and AI share a modest laptop. At rest, almost no motion. Use things that a web view
  draws cheaply: transforms, opacity, simple SVG or canvas. No video files or heavy 3D.
- For people who turn motion off in Windows, every state also works as a still picture.
- Never rely on colour alone. Text has good contrast. Everything works with the keyboard.
- When the microphone is on, this is always visible.

## What the animation can react to
- the loudness of the user's voice, live
- the loudness of her own voice, live
- the current state from the table above
- the position and size of the window or control she is working on, and which screen it is on
- the name of the step, its result, and how long it has been running

## What to deliver
1. Two or three clearly different directions for her look and motion, each shown in: ready, hearing, thinking, speaking,
   acting on a button, asking.
2. After I choose one: all states with their transitions, as a working web prototype. It should have a pretend desktop with a few
   windows and buttons that switch the state, including one that makes her travel to a button, click it and return.
3. The four size levels, on a light and a dark background, and in a full-screen game.
4. The permission question, a long answer, and the full panel with its sections.
5. Colours, type, spacing, timing and easing as a short list of values, so that it can be built with
   React and CSS.
