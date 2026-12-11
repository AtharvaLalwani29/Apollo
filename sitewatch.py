"""Watch websites for changes ("Apollo, watch internshala.com for data science").

Only public pages work: anything behind a login (like VTOP) shows Apollo the login page.
"""
import json
import re
import time
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests

import config

STATE_FILE = config.DATA_DIR / "watched_sites_state.json"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
LOGIN_ONLY = {"vtop"}


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "article",
             "td", "a", "span", "header", "footer", "title"}

    def __init__(self):
        super().__init__()
        self.lines, self.cur, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.cur.append(data)

    def flush(self):
        line = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if line:
            self.lines.append(line)
        self.cur = []


def meaningful(line):
    """Ignore lines that are just numbers, dates, times or counters (they change all the time)."""
    letters = re.findall(r"[A-Za-z]{3,}", line)
    if len(letters) < 2 or len(line) < 8:
        return False
    if re.search(r"\b(ago|updated|views?|cookies?|copyright|©)\b", line, re.I) and len(line) < 60:
        return False
    return True


def page_lines(url):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
    r.raise_for_status()
    p = _Text()
    p.feed(r.text)
    p.flush()
    seen, out = set(), []
    for line in p.lines:
        if meaningful(line) and line not in seen:
            seen.add(line)
            out.append(line[:300])
    return out[:600], r.url


# ── the list of watched sites ────────────────────────────────────────
def sites():
    return list(config.WATCH_SITES) + list(config.get_setting("watch_sites") or [])


def normalize_url(text):
    """'internshala dot com' / 'internshala.com/jobs' / a shortcut name → URL, or None."""
    t = text.strip().lower().rstrip(".!?")
    t = re.sub(r"\s+dot\s+", ".", t)
    t = re.sub(r"^(the|my)\s+", "", t)
    t = re.sub(r"\s+(website|site|page|web page)$", "", t)
    if t in config.WEBSITE_SHORTCUTS:
        return config.WEBSITE_SHORTCUTS[t]
    m = re.search(r"(https?://\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?)", t.replace(" ", ""))
    if m and "." in m.group(1):
        u = m.group(1)
        return u if u.startswith("http") else "https://" + u
    return None


def name_for(url):
    host = urlparse(url).netloc.replace("www.", "")
    for k, v in config.WEBSITE_SHORTCUTS.items():
        if v.rstrip("/") == url.rstrip("/"):
            return k.title() if len(k) > 4 else k.upper()
    return host


def add(url, keyword=None, name=None):
    current = config.get_setting("watch_sites") or []
    current = [s for s in current if s["url"] != url]
    current.append({"name": name or name_for(url), "url": url, "keyword": keyword or ""})
    config.set_setting("watch_sites", current)
    return current[-1]


def remove(query):
    q = query.lower().strip()
    current = config.get_setting("watch_sites") or []
    keep = [s for s in current if q not in s["name"].lower() and q not in s["url"].lower()]
    config.set_setting("watch_sites", keep)
    return len(current) - len(keep)


# ── checking ─────────────────────────────────────────────────────────
def _load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def check_all():
    """Returns a list of changes: {"name", "url", "new": [new lines], "note": str}."""
    state = _load_state()
    changes = []
    for site in sites():
        url, kw = site["url"], (site.get("keyword") or "").lower()
        try:
            lines, final_url = page_lines(url)
        except Exception as e:
            print(f"  (couldn't check {site['name']}: {e})", flush=True)
            continue
        old = state.get(url)
        state[url] = {"lines": lines, "checked": time.time()}
        if old is None:
            continue                       # first visit: just remember how it looks
        if "login" in final_url.lower() and "login" not in url.lower():
            continue                       # bounced to a login page; nothing useful to compare
        before = set(old.get("lines", []))
        new = [l for l in lines if l not in before]
        if kw:
            new = [l for l in new if kw in l.lower()]
        if not new:
            continue
        note = ""
        if len(before) and len(new) > 0.6 * max(len(lines), 1):
            note = "The page looks quite different, so it may have been redesigned."
        changes.append({"name": site["name"], "url": url, "new": new[:5], "note": note})
    STATE_FILE.write_text(json.dumps(state))
    return changes


def describe(change):
    first = change["new"][0]
    first = first if len(first) <= 120 else first[:117] + "…"
    more = len(change["new"]) - 1
    s = f"{change['name']} has something new: “{first}”"
    if more > 0:
        s += f", plus {more} more update{'s' if more > 1 else ''}"
    return s + "."
