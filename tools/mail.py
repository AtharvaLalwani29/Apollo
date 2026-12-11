"""Read-only email triage: finds unread mail and ranks what matters.

Two sources:
  • IMAP (Gmail, Yahoo, Zoho, iCloud…) when APOLLO_EMAIL is set — password comes from macOS Keychain
  • the Apple Mail app otherwise (works with any account you've added there, incl. Outlook/Exchange)
Apollo never sends, deletes or marks mail as read.
"""
import datetime
import email
import imaplib
import os
import re
import subprocess
from email.header import decode_header, make_header
from email.utils import parseaddr

import config
from . import tool, osascript

MAX_BODY_BYTES = 300_000


def _password():
    pw = os.getenv("APOLLO_EMAIL_PASSWORD")
    if pw:
        return pw
    r = subprocess.run(["security", "find-generic-password", "-s", config.KEYCHAIN_SERVICE,
                        "-a", config.EMAIL_ADDRESS, "-w"], capture_output=True, text=True)
    if r.returncode == 0:
        return r.stdout.strip()
    raise RuntimeError("no email password in Keychain — see 'Email setup' in the README")


def _decode(s):
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


def _snippet(msg, n=300):
    part = None
    if msg.is_multipart():
        for kind in ("text/plain", "text/html"):
            for p in msg.walk():
                if p.get_content_type() == kind and "attachment" not in str(p.get("Content-Disposition", "")):
                    part = p
                    break
            if part:
                break
    else:
        part = msg
    if part is None:
        return ""
    try:
        raw = part.get_payload(decode=True) or b""
        text = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
    except Exception:
        return ""
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(style|script).*?</\1>", " ", text)
        text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:n]


def score(sender, subject, snippet="", bulk=False):
    """Higher = more important. Simple, transparent rules you can tune in config.py."""
    s, blob, who = 0, f"{subject} {snippet}".lower(), sender.lower()
    if any(v.lower() in who for v in config.VIP_SENDERS):
        s += 5
    s += 2 * sum(1 for k in config.IMPORTANT_KEYWORDS if k in blob)
    if bulk:
        s -= 3
    if re.search(r"no-?reply|newsletter|marketing|promo|offers@|deals@|digest", who):
        s -= 2
    return s


def _from_imap(hours):
    since = (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%d-%b-%Y")
    M = imaplib.IMAP4_SSL(config.IMAP_HOST)
    rows = []
    try:
        M.login(config.EMAIL_ADDRESS, _password())
        M.select("INBOX", readonly=True)           # read-only: nothing gets marked as read
        _, data = M.search(None, "UNSEEN", "SINCE", since)
        ids = data[0].split()[-30:]
        for i in reversed(ids):
            _, d = M.fetch(i, "(RFC822.SIZE BODY.PEEK[HEADER])")
            size = int((re.search(rb"RFC822\.SIZE (\d+)", d[0][0]) or [0, b"0"])[1])
            msg = email.message_from_bytes(d[0][1])
            snippet = ""
            if size < MAX_BODY_BYTES:
                _, b = M.fetch(i, "(BODY.PEEK[])")
                snippet = _snippet(email.message_from_bytes(b[0][1]))
            name, addr = parseaddr(_decode(msg.get("From")))
            sender = f"{name} <{addr}>" if name else addr
            subject = _decode(msg.get("Subject")) or "(no subject)"
            bulk = bool(msg.get("List-Unsubscribe") or msg.get("List-Id"))
            rows.append((score(sender, subject, snippet, bulk), sender, subject, snippet))
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return rows


def _from_apple_mail():
    out = osascript('''
tell application "Mail"
  set out to ""
  set msgs to (messages of inbox whose read status is false)
  set n to count of msgs
  if n > 30 then set n to 30
  repeat with i from 1 to n
    set m to item i of msgs
    set out to out & (sender of m) & " ||| " & (subject of m) & linefeed
  end repeat
  return out
end tell''', timeout=90)
    rows = []
    for line in out.splitlines():
        if " ||| " in line:
            sender, subject = line.split(" ||| ", 1)
            rows.append((score(sender, subject), sender.strip(), subject.strip(), ""))
    return rows


@tool("Check unread emails and report the important ones. Use for 'any important mail?', 'check my inbox', etc.",
      {"hours": ("integer", "How far back to look in hours (default 24)")}, optional=("hours",))
def check_important_emails(hours=24):
    hours = max(1, int(hours or 24))
    if config.EMAIL_ADDRESS:
        rows, source = _from_imap(hours), config.EMAIL_ADDRESS
    else:
        rows, source = _from_apple_mail(), "Apple Mail"
    if not rows:
        return f"No unread emails ({source})."
    rows.sort(key=lambda r: r[0], reverse=True)
    important = [r for r in rows if r[0] >= 2]
    lines = []
    for sc, sender, subject, snip in rows[:12]:
        tag = "IMPORTANT" if sc >= 2 else "normal" if sc >= 0 else "low"
        lines.append(f"[{tag}] From {sender} — {subject}" + (f" — {snip[:160]}" if snip else ""))
    return (f"{len(rows)} unread ({source}), {len(important)} flagged important. Ranked:\n"
            + "\n".join(lines))
