"""APOLLO in the Mac menu bar. Started by Apollo.command (or `./run.sh --menubar`)."""
import shlex
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import config

APP_DIR = Path(__file__).resolve().parent
ICONS = {
    "starting": "Ⓐ…", "idle": "Ⓐ", "listening": "Ⓐ ●", "thinking": "Ⓐ ⋯",
    "speaking": "Ⓐ ♪", "paused": "Ⓐ ‖", "error": "Ⓐ ⚠",
}


def _dialog(message):
    subprocess.run(["osascript", "-e", f'display dialog "{message}" with title "APOLLO" '
                    'buttons {"OK"} default button "OK"'], capture_output=True)


def main():
    # no terminal here: everything printed goes to ~/.apollo/apollo.log
    log = open(config.DATA_DIR / "apollo.log", "a", buffering=1)
    sys.stdout = sys.stderr = log
    print(f"\n===== APOLLO menu bar started {time.strftime('%Y-%m-%d %H:%M:%S')} =====")

    import rumps
    import tools
    from main import already_running, claim_pid

    if already_running():
        _dialog("APOLLO is already running. Look for Ⓐ in the menu bar.")
        return
    claim_pid()
    try:   # menu-bar only: no Dock icon
        from AppKit import NSApplication
        NSApplication.sharedApplication().setActivationPolicy_(1)
    except Exception:
        pass
    tools.load_all()

    class ApolloMenu(rumps.App):
        def __init__(self):
            super().__init__("APOLLO", title=ICONS["starting"], quit_button=None)
            from main import Apollo
            self.core = Apollo("menubar")
            self.status_item = rumps.MenuItem("Starting up…")
            self.talk_item = rumps.MenuItem("Talk now (no wake word)", callback=self.on_talk)
            self.pause_item = rumps.MenuItem("Pause listening", callback=self.on_pause)
            self.mute_item = rumps.MenuItem("Mute voice", callback=self.on_mute)
            self.lock_item = rumps.MenuItem("Voice lock", callback=self.on_lock)
            self.menu = [
                self.status_item, None,
                self.talk_item, self.pause_item, self.mute_item, None,
                self.lock_item, rumps.MenuItem("Train my voice…", callback=self.on_train), None,
                rumps.MenuItem("Show conversation", callback=self.on_show),
                rumps.MenuItem("Open Apollo's documents", callback=self.on_docs),
                rumps.MenuItem("Open projects folder", callback=self.on_projects), None,
                rumps.MenuItem("Quit APOLLO", callback=self.on_quit),
            ]
            self.mute_item.state = int(bool(config.get_setting("muted")))
            threading.Thread(target=self.start_core, daemon=True).start()
            rumps.Timer(self.refresh, 0.4).start()

        # ── background brain ────────────────────────────────────────
        def start_core(self):
            from brain import check_ollama
            problem = check_ollama()
            for i in range(30):              # at login Ollama may still be starting
                if not problem:
                    break
                if i == 0:
                    subprocess.run(["open", "-a", "Ollama"], capture_output=True)
                self.core.set_state("starting", "Waiting for Ollama…")
                time.sleep(2)
                problem = check_ollama()
            if problem:
                self.core.set_state("error", problem)
                return
            try:
                self.core.run()
            except Exception as e:
                traceback.print_exc()
                self.core.set_state("error", f"Error: {e}")

        def refresh(self, _timer):
            c = self.core
            self.title = ICONS.get(c.state, "Ⓐ")
            self.status_item.title = c.detail or c.state
            self.pause_item.title = "Resume listening" if c.paused else "Pause listening"
            trained = config.VOICEPRINT_FILE.exists()
            self.lock_item.title = "Voice lock" if trained else "Voice lock (train your voice first)"
            self.lock_item.state = int(trained and bool(config.get_setting("voice_lock")))
            if c.stopped:
                rumps.quit_application()

        # ── menu actions ────────────────────────────────────────────
        def on_talk(self, _):
            self.core.paused = False
            self.core.talk_now = True

        def on_pause(self, _):
            self.core.paused = not self.core.paused

        def on_mute(self, item):
            muted = not config.get_setting("muted")
            config.set_setting("muted", muted)
            item.state = int(muted)

        def on_lock(self, _):
            if not config.VOICEPRINT_FILE.exists():
                rumps.alert("Train your voice first", "Choose “Train my voice…” in this menu. It takes about a minute.")
                return
            config.set_setting("voice_lock", not config.get_setting("voice_lock"))

        def on_train(self, _):
            self.core.paused = True
            cmd = f"cd {shlex.quote(str(APP_DIR))} && ./run.sh --enroll"
            subprocess.run(["osascript", "-e", f'tell application "Terminal" to do script "{cmd}"',
                            "-e", 'tell application "Terminal" to activate'])
            self.core.set_state("paused", "Paused for voice training — click Resume when done")

        def on_show(self, _):
            config.TRANSCRIPT_FILE.touch()
            subprocess.run(["open", "-e", str(config.TRANSCRIPT_FILE)])

        def on_docs(self, _):
            subprocess.run(["open", str(config.DOCS_DIR)])

        def on_projects(self, _):
            subprocess.run(["open", str(config.WORKSPACE)])

        def on_quit(self, _):
            self.core.stopped = True
            rumps.quit_application()

    ApolloMenu().run()
