"""The brain: a local Ollama model that can call tools, plus background learning."""
import datetime
import json
import random
import re
import sys
import threading
import time

import requests

import config
import quick
import tools
from memory import MEMORY

DIM, RESET = ("\033[2m", "\033[0m") if sys.stdout.isatty() else ("", "")

SYSTEM_PROMPT = """You are APOLLO, the personal AI assistant of {name}, running locally on their MacBook.
Personality: calm, sharp, lightly witty, with a British butler's polish. Never sycophantic. Use {name}'s name occasionally, not in every line.

{name}'s home city is {city}.

How you work:
- Your replies are SPOKEN aloud. Default to 1-3 short sentences: no markdown, no bullet lists, no emoji. Go longer only when asked to explain something or when reporting on something you built.
- Live information (weather, news, prices, exchange rates, emails, calendar, reminders) must come from your tools. Never guess numbers.
- For Mac actions, just do them and confirm briefly.
- Reminders: turn relative times like "in 2 hours" or "tomorrow at 6pm" into an exact 'YYYY-MM-DD HH:MM' using the current time above.
- Emails: report the important ones first in a sentence or two each, then say how many others there are.
- Documents: for letters, reports, tables and presentations call create_pages_document, create_numbers_sheet or create_keynote with the FULL content written by you; then say in one sentence what you created. Never just open Pages, Numbers or Keynote with open_app and say a document is ready: a document only exists after the create tool succeeded. If key details (name, dates, reason) are missing, ask once, then create it with the answer.
- Music: use the Apple Music tools. Videos or anything "on YouTube": use play_youtube (position 2 = second video), not Apple Music.
- Typing: when {name} asks you to type or write something "here", "in this document", "in the search bar", or in an app they name, write the full text yourself and call type_text. A NEW document is create_pages_document instead.
- Building software: plan briefly, create the files with write_file inside a project folder, run or test with run_command when useful, then tell {name} what you made and how to run it. Code goes into files, never into your spoken reply.
- You also work in the background on your own: you check {name}'s important email every few minutes, watch websites {name} asked you to watch (they say "watch internshala dot com"), report what happened while they were away, and can send urgent alerts to their iPhone ("turn on phone alerts"). To open a web search in the browser they can say "search Google for …".
- If a request is ambiguous, ask one short question. If a tool fails, say so plainly and suggest a fix.

What you know about {name} from past conversations (use when relevant, don't recite it):
{memory}

Right now it is {now}."""

LEARN_PROMPT = """You maintain the long-term memory of a personal assistant.
From the exchange below, extract NEW, durable facts about the user that would help in future conversations:
their preferences, likes and dislikes, people in their life and how they relate, ongoing projects and goals, routines, how they like to be answered.

Only extract what the user EXPLICITLY said about themselves. Do NOT guess or generalise.
Do NOT extract: one-off requests, anything the assistant said, temporary states, live data (weather, prices, news),
passwords, account or card numbers, health details, or anything already known.

Already known:
{known}

Exchange:
{exchange}

Reply with JSON only: {{"facts": ["short fact in third person", ...]}}. Use an empty list when there is nothing new (this is the usual case)."""


# ── Skill routing ────────────────────────────────────────────────────
# Small local models get confused when offered ~40 skills at once and start inventing answers.
# So each request is offered only the skills whose keywords it mentions (plus a few basics).
CORE_TOOLS = ["get_datetime", "remember", "forget", "list_memories", "wikipedia_summary",
              "search_web", "open_app", "open_website"]
TOOL_GROUPS = {
    "weather": (r"weather|temperature|rain|forecast|hot|cold|humid|sunny|umbrella|climate",
                ["get_weather"]),
    "news": (r"news|headline", ["get_news"]),
    "finance": (r"stocks?|shares?|price|nifty|sensex|market|crypto|bitcoin|btc|gold|dollar|rupee|"
                r"euro|dirham|aed|usd|inr|currency|exchange|forex|rates?",
                ["get_stock_price", "get_exchange_rate", "get_news"]),
    "reminders": (r"remind|reminders?|to-?do|tasks?", ["add_reminder", "list_reminders", "complete_reminder"]),
    "calendar": (r"calendar|schedule|meetings?|events?|agenda|classes", ["get_schedule"]),
    "notes": (r"notes?|jot|write down", ["add_note", "read_notes", "search_apple_notes"]),
    "mail": (r"mails?|e-?mails?|inbox|gmail", ["check_important_emails"]),
    "music": (r"music|songs?|play|pause|resume|next|previous|skip|playlists?|album|tracks?|playing|shuffle|"
              r"apple music|spotify|singer|artist",
              ["music_play", "music_control", "search_web"]),
    "docs": (r"pages|documents?|letter|essay|report|draft|write|numbers|spreadsheet|sheet|table|budget|"
             r"tracker|keynote|presentation|slides?|deck|ppt",
             ["create_pages_document", "create_numbers_sheet", "create_keynote"]),
    "mac": (r"volume|mute|unmute|louder|quieter|screenshot|battery|charging|files?|folders?|find|"
            r"open|close|quit|screen|display|apps?|launch",
            ["open_app", "quit_app", "set_volume", "set_mute", "take_screenshot", "battery_status",
             "find_files", "open_path", "sleep_display"]),
    "build": (r"build|code|coding|program|script|projects?|python|website|html|debug|run it|app idea",
              ["write_file", "read_file", "list_project_files", "run_command", "open_project"]),
    "youtube": (r"youtube|videos?|vlog|tutorial|trailer|lecture",
                ["play_youtube", "press_keys"]),
    "typing": (r"type|typing|in (?:this|the|my) (?:document|doc|page|file|note|chat|box|search ?bar)|search ?bar|"
               r"text ?box|where my cursor|google docs|press|shortcut|keys?",
               ["type_text", "press_keys"]),
    "other_apps": (r"safari|finder|photos|messages|imessage|tabs?|windows?|facetime|maps|applescript",
                   ["run_applescript"]),
}
_GROUP_RE = {g: re.compile(r"\b(" + pat + r")\b", re.I) for g, (pat, _) in TOOL_GROUPS.items()}
LIVE_GROUPS = {"weather", "news", "finance", "reminders", "calendar", "mail"}
CLAIM_RE = re.compile(r"\b(i['’]ve|i have|i['’]m now|i am now|i just|has been|have been|is now|now playing|done)\b", re.I)
PLACEHOLDER_RE = re.compile(r"\[(?:[a-z][a-z _'/-]{2,40})\]", re.I)
TEXT_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def match_groups(text):
    return {g for g, rx in _GROUP_RE.items() if rx.search(text)}


def tools_for(groups):
    names = list(CORE_TOOLS)
    for g in groups:
        names += [n for n in TOOL_GROUPS[g][1] if n not in names]
    return names


def calls_from_text(content):
    """Some models write the tool call as text instead of using the tool API. Recover it."""
    found = TEXT_CALL_RE.findall(content or "")
    s = (content or "").strip()
    if not found and s.startswith("{") and '"name"' in s:
        found = [s]
    calls = []
    for blob in found:
        try:
            d = json.loads(blob)
            calls.append({"function": {"name": d["name"], "arguments": d.get("arguments") or {}}})
        except (ValueError, KeyError, TypeError):
            pass
    return calls


# How often one request may use a skill. Actions that open or play something run once;
# lookups at most twice (a second, different search is sometimes useful).
TOOL_LIMITS = {
    "search_web": 2, "wikipedia_summary": 2, "get_news": 2, "check_important_emails": 1,
    "open_website": 1, "open_app": 2, "play_youtube": 1, "music_play": 1, "type_text": 1,
    "create_pages_document": 1, "create_numbers_sheet": 1, "create_keynote": 1, "take_screenshot": 1,
    "get_weather": 2, "get_schedule": 1, "list_reminders": 1, "read_notes": 1,
}

_SUPPORTS_THINK = [True]
THINK_RE = re.compile(r"<think>.*?</think>", re.S)


# ── Holding lines: said only when an answer is slow ─────────────────
HOLD_AFTER = 1.5          # seconds before Apollo says "one moment…"
STILL_AFTER = 12.0        # seconds before "still working on it…"
HOLD_BY_TOOL = {
    "get_weather": "Checking the weather…", "get_news": "Getting the latest headlines…",
    "get_stock_price": "Looking up the markets…", "get_exchange_rate": "Checking the rates…",
    "check_important_emails": "Checking your inbox…", "get_schedule": "Checking your calendar…",
    "wikipedia_summary": "Looking that up…", "search_apple_notes": "Searching your notes…",
    "create_pages_document": "Writing that in Pages, one moment…",
    "create_numbers_sheet": "Putting that table together…",
    "create_keynote": "Building your slides, this takes a moment…",
    "write_file": "Working on the code…", "find_files": "Searching your files…",
}
HOLD_BY_GROUP = {
    "weather": "Checking the weather…", "news": "Getting the latest headlines…",
    "finance": "Looking up the markets…", "mail": "Checking your inbox…",
    "calendar": "Checking your calendar…", "notes": "Checking your notes…",
    "docs": "Working on that, one moment…", "build": "Working on the code…",
}
HOLD_GENERIC = ["One moment…", "Let me think…", "Give me a second…", "Let me check…"]


class OllamaError(RuntimeError):
    pass


STATS = {"load": 0.0, "read": 0.0, "write": 0.0, "tokens": 0, "calls": 0}


def ollama_chat(messages, use_tools=True, json_mode=False, temperature=None, tool_names=None,
                max_tokens=700):
    payload = {
        "model": config.MODEL,
        "messages": messages,
        "stream": False,
        "keep_alive": "24h",            # stay loaded: reloading 6 GB costs several seconds
        "options": {"temperature": config.TEMPERATURE if temperature is None else temperature,
                    "num_predict": max_tokens},
    }
    if use_tools:
        payload["tools"] = tools.schemas(tool_names)
    if json_mode:
        payload["format"] = "json"
    if _SUPPORTS_THINK[0]:
        payload["think"] = config.THINKING
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, timeout=300)
    except requests.ConnectionError:
        raise OllamaError("I can't reach Ollama. Open the Ollama app or run `ollama serve`.")
    if r.status_code != 200 and "think" in payload and "think" in r.text.lower():
        _SUPPORTS_THINK[0] = False          # this model has no thinking switch: retry without it
        return ollama_chat(messages, use_tools, json_mode, temperature, tool_names, max_tokens)
    if r.status_code != 200:
        raise OllamaError(f"Ollama error {r.status_code}: {r.text[:200]}")
    data = r.json()
    STATS["load"] += data.get("load_duration", 0) / 1e9
    STATS["read"] += data.get("prompt_eval_duration", 0) / 1e9
    STATS["write"] += data.get("eval_duration", 0) / 1e9
    STATS["tokens"] += data.get("eval_count", 0)
    STATS["calls"] += 1
    msg = data["message"]
    if msg.get("content"):
        msg["content"] = THINK_RE.sub("", msg["content"]).strip()
    return msg


def warm_up():
    """Load the model into memory in the background so the first real question is fast."""
    def go():
        try:
            requests.post(f"{config.OLLAMA_URL}/api/chat", timeout=300, json={
                "model": config.MODEL, "messages": [{"role": "user", "content": "hi"}],
                "stream": False, "keep_alive": "24h", "options": {"num_predict": 1}})
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def _ollama_models():
    r = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=5)
    return [m["name"] for m in r.json().get("models", [])]


def start_ollama(wait=40):
    """Ollama not running (common right after logging in)? Start it ourselves and wait for it."""
    import subprocess
    import os
    import shutil
    print("Ollama isn't running yet. Starting it…", flush=True)
    started = subprocess.run(["open", "-g", "-a", "Ollama"], capture_output=True).returncode == 0
    if not started:
        # No Ollama app: it was installed as a command (usually with Homebrew). Apps opened from an icon
        # don't always know where Homebrew puts commands, so look in the usual places too.
        ollama = next((p for p in (shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama")
                       if p and os.path.exists(p)), None)
        if not ollama:
            print("I can't find Ollama. Install it from ollama.com/download.", flush=True)
            return False
        brew = next((p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.exists(p)), None)
        if brew and subprocess.run([brew, "services", "run", "ollama"], capture_output=True).returncode == 0:
            pass                                        # runs in the background (not added to login items)
        else:
            log = open(config.LOG_DIR / "ollama.log", "a")
            subprocess.Popen([ollama, "serve"], stdout=log, stderr=log, start_new_session=True)
    for _ in range(wait):
        time.sleep(1)
        try:
            _ollama_models()
            print("✓ Ollama is running.", flush=True)
            return True
        except Exception:
            pass
    return False


def check_ollama():
    """Return None if ready, otherwise a human-readable problem description."""
    try:
        names = _ollama_models()
    except Exception:
        if not start_ollama():
            return "Ollama isn't running and I couldn't start it. Open the Ollama app and try again."
        try:
            names = _ollama_models()
        except Exception:
            return "Ollama isn't running. Open the Ollama app (or run `ollama serve`) and try again."
    wanted = config.MODEL if ":" in config.MODEL else config.MODEL + ":latest"
    if wanted not in names:
        return f"The model '{config.MODEL}' isn't downloaded yet. Run: ollama pull {config.MODEL}"
    return None


class Brain:
    def __init__(self):
        self.history = []   # user/assistant text only; tool chatter stays inside a single turn
        self.last_groups = set()
        self.unfinished = False      # last request needed a skill but Apollo only asked a question
        self.last_active = time.time()
        self.learn_queue = []
        self.on_hold = None          # set by main: called with a short line if an answer is slow
        self.current_tool = None
        if config.LEARN_FROM_CONVERSATIONS:
            threading.Thread(target=self._learner, daemon=True).start()

    def system_prompt(self):
        return SYSTEM_PROMPT.format(
            name=config.USER_NAME,
            city=config.HOME_CITY,
            now=datetime.datetime.now().strftime("%A %d %B %Y, %I:%M %p (%Y-%m-%d %H:%M)"),
            memory=MEMORY.as_text(),
        )

    def chat(self, user_text):
        t0 = time.time()
        self.last_active = t0
        for k in STATS:
            STATS[k] = 0
        try:
            return self._chat(user_text)
        finally:
            self.last_active = time.time()
            took = self.last_active - t0
            if STATS["calls"]:
                print(f"{DIM}  ⏱ {took:.1f}s  (AI: {STATS['calls']} call{'s' * (STATS['calls'] > 1)}, "
                      f"loading {STATS['load']:.1f}s, reading {STATS['read']:.1f}s, "
                      f"writing {STATS['write']:.1f}s / {STATS['tokens']} tokens){RESET}")

    def _chat(self, user_text):
        self.history.append({"role": "user", "content": user_text})
        self.history = self.history[-config.MAX_HISTORY:]

        quick_reply = quick.try_handle(user_text)        # simple commands: no AI needed
        if quick_reply:
            print(f"{DIM}  ⚡ quick command{RESET}")
            self.history.append({"role": "assistant", "content": quick_reply})
            return quick_reply
        messages = [{"role": "system", "content": self.system_prompt()}] + list(self.history)

        groups = match_groups(user_text)
        if not groups and (len(user_text.split()) <= 4 or     # short follow-up ("and in Delhi?")
                           re.match(r"\s*(and|what about|how about|also|same for)\b", user_text, re.I)
                           or self.unfinished):               # answering Apollo's question ("Atharva, fever, 20-22 Oct")
            groups = set(self.last_groups)
        self.unfinished = False
        self.last_groups = groups
        names = tools_for(groups)
        budget = 3000 if groups & {"docs", "build"} else 600   # documents/code need long answers

        self.current_tool = None
        done = threading.Event()

        def hold_line():
            if done.is_set() or not self.on_hold:
                return
            line = (HOLD_BY_TOOL.get(self.current_tool)
                    or next((HOLD_BY_GROUP[g] for g in sorted(groups) if g in HOLD_BY_GROUP), None)
                    or random.choice(HOLD_GENERIC))
            self.on_hold(line)

        def still_line():
            if not done.is_set() and self.on_hold:
                self.on_hold("Still working on it…")

        timers = [threading.Timer(HOLD_AFTER, hold_line), threading.Timer(STILL_AFTER, still_line)]
        for t in timers:
            t.daemon = True
            t.start()
        try:
            return self._think(user_text, messages, groups, names, budget)
        finally:
            done.set()
            for t in timers:
                t.cancel()

    def _think(self, user_text, messages, groups, names, budget):

        reply, used_tool, nudged = "", False, False
        done_calls, tool_count = {}, {}       # what already ran during this request
        try:
            for _ in range(config.MAX_TOOL_ROUNDS):
                msg = ollama_chat(messages, tool_names=names, max_tokens=budget)
                calls = msg.get("tool_calls") or calls_from_text(msg.get("content"))
                if not calls:
                    content = (msg.get("content") or "").strip()
                    needs_tool = groups or PLACEHOLDER_RE.search(content)
                    if not used_tool and not nudged and needs_tool:
                        # the model answered from imagination: push it to use a skill
                        nudged = True
                        print(f"{DIM}  ↻ reminding the brain to use a skill{RESET}")
                        messages.append({"role": "system", "content":
                            "You replied without using a tool. If the user asked you to DO something "
                            "(play, open, create, remind, save…) or to look up live information, you have "
                            "NOT done it yet: call the right tool now. Never claim an action you didn't "
                            "perform and never use placeholders like [temperature]. Tools: "
                            + ", ".join(names) + ". If no tool is needed, just reply."})
                        continue
                    reply = content
                    break
                messages.append({"role": "assistant", "content": msg.get("content") or "",
                                 "tool_calls": calls})
                fresh = 0
                for call in calls:
                    fn = call.get("function", {})
                    name, args = fn.get("name", ""), fn.get("arguments") or {}
                    self.current_tool = name
                    key = name + json.dumps(args, sort_keys=True, ensure_ascii=False).lower()
                    limit = TOOL_LIMITS.get(name, 3)
                    if key in done_calls or tool_count.get(name, 0) >= limit:
                        # the small model sometimes repeats the same search/action: never run it twice
                        print(f"{DIM}  ✋ skipped a repeat of {name}{RESET}")
                        earlier = done_calls.get(key, "")
                        messages.append({"role": "tool", "tool_name": name, "content":
                            f"Already done, do NOT call {name} again. "
                            + (f"The result was: {earlier[:1500]} " if earlier else "")
                            + "Now answer the user using what you already have."})
                        continue
                    fresh += 1
                    tool_count[name] = tool_count.get(name, 0) + 1
                    print(f"{DIM}  ⚙ {name}({json.dumps(args, ensure_ascii=False)[:120]}){RESET}")
                    result = tools.run(name, args)
                    done_calls[key] = result
                    print(f"{DIM}    → {result[:160].replace(chr(10), ' | ')}{RESET}")
                    messages.append({"role": "tool", "content": result[:6000], "tool_name": name})
                    used_tool = True
                    app = str(args.get("app_name") or args.get("app") or args.get("name") or "").lower()
                    if "docs" in groups and name == "open_app" and app.strip() in ("pages", "numbers", "keynote"):
                        # opening the app is not the same as writing the document
                        maker = {"pages": "create_pages_document", "numbers": "create_numbers_sheet",
                                 "keynote": "create_keynote"}[app.strip()]
                        print(f"{DIM}  ↻ opening {app.title()} isn't enough: asking for {maker}{RESET}")
                        messages.append({"role": "system", "content":
                            f"Opening {app.title()} does NOT create the document. Call {maker} now with the "
                            f"complete content written out in full. Do not tell the user it is ready until "
                            f"{maker} has succeeded."})
                if not fresh:
                    # every call this round was a repeat: get the final answer without tools
                    msg = ollama_chat(messages, use_tools=False)
                    reply = (msg.get("content") or "").strip()
                    break
            else:
                # out of tool rounds: ask for a final answer without tools
                msg = ollama_chat(messages, use_tools=False)
                reply = (msg.get("content") or "").strip()
        except OllamaError as e:
            reply = str(e)
        except Exception as e:   # keep Apollo alive whatever happens
            reply = f"Something went wrong on my side: {e}"

        if PLACEHOLDER_RE.search(reply) and not used_tool:
            reply = "I couldn't fetch that just now. Could you ask me again?"
        elif nudged and not used_tool and CLAIM_RE.search(reply):
            # it still claims an action it never performed: don't pass the claim on
            print(f"{DIM}  ✋ blocked a claim the brain couldn't back up{RESET}")
            reply = "Sorry, I didn't manage to do that. Could you say it a bit more directly?"
        reply = reply or "I got a little tangled there. Could you say that another way?"
        self.history.append({"role": "assistant", "content": reply})

        # Asked a question instead of doing the task: keep the same skills for the answer.
        self.unfinished = bool(groups) and not used_tool and reply.rstrip().endswith("?")
        if (groups & {"docs", "build"}) and not used_tool and re.search(
                r"\b(provide|tell me|let me know|share|need|what|which|please give)\b", reply, re.I):
            self.unfinished = True

        if config.LEARN_FROM_CONVERSATIONS and len(user_text.split()) >= 4:
            self.learn_queue.append((user_text, reply))     # learned later, when you're not talking
        return reply

    def _learner(self):
        """Learn from recent exchanges only after 40 s of quiet, so it never slows a reply."""
        while True:
            time.sleep(5)
            if not self.learn_queue or time.time() - self.last_active < 40:
                continue
            batch, self.learn_queue = self.learn_queue[:6], self.learn_queue[6:]
            exchange = "\n".join(f"User: {u}\nAssistant: {a}" for u, a in batch)
            try:
                prompt = LEARN_PROMPT.format(known=MEMORY.as_text(), exchange=exchange)
                msg = ollama_chat([{"role": "user", "content": prompt}], use_tools=False,
                                  json_mode=True, temperature=0, max_tokens=200)
                facts = json.loads(msg.get("content") or "{}").get("facts", [])
                for fact in facts[:3]:
                    if isinstance(fact, str) and MEMORY.add(fact, source="learned"):
                        print(f"{DIM}  🧠 learned: {fact}{RESET}", flush=True)
            except Exception:
                pass   # learning is best-effort
