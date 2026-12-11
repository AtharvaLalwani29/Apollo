"""Reminders (Apple Reminders), notes (Apple Notes + Apollo's own file) and calendar."""
import datetime
import html

import config
import reminders
from . import tool, osascript, as_str

FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d")


def _parse_when(when):
    for fmt in FORMATS:
        try:
            dt = datetime.datetime.strptime(when.strip(), fmt)
            return dt.replace(hour=9) if fmt == "%Y-%m-%d" else dt   # date only → 9 AM
        except ValueError:
            pass
    raise ValueError("due time must look like 'YYYY-MM-DD HH:MM'")


def _applescript_date(var, dt):
    # set day to 1 first so changing month never overflows (e.g. 31 Jan → Feb)
    return (f"set {var} to current date\nset day of {var} to 1\n"
            f"set year of {var} to {dt.year}\nset month of {var} to {dt.month}\n"
            f"set day of {var} to {dt.day}\n"
            f"set time of {var} to {dt.hour * 3600 + dt.minute * 60}\n")


# ── Reminders ────────────────────────────────────────────────────────
def _apple_reminder(text, dt_):
    """Copy to Apple Reminders so it reaches the iPhone. Returns True if it worked."""
    try:
        osascript(_applescript_date("d", dt_) + 'tell application "Reminders"\n'
                  f"  tell default list to make new reminder with properties "
                  f"{{name:{as_str(text)}, due date:d, remind me date:d}}\nend tell", timeout=20)
        return True
    except Exception:
        return False


@tool("Set a reminder. Apollo says it out loud when it's due and also adds it to Apple Reminders. "
      "Convert phrases like 'tomorrow at 5pm' or 'in 2 hours' into an exact time first.",
      {"text": ("string", "What to be reminded about, e.g. 'call mom'"),
       "due": ("string", "Exact due time 'YYYY-MM-DD HH:MM' (24-hour)")})
def add_reminder(text, due):
    when = _parse_when(due)
    if when < datetime.datetime.now() - datetime.timedelta(minutes=1):
        return f"That time ({when:%d %b %I:%M %p}) has already passed. Please give a future time."
    reminders.add(text, when)
    synced = _apple_reminder(text, when)
    msg = f"Okay, I'll remind you to {reminders.second_person(text)} {reminders.when_words(when)}."
    if not synced:
        print("  (couldn't copy to Apple Reminders: allow Terminal under Privacy & Security → Automation)")
    return msg


@tool("List the user's upcoming reminders.")
def list_reminders():
    items = reminders.pending()
    if not items:
        return "You have no upcoming reminders."
    lines = [f"{reminders.second_person(r['text'])}: {reminders.when_words(datetime.datetime.fromisoformat(r['due']))}"
             for r in items[:10]]
    return f"You have {len(items)} upcoming reminder{'s' if len(items) != 1 else ''}: " + "; ".join(lines) + "."


@tool("Cancel or mark done a reminder.", {"text": ("string", "Words from the reminder, e.g. 'water'")})
def complete_reminder(text):
    n = reminders.cancel(text)
    try:
        osascript('tell application "Reminders" to set completed of (every reminder whose name contains '
                  f"{as_str(text)} and completed is false) to true", timeout=20)
    except Exception:
        pass
    return f"Cancelled the reminder about {text}." if n else f"I couldn't find a reminder about {text}."


# ── Notes ────────────────────────────────────────────────────────────
@tool("Save a note. It goes into Apple Notes and into Apollo's own notes so Apollo can read it back later.",
      {"title": ("string", "Short title"), "content": ("string", "The note itself")})
def add_note(title, content):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(config.NOTES_FILE, "a") as f:
        f.write(f"\n## {title}  ({stamp})\n{content}\n")
    body = as_str(f"<h1>{html.escape(title)}</h1><div>{html.escape(content).replace(chr(10), '<br>')}</div>")
    for target in ("default folder of default account", 'folder "Notes"'):
        try:
            osascript(f'tell application "Notes" to make new note at {target} with properties {{body:{body}}}')
            return f"Saved the note '{title}' to Apple Notes."
        except Exception:
            continue
    return f"Saved the note '{title}' in Apollo's notes (Apple Notes wasn't reachable)."


@tool("Read back notes the user saved with Apollo, optionally only those mentioning some words.",
      {"search": ("string", "Words to look for; omit for the latest notes")}, optional=("search",))
def read_notes(search=None):
    if not config.NOTES_FILE.exists():
        return "No notes saved yet."
    sections = [s.strip() for s in config.NOTES_FILE.read_text().split("\n## ") if s.strip()]
    if search:
        sections = [s for s in sections if search.lower() in s.lower()]
    if not sections:
        return f"No notes mention '{search}'."
    return "\n\n".join(sections[-8:])[-4000:]


# ── Calendar ─────────────────────────────────────────────────────────
@tool("Get the user's calendar events for a day from the Apple Calendar app.",
      {"days_from_today": ("integer", "0 = today (default), 1 = tomorrow, and so on")},
      optional=("days_from_today",))
def get_schedule(days_from_today=0):
    offset = int(days_from_today or 0)
    out = osascript(f'''
set d0 to current date
set time of d0 to 0
set d0 to d0 + ({offset} * days)
set d1 to d0 + (1 * days)
set out to ""
tell application "Calendar"
  repeat with c in calendars
    try
      repeat with e in (every event of c whose start date ≥ d0 and start date < d1)
        set st to start date of e
        set out to out & (time string of st) & " — " & (summary of e) & linefeed
      end repeat
    end try
  end repeat
end tell
return out''', timeout=90)
    day = "today" if offset == 0 else "tomorrow" if offset == 1 else f"in {offset} days"
    events = sorted(l for l in out.splitlines() if l.strip())
    return (f"Events {day}:\n" + "\n".join(events)) if events else f"Nothing on the calendar {day}."
