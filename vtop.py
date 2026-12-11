"""Bring VTOP data into APOLLO: attendance and digital-assignment deadlines.

You log in to VTOP yourself (captcha and all). Then either:
  • "Apollo, sync VTOP": APOLLO reads the tables from your logged-in VTOP tab in Safari or Chrome, or
  • on any VTOP page press ⌘A, ⌘C and paste it into the dashboard's "Import from VTOP" box.

APOLLO only reads. It never stores your password, never logs in for you, never submits anything.
"""
import datetime
import json
import re
import subprocess
import uuid

import college

TYPES = {"ETH": "Theory", "TH": "Theory", "ELA": "Lab", "LO": "Lab", "LAB": "Lab", "EPJ": "Project",
         "PJT": "Project", "SS": "Soft skills", "EMB": "Embedded"}
_CODE = r"[A-Z]{3,5}\d{3}[A-Z]?"
_COURSE_RX = re.compile(r"^\s*(\d{1,2})\s+(" + _CODE + r")\s*-\s*(.+?)\s+(ETH|ELA|LO|TH|LAB|EPJ|PJT|SS|EMB)\s+(\d{1,3}(?:\.\d+)?)\b", re.I)
_DATE = r"(\d{2})-(\d{2})-(\d{4})"
_DA_RX = re.compile(r"^\s*(\d{1,2})\s+(.+?)\t+(.+?)\t+" + _DATE + r"(?:\t+(.*))?$")


def parse(text):
    """Text copied from VTOP (tables arrive tab-separated) → {"courses": [...], "das": [...]}."""
    courses, das = [], []
    for raw in (text or "").splitlines():
        line = raw.replace("\xa0", " ").rstrip()
        if not line.strip():
            continue
        m = _COURSE_RX.match(line.replace("\t", " "))
        if m:
            _, code, name, typ, pct = m.groups()
            courses.append({"code": code.upper(), "name": re.sub(r"\s+", " ", name).strip(),
                            "type": typ.upper(), "pct": float(pct)})
            continue
        m = _DA_RX.match(re.sub(r" {2,}", "\t", line))
        if m:
            _, course, title, d, mo, y, uploaded = m.groups()
            try:
                due = datetime.datetime(int(y), int(mo), int(d), 23, 59)
            except ValueError:
                continue
            das.append({"course": course.strip(), "title": title.strip(), "due": due.strftime("%Y-%m-%dT%H:%M"),
                        "uploaded": bool((uploaded or "").strip())})
    if not das:
        das = _das_without_tabs(text, [c["name"] for c in courses])
    return {"courses": courses, "das": das}


def _das_without_tabs(text, names):
    """Pasted text sometimes loses its column breaks: split 'Basic Engineering Expt.No.9 22-10-2026'
    using the course names we know."""
    try:
        names = names + [r["course"].rsplit(" (", 1)[0] for r in college.load()["attendance"]]
    except Exception:
        pass
    names = sorted({n for n in names if n}, key=len, reverse=True)
    out = []
    for raw in (text or "").splitlines():
        m = re.match(r"^\s*\d{1,2}\s+(.+?)\s+" + _DATE + r"\s*(.*)$", raw.replace("\t", " "))
        if not m:
            continue
        body, d, mo, y, rest = m.groups()
        course = next((n for n in names if body.lower().startswith(n.lower() + " ")), None)
        if not course:
            continue
        try:
            due = datetime.datetime(int(y), int(mo), int(d), 23, 59)
        except ValueError:
            continue
        out.append({"course": course, "title": body[len(course):].strip(), "due": due.strftime("%Y-%m-%dT%H:%M"),
                    "uploaded": bool(rest.strip())})
    return out


def label(c):
    kind = TYPES.get(c["type"], c["type"].title())
    return f"{c['name']} ({kind})"


def apply(data):
    """Put parsed VTOP data into the dashboard's college data. Returns a short summary dict."""
    with college._lock:
        store = college.load()
        # attendance: one row per course + type, matched by code
        att = store["attendance"]
        updated = 0
        for c in data["courses"]:
            key = f"{c['code']}-{c['type']}"
            row = next((r for r in att if r.get("vtop") == key), None)
            if row is None:
                row = {"id": uuid.uuid4().hex[:8], "vtop": key}
                att.append(row)
            row.update({"course": label(c), "pct": c["pct"], "attended": None, "total": None,
                        "synced": datetime.datetime.now().isoformat(timespec="minutes")})
            updated += 1
        # digital assignments: added once, then kept up to date (your ticks stay)
        tasks = store["assignments"]
        new = 0
        for d in data["das"]:
            key = f"{d['course']}|{d['title']}".lower()
            row = next((t for t in tasks if t.get("vtop") == key), None)
            if row is None:
                tasks.append({"id": uuid.uuid4().hex[:8], "vtop": key, "title": d["title"], "course": d["course"],
                              "due": d["due"], "done": d["uploaded"]})
                new += 1
            else:
                row["due"] = d["due"]
                if d["uploaded"]:
                    row["done"] = True
        college.save(store)
    low = sorted(data["courses"], key=lambda c: c["pct"])
    return {"courses": updated, "das": len(data["das"]), "new_das": new,
            "lowest": f"{label(low[0])} at {low[0]['pct']:g}%" if low else ""}


def import_classes(text):
    """Classes from a VTOP Time Table page in the same text, if any. Returns how many were saved."""
    import timetable_import as ti
    found = ti.from_text(text)
    return len(found["classes"]), (ti.save(found["classes"]) if found["classes"] else 0)


def summary_text(s):
    if s.get("classes"):
        extra = f" Also read {s['classes']} class sessions from your timetable" + (f", {s['new_classes']} new." if s.get("new_classes") else ".")
    else:
        extra = ""
    if not s["courses"] and not s["das"] and s.get("classes"):
        return extra.strip().replace("Also read", "Read")
    if not s["courses"] and not s["das"]:
        return ("I couldn't find any courses or assignments in that. Open the VTOP home page "
                "(the one with Current Semester Course Registration Details) and try again.")
    parts = []
    if s["courses"]:
        parts.append(f"attendance for {s['courses']} course{'s' if s['courses'] != 1 else ''}")
    if s["das"]:
        parts.append(f"{s['das']} digital assignment{'s' if s['das'] != 1 else ''}"
                     + (f", {s['new_das']} new" if s["new_das"] else ""))
    text = "Synced from VTOP: " + " and ".join(parts) + "."
    if s["lowest"]:
        text += f" Your lowest attendance is {s['lowest']}."
    return text + extra


def import_text(text):
    s = apply(parse(text))
    s["classes"], s["new_classes"] = import_classes(text)
    return summary_text(s)


# ── reading straight from your logged-in browser tab ─────────────────
_JS = ("JSON.stringify(Array.from(document.querySelectorAll('table tr')).map(function(r){"
       "return Array.from(r.cells).map(function(c){return c.innerText.replace(/\\s+/g,' ').trim();}).join('\\t');}))")

_SAFARI = '''
tell application "Safari"
  repeat with w in windows
    repeat with t in tabs of w
      if URL of t contains "vtop" then return do JavaScript "%s" in t
    end repeat
  end repeat
end tell
return "NO_TAB"'''

_CHROME = '''
tell application "Google Chrome"
  repeat with w in windows
    repeat with t in tabs of w
      if URL of t contains "vtop" then return execute t javascript "%s"
    end repeat
  end repeat
end tell
return "NO_TAB"'''

NEED_SAFARI = ("Safari isn't letting me read the page yet. In Safari open Settings, Advanced, tick "
               "'Show features for web developers', then in the Develop menu choose "
               "'Allow JavaScript from Apple Events'.")
NEED_CHROME = ("Chrome isn't letting me read the page yet. In Chrome open View, Developer, "
               "and choose 'Allow JavaScript from Apple Events'.")


def _running(app):
    return subprocess.run(["pgrep", "-x", app], capture_output=True).returncode == 0


def _read(app, template):
    js = _JS.replace("\\", "\\\\").replace('"', '\\"')
    r = subprocess.run(["osascript", "-e", template % js], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        err = r.stderr.lower()
        if "javascript" in err or "apple events" in err or "not allowed" in err:
            raise PermissionError(NEED_SAFARI if app == "Safari" else NEED_CHROME)
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout.strip()


def sync_from_browser():
    """Read every table on the open VTOP tab and import it. Returns a spoken summary."""
    tried = False
    for app, template in (("Safari", _SAFARI), ("Google Chrome", _CHROME)):
        if not _running(app):
            continue
        tried = True
        try:
            out = _read(app, template)
        except PermissionError as e:
            return str(e)
        except Exception as e:
            return f"I couldn't read VTOP from {app}: {e}"
        if out == "NO_TAB" or not out:
            continue
        try:
            rows = json.loads(out)
        except ValueError:
            return "VTOP's page didn't come through properly. Refresh it and try again."
        joined = "\n".join(r for r in rows if r)
        data = parse(joined)
        n_classes, new_classes = import_classes(joined)
        if n_classes and not data["courses"] and not data["das"]:
            return summary_text({"courses": 0, "das": 0, "new_das": 0, "lowest": "", "classes": n_classes, "new_classes": new_classes})
        if not data["courses"] and not data["das"]:
            return ("I can see VTOP, but not your courses or timetable. Open the VTOP home page or "
                    "Academics, Time Table, then ask me again.")
        s = apply(data)
        s["classes"], s["new_classes"] = n_classes, new_classes
        return summary_text(s)
    if not tried:
        return "Open VTOP in Safari or Chrome and log in first, then ask me to sync."
    return "I couldn't find a VTOP tab. Open VTOP in Safari or Chrome, log in, then ask me again."
