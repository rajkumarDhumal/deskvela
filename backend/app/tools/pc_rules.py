"""The fixed rules for controlling the laptop: what happens without a question, and what never does.

Every function returns why the user has to be asked, or "" if nothing speaks against doing it at
once. Only what is known to be harmless and easy to undo gets "". What is not recognised gets a
reason too, so it asks at the level "everyday". A reason that is `Important` asks at every level.
No rule looks at what a model says about its own step. A saved preference uses the same tools, so
the same rules decide each time it runs.

Without a question: opening programs, games, folders and files that cannot run code; arranging
windows; sound, media, brightness and screens; dark mode, Bluetooth on, and opening a settings page.
Always with one: see the functions, and everything in other tools.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from app.browser.session import WebSession
from app.browser.sites import (
    Address,
    AddressError,
    has_consequences,
    is_download,
    is_plain_search,
    is_search,
    parse,
)
from app.desktop.programs import Program, is_console
from app.desktop.uia import EDITABLE, Node

# Programs that carry out what is in a file, or in what they are started with.
_RUNNERS = {
    "cmd", "powershell", "pwsh", "powershell_ise", "wt", "windowsterminal", "conhost",
    "openconsole", "bash", "git-bash", "git-cmd", "sh", "mintty", "wsl", "wslg", "ubuntu",
    "alacritty", "wezterm-gui", "wscript", "cscript", "mshta", "rundll32", "regsvr32", "msiexec",
    "installutil", "msbuild", "regedit", "reg", "mmc", "schtasks", "python", "pythonw", "py", "pyw",
    "node", "deno", "bun", "java", "javaw", "perl", "ruby", "php", "autohotkey", "autohotkey64",
    "psexec", "rscript", "lua", "tclsh", "wish", "julia", "groovy", "scala", "irb",
}  # fmt: skip
# The same with a version in the name, such as pythonw3.12 and AutoHotkeyUX.
_RUNNER_FAMILIES = re.compile(r"(autohotkey|autoit|python|pythonw|pwsh|powershell|ruby|lua)[\w.-]*")
_RUNNER_NAMES = re.compile(
    r"\b(python|powershell|terminal|command|shell|ubuntu|debian|kali|linux|autohotkey|node)\b",
    re.IGNORECASE,
)
# Files that only show something. Old Office files and those with an "m" can hold macros, web pages
# and shortcuts can start something, and an archive or disk image can hold anything.
_SHOWS_ONLY = {
    "txt", "md", "log", "csv", "tsv", "rtf", "pdf", "docx", "xlsx", "pptx", "odt", "ods", "odp",
    "epub", "json", "yaml", "yml", "srt", "vtt",
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "heic", "ico",
    "mp3", "wav", "flac", "m4a", "aac", "ogg", "opus",
    "mp4", "mkv", "avi", "mov", "webm", "m4v", "mpg", "mpeg",
}  # fmt: skip
# Addresses that start a game which is installed already, and nothing else.
_LAUNCHES = re.compile(
    r"steam://(rungameid|run)/\d+/?|"
    r"com\.epicgames\.launcher://apps/[\w.%-]+\?action=launch(&silent=true)?|"
    r"uplay://launch/\d+(/\d+)?|goggalaxy://openGameView/\d+",
    re.IGNORECASE,
)
# In the name of an entry of the Start menu, or in what it is started with.
_CHANGES_SOMETHING = re.compile(
    r"install|\bunins|set-?up|remove|delete|reset|repair|recover|restore|\bclean|\bformat|"
    r"defrag|\bupdate|upgrade|reload|migrat|erase|wipe|\bfactory\b|diagnos|bcdedit|"
    r"^/x\b|^/i\b|shut ?down|restart|reboot|sign ?out|log ?off",
    re.IGNORECASE,
)


_STARTS_ANOTHER = re.compile(r"--processStart \"?[\w .-]+\.exe\"?", re.IGNORECASE)

ADDRESS_CARRIES = "The address could carry something private."


class Important(str):
    """Why something is asked at the level "full" too."""


# Files that install something, or change Windows, when they are opened.
_INSTALLS = {"msi", "msix", "msixbundle", "appx", "appxbundle", "appinstaller", "msp", "msu", "exe",
             "com", "scr", "reg", "inf", "bat", "cmd", "ps1", "vbs", "js", "hta",
             "jar"}  # fmt: skip


def runs_code(exe: str) -> bool:
    stem = Path(exe).stem.lower()
    return stem in _RUNNERS or bool(_RUNNER_FAMILIES.fullmatch(stem)) or is_console(exe)


def runs_files(program: Program) -> bool:
    """Whether a program may carry out what is in a file that it gets."""
    if program.packaged:  # its path is not known
        return bool(_RUNNER_NAMES.search(program.name))
    return runs_code(program.exe)


def why_ask_before_program(program: Program) -> str:
    # The launcher of a game vouches for what it starts, however the game is called.
    if _LAUNCHES.fullmatch(program.target):
        return ""
    if "://" in program.target:
        try:  # a link that was installed with a program, such as its help
            harmless = not has_consequences(address := parse(program.target))
        except AddressError:
            harmless = False
        if harmless and not is_download(address):
            return ""
        return "This entry opens an address, and it is not known what that does."
    if program.exe:
        path = Path(program.exe)
        if path.is_dir() or path.suffix.removeprefix(".") in _SHOWS_ONLY:
            return ""
        if path.suffix != ".exe":
            return "This entry runs a script or a tool of Windows instead of a normal program."
        if path.stem == "update" and _STARTS_ANOTHER.fullmatch(program.arguments):
            return ""  # how Discord and many others start
        if program.arguments and runs_code(program.exe):
            return "This entry runs commands."
    elif not program.target.startswith("shell:AppsFolder\\"):
        return "It is not known what this entry starts."
    texts = (program.name, Path(program.exe).stem, program.arguments)
    if any(map(_CHANGES_SOMETHING.search, texts)):
        return Important("This entry may install, remove, repair or reset something.")
    return ""


def why_ask_before_file(path: Path, opener: str) -> str:
    """`opener` is the path of the program that opens it."""
    if path.is_dir():  # one with an id of Windows in its name opens something else
        return "This is a special folder of Windows." if "{" in path.name else ""
    if path.suffix.lower().removeprefix(".") in _INSTALLS:
        return Important("Opening this runs it, and it can install or change something.")
    if path.suffix.lower().removeprefix(".") not in _SHOWS_ONLY:
        return "Files of this type can run code, or it is not known what opening them does."
    if any(path.with_name(path.name + end).exists() for end in (".exe", ".com", ".bat", ".cmd")):
        return "There is a program with the same name next to it."
    if runs_code(opener):
        return "This laptop opens such files with a program that can run them."
    return ""


def is_named(text: str, address: Address) -> bool:
    """Whether the user asked for this site by its name, as in "open YouTube"."""
    parts = address.site.split(":")[0].split(".")
    if len(parts) < 2:
        return False
    name = parts[-3] if len(parts) > 2 and len(parts[-2]) <= 3 else parts[-2]  # bbc.co.uk
    words = re.findall(r"[^\W_]+", text.casefold())
    said = "".join(words)
    # The other parts could carry something: my-secret.example.com.
    others = [part for part in parts[:-1] if part != name]
    return len(name) > 2 and name in said and all(p in words or p in ("co", "com") for p in others)


# In any part of an address, also in names such as sendMessage and delete-account.
_DOES_SOMETHING = re.compile(
    r"\b(send|publish|post|submit|confirm|accept|approve|verify|cancel|delete|remove|unsubscribe|"
    r"subscribe|transfer|purchase|order|checkout|pay|buy|join|install|logout|signout|activate|"
    r"revoke|authorize|reset|invite|vote|donate|webhooks?)\b"
)
_PAGES = {"html", "htm", "xhtml", "shtml", "php", "asp", "aspx", "jsp", "jspx", "cfm", "do"}


def _split_words(address: Address) -> str:
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", unquote(address.rest))
    return re.sub(r"[\W_]+", " ", text).lower()


def _is_file(address: Address) -> bool:
    end = re.search(r"\.([a-z][a-z0-9]{0,11})$", urlsplit(address.url).path.lower())
    return bool(end) and end[1] not in _PAGES


def looks_like_file(name: str) -> bool:
    """Endings of files that are endings of websites too, such as report.zip."""
    end = name.rsplit(".", 1)[-1].strip().lower()
    return "." in name and (end in _SHOWS_ONLY or end in _FILE_ENDINGS)


_FILE_ENDINGS = {
    "zip",
    "exe",
    "msi",
    "bat",
    "cmd",
    "docm",
    "xlsm",
    "doc",
    "xls",
    "ppt",
    "js",
    "iso",
}


def why_ask_before_website(web: WebSession, address: Address) -> str:
    if has_consequences(address) or _DOES_SOMETHING.search(_split_words(address)):
        return Important("Opening it may already send, confirm, change or delete something.")
    if is_download(address) or _is_file(address):
        return "This may download a file."
    if web.user_wrote(address) or (address.is_front_page and is_named(web.user_text(), address)):
        return ""
    if is_search(address) and is_plain_search(address):
        return ""
    if sources := web.sources():
        return Important(
            f"This conversation has read {', '.join(sorted(sources))}. The assistant wrote this "
            "address, and it can carry some of that."
        )
    parts = urlsplit(address.url)
    if parts.query or parts.fragment or len(parts.path) > 80:
        return "The assistant wrote this address, and it carries more than the name of a page."
    return ""


# Closing ------------------------------------------------------------------------------------------

_UNSAVED = re.compile(
    r"^\s*[*•●]|[*•●]\s*$|[*•●]\s+[-–—]|\b(unsaved|not saved|modified|edited)\b", re.IGNORECASE
)
_MAKES_SOMETHING = re.compile(
    r"\b(save|undo|redo|record(ing)?|stop|leave|hang up|end (call|meeting)|send|post|submit|upload|"
    r"download(s|ing)?|disconnect|end|render|export|publish|pause|cancel|transfer|install(ing)?|insert)\b",
    re.IGNORECASE,
)
_FRAME = {"minimize", "maximize", "close", "restore", "restore down", "system", ""}


def names_of_controls(nodes: list[Node]) -> list[str]:
    return [n.name for n in nodes if n.clickable and n.name.strip().lower() not in _FRAME]


def why_ask_before_closing(title: str, nodes: list[Node], complete: bool, english: bool) -> str:
    """Whether a window certainly holds no work. It is only looked at here, nothing of it is sent
    anywhere. The program itself is asked to close too, so it can still offer to save."""
    names = names_of_controls(nodes)
    if _UNSAVED.search(title):
        return Important("It seems to hold something that is not saved.")
    if not complete or len(names) < 4 or not english:
        return "This app cannot tell whether something in it is not saved."
    if any(n.kind in EDITABLE and not n.read_only and (n.value.strip() or n.cut) for n in nodes):
        return Important("There is text in it that may not be saved.")
    if any(_MAKES_SOMETHING.search(name) for name in names if len(name) < 40):
        return Important("Something in it may be unfinished or not saved.")
    return ""


# Settings and commands ----------------------------------------------------------------------------


def why_ask_before_switch(name: Literal["dark_mode", "bluetooth", "wifi"], on: bool) -> str:
    if name == "dark_mode" or (name == "bluetooth" and on):
        return ""
    if name == "bluetooth":
        return Important("Headphones, a mouse or a keyboard that use Bluetooth stop working.")
    return Important("This changes the internet connection.")


# Words on a button, or in the question of a dialog. Of other languages only the usual ones.
DELETES = re.compile(
    r"\b(delet(e[sd]?|ing|ion)|remov(e[sd]?|ing)|eras(e[sd]?|ing)|wip(e[sd]?|ing)|shred|trash|purge|"
    r"empty (the |this )?(recycle|bin|trash|folder|spam|junk)|clean ?up|(disk|quick) format|"
    r"format (the |this )?(disk|drive|volume|partition|card|usb)|reset (this |your )?pc|"
    r"factory reset|(move|send) to (the )?(recycle )?bin|löschen|entfernen|supprimer|effacer|"
    r"eliminar|borrar|excluir|apagar|elimina|verwijderen|usuń)\b|"
    r"удалить|हटाएं|हटाएँ|मिटाएं|删除|刪除|削除|삭제",
    re.IGNORECASE,
)
# The step that pays. Opening a shop's basket or its checkout page is not one.
PAYS = re.compile(
    r"\b(buy|pay|purchase|donate|transfer|bid|send money|order now|"
    r"(place|confirm|complete|finish|submit)\b.{0,20}\b(order|payment|purchase|booking|bid)|"
    r"kaufen|bezahlen|bestellen|acheter|payer|comprar|pagar|acquista|paga)\b|खरीदें|भुगतान",
    re.IGNORECASE,
)
# What a control does if a click on it reaches other people, installs something, gives a
# permission, or cannot be undone.
IMPORTANT = re.compile(
    r"\b(send|resend|submit|post|publish|invite|call|join|withdraw|(un)?subscribe|transfer|"
    r"book now|discard|(don.?t|do not) save|overwrite|replace the|(un|re)?install|"
    r"update|upgrade|reset|sign ?(out|up)|log ?(out|off)|shut ?down|restart|reboot|deactivate|"
    r"(cancel|close|end|stop)\b.{0,20}\b(subscription|account|membership|order|booking|plan)|"
    r"end task|disable|(turn|switch) off|enable (content|macros|editing)|allow|accept|agree|"
    r"approve|grant|unlock|(show|reveal|view|display|unmask)\b.{0,20}\b(password|passcode|pin|key|secret))\b",
    re.IGNORECASE,
)
_DELETING_COMMAND = re.compile(
    r"delet|remove(?!emptyentries)|erase|wipe|shred|purge|unlink|rmtree|rimraf|truncat|recyclebin|"
    r"(send2|sendto)trash|movehere|\bprune\b|\s-sdel\b|cleanmgr|systemreset|/mir\b|"
    r"(?<![-\w])(rm|ri|del|rd|clc|rm(dir)?(sync)?|clear-content|clear-disk|initialize-disk|diskpart|"
    r"format-volume|sdelete|cipher|vssadmin|wbadmin)\b|\bformat(\.com)?\s+\S*[a-z]:|"
    r"\b(cargo|dotnet|mvnw?|gradlew?|make|flutter|npm|yarn|pip|go)\s+(\w+\s+)?-?clean\b|"
    r"\bgit\s.*\b(clean|reset|restore|stash\s+(drop|clear))\b|"
    r"\bgit\s.*\bcheckout\s+(-f|--|\.|\S+\.\w+(\s|$))|\bgit\s.*\bswitch\s.*(-f\b|--force|--discard)|"
    # These hide what a command does.
    r"\b(powershell|pwsh)\b.*\s[-/]e(c|n(c(o(d(ed\w*)?)?)?)?)?\s|frombase64|invoke-expression|\biex\b|"
    r"scriptblock\]?::create|\[char|&\s*\(|\.invoke\b",
    re.IGNORECASE,
)
_COMMIT_TEXT = re.compile(r"(\bgit commit\s(?:-\w+\s+)*?-\w*m\s+)(\"[^\"$`]*\"|'[^']*')")


def may_delete(command: str) -> bool:
    """Whether a command deletes, or hides what it does. A script or program that is started can
    still delete something: nobody can tell from its name."""
    command = _COMMIT_TEXT.sub(r"\1x", command)
    plain_text = re.sub(r"[`^\\\"']", "", command)  # r`m and d^el are still commands
    return any(_DELETING_COMMAND.search(text) for text in (command, plain_text))


# Commands that send something, install or remove programs, change Windows, end programs, replace a
# file without a copy, or run what they downloaded.
_IMPORTANT_COMMAND = re.compile(
    r"\b(winget|choco|scoop|msiexec|dism|pnputil)\b|\b(un|re)?install(-(package|module|script))?\b|"
    r"add-appx|\b(shutdown|logoff|restart-computer|stop-computer|rundll32)\b|"
    r"\brunas\b|\b(set-executionpolicy|reg(\.exe)?|regedit|bcdedit|sc(\.exe)?|netsh|schtasks|"
    r"icacls|takeown|attrib|net1?|wmic|powercfg|setx|wscript|cscript)\s|\bhk(lm|cu|cr|u):|"
    r"mppreference|\b(set|new|start|stop|restart|suspend|disable|enable|register|unregister|rename|"
    r"add|grant|revoke|resize)-(itemproperty|service|scheduled\w*|net\w*|local\w*|acl|computer|"
    r"partition|volume|disk|pnpdevice|wmi\w*|cim\w*|windows\w*)\b|"
    r"\b(stop-process|taskkill|kill|spps)\b|"
    r"send-mailmessage|\b(scp|sftp|ftp|ssh|rsync|telnet)\b|\bgit\s.*\bpush\b|\bgh\s|"
    r"\b(npm|yarn|pnpm|cargo|twine|docker|uv)\s.*\b(publish|upload|push)\b|"
    r"-method\s+[\"']?(post|put|patch|delete)|-(infile|body|form)\b|"
    r"\bcurl\b.*\s(-[a-z]*[dftxo]\b|--(data|form|upload|request|output|remote-name))|"
    r"\bwget\b|-outfile\b|bitstransfer|\bnew-item\b.*\s-force\b|"
    r"\bgit\s.*(\bbranch\s.*-(d|-delete)\b|--(output|global|system)\b)|"
    r"\bipconfig\s+[/-](release|renew)|"
    r"\.(post|put|upload\w*|downloadstring)(async)?\(|"
    r"\b(set-content|out-file|tee-object|export-\w+)\b(?!.*-append)|"
    r"\b(copy-item|move-item|copy|move|cp|mv|xcopy|robocopy)\b|"
    r"\[(system\.)?io\.|(?<![\d>*&=-])>(?!>)(?!\s*(\$null|&|nul\b))",
    re.IGNORECASE,
)


def why_important(command: str) -> str:
    """Why a command is asked at every level, or "". It is found by its words, so a script or
    program that is started can still do more than its name tells."""
    command = _COMMIT_TEXT.sub(r"\1x", command)
    plain_text = re.sub(r"[`^\\\"']", "", command)
    if any(_IMPORTANT_COMMAND.search(text) for text in (command, plain_text)):
        return "It may send, install, end or replace something, or change Windows."
    return ""


# These only look, and none of them shows what is in a file. Nothing can follow them.
_HARMLESS_COMMAND = re.compile(
    r"(get-(process|service|psdrive|netadapter|netipaddress|hotfix|computerinfo|uptime|date|"
    r"printer|startapps)|get-childitem|dir|ls|pwd|whoami|hostname|systeminfo|tasklist|ipconfig|"
    r"git (status|branch|remote|stash list|log --oneline( -\d{1,3})?)|"
    r"(git|node|npm|python|uv|cargo|rustc|dotnet|java|code) (--version|-v)|npm (ls|outdated))",
    re.IGNORECASE,
)


def is_harmless_command(command: str) -> bool:
    return is_safe_command(command) or bool(_HARMLESS_COMMAND.fullmatch(command.strip()))


# Commands that only tell something about the laptop. The whole text has to be the same.
_SAFE_COMMANDS = {
    "get-date",
    "get-timezone",
    "get-volume",
    "get-ciminstance win32_battery",
    "powercfg /getactivescheme",
}


def is_safe_command(command: str) -> bool:
    return " ".join(command.lower().split(" ")) in _SAFE_COMMANDS
