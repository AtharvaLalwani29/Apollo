"""Apollo's own reminders: he chimes, shows a notification and SAYS the reminder when it's due.

Stored in ~/.apollo/reminders.json. Each one is also copied to Apple Reminders (best effort)
so it reaches the iPhone. Spoken reminders work while Apollo is running.
"""
import datetime as dt
import json
import re
import subprocess
import threading
import time
import uuid

import config

FILE = config.DATA_DIR / "reminders.json"
_lock = threading.Lock()

# ── storage ──────────────────────────────────────────────────────────


def _load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return []


def _save(items):
    FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False))


def add(text, due):
    with _lock:
        items = _load()
        items.append({"id": uuid.uuid4().hex[:8], "text": text, "due": due.isoformat(timespec="minutes"),
                      "done": False, "created": dt.datetime.now().isoformat(timespec="minutes")})
        _save(items)


def pending():
    with _lock:
        items = [r for r in _load() if not r["done"]]
    return sorted(items, key=lambda r: r["due"])


def cancel(words):
    """Mark reminders containing these words as done. Returns how many."""
    w = words.lower().strip()
    with _lock:
        items, n = _load(), 0
        for r in items:
            if not r["done"] and w and w in r["text"].lower():
                r["done"], n = True, n + 1
        _save(items)
    return n


def take_due(now=None):
    """Return reminders that are due now and mark them done."""
    now = now or dt.datetime.now()
    with _lock:
        items, due = _load(), []
        for r in items:
            if not r["done"] and dt.datetime.fromisoformat(r["due"]) <= now:
                r["done"] = True
                due.append(r)
        if due:
            _save(items)
    return due


# ── friendly wording ─────────────────────────────────────────────────

_SWAP = {"my": "your", "me": "you", "myself": "yourself", "i": "you", "i'm": "you're", "mine": "yours"}


def second_person(task):
    return " ".join(_SWAP.get(w.lower(), w) for w in task.split())


def when_words(due, now=None):
    now = now or dt.datetime.now()
    clock = due.strftime("%I:%M %p").lstrip("0")
    if due.date() == now.date():
        mins = round((due - now).total_seconds() / 60)
        return f"in {mins} minute{'s' if mins != 1 else ''} ({clock})" if 0 < mins < 60 else f"today at {clock}"
    if due.date() == now.date() + dt.timedelta(days=1):
        return f"tomorrow at {clock}"
    return due.strftime("on %A %d %B at ") + clock


# ── understanding "in 10 minutes", "at 5 pm", "tomorrow at 9" ───────

NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
             "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "couple of": 2, "few": 3}
UNITS = {"second": 1 / 60, "sec": 1 / 60, "minute": 1, "min": 1, "hour": 60, "hr": 60, "day": 1440}
DAY_PARTS = {"morning": 9, "afternoon": 15, "evening": 18, "night": 21, "tonight": 21}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + ")"
_REL = re.compile(rf"\bin\s+(?:(half an? hour)|{_NUM}\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?))\b")
_CLOCK = re.compile(r"\bat\s+(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?|\bat\s+(noon|midnight)\b")
_BARE_CLOCK = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b")


def _num(s):
    return float(s) if re.match(r"\d", s) else NUM_WORDS[s]


def parse_when(phrase, now=None):
    """Turn a time phrase into a datetime, or None if it doesn't contain one."""
    now = (now or dt.datetime.now()).replace(second=0, microsecond=0)
    p = phrase.lower()

    m = _REL.search(p)
    if m:
        mins = _relative_minutes(m)
        return now + dt.timedelta(minutes=max(1, round(mins)))

    day = now.date()
    explicit_day = False
    if "day after tomorrow" in p:
        day, explicit_day = day + dt.timedelta(days=2), True
    elif "tomorrow" in p:
        day, explicit_day = day + dt.timedelta(days=1), True
    else:
        for i, wd in enumerate(WEEKDAYS):
            if re.search(rf"\b(on |this |next )?{wd}\b", p):
                ahead = (i - now.weekday()) % 7 or 7
                day, explicit_day = day + dt.timedelta(days=ahead), True
                break
    if re.search(r"\btoday\b|\btonight\b", p):
        explicit_day = True

    hour = minute = None
    m = _CLOCK.search(p) or _BARE_CLOCK.search(p)
    if m and m.re is _CLOCK and m.group(4):
        hour, minute = (12, 0) if m.group(4) == "noon" else (0, 0)
        if m.group(4) == "midnight" and not explicit_day:
            day += dt.timedelta(days=1)
    elif m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        ampm = (m.group(3) or "").replace(".", "")
        if hour > 23 or minute > 59:
            return None
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        elif not ampm and hour <= 12:
            # no am/pm: evening words win, otherwise pick the next time that hour comes round
            if re.search(r"\b(evening|night|tonight|afternoon)\b", p) and hour < 12:
                hour += 12
            elif not re.search(r"\bmorning\b", p) and hour < 12:
                candidate = dt.datetime.combine(day, dt.time(hour, minute))
                if candidate <= now or (not explicit_day and hour < 7):
                    hour += 12
    else:
        for part, h in DAY_PARTS.items():
            if re.search(rf"\b{part}\b", p):
                hour, minute = h, 0
                break
        if hour is None:
            if not explicit_day:
                return None
            hour, minute = 9, 0      # "tomorrow" with no time → 9 AM

    when = dt.datetime.combine(day, dt.time(hour % 24, minute))
    if when <= now and not explicit_day:
        when += dt.timedelta(days=1)
    return when


def _unit(word):
    w = word.lower()
    for key in ("second", "sec", "minute", "min", "hour", "hr", "day"):
        if w.startswith(key):
            return key
    return "minute"


def _relative_minutes(m):
    if m.group(1):
        return 30
    return _num(m.group(2)) * UNITS[_unit(m.group(3))]


_REQ = [
    # "remind me to X in 10 minutes" / "remind me to X at 5 pm" / "remind me to X tomorrow"
    re.compile(r"^(?:remind me|set (?:a |an )?(?:reminder|alarm)|reminder)\s+(?:to |about |that |for )?"
               r"(?P<task>.+?)\s+(?P<when>(?:in|at|on|by|tomorrow|tonight|today|this|next|day after)\b.*)$"),
    # "remind me in 10 minutes to X" / "remind me at 5 to X"
    re.compile(r"^(?:remind me|set (?:a |an )?(?:reminder|alarm))\s+(?P<when>(?:in|at|on|tomorrow|tonight|today|this|next)\b.+?)"
               r"\s+(?:to|about|that|for)\s+(?P<task>.+)$"),
]


def parse_request(text, now=None):
    """'remind me to drink water in 10 minutes' → ('drink water', datetime) or None."""
    t = text.lower().strip().rstrip(".!?")
    t = re.sub(r"^(hey |ok |okay )?(apollo[\s,]*)?(please |can you |could you )*", "", t)
    t = re.sub(r"\s+(please|thanks|thank you)$", "", t)
    for rx in _REQ:
        m = rx.match(t)
        if not m:
            continue
        when = parse_when(m.group("when"), now)
        task = re.sub(r"^(to|about|that)\s+", "", m.group("task")).strip(" ,")
        if (when and when.hour >= 12 and re.search(r"\b(wake|breakfast|jog|gym in the morning)\b", task)
                and not re.search(r"p\.?m|evening|night|afternoon", m.group("when"))):
            when -= dt.timedelta(hours=12)          # "wake up at 6" means 6 AM
            if when <= (now or dt.datetime.now()):
                when += dt.timedelta(days=1)
        if when and task:
            return task, when
    return None


# ── watcher: speaks reminders when they're due ──────────────────────

def notify(title, text):
    safe = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f'display notification "{safe(text)}" with title "{safe(title)}" '
                    'sound name "Glass"'], capture_output=True)


def start_watcher(announce, interval=10):
    """announce(text) is called (from a background thread) for each due reminder."""
    def loop():
        # reminders missed while Apollo was off: mention recent ones, drop old ones silently
        now = dt.datetime.now()
        for r in take_due(now):
            if now - dt.datetime.fromisoformat(r["due"]) < dt.timedelta(hours=12):
                announce(f"While I was offline, you had a reminder: {second_person(r['text'])}.")
        while True:
            time.sleep(interval)
            for r in take_due():
                announce(f"Reminder, {config.USER_NAME}: {second_person(r['text'])}.")
    threading.Thread(target=loop, daemon=True).start()
