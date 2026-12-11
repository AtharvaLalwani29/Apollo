"""Quick commands: short, unambiguous requests handled instantly by fixed rules, without the AI.

Faster than the AI, and they can't be "imagined": the action really happens, or Apollo says it failed.
Add your own by appending (pattern, function) to RULES.
"""
import re

import reminders
import tools

FILLER = re.compile(r"^(hey |ok |okay )?(apollo[\s,]*)?(please |can you |could you |would you |kindly )*", re.I)
TRAILING = re.compile(r"(\s+(please|for me|now|right now|apollo|thanks|thank you))+$", re.I)


def normalise(text):
    t = text.lower().strip()
    t = re.sub(r"[^\w\s%']", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = FILLER.sub("", t).strip()
    t = TRAILING.sub("", t).strip()
    return t


def _run(name, **args):
    return tools.run(name, args)


def _volume_step(delta):
    def f(m):
        try:
            cur = int(tools.osascript("output volume of (get volume settings)"))
        except Exception:
            cur = 50
        return _run("set_volume", level=max(0, min(100, cur + delta)))
    return f


MUSIC = r"(the )?(music|song|songs|track|playback|audio|apple music)"
RULES = [
    # ── music ──
    (rf"^(pause|stop|halt)( {MUSIC}| it| this)?$|^(stop|pause) playing( music)?$",
     lambda m: _run("music_control", action="pause")),
    (rf"^(resume|continue|unpause|keep playing)( {MUSIC}| it)?$|^play (it )?again$",
     lambda m: _run("music_control", action="resume")),
    (rf"^(next|skip)( {MUSIC}| this( one)?| it)?$|^(change|skip|switch)( the)? (song|track)$|^next one$|^play (the )?next( song| track)?$",
     lambda m: _run("music_control", action="next")),
    (rf"^(previous|go back|last)( (song|track))?$|^play (the )?previous( song| track)?$",
     lambda m: _run("music_control", action="previous")),
    (r"^what('s| is) (playing|this song|the song)( now)?$|^which song is (this|playing)$|^what song is this$",
     lambda m: _run("music_control", action="now_playing")),
    (r"^(play|shuffle)( some| my)?( music| songs| favourites| favorites| favourite songs| favorite songs)?$",
     lambda m: _run("music_play", query="favourites")),
    (r"^shuffle (on|off)$",
     lambda m: _run("music_control", action="shuffle_" + m.group(1))),
    # ── volume ──
    (r"^(set )?(the )?volume (to |at )?(\d{1,3})( percent| %|%)?$",
     lambda m: _run("set_volume", level=int(m.group(4)))),
    (r"^(volume up|turn (it|the volume) up|louder|increase (the )?volume)$", _volume_step(+15)),
    (r"^(volume down|turn (it|the volume) down|quieter|softer|lower (the )?volume|decrease (the )?volume)$",
     _volume_step(-15)),
    (r"^mute( (the )?(sound|volume|mac|audio))?$", lambda m: _run("set_mute", mute=True)),
    (r"^unmute( (the )?(sound|volume|mac|audio))?$", lambda m: _run("set_mute", mute=False)),
    # ── reminders ──
    (r"^(what are|show|list|read)( me)? my reminders$|^(any|do i have any) reminders$|^my reminders$",
     lambda m: _run("list_reminders")),
    (r"^(cancel|delete|remove|clear)( the| my)? reminder (about|for|to) (.+)$",
     lambda m: _run("complete_reminder", text=m.group(4))),
    # ── mac ──
    (r"^take a (screenshot|screen shot)$|^screenshot$", lambda m: _run("take_screenshot")),
    (r"^(what('s| is) the )?time( is it)?$|^what time is it$|^what('s| is) the (date|day)( today)?$",
     lambda m: _run("get_datetime")),
    (r"^(how much )?battery( (level|status|left|percentage))?$|^how('s| is) (the|my) battery$",
     lambda m: _run("battery_status")),
    (r"^(turn off|sleep|lock) (the )?(screen|display)$", lambda m: _run("sleep_display")),
    (r"^open (vtop|gmail|google drive|youtube|whatsapp|linkedin|moneycontrol|nse)$",
     lambda m: _run("open_website", url=m.group(1))),
]
_COMPILED = [(re.compile(p, re.I), f) for p, f in RULES]


_PENDING_TASK = [None]      # "remind me to buy milk" → "when?" → "at 6"


def _reminder(text):
    raw = text.lower()
    if _PENDING_TASK[0]:
        task, _PENDING_TASK[0] = _PENDING_TASK[0], None
        when = reminders.parse_when(raw)
        if when:
            return tools.run("add_reminder", {"text": task, "due": when.strftime("%Y-%m-%d %H:%M")})
    parsed = reminders.parse_request(text)
    if parsed:
        task, when = parsed
        return tools.run("add_reminder", {"text": task, "due": when.strftime("%Y-%m-%d %H:%M")})
    m = re.match(r"^(?:remind me|set (?:a |an )?reminder)\s+(?:to |about |that |for )?(.+)$", normalise(text))
    if m and not re.search(r"\b(in|at|on|tomorrow|tonight|today)\b", m.group(1)):
        _PENDING_TASK[0] = m.group(1)
        return f"Sure. When should I remind you to {reminders.second_person(m.group(1))}?"
    return None


def try_handle(text):
    """Return Apollo's reply if this is a quick command, else None."""
    t = normalise(text)
    if not t:
        return None
    out = _reminder(text)
    if out:
        return out
    for rx, fn in _COMPILED:
        m = rx.match(t)
        if m:
            out = fn(m)
            if out.startswith("Error"):
                return "I couldn't do that: " + out.split(":", 1)[-1].strip()
            return out
    return None
