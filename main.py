"""APOLLO — a local, voice-driven assistant for your Mac.

    python main.py --menubar  menu-bar app (what Apollo.command starts)
    python main.py            wake-word mode in the terminal: say "Apollo, …"
    python main.py --ptt      push-to-talk: press Enter, then speak
    python main.py --text     type instead of talking (add --quiet to mute the voice)
    python main.py --enroll   train the voice lock on your voice
"""
import argparse
import atexit
import datetime
import difflib
import json
import subprocess
import os
import re
import sys
import threading
import time
from pathlib import Path

import commands
import config
import tools
from brain import Brain, check_ollama
from voice import Mouth

TTY = sys.stdout.isatty()
CYAN, GREEN, DIM, BOLD, RESET = (("\033[96m", "\033[92m", "\033[2m", "\033[1m", "\033[0m")
                                 if TTY else ("",) * 5)
WAKE_RE = re.compile(r"\b(" + "|".join(w.replace(" ", r"\s+") for w in config.WAKE_WORDS)
                     + r")\b[\s,.!?]*", re.I)


def find_wake(text):
    """Where the wake word is in what Whisper heard, as (start, end), or None.
    Also catches near-misses like "Apolo", "A pollo", "Appolo"."""
    m = WAKE_RE.search(text)
    if m:
        return m.start(), m.end()
    words = list(re.finditer(r"[A-Za-z']+", text))
    target = config.WAKE_WORDS[0].replace(" ", "")
    for i, w in enumerate(words):
        for j in (i, i + 1):
            if j >= len(words):
                break
            joined = "".join(x.group().lower() for x in words[i:j + 1])
            if difflib.SequenceMatcher(None, joined, target).ratio() >= 0.85:
                end = words[j].end()
                while end < len(text) and text[end] in " ,.!?":
                    end += 1
                return words[i].start(), end
    return None


LEAD_INS = {"hey", "hi", "ok", "okay", "hello", "yo", "um", "uh", "so", "please", "oh"}


def addressed(text, w):
    """Was Apollo actually being spoken TO? Returns the command ("" = just the name),
    or None when "Apollo" was only mentioned in passing ("I was telling Apollo yesterday…").
    Counts as talking to Apollo: "Apollo, …", "Hey Apollo …", "OK Apollo …", "…, Apollo?" at the end."""
    before = text[:w[0]].strip(" ,.!?")
    after = text[w[1]:].strip(" ,.!?")
    words = [x.lower().strip(",.!?") for x in before.split()]
    if not words or (len(words) <= 2 and all(x in LEAD_INS for x in words)):
        return after
    if not after and len(words) >= 2:
        return before
    return None


EXIT_RE = re.compile(r"^\s*(good ?bye|shut ?down|exit|quit|power down)(\s+(apollo|now))?[\s.!]*$", re.I)
SLEEP_RE = re.compile(r"^\s*(go to sleep|stop listening|pause listening)(\s+(apollo|now))?[\s.!]*$", re.I)


def log_exchange(user, reply):
    now = datetime.datetime.now()
    with open(config.LOG_DIR / f"{now.date().isoformat()}.jsonl", "a") as f:
        f.write(json.dumps({"t": now.isoformat(timespec="seconds"), "user": user, "apollo": reply},
                           ensure_ascii=False) + "\n")
    with open(config.TRANSCRIPT_FILE, "a") as f:
        f.write(f"\n[{now:%d %b %H:%M}]  You: {user}\n{' ' * 15}APOLLO: {reply}\n")


def greeting():
    from proactive import time_greeting
    return f"{time_greeting()} Apollo online."


_BAD_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*([AaPp])(?:\.\s*[Mm]\.|\s*[Mm]\b)")


def fix_times(text):
    """The model sometimes writes '16:27 PM' or '09:05 PM'. Turn these into a clean '4:27 PM'."""
    def fix(m):
        h, mins, ap = int(m.group(1)), m.group(2), m.group(3).upper()
        if h >= 13:
            h, ap = h - 12, "P"
        elif h == 0:
            h, ap = 12, "A"
        return f"{h}:{mins} {ap}M"
    return _BAD_TIME_RE.sub(fix, text)


class Apollo:
    """The assistant. The menu-bar app reads .state / .detail and sets .paused / .talk_now."""

    def __init__(self, mode, quiet=False):
        self.mode = mode
        self.brain = Brain()
        self.mouth = Mouth(enabled=not quiet)
        self.ears = None
        self.lock = None
        self.state, self.detail = "starting", "Starting up…"
        self.paused = False
        self.talk_now = False
        self.stopped = False
        self.last_reply = ""
        self.proactive = None
        self.thinking = False          # True while the brain works on a request
        self.owner_verified_at = 0.0   # when the voice lock last recognised you
        self.thinking_ticker = None
        from media import Ducker
        self.ducker = Ducker()
        self.brain.on_hold = self.hold
        try:                                   # YouTube, typing and key presses as skills
            import appcontrol
            appcontrol.register(tools)
            appcontrol.start_tracking()
        except Exception as e:
            print(f"{DIM}  (app control not available: {e}){RESET}", flush=True)

    # ── setup ────────────────────────────────────────────────────────
    def setup(self):
        """Get to "listening" as fast as possible: slow extras load side by side in the background."""
        from brain import warm_up
        t0 = time.time()
        times = {}
        warm_up()                      # load the AI model while everything else starts
        if self.mode != "text":
            from voice import Ears
            from voicelock import VoiceLock
            self.lock = VoiceLock()
            lock_thread = None
            if self.lock.trained:      # the voice-lock model loads at the same time as speech recognition
                def load_lock():
                    t = time.time()
                    self.lock.warm_up()
                    times["voice lock"] = time.time() - t
                lock_thread = threading.Thread(target=load_lock, daemon=True)
                lock_thread.start()
            self.set_state("starting", "Loading speech recognition…")
            t = time.time()
            self.ears = Ears()
            times["speech recognition"] = time.time() - t
            self.set_state("starting", "Calibrating microphone…")
            print("Calibrating microphone — stay quiet for a second…")
            t = time.time()
            self.ears.calibrate()
            times["microphone"] = time.time() - t
            if lock_thread:
                lock_thread.join(90)
        took = ", ".join(f"{k} {v:.1f}s" for k, v in times.items())
        print(f"{DIM}  ⏱ ready to listen in {time.time() - t0:.1f}s{' (' + took + ')' if took else ''}{RESET}", flush=True)

    def set_state(self, state, detail=""):
        self.state, self.detail = state, detail

    # ── talking ──────────────────────────────────────────────────────
    def say(self, text):
        print(f"{CYAN}{BOLD}APOLLO:{RESET} {text}\n", flush=True)
        self.last_reply = text
        self.set_state("speaking", "Speaking…")
        self.mouth.speak(text)

    def handle(self, text):
        """Process one request. Returns False when the user wants Apollo to quit."""
        if EXIT_RE.match(text):
            self.say(f"Signing off. Have a good one, {config.USER_NAME}.")
            self.stopped = True
            return False
        if SLEEP_RE.match(text) and self.mode == "menubar":
            self.say("Going quiet. Click Resume in the menu bar when you need me.")
            self.paused = True
            return False
        print(f"{GREEN}{BOLD}You:{RESET} {text}", flush=True)
        self.set_state("thinking", f"Thinking: “{text[:40]}”")
        try:
            reply = commands.handle(text, self)        # search, watch sites, read mail, voice…
        except Exception as e:
            print(f"{DIM}  (command error: {e}){RESET}", flush=True)
            reply = None
        if reply:
            print(f"{DIM}  ⚡ direct command{RESET}")
            self.brain.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            self.brain.history = self.brain.history[-config.MAX_HISTORY:]
            self.brain.last_active = time.time()
        else:
            self.thinking = True
            try:
                reply = self.brain.chat(text)
            finally:
                self.thinking = False
        reply = fix_times(reply)
        log_exchange(text, reply)
        self.say(reply)
        return True

    def is_owner(self, audio, followup=False):
        if self.lock is None:
            return True
        # replying inside a conversation where you were just recognised: short answers like
        # "yes" or "the second one" get a little more benefit of the doubt
        recent = followup and time.time() - self.owner_verified_at < 90
        try:
            ok = self.lock.is_owner(audio, recent=recent)
        except TypeError:                                      # older voicelock.py
            ok = self.lock.is_owner(audio)
        except Exception as e:   # fail closed: a broken lock shouldn't let anyone in
            print(f"⚠️  Voice lock error: {e}", flush=True)
            self.mouth.speak("My voice lock isn't working. You can switch it off from the menu bar.")
            return False
        if ok and self.lock.last_score is not None:
            self.owner_verified_at = time.time()
            print(f"{DIM}  🔓 your voice (match {self.lock.last_score:.2f}, needs {self.lock.needed:.2f}){RESET}",
                  flush=True)
        if not ok:
            print(f"{DIM}  🔒 ignored a voice that isn't yours (match {self.lock.last_score:.2f}, "
                  f"needs {getattr(self.lock, 'needed', self.lock.threshold):.2f}){RESET}", flush=True)
            self.set_state("idle", "Ignored a voice that isn't yours")
            time.sleep(1)
        return ok

    def hold(self, line):
        """While a slow answer is being worked out: a soft Tink every few seconds
        (set THINKING_SOUND = "voice" in config.py to hear 'one moment…' instead)."""
        if getattr(config, "THINKING_SOUND", "tink") == "voice":
            print(f"{DIM}  💬 {line}{RESET}", flush=True)
            self.mouth.speak(line)
            return
        if self.thinking_ticker and self.thinking_ticker.is_alive():
            return                                   # already ticking
        print(f"{DIM}  … working on it{RESET}", flush=True)

        def tick():
            while self.thinking and not self.stopped:
                self.chime()
                for _ in range(30):                  # every 3 seconds until the answer is ready
                    if not self.thinking:
                        return
                    time.sleep(0.1)
        self.thinking_ticker = threading.Thread(target=tick, daemon=True)
        self.thinking_ticker.start()

    def chime(self):
        if self.mode != "text" and not config.get_setting("muted"):
            subprocess.Popen(["afplay", "-v", "0.4", "/System/Library/Sounds/Tink.aiff"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def converse(self, command=None):
        """One conversation, with music turned down while we talk."""
        self.ducker.duck()
        try:
            self._converse(command)
        finally:
            self.ducker.restore()

    def _converse(self, command=None):
        """The first command, then follow-ups without the wake word."""
        if not command:
            self.set_state("listening", "Listening…")
            self.mouth.speak(f"Yes, {config.USER_NAME}?")
            command, audio = self.ears.listen(wait_seconds=7, should_stop=lambda: self.stopped)
            if not command or not self.is_owner(audio, followup=True):
                return
        while command:
            self.chime()                       # instant "got it" while the brain works
            if not self.handle(command):
                return
            # Only keep listening without "Apollo" if Apollo just asked you something
            mode = getattr(config, "FOLLOW_UP_MODE", "question")
            if mode == "never" or (mode == "question" and not self.last_reply.rstrip().endswith("?")):
                return
            self.set_state("listening", "Listening for your answer…")
            print(f"{DIM}  (listening for a follow-up…){RESET}", flush=True)
            command, audio = self.ears.listen(wait_seconds=config.FOLLOW_UP_SECONDS,
                                              should_stop=lambda: self.paused or self.stopped)
            if command:
                if not self.is_owner(audio, followup=True):
                    return
                w = find_wake(command)
                if w and w[0] < 3:
                    command = command[w[1]:].strip(" ,.!?") or command

    # ── loops ────────────────────────────────────────────────────────
    def run_text(self):
        print(f"{DIM}Type to talk. 'exit' to quit.{RESET}\n")
        while not self.stopped:
            try:
                text = input(f"{GREEN}> {RESET}").strip()
            except EOFError:
                return
            if text:
                self.handle(text)

    def run_ptt(self):
        while not self.stopped:
            input(f"{DIM}[Enter] to speak…{RESET}")
            print(f"{DIM}  listening…{RESET}")
            text, audio = self.ears.listen(wait_seconds=8)
            if not text:
                print(f"{DIM}  (didn't catch anything){RESET}")
                continue
            if self.is_owner(audio):
                self.handle(text)

    def run_wake(self):
        print(f"{DIM}Listening for “Apollo”…{RESET}\n", flush=True)
        while not self.stopped:
            if self.paused:
                self.set_state("paused", "Paused — not listening")
                time.sleep(0.3)
                continue
            if self.talk_now:
                self.talk_now = False
                self.converse()
                continue
            self.set_state("idle", "Listening for “Apollo”")
            text, audio = self.ears.listen(should_stop=lambda: self.paused or self.talk_now or self.stopped,
                                           max_seconds=7)
            if not text:
                continue
            w = find_wake(text)
            command = addressed(text, w) if w else None
            note = "  (no wake word)" if not w else "  (Apollo was mentioned, not spoken to)" if command is None else ""
            print(f"{DIM}  heard: “{text}”{note}{RESET}", flush=True)
            if command is None:
                continue
            if not self.is_owner(audio):
                continue
            self.converse(command)

    def announce(self, text):
        """Called by the reminder watcher when something is due."""
        import reminders
        print(f"\n{CYAN}{BOLD}⏰ {text}{RESET}", flush=True)
        reminders.notify("APOLLO reminder", text)
        if self.mode == "text":
            print(f"{GREEN}> {RESET}", end="", flush=True)
        self.mouth.speak(text)

    def run(self):
        try:
            self.setup()
            if (Path(__file__).resolve().parent / "dashboard.py").exists():   # only if update 10+ is installed
                try:
                    import dashboard
                    dashboard.start(self)
                except Exception as e:
                    print(f"{DIM}  (dashboard not started: {e}){RESET}", flush=True)
            import reminders
            reminders.start_watcher(self.announce)
            # The greeting (and the email check inside it) happens in the background, so Apollo is
            # already listening while the natural voice finishes loading and the inbox is checked.
            greeter = threading.Thread(target=self.greet, daemon=True)
            greeter.start()
            if self.mode == "text":
                greeter.join(30)       # in text mode, show the greeting before the first prompt
            {"text": self.run_text, "ptt": self.run_ptt,
             "wake": self.run_wake, "menubar": self.run_wake}[self.mode]()
        except KeyboardInterrupt:
            print()
            self.say("Powering down.")
        self.stopped = True

    def greet(self):
        t0 = time.time()
        try:
            self.mouth.wait_ready(25)            # so the greeting uses the natural voice if it's coming
            if config.PROACTIVE:
                from proactive import Proactive
                import presence
                self.proactive = Proactive(self)
                line = self.proactive.startup_briefing()
                self.say(line)
                self.proactive.start()
                if config.KEEP_AWAKE_ON_POWER:
                    presence.keep_awake_on_power()
            else:
                self.say(greeting())
        except Exception as e:
            print(f"{DIM}  (greeting skipped: {e}){RESET}", flush=True)
        print(f"{DIM}  ⏱ voice and email ready {time.time() - t0:.1f}s after listening started{RESET}", flush=True)
        if self.mode != "text" and self.state == "speaking":
            self.set_state("idle", "Listening for “Apollo”")


# ── single instance guard ────────────────────────────────────────────
def already_running():
    """True only if the process in the PID file is really Apollo (a crash or sudden shutdown can leave
    the file behind, and macOS may since have given that number to some other program)."""
    try:
        pid = int(config.PID_FILE.read_text())
        if pid == os.getpid():
            return False
        os.kill(pid, 0)
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        if "main.py" in cmd or "menubar" in cmd.lower() or "apollo" in cmd.lower():
            return True
    except (OSError, ValueError):
        pass
    config.PID_FILE.unlink(missing_ok=True)   # leftover from a crash: clear it
    return False


def claim_pid():
    config.PID_FILE.write_text(str(os.getpid()))
    atexit.register(lambda: config.PID_FILE.unlink(missing_ok=True))


def main():
    ap = argparse.ArgumentParser(description="APOLLO — local voice assistant")
    ap.add_argument("--menubar", action="store_true", help="run as a menu-bar app")
    ap.add_argument("--text", action="store_true", help="type instead of speaking")
    ap.add_argument("--ptt", action="store_true", help="push-to-talk instead of wake word")
    ap.add_argument("--quiet", action="store_true", help="don't speak replies aloud")
    ap.add_argument("--enroll", action="store_true", help="train the voice lock on your voice")
    ap.add_argument("--add", action="store_true", help="with --enroll: add to your earlier training")
    args = ap.parse_args()

    if args.enroll:
        from voice import Ears
        from voicelock import enroll
        enroll(Ears(), Mouth(), add=args.add)
        return

    if args.menubar:
        import menubar
        menubar.main()
        return

    problem = check_ollama()
    if problem:
        print(f"⚠️  {problem}")
        sys.exit(1)
    mode = "text" if args.text else "ptt" if args.ptt else "wake"
    if mode != "text":
        if already_running():
            print("APOLLO is already running in the menu bar. Quit it there first.")
            sys.exit(1)
        claim_pid()
    tools.load_all()
    Apollo(mode, quiet=args.quiet).run()


if __name__ == "__main__":
    main()
