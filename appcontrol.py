"""Doing things inside apps: play a YouTube video, type into a document or search box, press keys.

Typing and key presses go through macOS "System Events", which needs a one-time permission:
System Settings → Privacy & Security → Accessibility → switch on Terminal (or Python/APOLLO).
"""
import json
import re
import subprocess
import threading
import time
from urllib.parse import parse_qs, quote_plus, urlparse

import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/129.0 Safari/537.36")
BROWSERS = ("Safari", "Google Chrome", "Arc", "Microsoft Edge", "Brave Browser", "Firefox")
APOLLO_APPS = ("Terminal", "iTerm2", "Python", "APOLLO", "Apollo")   # where Apollo itself runs
APP_NAMES = {
    "pages": "Pages", "notes": "Notes", "textedit": "TextEdit", "word": "Microsoft Word",
    "microsoft word": "Microsoft Word", "chrome": "Google Chrome", "google chrome": "Google Chrome",
    "safari": "Safari", "numbers": "Numbers", "keynote": "Keynote", "whatsapp": "WhatsApp",
    "messages": "Messages", "mail": "Mail", "vs code": "Visual Studio Code", "vscode": "Visual Studio Code",
    "code": "Visual Studio Code", "notion": "Notion",
}
ORDINALS = {"first": 1, "1st": 1, "top": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
            "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "last": 5}
KEY_CODES = {"enter": 36, "return": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
             "escape": 53, "esc": 53, "left": 123, "right": 124, "down": 125, "up": 126}
MODS = {"cmd": "command down", "command": "command down", "shift": "shift down",
        "option": "option down", "alt": "option down", "ctrl": "control down", "control": "control down"}
NEED_ACCESS = ("I'm not allowed to type yet. Open System Settings, Privacy and Security, Accessibility, "
               "and switch on Terminal, then try again.")

LAST_APP = [None]   # the last app you used that isn't Apollo's own window


# ── helpers ──────────────────────────────────────────────────────────
def _osa(script, timeout=15):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def frontmost():
    try:
        from AppKit import NSWorkspace      # fast; comes with pyobjc
        return NSWorkspace.sharedWorkspace().frontmostApplication().localizedName()
    except Exception:
        code, out, _ = _osa('tell application "System Events" to get name of first process whose frontmost is true', 5)
        return out if code == 0 else None


def _track():
    while True:
        try:
            app = frontmost()
            if app and app not in APOLLO_APPS:
                LAST_APP[0] = app
        except Exception:
            pass
        time.sleep(2)


def start_tracking():
    """Remember which app you were using, so 'type …' from Apollo's own window goes to the right place."""
    if not getattr(start_tracking, "started", False):
        start_tracking.started = True
        threading.Thread(target=_track, daemon=True).start()


def activate(app):
    _osa(f"tell application {_q(app)} to activate", 10)
    time.sleep(0.6)


def target_app(app=None):
    """The app to work in: the one named, else the one you're using (not Apollo's window)."""
    if app:
        name = APP_NAMES.get(app.lower().strip(), app.strip().title())
        activate(name)
        return name
    front = frontmost()
    if front in APOLLO_APPS and LAST_APP[0]:
        activate(LAST_APP[0])
        return LAST_APP[0]
    return front


def running(app):
    return subprocess.run(["pgrep", "-x", app], capture_output=True).returncode == 0


def front_browser():
    front = frontmost()
    if front in BROWSERS:
        return front
    if LAST_APP[0] in BROWSERS:
        return LAST_APP[0]
    for b in BROWSERS:
        if running(b):
            return b
    return None


def browser_url(browser):
    if browser == "Safari":
        code, out, _ = _osa('tell application "Safari" to get URL of front document', 5)
    elif browser in ("Google Chrome", "Arc", "Microsoft Edge", "Brave Browser"):
        code, out, _ = _osa(f"tell application {_q(browser)} to get URL of active tab of front window", 5)
    else:
        return None
    return out if code == 0 else None


# ── YouTube ──────────────────────────────────────────────────────────
def youtube_results(query):
    """[(video id, title), …] for a search, in YouTube's order, without ads or Shorts."""
    r = requests.get("https://www.youtube.com/results", params={"search_query": query},
                     headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                     cookies={"CONSENT": "YES+1"}, timeout=15)
    r.raise_for_status()
    out, seen = [], set()
    for m in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})"', r.text):
        vid = m.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        t = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', r.text[m.end():m.end() + 3000])
        title = ""
        if t:
            try:
                title = json.loads('"' + t.group(1) + '"')
            except ValueError:
                title = t.group(1)
        out.append((vid, title))
    return out


def play_youtube(query="", position=1, browser=None):
    """Play the Nth video for a search. With no search, uses the YouTube results page you have open."""
    position = max(1, int(position or 1))
    if not query:
        b = front_browser()
        url = browser_url(b) if b else None
        if url and "youtube.com/results" in url:
            query = parse_qs(urlparse(url).query).get("search_query", [""])[0]
        if not query:
            return "What should I search YouTube for?"
    try:
        results = youtube_results(query)
    except requests.RequestException:
        results = []
    if not results:
        subprocess.run(["open", "https://www.youtube.com/results?search_query=" + quote_plus(query)])
        return f"I couldn't pick a video, so I opened the YouTube results for {query}."
    vid, title = results[min(position, len(results)) - 1]
    url = f"https://www.youtube.com/watch?v={vid}"
    app = APP_NAMES.get((browser or "").lower(), browser) or front_browser()
    subprocess.run(["open", "-a", app, url] if app else ["open", url], capture_output=True)
    nth = "" if position == 1 else f"video number {position}, "
    return f"Playing {nth}“{title or 'the video'}” on YouTube."


VIDEO_KEYS = {"pause": "k", "play": "k", "resume": "k", "mute": "m", "unmute": "m", "fullscreen": "f",
              "forward": "l", "back": "j", "next": "shift+n", "captions": "c"}


def video_control(action):
    b = front_browser()
    if not b:
        return "I don't see a browser playing a video."
    activate(b)
    return press_keys(VIDEO_KEYS[action], quiet=True) or {
        "pause": "Paused.", "play": "Playing.", "resume": "Playing.", "mute": "Toggled mute.",
        "unmute": "Toggled mute.", "fullscreen": "Toggled full screen.", "forward": "Skipped ahead 10 seconds.",
        "back": "Went back 10 seconds.", "next": "Next video.", "captions": "Toggled captions."}[action]


# ── typing and keys ──────────────────────────────────────────────────
def _keystroke_error(err):
    return NEED_ACCESS if ("not allowed" in err or "1002" in err or "assistive" in err) else f"Typing failed: {err[:120]}"


def type_text(text, app=None, press_enter=False):
    """Type text where the cursor is, in the named app or the one you're using.
    Pastes via the clipboard (fast, handles any characters) and puts your clipboard back after."""
    text = str(text or "")
    if not text:
        return "There's nothing to type."
    name = target_app(app)
    if name in APOLLO_APPS:
        return "Click where you want the text first (in a document or search box), then ask me again."
    if name == "Pages" and app:
        code, out, _ = _osa('tell application "Pages" to count documents', 5)
        if code == 0 and out.strip() == "0":
            _osa('tell application "Pages" to make new document', 10)
            time.sleep(1.2)
    old = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    subprocess.run(["pbcopy"], input=text, text=True)
    code, _, err = _osa('tell application "System Events" to keystroke "v" using command down')
    if code == 0 and press_enter:
        time.sleep(0.2)
        code, _, err = _osa('tell application "System Events" to key code 36')
    time.sleep(0.4)
    subprocess.run(["pbcopy"], input=old, text=True)
    if code != 0:
        return _keystroke_error(err)
    words = len(text.split())
    return f"Typed {words} word{'s' if words != 1 else ''} into {name}" + (" and pressed Enter." if press_enter else ".")


def press_keys(keys, app=None, quiet=False):
    """keys like 'enter', 'space', 'cmd+t', 'shift+n', 'k'. Returns None on success when quiet."""
    if app:
        target_app(app)
    parts = [p.strip().lower() for p in str(keys).replace(" plus ", "+").split("+") if p.strip()]
    if not parts:
        return "Which key?"
    *mods, key = parts
    using = [MODS[m] for m in mods if m in MODS]
    using_s = f" using {{{', '.join(using)}}}" if using else ""
    if key in KEY_CODES:
        script = f'tell application "System Events" to key code {KEY_CODES[key]}{using_s}'
    elif len(key) == 1:
        script = f'tell application "System Events" to keystroke {_q(key)}{using_s}'
    else:
        return f"I don't know the key {key}."
    code, _, err = _osa(script)
    if code != 0:
        return _keystroke_error(err)
    return None if quiet else f"Pressed {keys}."


# ── as tools for the brain ───────────────────────────────────────────
SCHEMAS = {
    "play_youtube": {"type": "function", "function": {
        "name": "play_youtube",
        "description": "Play a YouTube video: searches YouTube and opens the Nth result (default the first) "
                       "in the browser. Use for any request to play/watch a video or something on YouTube.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to search for on YouTube"},
            "position": {"type": "integer", "description": "Which result: 1 = first video, 2 = second…"}},
            "required": ["query"]}}},
    "type_text": {"type": "function", "function": {
        "name": "type_text",
        "description": "Type text where the user's cursor is, in the app they are using (or the app named): "
                       "an open document, a search box, a chat. Write the FULL text to type. Use this when the "
                       "user says type/write something 'here', 'in this document', 'in the search bar'.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "The exact text to type"},
            "app": {"type": "string", "description": "Optional app to type into, e.g. Pages, Notes, Safari"},
            "press_enter": {"type": "boolean", "description": "Press Enter afterwards (e.g. to search)"}},
            "required": ["text"]}}},
    "press_keys": {"type": "function", "function": {
        "name": "press_keys",
        "description": "Press a key or shortcut in the app the user is using, e.g. 'enter', 'space', "
                       "'cmd+t' (new tab), 'cmd+s' (save), 'k' (pause YouTube).",
        "parameters": {"type": "object", "properties": {
            "keys": {"type": "string", "description": "Key or shortcut, like enter, space, cmd+t"},
            "app": {"type": "string", "description": "Optional app to switch to first"}},
            "required": ["keys"]}}},
}
FUNCTIONS = {"play_youtube": play_youtube, "type_text": type_text, "press_keys": press_keys}


def register(tools_module):
    """Add these skills to Apollo's existing tool list (once)."""
    if getattr(tools_module, "_appcontrol", False):
        return
    tools_module._appcontrol = True
    orig_schemas, orig_run = tools_module.schemas, tools_module.run

    def schemas(names=None):
        base = list(orig_schemas(names) or [])
        have = {(s.get("function") or {}).get("name") for s in base}
        extra = [s for n, s in SCHEMAS.items() if (names is None or n in names) and n not in have]
        return base + extra

    def run(name, args):
        if name in FUNCTIONS:
            try:
                args = {k: v for k, v in (args or {}).items()
                        if k in SCHEMAS[name]["function"]["parameters"]["properties"]}
                return FUNCTIONS[name](**args) or "Done."
            except Exception as e:
                return f"Error while running {name}: {e}"
        return orig_run(name, args)

    tools_module.schemas, tools_module.run = schemas, run
