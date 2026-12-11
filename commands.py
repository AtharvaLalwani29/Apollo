"""Direct commands handled without the AI model: instant, free and reliable.

handle(text, apollo) returns a reply, or None to let the brain deal with it.
"""
import re
import subprocess
import threading
from urllib.parse import quote_plus

import appcontrol
import config
import mailwatch
import phone
import sitewatch


def _clean(text):
    """Strip the wake word and politeness. Keeps the original letter case."""
    t = text.strip().strip(" .!?,")
    t = re.sub(r"^(hey\s+)?(apollo[,\s]+)", "", t, flags=re.I)
    t = re.sub(r"^(can you|could you|would you|please|will you)\s+", "", t, flags=re.I)
    t = re.sub(r"\s+(please|for me)$", "", t, flags=re.I)
    return t.strip()


# ── browser search ───────────────────────────────────────────────────
WHERE = r"(?P<where>google|the browser|browser|safari|chrome|youtube|the web|web|the internet|internet|online)"
SEARCH_RES = [
    re.compile(r"^(?:search|look up|google|find)\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in|using)\s+" + WHERE + r"$", re.I),
    re.compile(r"^(?:search|look)\s+(?:on\s+|in\s+)?" + WHERE + r"\s+(?:for\s+)?(?P<q>.+)$", re.I),
    re.compile(r"^google\s+(?P<q>.+)$", re.I),
    re.compile(r"^(?:show me|open)\s+(?:the\s+)?(?:search\s+)?results\s+for\s+(?P<q>.+)$", re.I),
    re.compile(r"^(?:search|look up)\s+(?:for\s+)?(?P<q>.+?)\s+and\s+(?:open|show)\s+(?:it|them|the results)"
               r"(?:\s+(?:in|on)\s+" + WHERE + r")?$", re.I),
]


def browser_search(t):
    for rx in SEARCH_RES:
        m = rx.match(t)
        if not m:
            continue
        q = m.group("q").strip()
        where = (m.groupdict().get("where") or "google").lower().replace("the ", "")
        if not q or q.lower() in ("it", "that", "this"):
            return None
        if where == "youtube":
            url = "https://www.youtube.com/results?search_query=" + quote_plus(q)
        else:
            url = "https://www.google.com/search?q=" + quote_plus(q)
        cmd = ["open", url]
        if where == "safari":
            cmd = ["open", "-a", "Safari", url]
        elif where == "chrome":
            cmd = ["open", "-a", "Google Chrome", url]
        subprocess.run(cmd, capture_output=True)
        place = "on YouTube" if where == "youtube" else f"in {where.title()}" if where in ("safari", "chrome") \
            else "in your browser"
        return f"Here are the results for {q} {place}."
    return None


# ── YouTube, typing, keys ────────────────────────────────────────────
ORD = r"(?P<ord>first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|top|last)"
YT_RES = [
    # "play the second video of lofi music on youtube", "play lofi music on youtube"
    re.compile(r"^(?:play|put on|open|watch|show me)\s+(?:the\s+)?(?:" + ORD + r"\s+)?(?:video|result)?\s*"
               r"(?:of|for|about|on|called)?\s*(?P<q>.+?)\s+(?:on|from|in)\s+youtube$", re.I),
    # "youtube lofi music", "play youtube video about black holes"
    re.compile(r"^(?:play\s+)?youtube\s+(?:video\s+)?(?:of|for|about|on)?\s*(?P<q>.+)$", re.I),
    # "play the first video" (uses the YouTube results page you have open)
    re.compile(r"^(?:play|open|click)\s+(?:the\s+)?" + ORD + r"\s+(?:video|result|one)$", re.I),
]
VIDEO_RES = [
    (re.compile(r"^(?:pause|stop)\s+(?:the\s+)?(?:video|youtube)$"), "pause"),
    (re.compile(r"^(?:resume|play|continue|unpause)\s+(?:the\s+)?(?:video|youtube)$"), "play"),
    (re.compile(r"^(?:next|skip(?:\s+to\s+the)?\s+next)\s+video$"), "next"),
    (re.compile(r"^(?:make\s+(?:it|the\s+video)\s+)?full\s*screen$|^(?:exit|leave)\s+full\s*screen$"), "fullscreen"),
    (re.compile(r"^(?:mute|unmute)\s+(?:the\s+)?(?:video|youtube)$"), "mute"),
    (re.compile(r"^(?:skip|go)\s+(?:ahead|forward)(?:\s+10\s+seconds)?$"), "forward"),
    (re.compile(r"^(?:go\s+back|rewind)(?:\s+10\s+seconds)?$"), "back"),
    (re.compile(r"^(?:turn\s+(?:on|off)\s+)?(?:captions|subtitles)(?:\s+(?:on|off))?$"), "captions"),
]
TYPE_RE = re.compile(r"^type\s+(?:out\s+)?(?P<q>.+?)(?:\s+(?:in|into|on)\s+(?:the\s+|my\s+|this\s+)?"
                     r"(?P<app>pages|notes|textedit|word|whatsapp|messages|chrome|safari|google|search\s*bar|"
                     r"document|doc|it|here))?(?P<enter>\s+and\s+(?:press|hit)\s+(?:enter|return|search))?$", re.I)
KEYS_RE = re.compile(r"^(?:press|hit)\s+(?P<k>(?:(?:cmd|command|shift|option|alt|ctrl|control)\s*(?:\+|plus)?\s*)*"
                     r"(?:enter|return|tab|space|delete|backspace|escape|esc|up|down|left|right|[a-z0-9]))(?:\s+key)?$", re.I)


def youtube(original):
    for rx in YT_RES:
        m = rx.match(original)
        if not m:
            continue
        gd = m.groupdict()
        q = (gd.get("q") or "").strip()
        if q.lower() in ("it", "that", "this", "something", "a video"):
            q = ""
        pos = appcontrol.ORDINALS.get((gd.get("ord") or "first").lower(), 1)
        return appcontrol.play_youtube(q, pos)
    return None


def typing(original):
    m = TYPE_RE.match(original)
    if m:
        text = m.group("q").strip().strip("\"'“”")
        app = (m.group("app") or "").lower()
        if app == "google":
            return browser_search("google " + text)
        enter = bool(m.group("enter")) or app.replace(" ", "") == "searchbar"
        if app in ("document", "doc", "it", "here", "search bar", "searchbar"):
            app = ""
        return appcontrol.type_text(text, app or None, press_enter=enter)
    t = original.lower()
    m = KEYS_RE.match(t)
    if m:
        keys = re.sub(r"\s*(\+|plus)\s*", "+", m.group("k").strip())
        keys = re.sub(r"(cmd|command|shift|option|alt|ctrl|control)\s+", r"\1+", keys)
        return appcontrol.press_keys(keys)
    for rx, action in VIDEO_RES:
        if rx.match(t):
            return appcontrol.video_control(action)
    return None


# ── watching websites ────────────────────────────────────────────────
WATCH_RE = re.compile(r"^(?:watch|monitor|keep an eye on|track|keep checking|keep watching)\s+(?P<what>.+?)"
                      r"(?:\s+for\s+(?P<kw>.+?))?(?:\s+(?:while i'm away|while i am away|when i'm away))?$")
UNWATCH_RE = re.compile(r"^(?:stop|don't|do not)\s+(?:watching|monitoring|tracking|checking)\s+(?P<what>.+)$")
LIST_WATCH_RE = re.compile(r"^(?:what|which)\s+(?:sites|websites|pages)\s+(?:are you|you're)\s+(?:watching|monitoring|tracking)"
                           r"|^(?:list|show)\s+(?:the\s+)?(?:watched|monitored)\s+(?:sites|websites|pages)")


def watching(t):
    if LIST_WATCH_RE.search(t):
        s = sitewatch.sites()
        if not s:
            return "I'm not watching any websites yet. Say, for example, watch internshala dot com."
        names = ", ".join(x["name"] + (f" for {x['keyword']}" if x.get("keyword") else "") for x in s)
        return f"I'm watching {names}, plus your important email."
    m = UNWATCH_RE.match(t)
    if m:
        what = re.sub(r"^(the\s+)", "", m.group("what")).replace(" dot ", ".")
        what = re.sub(r"\s+(website|site|page)$", "", what)
        n = sitewatch.remove(what)
        return f"Okay, I've stopped watching {what}." if n else f"I wasn't watching {what}."
    m = WATCH_RE.match(t)
    if not m:
        return None
    what, kw = m.group("what"), (m.group("kw") or "").strip()
    if re.search(r"\b(e-?mails?|mail|inbox|gmail)\b", what):
        return "I'm already keeping an eye on your important email, and I'll tell you when something comes in."
    if kw in ("changes", "updates", "anything new", "new stuff", "me", "anything"):
        kw = ""
    key = re.sub(r"^(the|my)\s+", "", what).strip()
    key = re.sub(r"\s+(website|site|page|portal)$", "", key)
    if key in sitewatch.LOGIN_ONLY:
        return ("VTOP needs a login with a captcha, so I can't watch it in the background. "
                "I'll keep watching your VIT emails instead, which is where most VTOP news arrives.")
    url = sitewatch.normalize_url(what)
    if not url:
        if kw or re.search(r"\b(website|site|page|portal)\b", what):
            return f"What's the web address? For example, say: watch {key.replace(' ', '')} dot com."
        return None            # e.g. "keep an eye on my battery": let the brain handle it
    site = sitewatch.add(url, keyword=kw)
    threading.Thread(target=sitewatch.check_all, daemon=True).start()   # take a first snapshot now
    extra = f" and tell you when something about {kw} appears" if kw else " and tell you when it changes"
    return (f"Okay, I'll check {site['name']} every {config.SITE_CHECK_MINUTES} minutes{extra}. "
            "Only public pages work, not ones that need a login.")


# ── reading the emails Apollo mentioned ──────────────────────────────
READ_RE = re.compile(r"^(?:read|open|what does|what's in|what is in)\s+(?:me\s+)?(?:the\s+)?"
                     r"(?P<n>first|second|third|fourth|fifth|last|1st|2nd|3rd|4th|5th|that|this|it)"
                     r"(?:\s+(?:one|email|e-mail|mail|message))?(?:\s+say)?$")


def read_mail(t):
    m = READ_RE.match(t)
    if not m:
        return None
    return mailwatch.read_aloud(m.group("n"))


# ── checking email ───────────────────────────────────────────────────
CHECK_MAIL_RE = re.compile(r"^(?:check|read|show|open)\s+(?:my\s+)?(?:new\s+|important\s+|unread\s+)*"
                           r"(?:e-?mails?|mails?|inbox|gmail)(?:\s+inbox)?$"
                           r"|^(?:do i have|have i got|did i get|any)\s+(?:any\s+)?(?:new\s+|important\s+|unread\s+)*"
                           r"(?:e-?mails?|mails?)(?:\s+today)?$"
                           r"|^(?:what's|what is)\s+in\s+my\s+inbox$")


def check_mail(t, apollo):
    if not CHECK_MAIL_RE.match(t):
        return None
    try:
        mails = mailwatch.check()
    except Exception as e:
        return f"I couldn't check your email: {e}."
    if mails is None:
        return ("I can't reach your email. Open the Mail app, or connect Gmail directly with an "
                "App Password so I can check it any time.")
    if not mails:
        return "No important unread emails from the last two days."
    p = getattr(apollo, "proactive", None)
    if p:
        p._tell_brain(mails)
    else:
        mailwatch.remember_digest(mails)
    mailwatch.mark_announced(mails)
    return mailwatch.digest(mails, intro="You have") + (" Want me to read it?" if len(mails) == 1
                                                         else " Want me to read any of them?")


# ── away report ──────────────────────────────────────────────────────
AWAY_RE = re.compile(r"^(?:what did i miss|what happened while i was (?:away|gone|out)|any updates"
                     r"|anything new|what's new|what did i miss while i was away)$")


def away_report(t, apollo):
    if not AWAY_RE.match(t):
        return None
    p = getattr(apollo, "proactive", None)
    if p and p.last_report:
        return p.last_report
    return None      # let the brain check mail etc.


# ── voice ────────────────────────────────────────────────────────────
VOICE_RES = [
    re.compile(r"^(?:change|switch)\s+(?:your\s+)?voice(?:\s+to\s+(?P<v>[\w ]+?))?$"),
    re.compile(r"^(?:use|try)\s+(?:the\s+|your\s+|my\s+)?(?P<v>[\w]+)(?:'s)?\s+voice$"),
    re.compile(r"^(?:talk|speak)\s+(?:like|as)\s+(?P<v>\w+)$"),
]


def voice(t, apollo):
    for rx in VOICE_RES:
        m = rx.match(t)
        if not m:
            continue
        v = (m.group("v") or "").strip()
        if v in ("mac", "old", "computer", "system", "robot", "the mac", "apple"):
            config.set_setting("voice_engine", "mac")
            return "Switched to the Mac voice."
        if v in ("natural", "new", "kokoro", "human", "normal", "default"):
            config.set_setting("voice_engine", "kokoro")
            config.set_setting("kokoro_voice", None)
            return _voice_ready(apollo, "Back to my natural voice.")
        if not v:
            if not apollo.mouth.kokoro:
                return apollo.mouth.kokoro_problem or "The natural voice isn't running right now."
            for name in ("george", "lewis", "fable"):
                apollo.mouth.speak_as(f"This is {name.title()}.", config.KOKORO_VOICES[name])
            return "Those were George, Lewis and Fable. Say, use Lewis's voice, to pick one."
        key = v.split()[0]
        if key in config.KOKORO_VOICES:
            config.set_setting("voice_engine", "kokoro")
            config.set_setting("kokoro_voice", config.KOKORO_VOICES[key])
            return _voice_ready(apollo, f"Done. This is how I sound as {key.title()}.")
        return ("I don't have that voice. I can be George, Lewis, Fable, Daniel, Michael, Adam, "
                "Emma, Isabella or Heart.")
    return None


def _voice_ready(apollo, ok):
    if apollo.mouth.kokoro:
        return ok
    return (apollo.mouth.kokoro_problem or "The natural voice isn't running right now.") + \
        " I'll switch once it's available."


# ── phone alerts ─────────────────────────────────────────────────────
PHONE_ON = re.compile(r"^(?:turn|switch)\s+on\s+(?:the\s+)?phone\s+(?:alerts|notifications)$"
                      r"|^(?:enable|start)\s+(?:the\s+)?phone\s+(?:alerts|notifications)$")
PHONE_OFF = re.compile(r"^(?:turn|switch)\s+off\s+(?:the\s+)?phone\s+(?:alerts|notifications)$"
                       r"|^(?:disable|stop)\s+(?:the\s+)?phone\s+(?:alerts|notifications)$")
PHONE_TEST = re.compile(r"^(?:send|try)\s+(?:me\s+)?a\s+test\s+(?:alert|notification)(?:\s+to\s+my\s+phone)?$")


def phone_alerts(t):
    if PHONE_ON.match(t):
        topic = phone.turn_on()
        print(f"\n   📱 ntfy topic:  {topic}\n      On your iPhone: install the free 'ntfy' app → + → "
              f"type that topic → Subscribe.\n", flush=True)
        return ("Phone alerts are on. Install the free ntfy app on your iPhone and subscribe to the "
                "topic shown on screen. Then say, send a test alert.")
    if PHONE_OFF.match(t):
        phone.turn_off()
        return "Phone alerts are off. I'll keep things for when you're back."
    if PHONE_TEST.match(t):
        if not config.get_setting("ntfy_topic"):
            return "Phone alerts aren't set up yet. Say, turn on phone alerts."
        ok = phone.send("APOLLO test", f"Hello {config.USER_NAME}, phone alerts work.", force=True)
        return "Sent. Check your phone." if ok else "That didn't go through. Check the internet connection."
    return None


# ── dashboard ────────────────────────────────────────────────────────
DASH_RE = re.compile(r"^(?:open|show|launch|bring up)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:apollo\s+)?(?:dashboard|home ?screen|control panel)$")


def open_dashboard(t):
    if not DASH_RE.match(t):
        return None
    try:
        import dashboard
    except ImportError:
        return "The dashboard isn't installed yet. It comes with update 10."
    subprocess.run(["open", dashboard.URL], capture_output=True)
    return "Here's your dashboard."


# ── voice lock ───────────────────────────────────────────────────────
LOCK_LOOSER = re.compile(r"^(?:make\s+)?(?:the\s+)?voice\s*lock\s+(?:less\s+strict|looser|more\s+lenient|easier)$"
                         r"|^(?:loosen|relax)\s+(?:the\s+)?voice\s*lock$")
LOCK_STRICTER = re.compile(r"^(?:make\s+)?(?:the\s+)?voice\s*lock\s+(?:more\s+strict|stricter|tighter|harder)$"
                           r"|^tighten\s+(?:the\s+)?voice\s*lock$")
LOCK_ONOFF = re.compile(r"^(?:turn|switch)\s+(?P<s>on|off)\s+(?:the\s+)?voice\s*lock$|^(?P<s2>enable|disable)\s+(?:the\s+)?voice\s*lock$")


def voice_lock(t, apollo):
    m = LOCK_ONOFF.match(t)
    if m:
        on = (m.group("s") or m.group("s2")) in ("on", "enable")
        config.set_setting("voice_lock", on)
        return "Voice lock is on. I'll only listen to you." if on else "Voice lock is off. I'll answer anyone."
    delta = -0.03 if LOCK_LOOSER.match(t) else 0.03 if LOCK_STRICTER.match(t) else None
    if delta is None:
        return None
    lock = getattr(apollo, "lock", None)
    if lock is None or not lock.trained:
        return "The voice lock isn't trained yet. Run ./run.sh --enroll in Terminal to train it."
    level = lock.adjust(delta)
    return (f"Done, a bit {'less strict' if delta < 0 else 'stricter'}. The unlock level is now {level:.2f}. "
            + ("If people near you can start talking to me, make it stricter again." if delta < 0 else
               "If I start ignoring you, make it less strict."))


# ── adding classes ───────────────────────────────────────────────────
ADD_CLASS_RE = re.compile(r"^(?:add|new|put in|save)\s+(?:a\s+)?(?:class|classes|lecture|lab)\b\s*(?P<rest>.*)$"
                          r"|^i\s+have\s+(?:a\s+)?(?:class|lecture|lab)\b\s*(?P<rest2>.*)$", re.I)


def add_class(original):
    m = ADD_CLASS_RE.match(original)
    if not m:
        return None
    import college
    rest = (m.group("rest") or m.group("rest2") or "").strip()
    if re.search(r"\blab\b", original, re.I) and not re.search(r"\blab\b", rest, re.I):
        rest = rest + " lab"
    rows, problems = college.parse_classes(rest)
    if not rows:
        why = problems[0]["why"] if problems else "it was empty"
        return (f"I didn't catch that ({why}). Say it like: add class DSA Lab Monday and Wednesday "
                "2 to 3:40 in SJT 502.")
    added = college.add_many(rows)
    if not added:
        return "That class is already in your timetable."
    return f"Added {college.describe_classes(rows)}."


# ── VTOP ─────────────────────────────────────────────────────────────
VTOP_RE = re.compile(r"^(?:sync|update|refresh|import|load|get)\s+(?:from\s+|my\s+)?vtop(?:\s+(?:data|attendance|details))?$"
                     r"|^(?:sync|update|refresh|check)\s+(?:my\s+)?(?:attendance|assignments|digital assignments)\s+(?:from|on)\s+vtop$")


def vtop_sync(t):
    if not VTOP_RE.match(t):
        return None
    import vtop
    return vtop.sync_from_browser()


# ── timetable from a screenshot ──────────────────────────────────────
READ_TT_RE = re.compile(r"^(?:read|scan|import|load|get|save)\s+(?:my\s+|the\s+)?(?:time\s*table|timetable|class schedule)"
                        r"(?:\s+(?:from\s+)?(?:the\s+|my\s+)?(?:latest\s+|last\s+)?(?:screenshot|image|picture|photo))?$")


def read_timetable(t):
    if not READ_TT_RE.match(t):
        return None
    import timetable_import as ti
    pic = ti.latest_screenshot()
    if not pic:
        return "I couldn't find a screenshot. Take one of your VTOP timetable, then ask me again."
    try:
        found = ti.from_image(pic)
    except ti.ImageReadError as e:
        return str(e)
    if not found["classes"]:
        return (f"I read {pic.name}, but didn't find any VIT class codes in it. Take a screenshot of the "
                "Time Table grid itself, then ask me again.")
    added = ti.save(found["classes"])
    return (f"Read your timetable from {pic.name}: {ti.describe(found['classes'])}. "
            + (f"Saved {added} new." if added else "They were all already saved.")
            + " Check the day ring on your dashboard.")


# ── renaming a course code ───────────────────────────────────────────
RENAME_RE = re.compile(r"^(?:rename|call|name)\s+(?P<code>[A-Za-z]{3,5}\s?\d{3}[A-Za-z]?)\s+(?:to|as)\s+(?P<name>.+)$", re.I)


def rename_course(original):
    m = RENAME_RE.match(original)
    if not m:
        return None
    import college
    code = m.group("code").replace(" ", "").upper()
    name = m.group("name").strip(" .\"'“”")
    n = college.rename_course(code, name)
    return f"Done. {code} is now {name}" + (f", updated in {n} places." if n else ". I'll use that name from now on.")


# ── entry point ──────────────────────────────────────────────────────
def handle(text, apollo):
    original = _clean(text)
    t = original.lower()
    if not t:
        return None
    for fn in (rename_course, add_class, youtube, typing, browser_search):
        reply = fn(original)
        if reply:
            return reply
    for fn in (read_timetable, vtop_sync, open_dashboard, watching, read_mail, phone_alerts):
        reply = fn(t)
        if reply:
            return reply
    for fn in (check_mail, voice_lock, voice, away_report):
        reply = fn(t, apollo)
        if reply:
            return reply
    return None
