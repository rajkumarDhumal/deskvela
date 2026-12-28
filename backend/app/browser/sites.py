"""Which web addresses may be used, and what can be told from an address alone."""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, unquote, urldefrag, urljoin, urlsplit, urlunsplit

_LOCAL_ENDINGS = ("localhost", "local", "internal", "lan", "home", "intranet", "arpa", "corp")
# Sign-in and password pages. An address with "/" also covers everything below it.
_NEVER = (
    "accounts.google.com", "myaccount.google.com", "passwords.google.com",
    "login.microsoftonline.com", "login.live.com", "account.live.com", "account.microsoft.com",
    "mysignins.microsoft.com", "appleid.apple.com", "account.apple.com", "idmsa.apple.com",
    "github.com/settings", "github.com/login", "github.com/sessions", "accountscenter.facebook.com",
    "accountscenter.instagram.com", "auth.openai.com", "1password.com", "1password.eu",
    "bitwarden.com", "bitwarden.eu", "lastpass.com", "dashlane.com", "pass.proton.me",
    "account.proton.me", "keepersecurity.com", "keepersecurity.eu", "nordpass.com", "roboform.com",
)  # fmt: skip
# Never part of "allow all reading", because the user is probably signed in and the content private.
# The list cannot be complete, which is why sites the user has open are left out as well.
_PRIVATE = (
    "google.com", "outlook.com",
    "outlook.live.com", "outlook.office.com", "outlook.office365.com", "office.com",
    "sharepoint.com", "onedrive.live.com", "1drv.ms", "teams.microsoft.com", "teams.live.com",
    "icloud.com", "proton.me", "zoho.com", "dropbox.com", "box.com", "notion.so", "notion.com",
    "web.whatsapp.com", "web.telegram.org", "messenger.com", "facebook.com", "instagram.com",
    "linkedin.com", "discord.com", "slack.com", "paypal.com", "wise.com", "stripe.com",
    "chatgpt.com", "claude.ai",
)  # fmt: skip
# Parts of Google that show the same to everybody. All others belong to an account.
_PUBLIC_GOOGLE = (
    "cloud",
    "developers",
    "support",
    "news",
    "scholar",
    "translate",
    "blog",
    "policies",
)
_PRIVATE_WORDS = re.compile(
    r"^(web)?mail\d*$|^inbox$|^my$|^myaccount$|^accounts?$|^login$|^signin$|^auth$|^sso$|^portal$|"
    r"^dashboard$|^admin$|^billing$|^pay$|^wallet$|bank"
)
_SEARCH_SITES = ("search.brave.com", "google.com", "bing.com", "duckduckgo.com", "startpage.com",
                 "ecosia.org", "search.yahoo.com", "google.co.in")  # fmt: skip
_SEARCH_PATH = re.compile(r"/(search|html|lite|sp/search|do/search)?/?$")
_SEARCH_NAMES = {"q", "query", "search", "search_query", "s", "k", "p", "text", "hl", "lang",
                 "page", "start", "source", "sort"}  # fmt: skip
# Opening such an address may do something at once. Only complete parts of the address count, so
# that an article such as /court-approves-plan is not meant.
_CONSEQUENCES = {
    "confirm", "accept", "approve", "verify", "cancel", "delete", "remove", "unsubscribe",
    "optout", "logout", "signout", "logoff", "submit", "formresponse", "activate", "revoke",
    "authorize", "checkout", "pay", "buy",
}  # fmt: skip
_CONSEQUENCE_LABEL = re.compile(
    r"\b(confirm|accept|approve|verify|cancel|delete|remove|unsubscribe|opt.?out|"
    r"(log|sign).?(out|off)|activate|revoke|authori[sz]e|pay|buy|download)\b",
    re.IGNORECASE,
)
_DOWNLOADS = re.compile(
    r"\.(exe|msi|msix|zip|rar|7z|gz|tar|iso|dmg|apk|jar|bat|cmd|ps1|vbs|scr|docx?|xlsx?|pptx?|"
    r"csv|torrent|bin)$",
    re.IGNORECASE,
)
_ADDRESS_INSIDE = re.compile(r"//+([^/?#&\s]*)|https?:(?!//)", re.IGNORECASE)
_ASCII = "!$%&'()*+,-./:;=?@[]_|~"  # stays as it is. Letters and digits always do


class AddressError(ValueError):
    """A problem to report to the model and the user as it is."""


@dataclass(frozen=True)
class Address:
    url: str
    host: str  # as the browser contacts it, in ASCII
    site: str  # what the user allows: the host without "www.", with the port if it has one

    @property
    def is_front_page(self) -> bool:
        parts = urlsplit(self.url)
        return parts.path in ("", "/") and not parts.query and not parts.fragment

    @property
    def document(self) -> str:
        """The part of the address that the server gets."""
        return urldefrag(self.url)[0]

    @property
    def rest(self) -> str:
        """Everything after the host."""
        return self.url.split("/", 3)[3]


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_global
    except ValueError:
        return False


def _belongs(host: str, names: tuple[str, ...]) -> bool:
    return any(host == name or host.endswith(f".{name}") for name in names)


def parse(text: str) -> Address:
    """Raises AddressError for everything that is not an ordinary public web page. The browser gets
    the address that is put together here, so both understand the same."""
    text = text.strip()
    if "://" not in text and not re.match(r"[a-z][a-z0-9+-]*:(?!\d)", text, re.IGNORECASE):
        text = f"https://{text}"
    problem = AddressError("This is not a complete web address, such as https://example.com/page.")
    if re.search(r"[\s\\\x00-\x1f\x7f]", text):
        raise problem
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").rstrip("."), parts.port
        if not host.isascii():
            host = host.encode("idna").decode()
    except (ValueError, UnicodeError):
        raise problem from None
    if parts.scheme not in ("http", "https"):
        raise AddressError("Only web pages can be opened, with https:// or http://.")
    if "@" in parts.netloc:
        raise AddressError("Addresses with a user name in them are not opened.")
    literal = ":" in host or re.fullmatch(r"\d+|0x[0-9a-f]*", host.rsplit(".", 1)[-1])
    if literal:
        allowed = _is_public(host)
    else:
        if not re.fullmatch(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*", host):
            raise problem
        allowed = "." in host and host.rsplit(".", 1)[-1] not in _LOCAL_ENDINGS
    if not allowed:
        raise AddressError("Addresses on this laptop or the home network are never used.")
    if port == (443 if parts.scheme == "https" else 80):
        port = None
    where = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    # What is not plain text is written as the browser sends it, so nothing can hide in it.
    path = re.sub(r"%2e", ".", quote(parts.path, _ASCII), flags=re.IGNORECASE)
    path = urlsplit(urljoin("https://x/", re.sub(r"^/+", "/", path))).path or "/"
    query, fragment = quote(parts.query, _ASCII), quote(parts.fragment, _ASCII)
    url = urlunsplit((parts.scheme, where, path, query, fragment))
    site = where.removeprefix("www.")
    path = f"{site}{unquote(path).lower()}/"
    if _belongs(host, _NEVER) or any(
        "/" in name and path.startswith(f"{name}/") for name in _NEVER
    ):
        raise AddressError("Sign-in, account security and password pages are only for the user.")
    return Address(url, host, site)


def leads_home(host: str) -> bool:
    """Whether a public name points to this laptop or the home network. Asking this already
    contacts servers on the internet, so only after the user allowed the site."""
    try:
        found = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return False  # the browser will say what is wrong
    return any(not _is_public(str(entry[4][0])) for entry in found)


def is_search(address: Address) -> bool:
    """A page with results. Other pages of the same company can show the user's account."""
    path = urlsplit(address.url).path
    return address.site in _SEARCH_SITES and bool(_SEARCH_PATH.match(path))


def is_private(site: str) -> bool:
    host = site.split(":")[0]
    if host in (f"{name}.google.com" for name in _PUBLIC_GOOGLE):
        return False
    return _belongs(host, _PRIVATE) or any(map(_PRIVATE_WORDS.search, host.split(".")))


def is_plain_search(address: Address) -> bool:
    names = [name for name, _ in parse_qsl(urlsplit(address.url).query, keep_blank_values=True)]
    return all(name.lower() in _SEARCH_NAMES for name in names)


def _words(address: Address) -> set[str]:
    parts = urlsplit(address.url)
    found = [*parts.path.split("/"), *re.split(r"[/?&=]", parts.fragment)]
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        found += [name, value]
    return {re.sub(r"[-_ ]", "", re.sub(r"\.\w+$", "", unquote(word))).lower() for word in found}


def has_consequences(address: Address, labels: tuple[str, ...] = ()) -> bool:
    """`labels` are the texts of the link. Long ones are headlines and say nothing."""
    if _words(address) & _CONSEQUENCES:
        return True
    return any(len(label.split()) <= 4 and _CONSEQUENCE_LABEL.search(label) for label in labels)


def names_deleting(address: Address) -> bool:
    return bool(_words(address) & {"delete", "remove", "trash", "destroy", "purge"})


def is_download(address: Address) -> bool:
    return bool(_DOWNLOADS.search(urlsplit(address.url).path))


def sites_inside(address: Address) -> list[str]:
    """Other sites named in an address. The page may forward to them, with all that is in it."""
    text = address.rest
    for _ in range(3):
        text = unquote(text)
    found = []
    for match in _ADDRESS_INSIDE.finditer(text.replace("\\", "/")):
        host = (match[1] or "").rsplit("@", 1)[-1].lower().removeprefix("www.")
        plain = re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?", host)
        found.append(host if plain else "another site")
    return [host for host in dict.fromkeys(found) if host != address.site]
