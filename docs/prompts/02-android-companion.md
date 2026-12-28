# Task: Android companion app

## Goal

An Android app that lets the user talk to the assistant on their own laptop, by voice or text, with the same memory and
conversations, from anywhere, and use it to control the laptop and to get help with things on the phone.

The laptop stays the brain: models, memory, tools and permission rules live there. The phone is a second window onto them,
plus a few abilities of its own.

```
Phone app -- Tailscale (encrypted) -- phone entrance (new) -- chat, memory, tools, voice
```

## Read first

`ARCHITECTURE.md`, `SECURITY.md`, `TECHNICAL_DECISIONS.md` (permissions, approvals, memory, night shift, reminders, morning
summary).

## How the relevant code works today

- The backend is Python FastAPI (`backend/app`, entry `main.py`). The Tauri shell (`desktop/src/backend.rs`) starts it on a
  random port on `127.0.0.1` with a new token for every start.
- `backend/app/auth.py`: every request needs that token, and foreign `Host` and `Origin` values are refused. Only this laptop
  can talk to it. **Keep it that way.**
- Chat: `POST /chat` in `backend/app/chat.py` answers with a stream of JSON lines. `ChatBody` shows what a message holds.
  Conversations: `GET /conversations` and `.../messages`.
- **One reply is written at a time.** A second one gets HTTP 409.
- A client that drops the connection is expected to stop the reply. Check this in `chat.py`; it matters on mobile networks.
- Approvals: a tool step that needs a yes appears as an action in state `waiting`, answered with
  `POST /actions/{id}/decision` (`backend/app/tools/routes.py`). The rules are in `tools/levels.py` and `tools/runner.py`.
- `/events` is a WebSocket for live notices, `/voice` for speech (`backend/app/voice/routes.py`). Both authenticate with their
  first message.
- Reminders: `tools/reminders.py`. Morning summary: `tools/morning.py`. Laptop actions: `tools/pc.py`, `tools/apps.py`,
  `tools/files.py`. Claude Code: `tools/coding.py`, `claude_code.py`. Memory: `tools/memories.py` and `tools/memory.py`.
- Database changes: add the next numbered file in `backend/app/db/migrations/`.
- In the source, the assistant's working title is `luna` and the program is called "Personal AI".

## Decisions already made

| Topic | Decision |
|:--|:--|
| Phone | Android 16, a native Kotlin app in a new `phone/` folder. A web app cannot read notifications or use Accessibility |
| Connection | Tailscale. No public address, no port forwarding, Tailscale Funnel stays off |
| Access from the phone | The same access level as set on the laptop, changing at once when it changes there |
| Protection | The app opens only with a fingerprint or the phone's screen lock |
| Typical laptop state | Must work when the laptop is plugged in, lid open and unlocked. Must say clearly what stops when it is locked, asleep or off |
| Phone replies | Answers to phone messages are heard on the phone only, never aloud at the laptop |
| Installing | Over USB or a signed APK; no app store |
| Left out | Bank and payment apps, anything to do with phone calls, camera features |

**Always off-limits, enforced by the phone itself:** banking and UPI apps, password managers, calls, camera, passwords, PINs,
the lock screen and payment screens. No message from the laptop and no AI output may override this.

## Features

1. **Talk** by text or hold-to-talk. The laptop does speech recognition and speaks the answer back. No always-listening wake
   word at first.
2. **Laptop control:** open things, send files both ways (only approved folders), share copied text (phone to laptop needs a
   tap), see and prompt Claude Code.
3. **Remote control:** view the laptop screen (view only, with a visible sign on the laptop), music and volume, lock, dim the
   screen, shut down (always asks). "Lock now" warns first that the phone cannot unlock it again. The app never unlocks.
4. **Notifications:** only important ones bother the user. Fixed rules on the phone sort first. WhatsApp replies use the
   notification's own reply button, one tap of approval per message. Instagram: notifications only.
5. **Phone actions:** open apps and tap around while the phone is unlocked (Accessibility), location reminders, ring a lost phone.
6. **Orders:** food and shopping apps, always stopping before payment (see the table below).
7. **Morning briefing:** reminders, deliveries, important messages.
8. **Sharing:** send any link, photo or file to the assistant from Android's share menu.
9. **Routines:** for example "goodnight" sets an alarm, silences the phone and locks the laptop or puts it to sleep.
10. **Offline notes:** tell it things while the laptop is off; they sync later, exactly once, keeping the time they were said,
    so "tomorrow" stays right. Anything risky asks again when it syncs.

## Secure pairing (required in phase 1)

1. The user turns on "Phone" in the laptop's settings. It is off by default.
2. The laptop shows a one-time code for two minutes, with few attempts. The user types it (no camera).
3. The phone makes a key in Android's secure hardware (Keystore). The laptop shows the phone's name and the user confirms.
4. Every later connection needs the Tailscale network **and** that key. Protect against replay.
5. One button on the laptop removes a phone, and it takes effect at once.

The phone entrance is a **new, separate** listener with a short list of allowed requests. Do not open the existing API to the
network and do not give the phone the per-start token. Listen only on the Tailscale interface. Use neutral machine names:
enabling Tailscale HTTPS certificates publishes the name in a public list.

## When the laptop is off or asleep

| Laptop | What works |
|:--|:--|
| On, unlocked | Everything |
| On, locked | Chat, files, music and volume (test this). No screen view, clicking or typing into VS Code |
| Asleep or off | Treat as unreachable. The phone takes notes, shares and shows synced reminders |

Do not rely on waking the laptop over the network. After a restart, Windows waits for a sign-in.

## Limits, risks and account bans

| Thing | State | Rule |
|:--|:--|:--|
| Accessibility | Android's most powerful permission; some bank apps refuse to run while it is on | Its own switch, a list of allowed apps, a "stop" that works at once. Built last |
| Login codes | Android 15 and later hide them from notification readers | Do not try to get around it |
| Clipboard | Cannot be read in the background | Require a tap |
| Location reminders | Need "all the time" location and can be late | Places stay on the phone |
| WhatsApp | Terms forbid auto-messaging; a risk, though low, stays | No automatic, bulk or first messages |
| Instagram | | Notifications only, no automation |
| Swiggy | Has an official MCP server with conflicting rules for third parties; cash on delivery, no cancelling | At most build a cart, only if permitted; block the order call. Otherwise just open the app |
| Zomato | Third-party apps are not allowed on its MCP server | Only open the app |
| Amazon | Acts against shopping agents | Open a search, track deliveries from notifications. Do not operate the app |
| Blinkit | Terms not checked | Treat like Amazon |

Check each service's current terms yourself before building against it, and write down what you found. Never add automation
that a service forbids.

## Constraints and security rules

- Existing features keep working exactly as before. With "Phone" turned off, nothing new listens on the network.
- The laptop's permission rules apply to phone requests. The phone adds no shortcut around a question card. A card on the
  phone shows exactly what the laptop would show, and a yes covers only that.
- Never send notification text, location or files to a model unless the user chose to, per app. Other people's messages are in
  there.
- Store on the phone as little as possible, encrypted. Do not put secrets, tokens or message text in logs.
- No secrets in the repository. Firebase configuration files, signing keys and `.apk` files are never committed: add them to
  `.gitignore`.
- Battery: no permanent connection from the app. Use a push signal that carries no content ("something is new"), then fetch
  over Tailscale. Target under 3% a day for the app and Tailscale together, measured. Android allows one VPN at a time.
- Costs: Tailscale's personal plan, Firebase Cloud Messaging and USB installation are free. Chats use the user's existing
  Claude or ChatGPT plan. Add nothing paid without asking.

## Out of scope

Bank and payment apps, phone calls and SMS control, camera, unlocking either device, waking a laptop that is off, an iOS
app, publishing to a store, a cloud server of our own, and placing or paying for an order.

## Phases

Build in this order, one pull request or a few per phase. **Phases 1 and 2 are the first version.**

| Phase | Contents | Test before going on |
|:--|:--|:--|
| 0. Checks | Tailscale on both; reach a test server with the laptop unlocked, locked and asleep | Reachable for a day on mobile data; battery use noted |
| 1. Connect | Pairing, fingerprint, text chat, approvals, same access level, "Lock now", removing a phone | Wrong, old and reused codes fail; a removed phone is locked out; replies survive a change of network; busy (409) is shown |
| 2. Talk and share | Hold to talk, share menu, offline notes | A real voice outdoors; notes from flight mode arrive exactly once; the laptop stays silent |
| 3. Remote control | Screen view, Claude Code, music, volume, dimming, power, files, copied text, push | Each from mobile data, locked and unlocked; shutdown always asks |
| 4. Notifications | Sorting, WhatsApp replies, reminders, ringing | A week of real use; replies only to a test contact; nothing sent without a tap |
| 5. Daily life | Briefing, places, routines | Real mornings, also with the laptop off; a real walk |
| 6. Orders | Opening shops, delivery tracking, cart only where permitted | Proof that an order cannot be placed |
| 7. Tapping in apps | Accessibility | Blocked apps, password fields and payment screens refuse; "stop" works at once |

## Steps

1. Set up the project and run all checks.
2. Phase 0, then a design document `docs/design/PHONE.md`: the protocol of the phone entrance (every request and its answer),
   pairing, keys, replay protection, how a reply survives a dropped connection, offline sync, the data stored on each side,
   the threats and how each is met. **Stop and get a yes from the person running you, and send the design as its own pull
   request, before writing the entrance or the app.**
3. Build phase by phase. Do not start a phase while the one before fails its test.
4. Update `ARCHITECTURE.md`, `SECURITY.md` and `TECHNICAL_DECISIONS.md` with each phase.

## Open questions for the maintainer

Ask in the pull request when you reach the phase: Is Firebase push all right? Which notification text may go to a model, from
which apps? Which people and apps count as important, and what are the quiet hours? Should "goodnight" lock or sleep?
Should Swiggy carts be attempted at all?

## How to test

- Backend: pytest with a **simulated phone**, covering every allowed request, every refused one, pairing failures, replay,
  removal, a level change, a dropped connection and offline sync. Then `tools/check.ps1`.
- Android: unit tests, instrumented tests for the block list and Accessibility rules, and Android lint.
- By hand: a real Android 16 phone on Wi-Fi and on mobile data, against your own laptop and your own test accounts.
- Security checks: from another device on the network and on the tailnet, without pairing, everything is refused; the existing
  API is not reachable from outside the laptop.

## Done when

A phase is done when its test in the table passes on a real phone, the automated tests pass (apart from those that failed
before your work), the documents are updated, and the pull request says what was tested on hardware and what was not.
The first version is done when phases 1 and 2 meet this and existing laptop features behave as before with "Phone" off.
