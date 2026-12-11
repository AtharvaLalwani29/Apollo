"""APOLLO's dashboard: a page on your own Mac at http://localhost:7777

Only reachable from this Mac. Every change needs a secret token that's built into the page,
so other websites open in your browser can't control Apollo.
"""
import datetime
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import college
import config
import mailwatch
import phone
import sitewatch

PORT = getattr(config, "DASHBOARD_PORT", 7777)
URL = f"http://localhost:{PORT}"
PAGE = Path(__file__).resolve().parent / "dashboard.html"
TOKEN = secrets.token_urlsafe(24)
STARTED = time.time()
SETTINGS = {"muted": bool, "voice_lock": bool, "phone_alerts": bool, "voice_engine": str, "kokoro_voice": str}

_mail = {"items": None, "checked": None, "error": "", "busy": False}
_ask_lock = threading.Lock()
APOLLO = None


# ── data for the page ────────────────────────────────────────────────
def _mail_view(m):
    return {"who": mailwatch.who(m), "subject": mailwatch.topic(m, 14), "urgent": bool(m.get("urgent")),
            "snippet": (m.get("body") or "")[:220], "addr": m.get("addr", "")}


def refresh_mail():
    if _mail["busy"]:
        return
    _mail["busy"] = True

    def go():
        try:
            items = mailwatch.check()
            if items is None:
                _mail["error"] = "Open the Mail app or connect Gmail so I can check your email."
                _mail["items"] = []
            else:
                _mail["items"], _mail["error"] = items, ""
        except Exception as e:
            _mail["error"] = f"Couldn't check email: {e}"
        _mail["checked"] = time.time()
        _mail["busy"] = False
    threading.Thread(target=go, daemon=True).start()


_sys = {"t": 0, "data": {}}


def system_stats():
    """CPU load, memory in use and battery for the HUD (cached for 20 s, never fails)."""
    import os
    import re as _re
    import subprocess
    if time.time() - _sys["t"] < 20:
        return _sys["data"]
    d = {}
    try:
        cores = os.cpu_count() or 1
        d["cpu"] = min(100, round(os.getloadavg()[0] / cores * 100))
    except (OSError, AttributeError):
        pass
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3).stdout
        m = _re.search(r"(\d+)%;\s*([a-z ]+)", out)
        if m:
            d["battery"], d["charging"] = int(m.group(1)), m.group(2).strip() in ("charging", "charged", "finishing charge")
    except Exception:
        pass
    try:
        total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3).stdout)
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3).stdout
        page = int(_re.search(r"page size of (\d+)", vm).group(1))
        used = sum(int(_re.search(rf"{k}:\s+(\d+)", vm).group(1)) for k in
                   ("Pages active", "Pages wired down", "Pages occupied by compressor")) * page
        d["memory"] = round(used / total * 100)
        d["memory_gb"] = round(total / 2**30)
    except Exception:
        pass
    _sys.update(t=time.time(), data=d)
    return d


def _recent(n=8):
    f = config.LOG_DIR / f"{datetime.date.today().isoformat()}.jsonl"
    try:
        lines = f.read_text().strip().splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            d = json.loads(line)
            out.append({"t": d.get("t", "")[11:16], "user": d.get("user", ""), "apollo": d.get("apollo", "")})
        except ValueError:
            pass
    return out


def state():
    a = APOLLO
    from proactive import time_greeting
    mouth = getattr(a, "mouth", None)
    sites = []
    try:
        st = json.loads(sitewatch.STATE_FILE.read_text())
    except (OSError, ValueError):
        st = {}
    for s in sitewatch.sites():
        sites.append({**s, "checked": st.get(s["url"], {}).get("checked")})
    mail_items = _mail["items"] if _mail["items"] is not None else list(mailwatch.LAST_DIGEST)
    p = getattr(a, "proactive", None)
    return {
        "greeting": time_greeting(),
        "user": config.USER_NAME,
        "apollo": {
            "state": getattr(a, "state", "offline"), "detail": getattr(a, "detail", ""),
            "paused": bool(getattr(a, "paused", False)), "mode": getattr(a, "mode", ""),
            "model": config.MODEL, "uptime_min": int((time.time() - STARTED) / 60),
            "voice_engine": (mouth.engine() if mouth else config.get_setting("voice_engine")) or "mac",
            "kokoro_voice": config.get_setting("kokoro_voice") or getattr(config, "KOKORO_VOICE", ""),
            "kokoro_ok": bool(mouth and getattr(mouth, "kokoro", None)),
            "voices": getattr(config, "KOKORO_VOICES", {}),
            "muted": bool(config.get_setting("muted")), "voice_lock": bool(config.get_setting("voice_lock")),
            "phone_alerts": bool(config.get_setting("phone_alerts")), "ntfy_topic": config.get_setting("ntfy_topic"),
        },
        "mail": {"items": [_mail_view(m) for m in mail_items[:8]], "checked": _mail["checked"],
                 "error": _mail["error"], "busy": _mail["busy"]},
        "away": {"report": getattr(p, "last_report", "") if p else "",
                 "away_now": bool(p and p.away_since)},
        "sites": sites,
        "recent": _recent(),
        "system": system_stats(),
        "college": college.summary(),
    }


def pulse():
    """Tiny, fast status for the voice wave: state, speaking, and the live microphone level (0-1)."""
    a = APOLLO
    if a is None:
        return {"state": "offline"}
    mouth, ears = getattr(a, "mouth", None), getattr(a, "ears", None)
    level = 0.0
    try:
        if ears is not None and ears.levels:
            level = min(1.0, float(ears.levels[-1]) / max(ears.threshold * 4, 1e-4))
    except Exception:
        pass
    speaking = bool(getattr(mouth, "speaking", False))
    state = "paused" if getattr(a, "paused", False) else ("speaking" if speaking else getattr(a, "state", "idle"))
    return {"state": state, "level": round(level, 3)}


def ask(text):
    a = APOLLO
    if a is None:
        return "APOLLO isn't running."
    with _ask_lock:
        before = a.last_reply
        a.handle(text)
        return a.last_reply if a.last_reply != before else (a.last_reply or "Done.")


def action(name):
    a = APOLLO
    if name == "pause" and a:
        a.paused = True
        return "Paused. I'm not listening."
    if name == "resume" and a:
        a.paused = False
        return "Listening again."
    if name == "check_mail":
        refresh_mail()
        return "Checking your email…"
    if name == "check_sites":
        threading.Thread(target=sitewatch.check_all, daemon=True).start()
        return "Checking your websites…"
    if name == "test_phone":
        if not config.get_setting("ntfy_topic"):
            phone.turn_on()
        ok = phone.send("APOLLO test", f"Hello {config.USER_NAME}, phone alerts work.", force=True)
        return "Test alert sent." if ok else "The test alert didn't go through. Check the internet connection."
    raise ValueError("unknown action")


# ── HTTP ─────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _local(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("localhost", "127.0.0.1")

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._local():
            return self._send(403, {"error": "forbidden"})
        if self.path in ("/", "/index.html"):
            html = PAGE.read_text().replace("__APOLLO_TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if self.path == "/api/pulse":
            return self._send(200, pulse())
        if self.path == "/api/state":
            try:
                return self._send(200, state())
            except Exception as e:
                return self._send(500, {"error": str(e)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._local() or self.headers.get("X-Apollo-Token") != TOKEN:
            return self._send(403, {"error": "forbidden"})
        try:
            limit = 20_000_000 if self.path == "/api/timetable/image" else 100_000
            n = min(int(self.headers.get("Content-Length") or 0), limit)
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/college":
                college.change(body.get("section"), body.get("action"), body.get("item"), body.get("id"))
                return self._send(200, {"ok": True})
            if self.path == "/api/timetable/image":
                import base64
                import tempfile
                import timetable_import as ti
                raw = base64.b64decode(str(body.get("data", "")).split(",", 1)[-1])
                suffix = Path(str(body.get("name", "x.png"))).suffix.lower() or ".png"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fh:
                    fh.write(raw)
                try:
                    found = ti.from_image(fh.name)
                except ti.ImageReadError as e:
                    return self._send(200, {"classes": [], "error": str(e)})
                finally:
                    Path(fh.name).unlink(missing_ok=True)
                return self._send(200, {"classes": found["classes"]})
            if self.path == "/api/timetable/text":
                import timetable_import as ti
                return self._send(200, {"classes": ti.from_text(str(body.get("text", ""))[:200000])["classes"]})
            if self.path == "/api/timetable/save":
                import timetable_import as ti
                classes = [c for c in body.get("classes", []) if isinstance(c, dict)][:200]
                return self._send(200, {"added": ti.save(classes, replace=bool(body.get("replace")))})
            if self.path == "/api/vtop/sync":
                import vtop
                return self._send(200, {"message": vtop.sync_from_browser()})
            if self.path == "/api/vtop/import":
                import vtop
                return self._send(200, {"message": vtop.import_text(str(body.get("text", ""))[:200000])})
            if self.path == "/api/classes/preview":
                rows, problems = college.parse_classes(str(body.get("text", ""))[:5000])
                return self._send(200, {"classes": rows, "problems": problems})
            if self.path == "/api/classes/add":
                rows, problems = college.parse_classes(str(body.get("text", ""))[:5000])
                return self._send(200, {"added": college.add_many(rows), "problems": problems})
            if self.path == "/api/classes/clear":
                college.clear_timetable()
                return self._send(200, {"ok": True})
            if self.path == "/api/setting":
                key, value = body.get("key"), body.get("value")
                if key not in SETTINGS:
                    raise ValueError("unknown setting")
                if key == "phone_alerts" and value:
                    phone.turn_on()
                config.set_setting(key, SETTINGS[key](value) if value is not None else None)
                return self._send(200, {"ok": True})
            if self.path == "/api/action":
                return self._send(200, {"ok": True, "message": action(body.get("name"))})
            if self.path == "/api/ask":
                text = str(body.get("text", "")).strip()[:500]
                if not text:
                    raise ValueError("empty")
                return self._send(200, {"ok": True, "reply": ask(text)})
        except Exception as e:
            return self._send(400, {"error": str(e)})
        self._send(404, {"error": "not found"})


def start(apollo):
    """Start the dashboard server in the background. Returns the URL, or None if the port is taken."""
    global APOLLO
    APOLLO = apollo
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        print(f"  (dashboard not started: {e})", flush=True)
        return None
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Dashboard: {URL}", flush=True)
    return URL
