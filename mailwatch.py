"""Finds important unread email for the proactive greeting and away reports.

Read-only: it never marks anything as read, moves or deletes mail.
Uses Gmail over IMAP when APOLLO_EMAIL is set (password in Keychain, see README),
otherwise the Apple Mail app, but only if Mail is already open.
"""
import datetime
import email
import email.header
import email.utils
import html
import imaplib
import json
import re
import subprocess
import threading

import config

ANNOUNCED_FILE = config.DATA_DIR / "mail_announced.json"
QUIET_ONLY = {"otp", "verification"}   # codes expire fast; never worth announcing on their own
NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_lock = threading.Lock()
LAST_DIGEST = []        # the mails Apollo last told you about, so "read the first one" works


# ── deciding what's important ────────────────────────────────────────
def _kw_rx(kw):
    # Short all-caps words (CAT, FAT, DA, VIT) must match exactly so "cat" or "data" don't count.
    if kw.isupper() and len(kw) <= 5:
        return re.compile(r"(?<![A-Za-z])" + re.escape(kw) + r"(?![A-Za-z])")
    return re.compile(r"\b" + re.escape(kw) + r"\b", re.I)


_IMPORTANT = [(k, _kw_rx(k)) for k in config.IMPORTANT_KEYWORDS]
_URGENT = [(k, _kw_rx(k)) for k in config.URGENT_KEYWORDS]


def classify(name, addr, subject):
    """(important, urgent) for one email, judged on sender and subject only."""
    hay = f"{name} {subject}"
    who = f"{name} {addr}".lower()
    hits = [k for k, rx in _IMPORTANT if rx.search(hay)]
    real = [k for k in hits if k.lower() not in QUIET_ONLY]
    vip = any(v.lower() in who for v in config.VIP_SENDERS)
    dom = addr.lower().rsplit("@", 1)[-1] if "@" in addr else ""
    college = any(dom == d or dom.endswith("." + d) for d in config.IMPORTANT_DOMAINS)
    important = bool(real) or vip or college
    urgent = important and any(rx.search(subject) for _, rx in _URGENT)
    return important, urgent


# ── reading the mailbox ──────────────────────────────────────────────
def _decode(value):
    out = []
    for part, charset in email.header.decode_header(value or ""):
        if isinstance(part, bytes):
            out.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(part)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return html.unescape(s)


def _body_text(msg, limit=1500):
    plain, rich = None, None
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() != "text" or part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if part.get_content_subtype() == "plain" and plain is None:
            plain = text
        elif part.get_content_subtype() == "html" and rich is None:
            rich = _strip_html(text)
    text = plain or rich or ""
    text = re.sub(r"https?://\S+", "", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _keychain_password():
    for extra in (["-a", config.EMAIL_ADDRESS], []):
        r = subprocess.run(["security", "find-generic-password", "-s", config.KEYCHAIN_SERVICE, *extra, "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    raise RuntimeError("no email password in Keychain")


def _fetch_imap(days=2, limit=40):
    mails = []
    M = imaplib.IMAP4_SSL(config.IMAP_HOST, timeout=20)
    try:
        M.login(config.EMAIL_ADDRESS, _keychain_password())
        M.select("INBOX", readonly=True)
        uids = None
        if "gmail" in config.IMAP_HOST:
            try:   # Gmail can skip Promotions/Social for us
                typ, data = M.uid("SEARCH", "X-GM-RAW",
                                  f'"is:unread newer_than:{days}d -category:promotions -category:social"')
                if typ == "OK":
                    uids = data[0].split()
            except imaplib.IMAP4.error:
                uids = None
        if uids is None:
            since = (datetime.date.today() - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
            typ, data = M.uid("SEARCH", None, "UNSEEN", "SINCE", since)
            uids = data[0].split() if typ == "OK" else []
        for uid in reversed(uids[-limit:]):
            typ, data = M.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])")
            raw = next((d[1] for d in data if isinstance(d, tuple)), None)
            if not raw:
                continue
            h = email.message_from_bytes(raw)
            name, addr = email.utils.parseaddr(_decode(h.get("From")))
            subject = _decode(h.get("Subject")) or "(no subject)"
            important, urgent = classify(name, addr, subject)
            if not important:
                continue
            body = ""
            typ, data = M.uid("FETCH", uid, "(BODY.PEEK[]<0.200000>)")
            full = next((d[1] for d in data if isinstance(d, tuple)), None)
            if full:
                body = _body_text(email.message_from_bytes(full))
            mails.append({"id": (h.get("Message-ID") or f"uid-{uid.decode()}").strip(),
                          "name": name, "addr": addr, "subject": subject,
                          "date": h.get("Date", ""), "urgent": urgent, "body": body})
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return mails


# Fast version: fetch read-status and date of all inbox messages in two bulk requests, pick the
# recent unread ones inside AppleScript, then only look up details for those few. (Asking Mail for
# "messages whose read status is false" checks every message one by one and can take minutes.)
_MAIL_LIST = '''
set cutoff to (current date) - (%DAYS% * days)
set out to ""
tell application "Mail"
  set mb to inbox
  set rs to read status of every message of mb
  set ds to date received of every message of mb
  set picked to {}
  repeat with i from 1 to count of rs
    if (item i of rs) is false then
      if (item i of ds) > cutoff then set end of picked to i
    end if
    if (count of picked) is greater than or equal to 40 then exit repeat
  end repeat
  repeat with i in picked
    set m to message (contents of i) of mb
    set out to out & (contents of i) & "\u2016" & (message id of m) & "\u2016" & (sender of m) & "\u2016" & (subject of m) & "\u2016" & ((date received of m) as «class isot» as string) & "\u00b6"
  end repeat
end tell
return out'''

_MAIL_BODY = '''
tell application "Mail"
  set m to message {idx} of inbox
  if message id of m is "{mid}" then return content of m
  return ""
end tell'''


def _mail_app_running():
    return subprocess.run(["pgrep", "-x", "Mail"], capture_output=True).returncode == 0


def _fetch_mail_app(days=2):
    if not _mail_app_running():      # never pop Mail open in the background
        return None
    try:
        r = subprocess.run(["osascript", "-e", _MAIL_LIST.replace("%DAYS%", str(int(days)))],
                           capture_output=True, text=True, timeout=45)
    except subprocess.TimeoutExpired:
        raise RuntimeError("the Mail app took too long to answer. Connecting Gmail directly "
                           "(App Password, see UPDATE-9.md) is much faster")
    if r.returncode != 0:
        raise RuntimeError("the Mail app refused: " + (r.stderr.strip()[:150] or "unknown error"))
    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    mails = []
    for row in r.stdout.strip().split("¶"):
        parts = row.split("‖")
        if len(parts) != 5:
            continue
        idx, mid, sender, subject, when = (p.strip() for p in parts)
        try:
            if datetime.datetime.fromisoformat(when) < cutoff:
                continue
        except ValueError:
            pass
        name, addr = email.utils.parseaddr(sender)
        important, urgent = classify(name, addr, subject)
        if not important:
            continue
        body = ""
        safe = mid.replace('"', "").replace("\\", "")
        try:
            b = subprocess.run(["osascript", "-e", _MAIL_BODY.format(idx=int(idx) if idx.isdigit() else 1, mid=safe)],
                               capture_output=True, text=True, timeout=20)
            if b.returncode == 0:
                body = re.sub(r"\s+", " ", b.stdout).strip()[:1500]
        except subprocess.TimeoutExpired:
            pass
        mails.append({"id": mid, "name": name, "addr": addr, "subject": subject or "(no subject)",
                      "date": when, "urgent": urgent, "body": body})
    return mails


def available():
    return bool(config.EMAIL_ADDRESS) or _mail_app_running()


def check(days=2):
    """Important unread mail from the last couple of days, newest first. Each has 'new': True
    if Apollo hasn't told you about it yet. Returns None if no mailbox is reachable."""
    with _lock:
        if config.EMAIL_ADDRESS:
            mails = _fetch_imap(days)
        else:
            mails = _fetch_mail_app(days)
        if mails is None:
            return None
        told = set(_load_announced())
        for m in mails:
            m["new"] = m["id"] not in told
        return mails


def _load_announced():
    try:
        return json.loads(ANNOUNCED_FILE.read_text())
    except (OSError, ValueError):
        return []


def mark_announced(mails):
    ids = _load_announced()
    ids += [m["id"] for m in mails if m["id"] not in ids]
    ANNOUNCED_FILE.write_text(json.dumps(ids[-500:]))


# ── saying it out loud ───────────────────────────────────────────────
def who(m):
    name = re.sub(r"[\"']", "", m.get("name") or "").strip()
    if name and "@" not in name and not re.search(r"no.?reply", name, re.I):
        return name
    dom = (m.get("addr") or "").rsplit("@", 1)[-1]
    if "vit.ac.in" in dom or "vitstudent.ac.in" in dom:
        return "VIT"
    label = dom.split(".")[-2] if dom.count(".") >= 1 else dom
    return label.upper() if len(label) <= 4 else label.capitalize() or "someone"


def topic(m, words=10):
    s = re.sub(r"^\s*((re|fw|fwd|aw)\s*:\s*)+", "", m.get("subject") or "", flags=re.I)
    s = re.sub(r"[^\w\s&/,.:()'-]", "", s).strip(" -:")
    w = s.split()
    return " ".join(w[:words]) + ("…" if len(w) > words else "") or "no subject"


def count_words(n):
    return NUMBER_WORDS[n] if n < len(NUMBER_WORDS) else str(n)


def digest(mails, intro="You received", most=3):
    """'You received three important emails: one from VIT about CAT 2 schedule, …'"""
    n = len(mails)
    if n == 0:
        return ""
    if n == 1:
        m = mails[0]
        return f"{intro} an important email from {who(m)} about {topic(m)}."
    items = [f"one from {who(m)} about {topic(m, 8)}" for m in mails[:most]]
    listed = ", ".join(items[:-1]) + (", and " if n <= most else ", ") + items[-1]
    more = n - most
    tail = f", and {count_words(more)} more" if more > 0 else ""
    return f"{intro} {count_words(n)} important emails: {listed}{tail}."


def remember_digest(mails):
    LAST_DIGEST[:] = list(mails)


def read_aloud(which):
    """Text for 'read the first one' etc., or None if Apollo hasn't mentioned any mail."""
    if not LAST_DIGEST:
        return None
    idx = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2,
           "three": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1,
           "it": 0, "that": 0, "this": 0}.get(which, 0)
    try:
        m = LAST_DIGEST[idx]
    except IndexError:
        return f"I only mentioned {count_words(len(LAST_DIGEST))}."
    body = m.get("body") or "There's no text in it, just the subject."
    return f"From {who(m)}, subject: {topic(m, 20)}. {body}"
