"""Control the Mac: apps, websites, volume, screenshots, files."""
import datetime
import subprocess
import urllib.parse
from pathlib import Path

import config
from . import tool, osascript, as_str, as_bool


@tool("Get the current date and time.")
def get_datetime():
    return datetime.datetime.now().strftime("%A, %d %B %Y, %I:%M %p")


@tool("Open a Mac application by name, e.g. Safari, Notes, Spotify, WhatsApp, Calendar, Visual Studio Code.",
      {"app_name": ("string", "Application name")})
def open_app(app_name):
    r = subprocess.run(["open", "-a", app_name], capture_output=True, text=True)
    return f"Opened {app_name}." if r.returncode == 0 else f"I couldn't find an app called {app_name}."


@tool("Quit a running Mac application.", {"app_name": ("string", "Application name")})
def quit_app(app_name):
    osascript(f"tell application {as_str(app_name)} to quit")
    return f"Closed {app_name}."


@tool("Open a website in the default browser. Known names work too: VTOP, Gmail, Google Drive, "
      "YouTube, WhatsApp, LinkedIn, Moneycontrol, NSE.",
      {"url": ("string", "Website address (e.g. youtube.com) or a known name (e.g. VTOP)")})
def open_website(url):
    key = url.lower().strip().rstrip(".")
    if key in config.WEBSITE_SHORTCUTS:
        subprocess.run(["open", config.WEBSITE_SHORTCUTS[key]])
        return f"Opened {url}."
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    subprocess.run(["open", url])
    return f"Opened {url}."


@tool("Search Google or YouTube in the browser. Use for 'search for X', 'google X', or 'play X on YouTube'.",
      {"query": ("string", "What to search for"), "site": ("string", "'google' (default) or 'youtube'")},
      optional=("site",))
def search_web(query, site="google"):
    q = urllib.parse.quote_plus(query)
    if site and site.lower().startswith("you"):
        url, site = f"https://www.youtube.com/results?search_query={q}", "YouTube"
    else:
        url, site = f"https://www.google.com/search?q={q}", "Google"
    subprocess.run(["open", url])
    return f"Searching {site} for {query}."


@tool("Set the Mac's speaker volume.", {"level": ("integer", "0 to 100")})
def set_volume(level):
    level = max(0, min(100, int(level)))
    osascript(f"set volume output volume {level} without output muted")
    return f"Volume set to {level}."


@tool("Mute or unmute the Mac's sound.", {"mute": ("boolean", "true to mute, false to unmute")})
def set_mute(mute):
    m = as_bool(mute)
    osascript(f"set volume output muted {'true' if m else 'false'}")
    return "Muted." if m else "Unmuted."


@tool("Take a screenshot of the whole screen and save it to the Desktop.")
def take_screenshot():
    path = Path.home() / "Desktop" / f"Apollo {datetime.datetime.now():%Y-%m-%d at %H.%M.%S}.png"
    subprocess.run(["screencapture", "-x", str(path)], check=True)
    return f"Screenshot saved to your Desktop as '{path.name}'."


@tool("Get the battery level and whether the Mac is charging.")
def battery_status():
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout.strip()
    lines = out.splitlines()
    return lines[-1].split("\t")[-1].strip() if len(lines) > 1 else out


@tool("Find files on the Mac by name using Spotlight.", {"name": ("string", "Part of the file name")})
def find_files(name):
    r = subprocess.run(["mdfind", "-name", name], capture_output=True, text=True, timeout=20)
    hits = [h for h in r.stdout.splitlines() if "/Library/" not in h and "/." not in h][:10]
    return "\n".join(hits) if hits else f"No files with '{name}' in the name."


@tool("Open a file or folder at a full path (use find_files first if you don't know the path).",
      {"path": ("string", "Full path, e.g. ~/Documents/report.pdf")})
def open_path(path):
    p = Path(path).expanduser()
    if not p.exists():
        return f"{p} doesn't exist."
    subprocess.run(["open", str(p)])
    return f"Opened {p.name}."


@tool("Turn the display off (put the screen to sleep).")
def sleep_display():
    subprocess.run(["pmset", "displaysleepnow"])
    return "Screen off."
