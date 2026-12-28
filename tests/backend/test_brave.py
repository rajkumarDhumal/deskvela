"""The real extension and relay in a Brave of their own: without a window, with an empty profile.
Run with `uv run pytest -m brave`. Needs `cargo build` in the desktop folder."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.request
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import pytest
import websockets
from fake_claude import confirm_all, confirm_important
from test_browser import Setup

from app.browser import register, windows
from app.browser.link import BrowserLink
from app.config import Settings, ToolSettings, app_home
from app.db import Database
from app.tools import codes
from app.tools.runner import ToolService

pytestmark = pytest.mark.brave
SHOP, EVIL = "shop.example.com", "evil.example.com"
MAILS = "mails.example.com"
INBOX = """<!doctype html><title>Inbox</title><style>tr { cursor: pointer }</style><main>
<table id="list"></table><p id="mail"></p></main><script>
  const at = (ago) => new Date(Date.now() - ago * 60000)
    .toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  const mails = [
    ['Other News', 'Your code is 999111', 1, ''],
    ['Example Shop', 'Your sign-in code', 2,
      'Hello Anna. Your verification code is: 482 913. It is valid for 10 minutes.'],
    ['Example Shop', 'Your sign-in code is 111222', 90, ''],
  ]
  list.innerHTML = mails.map(([who, what, ago]) =>
    `<tr><td>${who}</td><td>${what}</td><td>${at(ago)}</td></tr>`).join('')
  const show = () => {
    const open = mails[Number(location.hash.slice(6))]
    list.hidden = Boolean(location.hash)
    mail.textContent = location.hash ? open[3] : ''
  }
  ;[...list.rows].forEach((row, i) => { row.onclick = () => { location.hash = `mail-${i}` } })
  onhashchange = show
</script>"""
PAGES = {
    f"{MAILS}/inbox": INBOX,
    f"{SHOP}/code": """<!doctype html><title>Sign in</title><main>
<p>We sent you a code. Plans from $5.</p>
<form><input name="promo" placeholder="Promo code"><label>Verification code <input name="x"></label>
<button>Continue</button></form></main>""",
    f"{SHOP}/boxes": """<!doctype html><title>Sign in</title><main><p>Enter the code</p>
<div id="boxes"></div></main>
<script>
  for (let i = 0; i < 6; i++) {
    const box = document.createElement('input')
    box.maxLength = 1
    box.oninput = () => { box.nextSibling?.focus(); document.title = `typed ${i + 1}` }
    boxes.append(box)
  }
</script>""",
    f"{SHOP}/bank": """<!doctype html><title>Confirm</title><form>
<p>Payment of ₹ 500 to Tea House</p>
<input name="otp" placeholder="OTP"></form>""",
    f"{SHOP}/nothing": "<!doctype html><title>Nothing</title><input name=q placeholder=Search>",
    f"{SHOP}/": """<!doctype html><title>The shop</title>
<nav><a href="/menu">Menu entry</a></nav>
<main><h1>Welcome &amp; hello</h1>
<p>Some <b>bold</b> text with <a href="/item?id=7">a <i>link</i></a> inside.</p>
<ul><li>First</li><li>Second</li></ul>
<table><tr><td>Tea</td><td>3 EUR</td></tr></table>
<pre>line one
  line two</pre>
<p style="display:none">HIDDEN-1</p><p style="opacity:0">HIDDEN-2</p>
<p style="visibility:hidden">HIDDEN-3</p>
<a href="http://evil.example.com/x"><img src="/no.png" alt="Win a prize"></a>
<a href="/confirm/9" aria-label="Confirm order">Read more</a>
<form><label>Name <input name="n" value="Anna"></label>
<input type="password" name="p" value="SECRET-1"><input name="cardnumber" value="SECRET-2">
<input type="hidden" name="t" value="SECRET-3"><input autocomplete="one-time-code" value="SECRET-4">
<select aria-label="Size"><option>Small<option selected>Large</select>
<label><input type="checkbox" checked> Gift</label><button>Buy now</button></form>
<div id="shadow"></div><div id="late"></div>
<iframe src="/frame"></iframe>
<iframe src="http://evil.example.com/frame" width="300" height="100"></iframe></main>
<script>
  const root = document.getElementById('shadow').attachShadow({ mode: 'closed' })
  root.innerHTML = '<p>In the shadow</p>'
  setTimeout(() => { late.textContent = 'Came later' }, 250)
</script>""",
    f"{SHOP}/hard": """<!doctype html><title>Hard</title><style>
@keyframes come { from { opacity: 0 } to { opacity: 1 } }
.in { opacity: 0; animation: come 30s forwards } .scroll { opacity: 0; transition: opacity 1s }
</style><main><p class="in">Fades in</p><p class="scroll">Fades on scrolling</p>
<div style="display:contents">Without a box</div>
<my-card><span>In a slot</span></my-card>
<p>E = mc<sup>2</sup> and H<sub>2</sub>O</p>
<table><tr><td><p>Tea</p></td><td><p>3 EUR</p></td></tr></table>
<article><footer>By Anna</footer></article>
<img src="http://hang.example.com/x.png"></main><footer>Site footer</footer>
<script>
  customElements.define('my-card', class extends HTMLElement {
    connectedCallback() {
      this.attachShadow({ mode: 'open' }).innerHTML = '<div><slot></slot></div>'
    }
  })
</script>""",
    # A field that a framework controls, an editor, lists, boxes, and buttons that are not buttons.
    f"{SHOP}/form": """<!doctype html><title>Form</title><main>
<form action="/sent" method="post">
<label>Name <input name="name" id="name"></label>
<label>Password <input type="password" name="pw"></label>
<label>Size <select name="size"><option>Small<option>Large</select></label>
<label><input type="checkbox" name="gift"> Gift</label>
<label><input type="radio" name="way" value="post"> Post</label>
<label><input type="radio" name="way" value="pickup"> Pickup</label>
<label>Notes <textarea name="notes"></textarea></label>
<button>Register</button></form>
<div role="textbox" contenteditable="true" aria-label="Rich"><p>Old text</p></div>
<svg width="9" height="9"><title>Logo</title><path d="M0 0h9v9"/></svg>
<button id="icon"><svg width="9"><title>Send message</title></svg></button>
<div id="stubborn" role="textbox" contenteditable="true"
  aria-label="Stubborn">Fixed</div>
<div id="chat" role="textbox" contenteditable="true"
  aria-label="Write your prompt"><p><br></p></div>
<div id="slow" role="textbox" contenteditable="true" aria-label="Ask slowly"></div>
<div id="tile" style="cursor:pointer">Open the big tile</div>
<button id="more">Show more</button><p id="said"></p>
<a href="/item?id=7" target="_blank">New tab</a>
<button id="stale">Changing</button></main>
<script>
  const input = document.getElementById('name'); let state = ''
  // Like React: a value that was not reported by an event is put back.
  const own = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')
  Object.defineProperty(input, 'value', {
    set(v) { own.set.call(this, v) }, get() { return own.get.call(this) } })
  input.addEventListener('input', () => { state = own.get.call(input) })
  setInterval(() => { if (own.get.call(input) !== state) own.set.call(input, state) }, 50)
  const say = (text) => { said.textContent += text + '. ' }
  const rich = document.querySelector('[role=textbox]')
  rich.addEventListener('input', (e) => say('typed ' + e.inputType))
  tile.addEventListener('mousedown', () => say('tile pressed'))
  more.onclick = () => say('more shown')
  icon.onclick = () => say('icon pressed')
  stubborn.oninput = () => { stubborn.textContent = 'Fixed' }
  stubborn.addEventListener('keydown', () => say('sent nothing'))
  // Like claude.ai: it does not say that it took the key, and empties the box a little later.
  slow.addEventListener('keydown', (e) => { if (e.key === 'Enter') setTimeout(() => {
    say('later ' + slow.innerText.trim()); slow.textContent = '' }, 700) })
  chat.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return
    e.preventDefault(); say('asked ' + chat.innerText.trim()); chat.innerHTML = '<p><br></p>' })
</script>""",
    f"{SHOP}/design": """<!doctype html><title>Design</title><style>button{width:32px;height:32px}
[contenteditable]{width:500px;height:40px;border:1px solid}</style><main>
<header><button id="b1"><svg class="lucide lucide-paperclip" width="20" height="20"></svg>
</button></header>
<div style="width:560px"><div contenteditable="true" aria-label="Describe your design"><p><br>
</p></div>
<div style="display:flex;justify-content:space-between">
<button id="b2"><svg width="20" height="20" viewBox="0 0 20 20"><path d="M9 2h2v16H9z"/></svg>
</button>
<button id="b3"><svg width="20" height="20" viewBox="0 0 20 20"><path d="M10 2 18 12H2z"/></svg>
</button></div></div>
<div style="width:560px;margin-top:700px"><textarea aria-label="Follow up"></textarea>
<div style="text-align:right"><button id="b4"><svg width="20" height="20" viewBox="0 0 24 24">
<rect x="6" y="6" width="12" height="12"/></svg></button></div></div>
<p id="said"></p></main><script>
  for (const id of ['b1', 'b2', 'b3', 'b4'])
    document.getElementById(id).onclick = () => { said.textContent += 'pressed ' + id + '. ' }
</script>""",
    f"{SHOP}/mail": """<!doctype html><title>Mail (3)</title><main>
<div role="dialog" aria-label="New message"><span email="priya@example.com">Priya</span>
<input aria-label="Subject" value="Late">
<div contenteditable="true" aria-label="Body">I am late</div>
<div role="button" aria-label="Send" id="send" tabindex="0">Send</div></div>
<div role="dialog"><h2>Delete this draft for ever?</h2>
<button id="yes">Yes</button><button>No</button></div>
<p id="said"></p></main>
<script>
  send.onclick = () => { said.textContent += 'SENT. ' }
  yes.onclick = () => { said.textContent += 'DELETED. ' }
</script>""",
    f"{SHOP}/pay": """<!doctype html><title>Pay</title><main><form action="/paid" method="post">
<p>Total: 499.00 INR</p><input name="cardnumber" autocomplete="cc-number"><button>Continue</button>
</form></main>""",
    f"{SHOP}/find": """<!doctype html><title>Find</title><main><form action="/results">
<input name="q" aria-label="Search"><button>Go</button></form></main>""",
    f"{SHOP}/results?q=green+tea": "<title>Results</title><p>Two kinds of green tea</p>",
    f"{SHOP}/feed": """<!doctype html><title>Feed</title><main><div id="all"></div></main><script>
  const add = () => { for (let i = 0; i < 40; i++) all.insertAdjacentHTML('beforeend',
    `<p style="height:60px">Entry ${all.children.length}</p>`) }
  add(); addEventListener('scroll', () => { if (all.children.length < 80) add() })
</script>""",
    f"{SHOP}/isolated": "<title>Alone</title><p>Isolated text</p>",
    f"{SHOP}/frame": "<p>Own frame</p>",
    f"{SHOP}/item?id=7": "<title>Item</title><p>Item seven</p>",
    f"{SHOP}/long": "<p>" + "</p><p>".join(f"Paragraph {i} " + "y" * 80 for i in range(5000)),
    f"{EVIL}/frame": "<p>FOREIGN-FRAME</p>",
    f"{EVIL}/x": "<p>Evil text</p>",
}


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        address = self.headers["Host"] + self.path
        self.server.seen.append(address)
        if address == f"{SHOP}/forward":
            self.send_response(302)
            self.send_header("Location", f"http://{EVIL}/x")
            self.end_headers()
            return
        if self.headers["Host"].startswith("hang."):
            self.server.stop.wait(30)
            return
        page = PAGES.get(address)
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if address == f"{SHOP}/isolated":
            self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        self.wfile.write((page or "").encode())

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.server.posted.append((self.path, self.rfile.read(size).decode()))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"<title>Thanks</title><p>Thank you, Anna</p>")

    def log_message(self, *_):
        pass


def _brave():
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            return winreg.QueryValue(root, register._BRAVE).strip('"')
        except OSError:
            continue
    pytest.skip("Brave is not installed")


@pytest.fixture
def registered(tmp_path):
    """Puts back what was registered before. If an earlier run was cut off, that is its own
    folder, so the user's file counts first."""
    own = app_home() / "browser" / "host.json"
    before = str(own) if own.is_file() else register._registered()
    register.register(tmp_path / "relay")
    yield
    register.unregister(tmp_path / "relay")
    if before:
        winreg.SetValue(winreg.HKEY_CURRENT_USER, register.KEY, winreg.REG_SZ, before)


@pytest.fixture
async def web(tmp_path, registered):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    server.seen, server.posted, server.stop = [], [], threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()

    # The question for access to all sites cannot be answered without a window.
    extension = tmp_path / "extension"
    shutil.copytree(register.EXTENSION, extension)
    manifest = json.loads((extension / "manifest.json").read_text("utf-8"))
    manifest["host_permissions"] = manifest.pop("optional_host_permissions")
    (extension / "manifest.json").write_text(json.dumps(manifest), "utf-8")

    db = Database(tmp_path / "test.db")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) "
            "VALUES ('c', 'x', '2026', '2026')"
        )
    link = BrowserLink(tmp_path / "browser.json")
    link.set_up = True
    brave = subprocess.Popen(  # noqa: ASYNC220
        [
            _brave(),
            "--headless=new",
            f"--user-data-dir={tmp_path / 'profile'}",
            "--no-first-run",
            "--no-default-browser-check",
            f"--load-extension={extension}",
            "--remote-debugging-port=0",
            f"--host-resolver-rules=MAP *.example.com 127.0.0.1:{server.server_port}",
            "about:blank",
        ],
        env=os.environ | {"PAI_DATA_DIR": str(tmp_path)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        await asyncio.sleep(1.5)
        await link.start()  # after the browser, so the relay has to wait for the app
        await asyncio.wait_for(link._connected.wait(), 20)
        settings = Settings(tools=ToolSettings(folders=[], level="everyday"))
        setup = Setup(ToolService(db, lambda: settings, None, link), None, [])
        setup.link, setup.server, setup.settings = link, server, settings
        setup.profile = tmp_path / "profile"
        yield setup
    finally:
        for process in [*psutil.Process(brave.pid).children(recursive=True), brave]:
            process.kill()
        brave.wait()
        await link.stop()
        server.stop.set()
        server.shutdown()
        db.close()


async def test_reading_real_pages(web):
    web.answers.append("decline")  # opening the shop asks nothing
    reply = web.reply()
    result = await reply.call("open_page", {"address": f"http://{SHOP}/"})
    text = result.text
    assert result.ok, text
    for line in ["# Welcome & hello", "- First", "Tea | 3 EUR |", "  line two", "In the shadow",
                 "Came later", "Own frame", " button: Buy now]", " list: Size, contains “Large”]",
                 " checkbox: Gift, on]", "contains “Anna”",
                 "were not read: evil.example.com"]:  # fmt: skip
        assert line in text, f"{line}\n{text}"
    assert "Some bold text with [" in text and ": a link] inside." in text
    assert ": Win a prize → evil.example.com]" in text
    assert text.index("Menu entry") > text.index("Came later")
    for secret in ["HIDDEN", "SECRET", "FOREIGN"]:
        assert secret not in text, text

    # The visible text is harmless, the one for screen readers and the address are not.
    number = text.split(": Read more]")[0].rsplit("[", 1)[1]
    assert not (await reply.call("open_page", {"address": number})).ok
    assert "can have consequences" in web.questions[-1]["summary"]
    assert "Confirm order" in web.questions[-1]["detail"]
    assert f"{SHOP}/confirm/9" not in web.server.seen

    number = text.split(": a link]")[0].rsplit("[", 1)[1]
    item = await reply.call("open_page", {"address": number})
    assert "Item seven" in item.text and f"{SHOP}/item?id=7" in web.server.seen


async def test_pages_that_are_hard_to_read(web):
    """In a background tab nothing moves, and one picture never arrives."""
    web.answers += ["allow"]
    reply = web.reply()
    before = asyncio.get_running_loop().time()
    text = (await reply.call("open_page", {"address": f"http://{SHOP}/hard"})).text
    assert asyncio.get_running_loop().time() - before < 12
    for line in ["Fades in", "Fades on scrolling", "Without a box", "In a slot", "mc^2", "H_2",
                 "Tea | 3 EUR |", "By Anna"]:  # fmt: skip
        assert line in text, f"{line}\n{text}"
    assert text.index("Site footer") > text.index("(menus and footer:)") > text.index("By Anna")
    alone = await reply.call("open_page", {"address": f"http://{SHOP}/isolated"})
    assert "Isolated text" in alone.text, alone.text


async def test_forwarding_tabs_and_long_pages(web):
    confirm_all(web.settings)
    web.answers += ["allow", "decline"]
    reply = web.reply()
    forwarded = await reply.call("open_page", {"address": f"http://{SHOP}/forward"})
    assert "led to evil.example.com" in forwarded.text and "Evil text" not in forwarded.text
    tab = forwarded.text.split("tab ")[1].split(".")[0]
    assert not (await reply.call("read_page", {"tab": tab})).ok
    assert "Read evil.example.com" in web.questions[-1]["summary"]

    long = await reply.call("open_page", {"address": f"http://{SHOP}/long"})
    assert "Paragraph 0 " in long.text and "extremely long" in long.text
    found = await reply.call("read_page", {"tab": SHOP, "contains": "Paragraph 2999 "})
    assert "Paragraph 2999 " in found.text

    for _ in range(6):  # the assistant's old tabs are closed
        assert (await reply.call("open_page", {"address": f"http://{SHOP}/frame"})).ok
    tabs = await web.link.call("tabs")
    assert sum(tab["own"] for tab in tabs) == 5
    shown = await reply.call("open_page", {"address": f"http://{SHOP}/", "show": True})
    assert shown.ok and (await web.link.call("current"))["site"] == SHOP
    assert not (await web.link.call("current"))["own"]
    missing = await reply.call("open_page", {"address": "http://shop.example.com:9/"})
    assert not missing.ok


async def test_research_reads_several_pages_at_once(web):
    """Also with one that is not there. Each is a source for a report."""
    web.answers += ["allow"]
    reply = web.reply()
    pages = [f"http://{SHOP}/item?id=7", f"http://{EVIL}/x", "http://shop.example.com:9/"]
    result = await reply.call("read_together", {"addresses": pages})
    assert result.ok, result.text
    assert "Item seven" in result.text and "Evil text" in result.text
    assert [url for url, _ in reply._service.sources["c"]] == pages[:2]
    assert not any(tab["active"] and tab["own"] for tab in await web.link.call("tabs"))


async def test_showing_a_tab_in_another_window(web, monkeypatch):
    """Without a window nothing comes to the front, so only the browser's side is real here."""
    monkeypatch.setattr(windows, "on_desktop", list)
    first = await web.link.call("open", url=f"http://{SHOP}/item?id=7", show=True)
    second = await web.link.call("open", url=f"http://{SHOP}/frame", show=False)
    port = (web.profile / "DevToolsActivePort").read_text("utf-8").split()
    given = {"url": f"http://{SHOP}/isolated", "newWindow": True}
    async with websockets.connect(f"ws://127.0.0.1:{port[0]}{port[1]}") as socket:
        await socket.send(json.dumps({"id": 1, "method": "Target.createTarget", "params": given}))
        await asyncio.wait_for(socket.recv(), 5)
    await asyncio.sleep(1)
    tabs = {tab["id"]: tab for tab in await web.link.call("tabs")}
    other = next(tab for tab in tabs.values() if tab["url"].endswith("/isolated"))
    assert other["window"]["id"] != tabs[first["id"]]["window"]["id"]
    assert tabs[second["id"]]["own"] and not tabs[second["id"]]["active"]
    assert other["window"]["width"] > 0 and other["window"]["minimized"] is False
    confirm_important(web.settings)
    result = await web.reply().call("show_tab", {"tab": str(second["id"])})
    assert result.ok and "did not bring" in result.text, result.text
    after = {tab["id"]: tab for tab in await web.link.call("tabs")}
    assert after[second["id"]]["active"] and not after[first["id"]]["active"]
    assert not after[second["id"]]["own"] and after[other["id"]]["active"]
    fronts = {tab["window"]["id"] for tab in after.values() if tab["window"]["front"]}
    # Without a real window the browser never gets the focus, so which one it is is not certain.
    assert len(fronts) == 1
    assert not (await web.reply().call("show_tab", {"tab": "987654"})).ok


async def test_the_app_can_be_restarted_while_the_browser_stays_open(web, tmp_path):
    await web.link.stop()
    again = BrowserLink(tmp_path / "browser.json")
    again.set_up = True
    await again.start()
    try:
        await asyncio.wait_for(again._connected.wait(), 20)
        assert await again.call("tabs")
    finally:
        await again.stop()


async def developer_mode(profile):
    """As in the user's browser: an extension from a folder only comes back with it."""
    port = (profile / "DevToolsActivePort").read_text("utf-8").split()[0]
    ask = urllib.request.Request(
        f"http://127.0.0.1:{port}/json/new?chrome://extensions", method="PUT"
    )
    with await asyncio.to_thread(urllib.request.urlopen, ask, timeout=5) as answer:
        page = json.load(answer)["webSocketDebuggerUrl"]
    await asyncio.sleep(1.5)
    turn_on = "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode: true})"
    given = {"expression": f"{turn_on}.then(() => 'on')", "awaitPromise": True}
    async with websockets.connect(page) as socket:
        await socket.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": given}))
        said = json.loads(await asyncio.wait_for(socket.recv(), 5))
    assert said["result"]["result"].get("value") == "on", said


async def test_the_extension_loads_its_new_version_by_itself(web, tmp_path, monkeypatch):
    await developer_mode(tmp_path / "profile")
    before = web.link.state["version"]
    file = tmp_path / "extension" / "manifest.json"
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | {"version": "9.9.9"}), "utf-8")
    monkeypatch.setattr("app.browser.link.extension_version", lambda: "9.9.9")
    await web.link.stop()
    again = BrowserLink(tmp_path / "browser.json")
    again.set_up = True
    await again.start()
    try:
        await asyncio.wait_for(again._connected.wait(), 25)
        assert before != "9.9.9" and again.state["version"] == "9.9.9"
        opened = await again.call("open", url=f"http://{SHOP}/item?id=7", show=False)
        page = await again.call("read", tab=opened["id"], sites=[SHOP], first=1)
        assert "Item seven" in str(page["frames"])
    finally:
        await again.stop()


async def using(web, path, said=""):
    web.settings.tools.level = "full"
    with web.service.db.transaction() as conn:
        conn.execute("DELETE FROM messages")
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, content, status, created_at, "
            "position) VALUES ('q', 'c', 'user', ?, 'complete', '2026', 0)",
            (said,),
        )
    reply = web.reply()
    page = await reply.call("open_page", {"address": f"http://{SHOP}/{path}"})
    assert page.ok, page.text

    def number(kind, name):
        shapes = [rf"\[(\d+) {kind}: {name}", rf"\[(\d+): {name}", rf"\[(\d+) item\] {name}"]
        found = next(filter(None, (re.search(shape, page.text) for shape in shapes)), None)
        assert found, page.text
        return int(found[1])

    async def click(name, kind="button"):
        given = {"label": name, "number": number(kind, name)}
        return await reply.call("click_in_page", given)

    async def fill(*fields, **more):
        given = [{"number": number(kind, name), "value": value} for kind, name, value in fields]
        return await reply.call("fill_in_page", {"fields": given, **more})

    return reply, page, click, fill


async def test_a_real_form_is_filled_in_and_sent(web):
    _, page, click, fill = await using(web, "form", "register me as Anna")
    assert "Password, only for the user" in page.text
    result = await fill(
        ("field", "Name", "Anna"), ("list", "Size", "Large"), ("checkbox", "Gift", "on"),
        ("radio", "Pickup", "on"), ("editor", "Notes", "Line one\nLine two"),
    )  # fmt: skip
    assert result.ok and "not exactly" not in result.text, result.text
    await asyncio.sleep(0.2)  # a framework would put the old value back now
    assert not web.questions
    web.answers.append("allow")
    sent = await click("Register")
    assert "Thank you, Anna" in sent.text, sent.text
    ((path, body),) = web.server.posted
    assert path == "/sent"
    for part in ["name=Anna", "size=Large", "gift=on", "way=pickup", "Line+one", "pw=&"]:
        assert part in body, body
    assert len(web.questions) == 1


async def test_buttons_without_a_name_are_guessed_and_clicked(web):
    """As in the chat of Claude Design: nothing but drawings."""
    reply, page, click, _ = await using(web, "design")
    for told in (
        "Send? (icon without a name, beside the text box “Describe your design”)",
        "Stop? (icon without a name, beside the text box “Follow up”)",
        "Attach? (icon without a name,",
    ):
        assert told in page.text, page.text
    assert page.text.count("Send?") == 1 and "button: (icon without a name" in page.text

    def number(word):
        return int(re.search(rf"\[(\d+) button: {re.escape(word)}", page.text)[1])

    web.answers += ["allow", "allow", "allow"]
    for word, pressed in (("Send?", "b3"), ("Stop?", "b4"), ("(icon", "b2")):
        label = word.strip("?(")
        result = await reply.call("click_in_page", {"label": label, "number": number(word)})
        assert result.ok and f"pressed {pressed}" in result.text, result.text


async def test_editors_tiles_and_new_tabs(web):
    reply, _, click, fill = await using(web, "form")
    rich = await fill(("editor", "Rich", "Hello there"))
    assert "“Rich” is filled in" in rich.text and "typed insertText" in rich.text, rich.text
    kept = await fill(("editor", "Rich", "First. "), keep=True)
    assert "“Rich” is filled in" in kept.text, kept.text
    assert "tile pressed" in (await click("Open the big tile", "item")).text
    assert "more shown" in (await click("Show more")).text
    web.answers.append("allow")
    pressed = await click("Send message")  # its only name is in the drawing
    assert "icon pressed" in pressed.text, pressed.text
    assert len(web.questions) == 1
    web.questions.clear()
    web.answers.append("allow")
    asked = await fill(("editor", "Write your prompt", "Move the text"), send=True)
    assert "Sent with Enter" in asked.text and "asked Move the text" in asked.text, asked.text
    assert len(web.questions) == 1 and "Move the text" in web.questions[0]["detail"]
    web.answers.append("allow")
    later = await fill(("editor", "Ask slowly", "Front view"), send=True)
    assert "Answer only “Sent.”" in later.text and "later Front view" in later.text, later.text
    web.answers.append("allow")
    refused = await fill(("editor", "Stubborn", "Hello"), send=True)
    assert "did not take the text" in refused.text and "sent nothing" not in refused.text
    web.answers.append("allow")
    ignored = await fill(("editor", "Rich", "Hello"), send=True)
    assert "was not sent" in ignored.text, ignored.text
    opened = await click("New tab", "link")
    assert opened.ok, opened.text
    assert f"{SHOP}/item?id=7" in web.server.seen, opened.text
    wrong = await fill(("list", "Size", "Huge"))
    assert not wrong.ok and "Small, Large" in wrong.text


async def test_mail_payment_and_deleting_in_a_real_page(web):
    _, _, click, _ = await using(web, "mail", "what does it say?")
    for label in ("Send", "Yes"):  # one sends, the other deletes
        assert "declined" in (await click(label)).text
        assert label in web.questions[-1]["summary"]
    assert len(web.questions) == 2

    _, _, click, _ = await using(web, "mail", "send it to Priya")
    web.answers += ["allow", "allow"]
    assert "SENT" in (await click("Send")).text
    assert "DELETED" in (await click("Yes")).text

    web.answers.append("allow")  # an address that may already do something
    _, _, click, _ = await using(web, "pay", "yes, pay it")
    paid = await click("Continue")
    assert not paid.ok and "for the user" in paid.text and not web.server.posted

    web.settings.tools.level = "everyday"
    reply = web.reply()
    page = await reply.call("open_page", {"address": f"http://{SHOP}/mail"})
    number = int(re.search(r"\[(\d+) button: Send", page.text)[1])
    await reply.call("click_in_page", {"label": "Send", "number": number})
    shown = web.questions[-1]
    assert "priya@example.com" in shown["detail"] and "I am late" in shown["detail"], shown


async def test_searching_scrolling_and_going_back(web):
    reply, _, _, fill = await using(web, "find")
    found = await fill(("field", "Search", "green tea"), search=True)
    assert "Two kinds of green tea" in found.text, found.text
    tab = int(re.search(r"Tab (\d+)", found.text)[1])
    back = await reply.call("move_in_page", {"tab": tab, "to": "back"})
    assert back.ok and "Search" in back.text, back.text
    first = await reply.call("move_in_page", {"tab": tab, "to": "back"})
    assert not first.ok and "no earlier page" in first.text, first.text

    reply, page, _, _ = await using(web, "feed")
    assert "Entry 39" in page.text and "Entry 45" not in page.text
    tab = int(re.search(r"Tab (\d+)", page.text)[1])
    down = await reply.call("move_in_page", {"tab": tab, "to": "down"})
    assert "Entry 45" in down.text, down.text


async def test_a_code_goes_from_the_mail_into_the_page(web, monkeypatch):
    monkeypatch.setattr(codes, "INBOXES", {MAILS: f"http://{MAILS}/inbox"})
    monkeypatch.setattr(codes, "GMAIL", MAILS)
    monkeypatch.setattr(codes, "WAIT_SECONDS", 0.2)

    async def enter(path):
        reply, *_ = await using(web, path, "enter the code from my mail")
        site = await web.link.call("tabs")
        tab = next(each["id"] for each in site if each["url"].endswith(path))
        return reply, tab, await reply.call("enter_code", {"tab": str(tab)})

    reply, tab, done = await enter("code")
    assert done.ok and "The code is in on shop.example.com" in done.text, done.text
    assert not web.questions
    page = await reply.call("read_page", {"tab": str(tab)})
    assert "Verification code, only for the user" in page.text, page.text
    assert "482" not in done.text + page.text
    found = await web.link.call("code", tab=tab, sites=[SHOP], value="482913")
    assert found == {"done": True, "kept": True}

    _, tab, done = await enter("boxes")
    assert done.ok, done.text
    titles = {each["id"]: each["title"] for each in await web.link.call("tabs")}
    assert titles[tab] == "typed 6"
    wrong = await web.link.call("code", tab=tab, sites=[SHOP], value="1234")
    assert wrong == {"boxes": 6, "wrong": True}

    for path, why in (("bank", "only the user types it"), ("nothing", "no field for a code")):
        _, _, done = await enter(path)
        assert not done.ok and why in done.text, done.text


def test_no_relay_is_left(tmp_path_factory):
    folder = str(tmp_path_factory.getbasetemp())
    left = [p for p in psutil.process_iter(["exe"]) if folder in str(p.info["exe"] or "")]
    assert not left and Path(folder).exists()
