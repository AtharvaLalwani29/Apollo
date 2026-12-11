"""Read a VIT (FFCS) timetable from a screenshot, a photo, or text copied from VTOP.

Every registered class appears in the grid as SLOT-CODE-TYPE-ROOM, e.g. "D2-BACHY105-ETH-PRP209-ALL03".
Each slot always sits at the same day and time, so APOLLO only needs to read those codes and look the
slot up in the table below: it never has to guess positions in the picture.

Images are read with the Mac's built-in text recognition (Vision, the same engine as Live Text):
free, offline, and the image never leaves your Mac.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import college

# ── VIT slot grid (Fall 2026-27, from VTOP's Time Table page) ─────────
THEORY_TIMES = [("08:00", "08:50"), ("09:00", "09:50"), ("10:00", "10:50"), ("11:00", "11:50"), ("12:00", "12:50"),
                None, ("14:00", "14:50"), ("15:00", "15:50"), ("16:00", "16:50"), ("17:00", "17:50"),
                ("18:00", "18:50"), ("18:51", "19:00"), ("19:01", "19:50")]
LAB_TIMES = [("08:00", "08:50"), ("08:51", "09:40"), ("09:51", "10:40"), ("10:41", "11:30"), ("11:40", "12:30"),
             ("12:31", "13:20"), ("14:00", "14:50"), ("14:51", "15:40"), ("15:51", "16:40"), ("16:41", "17:30"),
             ("17:40", "18:30"), ("18:31", "19:20"), None]
THEORY_GRID = {
    "Mon": "A1 F1 D1 TB1 TG1 - A2 F2 D2 TB2 TG2 - V3",
    "Tue": "B1 G1 E1 TC1 TAA1 - B2 G2 E2 TC2 TAA2 - V4",
    "Wed": "C1 A1 F1 V1 V2 - C2 A2 F2 TD2 TBB2 - V5",
    "Thu": "D1 B1 G1 TE1 TCC1 - D2 B2 G2 TE2 TCC2 - V6",
    "Fri": "E1 C1 TA1 TF1 TD1 - E2 C2 TA2 TF2 TDD2 - V7",
    "Sat": "V8 X11 X12 Y11 Y12 - X21 Z21 Y21 W21 W22 - V9",
    "Sun": "V10 Y11 Y12 X11 X12 - Y21 Z21 X21 W21 W22 - V11",
}
LAB_START = {"Mon": (1, 31), "Tue": (7, 37), "Wed": (13, 43), "Thu": (19, 49), "Fri": (25, 55), "Sat": (71, 77), "Sun": (83, 89)}


def _build():
    slots = {}
    for day, row in THEORY_GRID.items():
        for col, slot in enumerate(row.split()):
            if slot != "-" and THEORY_TIMES[col]:
                slots.setdefault(slot, []).append((day, *THEORY_TIMES[col]))
    for day, (a, b) in LAB_START.items():
        for i in range(6):
            slots[f"L{a + i}"] = [(day, *LAB_TIMES[i])]
            slots[f"L{b + i}"] = [(day, *LAB_TIMES[6 + i])]
    return slots


SLOTS = _build()
KIND = {"ETH": "", "TH": "", "ELA": "Lab", "LO": "Lab", "LAB": "Lab", "EPJ": "Project", "SS": "Soft skills"}

# SLOT-CODE-TYPE[-ROOM][-ALL03]   (OCR sometimes reads 0 as O and 1 as I/l, so those are allowed and fixed)
_TOKEN = re.compile(r"\b([A-Z]{1,4}[0-9OIl]{1,2})\s*-\s*([A-Z]{3,5}[0-9OIl]{3}[A-Z]?)\s*-\s*(ETH|ELA|L[O0]|TH|EPJ|SS|LAB)"
                    r"(?:\s*-\s*([A-Z]{2,5}\s?[0-9OIl]{2,4}[A-Z]?))?", re.I)


def _digits(s):
    head = re.match(r"[A-Za-z]+", s).group(0)
    return head.upper() + s[len(head):].replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")


def extract(text):
    """All SLOT-CODE-TYPE-ROOM entries in some text → [(slot, code, type, room)]."""
    text = re.sub(r"-\s*\n\s*", "-", text or "")             # cells split over two lines: "D2-BACHY105-ETH-\nPRP209"
    out, seen = [], set()
    for m in _TOKEN.finditer(text):
        slot, code, typ, room = m.groups()
        slot, code = _digits(slot), _digits(code)
        typ = typ.upper().replace("0", "O")
        room = _digits(room.replace(" ", "")) if room else ""
        if room.upper().startswith("ALL"):
            room = ""
        key = (slot, code, typ)
        if slot in SLOTS and key not in seen:
            seen.add(key)
            out.append((slot, code, typ, room))
    return out


def known_names():
    """Course names learned from the VTOP sync: code → name."""
    names = {}
    try:
        data = college.load()
        names.update(data.get("course_names", {}))
        for r in data["attendance"]:
            key = r.get("vtop") or ""
            if "-" in key:
                names.setdefault(key.split("-")[0], r["course"].rsplit(" (", 1)[0])
    except Exception:
        pass
    return names


def to_classes(entries, names=None):
    """Expand slots to day/time rows, joining back-to-back lab slots (L5 + L6) into one session."""
    names = names if names is not None else known_names()
    rows = []
    for slot, code, typ, room in entries:
        base = names.get(code, code)
        kind = KIND.get(typ, typ.title())
        course = f"{base} {kind}".strip() if kind else base
        venue = re.sub(r"^([A-Z]+)(\d)", r"\1 \2", room) if room else ""
        for day, start, end in SLOTS[slot]:
            rows.append({"day": day, "start": start, "end": end, "course": course, "venue": venue, "code": code, "slot": slot})
    rows.sort(key=lambda r: (college._ORDER.index(r["day"]), r["start"]))
    merged = []
    for r in rows:
        prev = merged[-1] if merged else None
        if (prev and prev["day"] == r["day"] and prev["course"] == r["course"] and prev["venue"] == r["venue"]
                and 0 <= college._hm(r["start"]) - college._hm(prev["end"]) <= 11):
            prev["end"] = r["end"]
            prev["slot"] += "+" + r["slot"]
        else:
            merged.append(dict(r))
    return merged


# ── reading images ───────────────────────────────────────────────────
class ImageReadError(RuntimeError):
    pass


def _vision():
    try:
        import Vision  # noqa: F401
        from Foundation import NSURL  # noqa: F401
        return True
    except ImportError:
        pass
    if sys.platform != "darwin":
        raise ImageReadError("Reading images needs a Mac.")
    print("Installing the Mac text-recognition bridge for Python (one time)…", flush=True)
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pyobjc-framework-Vision"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise ImageReadError("I couldn't set up image reading. In Terminal run: "
                             f"{sys.executable} -m pip install pyobjc-framework-Vision")
    return True


def ocr_lines(path):
    """Text in an image as [(text, x, y, w, h)] with 0-1 coordinates (y measured from the top)."""
    _vision()
    import Vision
    from Foundation import NSURL
    url = NSURL.fileURLWithPath_(str(path))
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    ok = handler.performRequests_error_([req], None)
    if isinstance(ok, tuple):
        ok = ok[0]
    if not ok:
        raise ImageReadError("The Mac couldn't read that image.")
    lines = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        b = obs.boundingBox()
        lines.append((str(cands[0].string()), b.origin.x, 1 - b.origin.y - b.size.height, b.size.width, b.size.height))
    return lines


def join_cells(lines):
    """Put each cell's second line (the room) back after its first: 'D2-BACHY105-ETH-' + 'PRP209-ALL03'."""
    lines = sorted(lines, key=lambda l: (round(l[2], 3), l[1]))
    used, out = set(), []
    for i, (t, x, y, w, h) in enumerate(lines):
        if i in used:
            continue
        text = t.strip()
        if text.endswith("-"):
            cx = x + w / 2
            best = None
            for j, (t2, x2, y2, w2, h2) in enumerate(lines):
                if j == i or j in used or y2 <= y or y2 - y > 3 * h:
                    continue
                if x2 - 0.01 <= cx <= x2 + w2 + 0.01:
                    if best is None or y2 < lines[best][2]:
                        best = j
            if best is not None:
                used.add(best)
                text += lines[best][0].strip()
        out.append(text)
    return "\n".join(out)


def from_image(path):
    lines = ocr_lines(path)
    if not lines:
        raise ImageReadError("I couldn't find any text in that image.")
    return from_text(join_cells(lines))


def from_text(text):
    entries = extract(text)
    return {"classes": to_classes(entries), "entries": entries}


def latest_screenshot():
    """Newest screenshot (where macOS saves them, usually the Desktop) from the last day."""
    folder = Path.home() / "Desktop"
    try:
        loc = subprocess.run(["defaults", "read", "com.apple.screencapture", "location"],
                             capture_output=True, text=True).stdout.strip()
        if loc:
            folder = Path(os.path.expanduser(loc))
    except Exception:
        pass
    pics = [p for p in folder.glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".heic")]
    pics.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return pics[0] if pics else None


def save(classes, replace=False):
    if replace:
        college.clear_timetable()
    return college.add_many([{k: c[k] for k in ("day", "start", "end", "course", "venue")} for c in classes])


def describe(classes):
    if not classes:
        return ""
    courses = sorted({c["course"] for c in classes})
    days = len({c["day"] for c in classes})
    return (f"{len(classes)} class sessions across {days} day{'s' if days != 1 else ''}: "
            + ", ".join(courses[:6]) + (f" and {len(courses) - 6} more" if len(courses) > 6 else ""))
