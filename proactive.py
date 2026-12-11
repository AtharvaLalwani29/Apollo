"""Proactive mode: Apollo keeps working while you aren't asking it anything.

- Greets you by time of day and tells you about important email.
- Checks mail every few minutes; tells you right away if you're at the Mac.
- When you're away (screen locked, or no keyboard/mouse for a while) it keeps watching email and
  websites, sends urgent things to your iPhone (if phone alerts are on), and when you come back
  says what happened while you were gone.
"""
import datetime
import threading
import time

import config
import mailwatch
import phone
import presence
import sitewatch

DIM, RESET = "\033[2m", "\033[0m"


def time_greeting(name=None):
    name = name or config.USER_NAME
    h = datetime.datetime.now().hour
    if 4 <= h < 12:
        return f"Good morning, {name}."
    if 12 <= h < 17:
        return f"Good afternoon, {name}."
    if 17 <= h < 22:
        return f"Good evening, {name}."
    return f"Hey {name}, working late?"


def say_duration(seconds):
    m = int(seconds // 60)
    if m < 60:
        return f"{m} minutes"
    h, m = divmod(m, 60)
    hours = "an hour" if h == 1 else f"{h} hours"
    return hours if m < 10 else f"{hours} and {m} minutes"


class Proactive(threading.Thread):
    TICK = 15   # seconds between looks around

    def __init__(self, apollo):
        super().__init__(daemon=True)
        self.apollo = apollo
        self.away_since = None
        self.away_mail = []          # important mail that arrived while you were away
        self.away_sites = []         # website changes while you were away
        self.away_notes = []         # class / deadline reminders that fired while you were away
        self.last_mail_check = time.time()      # the start-up briefing just checked
        self.last_site_check = 0.0
        self.last_report = ""
        self.greeted_on = datetime.date.today()
        self.mail_problem_said = False
        self.college_alerted = set()

    # ── start-up ─────────────────────────────────────────────────────
    def startup_briefing(self):
        """'Good evening, Atharva. Apollo online. You received three important emails: …'"""
        line = f"{time_greeting()} Apollo online."
        mails = self._check_mail_with_timeout(15)
        if mails:
            new = [m for m in mails if m["new"]]
            if new:
                line += " " + mailwatch.digest(new) + (" Want me to read it?" if len(new) == 1
                                                       else " Want me to read any of them?")
                self._tell_brain(new)
                mailwatch.mark_announced(new)
            else:   # already told you about these on an earlier start
                n = len(mails)
                line += (f" You still have {mailwatch.count_words(n)} unread important "
                         f"email{'s' if n > 1 else ''} I mentioned earlier.")
                self._tell_brain(mails)
        elif mails == []:
            line += " No important emails waiting."
        return line

    def _check_mail_with_timeout(self, seconds):
        box = {}

        def go():
            try:
                box["mails"] = mailwatch.check()
            except Exception as e:
                box["error"] = e
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(seconds)
        if "error" in box:
            print(f"{DIM}  (couldn't check email: {box['error']}){RESET}", flush=True)
        return box.get("mails")

    # ── main loop ────────────────────────────────────────────────────
    def run(self):
        while not self.apollo.stopped:
            try:
                self.tick()
            except Exception as e:      # never let a background hiccup kill Apollo
                print(f"{DIM}  (proactive: {e}){RESET}", flush=True)
            time.sleep(self.TICK)

    def present(self):
        if time.time() - self.apollo.brain.last_active < config.AWAY_AFTER_MINUTES * 60:
            return True                 # talking to Apollo by voice counts as being here
        return not presence.is_away()

    def tick(self):
        now = time.time()
        here = self.present()
        if not here and self.away_since is None:
            self.away_since = now - min(presence.idle_seconds(), now - self.apollo.brain.last_active)
            print(f"{DIM}  🚶 you seem to be away; keeping watch{RESET}", flush=True)
        elif here and self.away_since is not None:
            gone = now - self.away_since
            self.away_since = None
            self.on_return(gone)

        if now - self.last_mail_check >= config.MAIL_CHECK_MINUTES * 60:
            self.last_mail_check = now
            self.check_mail(here)
        try:   # class in 15 minutes, deadline within a day (from the dashboard's college data)
            import college
            for line in college.alerts(datetime.datetime.now(), self.college_alerted):
                if here:
                    self.tell(line, "APOLLO")
                else:
                    self.away_events_note(line)
        except Exception as e:
            print(f"{DIM}  (college alerts: {e}){RESET}", flush=True)
        if sitewatch.sites() and now - self.last_site_check >= config.SITE_CHECK_MINUTES * 60:
            self.last_site_check = now
            self.check_sites(here)

    # ── email ────────────────────────────────────────────────────────
    def check_mail(self, here):
        mails = self._check_mail_with_timeout(90)
        if not mails:
            return
        new = [m for m in mails if m["new"]]
        if not new:
            return
        mailwatch.mark_announced(new)
        if here:
            self._tell_brain(new)
            self.tell(mailwatch.digest(new, intro=f"{config.USER_NAME}, you just got"), "Important email")
        else:
            self.away_mail += new
            for m in new:
                if m["urgent"]:
                    phone.send(f"Email from {mailwatch.who(m)}", mailwatch.topic(m, 20), urgent=True)

    def _tell_brain(self, mails):
        """So follow-ups like 'summarize them' or 'what does the first one say' have context."""
        mailwatch.remember_digest(mails)
        details = " | ".join(f"{i + 1}. From {mailwatch.who(m)} <{m['addr']}>: {m['subject']}. "
                             f"{(m.get('body') or '')[:300]}" for i, m in enumerate(mails[:5]))
        brain = self.apollo.brain
        brain.history.append({"role": "assistant",
                              "content": mailwatch.digest(mails) + f" (Email details: {details})"})
        brain.history = brain.history[-config.MAX_HISTORY:]
        brain.last_groups = {"mail"}

    # ── websites ─────────────────────────────────────────────────────
    def check_sites(self, here):
        changes = sitewatch.check_all()
        for c in changes:
            text = sitewatch.describe(c)
            if here:
                self.tell(text, f"{c['name']} changed")
            else:
                self.away_sites.append(c)
                phone.send(f"{c['name']} changed", text)

    def away_events_note(self, line):
        self.away_notes.append(line)
        phone.send("APOLLO", line)

    # ── coming back ──────────────────────────────────────────────────
    def on_return(self, gone):
        mails, sites, notes = self.away_mail, self.away_sites, self.away_notes
        self.away_mail, self.away_sites, self.away_notes = [], [], []
        new_day = datetime.date.today() != self.greeted_on
        if gone < config.WELCOME_BACK_AFTER_MINUTES * 60 and not mails and not sites and not notes and not new_day:
            return
        time.sleep(3)                       # let them settle in first
        parts = [time_greeting() if (new_day or gone >= 3 * 3600) else f"Welcome back, {config.USER_NAME}."]
        self.greeted_on = datetime.date.today()
        if mails or sites or notes:
            parts.append(f"While you were away for {say_duration(gone)},")
            news = []
            if mails:
                news.append(mailwatch.digest(mails, intro="you received").rstrip("."))
                self._tell_brain(mails)
            for c in sites[:3]:
                news.append(sitewatch.describe(c).rstrip("."))
            for line in notes[:3]:
                news.append(line.rstrip("."))
            parts.append("; and ".join(news) + ".")
            if mails:
                parts.append("Want me to read it?" if len(mails) == 1 else "Want me to read any of them?")
        else:
            parts.append("Nothing important came in while you were away.")
        text = " ".join(parts)
        self.last_report = text
        self.tell(text, "While you were away")

    # ── speaking without interrupting ────────────────────────────────
    def busy(self):
        if self.apollo.mode == "text":
            return self.apollo.state == "thinking"
        return self.apollo.state in ("listening", "thinking", "speaking", "starting")

    def tell(self, text, title="APOLLO"):
        waited = 0
        while self.busy() and waited < 120:       # don't talk over a conversation
            time.sleep(1)
            waited += 1
        import reminders
        try:
            reminders.notify(title, text)
        except Exception:
            pass
        print(f"\n\033[96m\033[1mAPOLLO:\033[0m {text}\n", flush=True)
        if self.apollo.mode == "text":
            print("\033[92m> \033[0m", end="", flush=True)
        if not self.apollo.paused:
            self.apollo.mouth.speak(text)
