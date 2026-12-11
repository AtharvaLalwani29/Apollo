"""Apple apps: Music, Pages, Numbers, Keynote, Notes search, and general app control (with your OK)."""
import csv
import datetime
import io
import re
import subprocess
import urllib.parse

import config
from . import tool, osascript, as_str, ask_confirm


def _safe_name(title):
    name = re.sub(r"[^\w\- ]+", "", title).strip()[:60] or "Untitled"
    return name


def _target(title, ext):
    """A not-yet-existing file path in ~/Documents/Apollo."""
    base = config.DOCS_DIR / f"{_safe_name(title)}.{ext}"
    if not base.exists():
        return base
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H.%M")
    return config.DOCS_DIR / f"{_safe_name(title)} {stamp}.{ext}"


# ── Apple Music ──────────────────────────────────────────────────────
VAGUE_MUSIC = {"", "music", "some music", "songs", "a song", "my music", "my library", "library", "shuffle"}

@tool("Play music in Apple Music: a song, artist, album or playlist name from the user's library. "
      "If it isn't in the library, Apple Music opens a search for it.",
      {"query": ("string", "Song, artist, album or playlist, e.g. 'Kishore Kumar'. Use 'favourites' or omit it to shuffle the user's favourite songs/library.")},
      optional=("query",))
def music_play(query=""):
    q = (query or "").lower().strip()
    if q in VAGUE_MUSIC or any(w in q for w in ("favorite", "favourite", "recent", "anything", "something")):
        out = osascript('''
tell application "Music"
  set shuffle enabled to true
  repeat with nm in {"Favourite Songs", "Favorite Songs", "Loved"}
    try
      play playlist (nm as text)
      return "playlist:" & nm
    end try
  end repeat
  if (count of tracks of library playlist 1) is 0 then return "empty"
  play library playlist 1
  return "library"
end tell''', timeout=45)
        if out.startswith("playlist:"):
            return f"Shuffling your {out[9:]}."
        if out == "library":
            return "Shuffling your Apple Music library."
        return ("Your Apple Music library is empty, so there's nothing to shuffle. "
                "Add songs to your library, or name a song or artist to search for.")
    result = osascript(f'''
tell application "Music"
  set q to {as_str(query)}
  set pls to (every user playlist whose name is q)
  if pls is not {{}} then
    play item 1 of pls
    return "playlist:" & name of item 1 of pls
  end if
  set res to search library playlist 1 for q
  if res is {{}} then return "none"
  play item 1 of res
  return "track:" & (name of item 1 of res) & " by " & (artist of item 1 of res)
end tell''', timeout=45)
    if result.startswith("playlist:"):
        return f"Playing your playlist {result[9:]}."
    if result.startswith("track:"):
        return f"Playing {result[6:]}."
    subprocess.run(["open", "music://music.apple.com/search?term=" + urllib.parse.quote(query)])
    return (f"'{query}' isn't in your library, so I opened an Apple Music search for it. "
            "Tap play on the result you want.")


@tool("Control Apple Music playback.",
      {"action": ("string", "One of: pause, resume, next, previous, stop, now_playing, shuffle_on, shuffle_off")})
def music_control(action):
    a = action.lower().replace(" ", "_")
    scripts = {
        "pause": "pause", "resume": "play", "play": "play", "next": "next track",
        "previous": "previous track", "stop": "stop",
        "shuffle_on": "set shuffle enabled to true", "shuffle_off": "set shuffle enabled to false",
    }
    if a in ("now_playing", "what_is_playing", "current"):
        out = osascript('tell application "Music" to if player state is playing then '
                        'return (name of current track) & " by " & (artist of current track)')
        return f"Now playing {out}." if out else "Nothing is playing."
    if a not in scripts:
        return f"I don't know the music action '{action}'."
    osascript(f'tell application "Music" to {scripts[a]}')
    return {"pause": "Paused.", "stop": "Stopped.", "resume": "Resuming.", "play": "Resuming.",
            "next": "Skipping to the next track.", "previous": "Going back a track.",
            "shuffle_on": "Shuffle on.", "shuffle_off": "Shuffle off."}[a]


# ── Pages ────────────────────────────────────────────────────────────
@tool("Create a Pages document with text you write (letters, notes, reports, essays). "
      "Write the complete text; it is saved in Documents/Apollo and opened.",
      {"title": ("string", "Document title, also the file name"),
       "content": ("string", "Full text of the document. Use blank lines between paragraphs.")})
def create_pages_document(title, content):
    path = _target(title, "pages")
    osascript(f'''
set f to POSIX file {as_str(str(path))}
tell application "Pages"
  activate
  set d to make new document
  set body text of d to {as_str(title + chr(10) + chr(10) + content)}
  try
    save d in f
  end try
end tell''', timeout=60)
    return f"Created the Pages document '{title}' in Documents/Apollo and opened it."


# ── Numbers ──────────────────────────────────────────────────────────
@tool("Create a Numbers spreadsheet from table data (budgets, lists, trackers, comparisons). "
      "Give the data as CSV with a header row; it opens in Numbers.",
      {"title": ("string", "Spreadsheet title, also the file name"),
       "csv_data": ("string", "Table as CSV, first row = column headers, e.g. 'Item,Amount\\nRent,25000'")})
def create_numbers_sheet(title, csv_data):
    rows = list(csv.reader(io.StringIO(csv_data.strip())))
    if not rows:
        return "There was no table data."
    path = _target(title, "csv")
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    subprocess.run(["open", "-a", "Numbers", str(path)], check=True)
    return (f"Opened '{title}' in Numbers with {len(rows) - 1} rows. "
            "Use File > Save in Numbers to keep it as a Numbers file.")


# ── Keynote ──────────────────────────────────────────────────────────
def _parse_outline(outline):
    """'# Slide title' lines start a slide; '- bullet' lines (or any other text) are its body."""
    slides, cur = [], None
    for line in outline.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            cur = {"title": s.lstrip("#").strip(), "bullets": []}
            slides.append(cur)
        else:
            if cur is None:
                cur = {"title": "", "bullets": []}
                slides.append(cur)
            cur["bullets"].append(s.lstrip("-•* ").strip())
    return slides


@tool("Create a Keynote presentation. Write an outline where each slide starts with '# Slide title' "
      "followed by '- bullet' lines (3-5 short bullets per slide). It is saved in Documents/Apollo and opened.",
      {"title": ("string", "Presentation title (shown on the first slide)"),
       "outline": ("string", "Slides in the form '# Title\\n- bullet\\n- bullet\\n# Next title\\n- bullet'"),
       "subtitle": ("string", "Optional subtitle for the title slide")},
      optional=("subtitle",))
def create_keynote(title, outline, subtitle=""):
    slides = _parse_outline(outline)
    if not slides:
        return "The outline was empty. Give slides as '# Title' followed by '- bullet' lines."
    path = _target(title, "key")
    parts = [f'''
set f to POSIX file {as_str(str(path))}
tell application "Keynote"
  activate
  try
    set d to make new document with properties {{document theme:theme "Basic White"}}
  on error
    set d to make new document
  end try
  tell d
    try
      set object text of default title item of slide 1 to {as_str(title)}
      set object text of default body item of slide 1 to {as_str(subtitle or datetime.date.today().strftime('%d %B %Y'))}
    end try''']
    for s in slides[:30]:
        parts.append(f'''
    try
      set s to make new slide with properties {{base slide:master slide "Title & Bullets"}}
    on error
      set s to make new slide
    end try
    try
      set object text of default title item of s to {as_str(s["title"])}
    end try
    try
      set object text of default body item of s to {as_str(chr(10).join(s["bullets"]))}
    end try''')
    parts.append('''
  end tell
  try
    save d in f
  end try
end tell''')
    osascript("".join(parts), timeout=120)
    return f"Created a {len(slides) + 1}-slide Keynote presentation '{title}' in Documents/Apollo and opened it."


# ── Apple Notes search ───────────────────────────────────────────────
@tool("Search the user's Apple Notes by words in the title or text and read back what they say.",
      {"query": ("string", "Words to search for")})
def search_apple_notes(query):
    out = osascript(f'''
tell application "Notes"
  set q to {as_str(query)}
  set found to (notes whose name contains q or plaintext contains q)
  set n to count of found
  if n > 5 then set n to 5
  set out to ""
  repeat with i from 1 to n
    set nt to item i of found
    set p to plaintext of nt
    if length of p > 500 then set p to text 1 thru 500 of p
    set out to out & "## " & (name of nt) & linefeed & p & linefeed & linefeed
  end repeat
  return out
end tell''', timeout=90)
    return out or f"No Apple Notes mention '{query}'."


# ── Anything else on the Mac (always asks first) ─────────────────────
@tool("Control any other Mac app by running AppleScript you write (e.g. Safari tabs, Finder windows, "
      "Photos, Messages drafts, Calendar edits). Use ONLY when no other tool fits. "
      "The user sees the script and must click Allow before it runs.",
      {"script": ("string", "The AppleScript to run"),
       "purpose": ("string", "One plain sentence saying what it will do")})
def run_applescript(script, purpose):
    preview = script if len(script) < 700 else script[:700] + "\n…"
    if not ask_confirm(f"{purpose}\n\nScript:\n{preview}"):
        return "The user declined, so I didn't run it."
    out = osascript(script, timeout=90)
    return out or "Done."
