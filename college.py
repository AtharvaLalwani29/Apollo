"""Atharva's college data for the dashboard: timetable, exams, assignments, attendance.

Stored in ~/.apollo/college.json and edited from the dashboard.
"""
import datetime
import json
import math
import re
import threading
import uuid

import config

FILE = config.DATA_DIR / "college.json"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SECTIONS = {
    "timetable": ["day", "start", "end", "course", "venue"],
    "exams": ["name", "date"],
    "assignments": ["title", "course", "due", "done"],
    "attendance": ["course", "attended", "total"],
}
_lock = threading.Lock()


def load():
    try:
        data = json.loads(FILE.read_text())
    except (OSError, ValueError):
        data = {}
    for k in SECTIONS:
        data.setdefault(k, [])
    data.setdefault("min_attendance", 75)
    return data


def save(data):
    FILE.write_text(json.dumps(data, indent=2))


def _clean(section, item):
    out = {k: item.get(k) for k in SECTIONS[section] if k in item}
    for k in ("attended", "total"):
        if k in out:
            out[k] = max(0, int(out[k] or 0))
    if "done" in out:
        out["done"] = bool(out["done"])
    for k, v in list(out.items()):
        if isinstance(v, str):
            out[k] = v.strip()[:120]
    return out


def change(section, action, item=None, item_id=None):
    """action: add | update | delete | bump (attendance: item={"present": true/false})."""
    if section not in SECTIONS:
        raise ValueError("unknown section")
    with _lock:
        data = load()
        rows = data[section]
        if action == "add":
            row = _clean(section, item or {})
            row["id"] = uuid.uuid4().hex[:8]
            if section == "assignments":
                row.setdefault("done", False)
            if section == "attendance":
                row.setdefault("attended", 0)
                row.setdefault("total", 0)
            rows.append(row)
        else:
            row = next((r for r in rows if r.get("id") == item_id), None)
            if row is None:
                raise ValueError("item not found")
            if action == "delete":
                rows.remove(row)
            elif action == "update":
                row.update(_clean(section, item or {}))
            elif action == "bump" and section == "attendance":
                row["total"] = row.get("total", 0) + 1
                if (item or {}).get("present"):
                    row["attended"] = row.get("attended", 0) + 1
            else:
                raise ValueError("unknown action")
        save(data)
        return data


# ── calculations ─────────────────────────────────────────────────────
def _hm(s):
    try:
        h, m = (int(x) for x in str(s).split(":")[:2])
        return h * 60 + m
    except ValueError:
        return None


def today_classes(now=None, data=None):
    now = now or datetime.datetime.now()
    data = data or load()
    day = DAYS[now.weekday()]
    rows = [r for r in data["timetable"] if r.get("day") == day and _hm(r.get("start")) is not None]
    return sorted(rows, key=lambda r: _hm(r["start"]))


def attendance_info(row, minimum):
    if row.get("total") is None and row.get("pct") is not None:      # synced from VTOP: percentage only
        pct = float(row["pct"])
        safe = pct >= minimum
        note = "From VTOP" if safe else f"Below {minimum}%: attend every class"
        return {**row, "pct": round(pct, 1), "safe": safe, "note": note, "vtop_only": True,
                "attended": row.get("attended") or 0, "total": row.get("total") or 0}
    a, t = row.get("attended", 0) or 0, row.get("total", 0) or 0
    pct = (100 * a / t) if t else None
    if t == 0:
        note = "No classes counted yet"
    elif pct >= minimum:
        skip = math.floor((100 * a - minimum * t) / minimum)
        note = f"Can miss {skip} more" if skip > 0 else "Don't miss the next one"
    else:
        need = math.ceil((minimum * t - 100 * a) / (100 - minimum))
        note = f"Attend the next {need} to reach {minimum}%"
    return {**row, "pct": None if pct is None else round(pct, 1), "safe": pct is None or pct >= minimum,
            "note": note}


def summary(now=None):
    now = now or datetime.datetime.now()
    data = load()
    mins = now.hour * 60 + now.minute
    classes = today_classes(now, data)
    nxt = next((c for c in classes if _hm(c["start"]) > mins), None)
    current = next((c for c in classes if _hm(c["start"]) <= mins < (_hm(c.get("end")) or 0)), None)
    today = now.date()

    exams = []
    for e in data["exams"]:
        try:
            d = datetime.date.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        if d >= today:
            exams.append({**e, "days": (d - today).days})
    exams.sort(key=lambda e: e["days"])

    tasks = []
    for a in data["assignments"]:
        try:
            due = datetime.datetime.fromisoformat(a["due"])
        except (KeyError, ValueError, TypeError):
            due = None
        hours = None if due is None else (due - now).total_seconds() / 3600
        tasks.append({**a, "hours_left": None if hours is None else round(hours, 1),
                      "overdue": hours is not None and hours < 0 and not a.get("done")})
    tasks.sort(key=lambda a: (a.get("done", False), a["hours_left"] if a["hours_left"] is not None else 1e9))

    att = [attendance_info(r, data["min_attendance"]) for r in data["attendance"]]
    return {"day": DAYS[now.weekday()], "classes": classes, "next": nxt, "current": current,
            "exams": exams, "assignments": tasks, "attendance": att,
            "min_attendance": data["min_attendance"], "timetable": data["timetable"]}


def alerts(now, already):
    """Things worth saying out loud now: a class in 15 minutes, a deadline within a day.
    `already` is a set of keys that were announced before (updated here)."""
    out = []
    data = load()
    mins = now.hour * 60 + now.minute
    for c in today_classes(now, data):
        start = _hm(c["start"])
        key = f"class-{now.date()}-{c.get('id')}"
        if 0 < start - mins <= 15 and key not in already:
            already.add(key)
            where = f" in {c['venue']}" if c.get("venue") else ""
            out.append(f"{c['course']} starts in {start - mins} minutes{where}.")
    for a in data["assignments"]:
        if a.get("done"):
            continue
        try:
            due = datetime.datetime.fromisoformat(a["due"])
        except (KeyError, ValueError, TypeError):
            continue
        hours = (due - now).total_seconds() / 3600
        key = f"due-{a.get('id')}-{a.get('due')}"
        if 0 < hours <= 24 and key not in already:
            already.add(key)
            when = due.strftime("%-I:%M %p") if due.date() == now.date() else "tomorrow " + due.strftime("%-I:%M %p")
            out.append(f"Reminder: {a['title']} is due {when}.")
    return out


# ── adding classes from plain English ────────────────────────────────
DAY_WORDS = {
    "mon": "Mon", "monday": "Mon", "mondays": "Mon", "tue": "Tue", "tues": "Tue", "tuesday": "Tue", "tuesdays": "Tue",
    "wed": "Wed", "weds": "Wed", "wednesday": "Wed", "wednesdays": "Wed", "thu": "Thu", "thur": "Thu", "thurs": "Thu",
    "thursday": "Thu", "thursdays": "Thu", "fri": "Fri", "friday": "Fri", "fridays": "Fri", "sat": "Sat",
    "saturday": "Sat", "saturdays": "Sat", "sun": "Sun", "sunday": "Sun", "sundays": "Sun",
}
_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_TIME = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_RANGE_RX = re.compile(r"\b" + _TIME + r"\s*(?:-|–|—|to|till|until)\s*" + _TIME + r"\b", re.I)
_START_RX = re.compile(r"\b(?:at|from)\s+" + _TIME + r"\b|\b(\d{1,2})[:.](\d{2})\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b", re.I)
_VENUE_RX = re.compile(r"\b(?:in|at|room|venue)?\s*\b([A-Z]{2,5})\s?-?\s?(\d{2,3}[A-Z]?)\b")   # SJT 502, TT403 (not CSE2001)
_FILLER = r"\b(add|a|an|new|class|classes|lecture|every|each|on|and|from|to|in|at|room|venue|i|have|my|the|is|are|of|with)\b"


def _to_24(h, m, ap, other_ap=None):
    h, m = int(h), int(m or 0)
    ap = (ap or other_ap or "").lower().replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    elif not ap and 1 <= h <= 7:
        h += 12                       # college hours: "2 to 3:40" means afternoon
    return h, m


def parse_class_line(line):
    """'DSA Lab Mon Wed 2-3:40 SJT 502' → [{day, start, end, course, venue}, …] or raises ValueError."""
    text = " " + re.sub(r"\s+", " ", line.strip()) + " "
    low = text.lower()
    # days
    days = []
    if re.search(r"\b(weekdays|every ?day|daily|mon(day)?\s*(?:-|–|to)\s*fri(day)?)\b", low):
        days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    m = re.search(r"\b(mon|tue|wed|thu|fri|sat)[a-z]*\s*(?:-|–|to)\s*(mon|tue|wed|thu|fri|sat)[a-z]*\b", low)
    if m and not days:
        a, b = _ORDER.index(DAY_WORDS[m.group(1)]), _ORDER.index(DAY_WORDS[m.group(2)])
        days = _ORDER[a:b + 1]
        text = text[:m.start()] + " " + text[m.end():]
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in DAY_WORDS and DAY_WORDS[w] not in days:
            days.append(DAY_WORDS[w])
    days.sort(key=_ORDER.index)
    # times
    m = _RANGE_RX.search(text)
    if m:
        h1, m1, ap1, h2, m2, ap2 = m.groups()
        s = _to_24(h1, m1, ap1, ap2 if not ap1 and ap2 and int(h1) <= int(h2) else None)
        e = _to_24(h2, m2, ap2, None)
        if e <= s and not ap2:                              # "11 to 12:40"
            e = (e[0] + 12, e[1]) if e[0] + 12 < 24 else e
        text = text[:m.start()] + " " + text[m.end():]
    else:
        m = _START_RX.search(text)
        if not m:
            raise ValueError("no time")
        g = m.groups()
        if g[0]:
            s = _to_24(g[0], g[1], g[2])
        elif g[3]:
            s = _to_24(g[3], g[4], g[5])
        else:
            s = _to_24(g[6], 0, g[7])
        text = text[:m.start()] + " " + text[m.end():]
        e = None
    # venue (like SJT 502, TT403, SMV-120)
    venue = ""
    vm = _VENUE_RX.search(text)
    if vm and vm.group(1).lower() not in DAY_WORDS and vm.group(1).upper() not in ("AM", "PM"):
        venue = f"{vm.group(1)} {vm.group(2)}"
        text = text[:vm.start(1)] + " " + text[vm.end(2):]
    # course: whatever is left, minus days and filler words
    rest = re.sub(r"\b(" + "|".join(DAY_WORDS) + r"|weekdays|everyday|daily)\b", " ", text, flags=re.I)
    rest = re.sub(r"\b(mon|tue|wed|thu|fri|sat)[a-z]*\s*(?:-|–)\s*", " ", rest, flags=re.I)
    rest = re.sub(_FILLER, " ", rest, flags=re.I)
    course = re.sub(r"[\s,;:|/·-]+", " ", rest).strip(" .")
    if not days:
        raise ValueError("no day")
    if not course:
        raise ValueError("no course name")
    if e is None:
        mins = 100 if re.search(r"\blab\b", course, re.I) else 50
        t = s[0] * 60 + s[1] + mins
        e = (t // 60, t % 60)
    fmt = lambda hm: f"{hm[0]:02d}:{hm[1]:02d}"
    return [{"day": d, "start": fmt(s), "end": fmt(e), "course": course[:60], "venue": venue} for d in days]


def parse_classes(text):
    """Many lines (or ; separated) → (classes, problems)."""
    classes, problems = [], []
    for line in re.split(r"[\n;]+", text or ""):
        if not line.strip():
            continue
        try:
            classes += parse_class_line(line)
        except ValueError as e:
            problems.append({"line": line.strip(), "why": {"no time": "couldn't find a time",
                             "no day": "couldn't find a day", "no course name": "couldn't find the course name"}
                             .get(str(e), str(e))})
    return classes, problems


def add_many(rows):
    with _lock:
        data = load()
        have = {(r.get("day"), r.get("start"), (r.get("course") or "").lower()) for r in data["timetable"]}
        added = 0
        for item in rows:
            row = _clean("timetable", item)
            if (row.get("day"), row.get("start"), (row.get("course") or "").lower()) in have:
                continue                                    # already there
            row["id"] = uuid.uuid4().hex[:8]
            data["timetable"].append(row)
            added += 1
        save(data)
        return added


def rename_course(code, name):
    """'BAMAT101' → 'Multivariable Calculus' everywhere it appears, and remember it for future imports."""
    code, name = code.upper().strip(), name.strip()[:60]
    changed = 0
    with _lock:
        data = load()
        data.setdefault("course_names", {})[code] = name
        for r in data["timetable"] + data["assignments"] + data["attendance"]:
            for key in ("course",):
                v = r.get(key) or ""
                if v.upper().startswith(code):
                    r[key] = name + v[len(code):]
                    changed += 1
        save(data)
    return changed


def clear_timetable():
    with _lock:
        data = load()
        data["timetable"] = []
        save(data)


def describe_classes(rows):
    if not rows:
        return ""
    by = {}
    for r in rows:
        by.setdefault((r["course"], r["start"], r["end"], r["venue"]), []).append(r["day"])
    names = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday",
             "Sat": "Saturday", "Sun": "Sunday"}

    def t12(hm):
        h, m = (int(x) for x in hm.split(":"))
        return f"{h % 12 or 12}:{m:02d} {'PM' if h >= 12 else 'AM'}"
    parts = []
    for (course, s, e, v), ds in by.items():
        dl = [names[d] for d in ds]
        days = dl[0] if len(dl) == 1 else ", ".join(dl[:-1]) + " and " + dl[-1]
        parts.append(f"{course} on {days}, {t12(s)} to {t12(e)}" + (f" in {v}" if v else ""))
    return "; ".join(parts)
