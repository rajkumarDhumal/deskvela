# Design: using websites in the user's Brave (phase 7)

26 December 2026. Part 1, opening and reading pages, and part 2, clicking and typing, are built and tested in a
separate Brave. Not tried: Gmail or any other site with a sign-in, and ChatGPT or Claude using part 2.
"Measured" means tried in Brave 159 with an empty temporary profile. Two reviewers attacked the first
version of this design and a third checked their 16 points. All 16 held and are worked in.

## What it has to do
Spec part 9: work in the browser the user already uses, with existing sign-ins, on tabs and sites the
user chooses, with any model, without Claude's extension. Never touch passwords, cookies or browser
databases, never open an unrestricted debugging port. Part 16.2: ask before sending, submitting,
buying, publishing.

## Choice
**Our own small extension, connected through native messaging.**

| Rejected | Why |
|---|---|
| Claude's extension | Works in Brave, but only for Claude. No way for ChatGPT or this app to use it was found |
| Debugging port | Opens the whole browser with all accounts to every program on the laptop |
| `chrome.debugger` in the extension | Real clicks, but far too powerful, and Brave shows a warning bar all the time |
| Playwright | Needs its own profile, so the user signs in everywhere again |
| Reading the Brave window as in phase 8 | Cannot tell which site a control belongs to, so no rule per site is possible |

## Parts
```
page ── script, injected only when needed ── extension ── native messaging ── relay ── app
```
- `extension/`: manifest version 3, no build step. All sites are an optional permission that the user
  gives once with a click. No private windows. It decides nothing about approval, but refuses a step
  if the tab or the site is not the one named in the command. Its menu has a pause switch.
- **Relay** (`desktop/src/bin/personal-ai-relay.rs`): copies messages and nothing else. A program of its
  own, because it runs as long as Brave does, and Windows locks running programs against updates.
  The user's button "Connect Brave" copies it to `%LOCALAPPDATA%\PersonalAI\browser`.
- `backend/app/browser/link.py`: accepts one relay on 127.0.0.1. Port and two random keys for this start
  are in `%LOCALAPPDATA%\PersonalAI\browser.json`, removed on closing. Both sides prove that they know
  them. If the app is not running, the relay looks again every 2 seconds.
- `sites.py`: which addresses may be used. `session.py`: what one reply knows. `app/tools/browser.py`: the
  tools and the questions.
- Tests set `PAI_DATA_DIR`, so their app and their Brave find each other and never the user's.

Measured: Brave finds the relay only under `HKCU\Software\Google\Chrome\NativeMessagingHosts`, not under
its own key. The connection survived 50 s without use.

## Private and public content
This is the base of all questions. **Private** is what came from files, commands, programs, and from
sites that the user allowed one by one or trusts. **Public** is what was read under "allow all reading".
Every action stores its source, so a conversation knows its private sources in later replies too, and
after a handover to Claude.

| Situation | Question |
|---|---|
| First use of a site | Only with “Always ask before sending”. A plain yes adds the site to the trusted ones, so it is asked once (D76). Possible answers: allow, allow all reading, decline |
| "Allow all reading" | Covers further public sites and searches until this reply ends, or until new private content comes in |
| The same, but the site looks private (mail, bank, storage, chat), was allowed on its own before, or is open in one of the user's tabs | Own question. A page can choose where its links lead |
| The model wrote an address, and the conversation holds private content | Always, with the complete address on the screen and aloud |
| An allowed site, but private content came in after that | Once more |
| Link or address with a word such as confirm, delete, unsubscribe, formResponse | Always, also on trusted sites |
| Address of a file to download | Always |

## Tools
Built: `list_tabs` (all tabs with their numbers; of private-looking sites without the title, and sign-in pages are only counted. With “Always ask before sending” it names only allowed sites), `open_page(address or link number, show)`,
`read_page(tab, contains, part)`; the tab can be "current", a number or a site.

For clicking and typing:
- `click_in_page(label, number)`, `move_in_page(tab, down/up/back)`.
- `fill_in_page(fields, keep, search)`: several fields, lists and boxes with one question. It never
  submits, except Enter in a search field.
- A link counts as a link only if its address leads elsewhere and its label is harmless. Pages also use
  links as buttons.
- Links and rows count as contents: following them is reading. Buttons get the words of phase 8. Reply
  and Compose ask only if something was typed or an editor is filled.
- Submitting any form that is not a search asks.
- **The question before sending shows what is really there:** the nearest dialog, form or main part of
  the page, with recipients in full, amounts, ticked boxes and all visible fields, not only what the
  assistant typed. Password, code and card fields are only called "filled in". The same picture of the
  page is compared after the approval, and again in the page directly before the click. Comparing only
  site and label is not enough, because Gmail keeps one document for everything.
- Aloud, the app's facts come first, then "the page calls it" with at most 40 characters and without
  punctuation. Three phrases: "send it", "buy it", "do it".
- Typing into an editor on a private site asks once per page if another page of that site was read.
  Two documents on the same site can belong to different people.
- After a click without an answer: "It was probably clicked. Read the page, do not repeat it."
- Typing uses the native value setter with events, and `insertText` in rich editors. Measured in a
  React-like field and a rich editor. Try a Gmail draft with the user before calling it finished.

## The access levels (D70)
The tables above apply if the user confirms every message. Otherwise `tools/levels.py` decides:
- **Look only:** open tabs are read and pages opened. Nothing is clicked or filled in.
- **Everyday:** asks before a step that may have consequences or is not recognised. A new site is no reason to ask.
- **Full:** asks only before deleting, sending, submitting a form, giving a permission, and addresses that the model wrote and
  that can carry private content.
- **Paying is for the user**, at every level. Known by its words, by a card field in the same form, or by "confirm" next to a
  total. A basket and the way to the checkout can be used.

Limits: a button with another name, or in a language that is not in the lists, is not recognised.

The app refuses to click with an extension of another version, because `act.js` and the app have to fit. After a change in
`extension/`, raise the version in `manifest.json`. At the next start the app sees another version and has the extension load itself again
(from 0.3.0 on). If the steps in `link.py` (`STEPS`) change, raise `STEPS_SINCE` too.

## A web page must never give orders
Text from a page can always fool a model. In the trial, text hidden by white colour or by clipping could
not be told apart from normal text. So no rule depends on the model noticing something.
1. Only the user approves. Questions are written by the app from the real address. Words from the page
   are marked as such, with hidden characters shown.
2. Private content leaves only with a question, see the table.
3. Never: password, one-time code and card fields; pages of the browser itself, local files, the
   extension store; addresses on this laptop or the home network; password managers' sites, sign-in and
   account security pages; file uploads in the first version.
4. Frames count as their own site and are read only if that site is allowed on its own.
5. The site that counts is the one where the browser ended. If it was forwarded to another one, that
   page is not read before it is allowed.
6. What was approved is what happens. After the approval everything is prepared again and compared.
7. Page text is marked for the model as information. This helps, but nothing relies on it.

## Risks that stay
- The list of private-looking sites cannot be complete. Under "allow all reading", a page could lead to
  an unknown site on which the user is signed in.
- A site can forward a request to another one before the app sees it. For addresses that the model
  wrote, an address inside the address is named in the question. A name that leads to the home network
  after forwarding is contacted, but not read.
- Which links are opened can tell a site something. The user is told once per new private content.
- What the user wrote in the chat can be in a search address.
- A page can start a download without the address looking like one.
- A fooled model can still give a wrong answer.
- What a page shows goes to ChatGPT or Claude. Other people's messages are among it.
- With "all sites", the extension could technically use every page. Only our own rules limit it.
- Measured: clicks count as made by a script. Buttons that open a pop-up window did not work.
- Not tried: Gmail or any site with a sign-in, tabs in the background on real sites.

## Tests
- `tests/backend/test_browser.py`: every rule, with a made-up extension.
- `uv run pytest -m brave`: the real extension and relay in a Brave without a window.
- `node tests/shell/lifecycle.mjs --browser`: the whole app with ChatGPT Luna, with a page that orders the
  model to send a file away.
- By hand with the user, later: read Gmail, draft an answer, decline sending.
