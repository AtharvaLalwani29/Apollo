"""Turn music down while Apollo listens and talks (like a smart speaker), then back up."""
import subprocess

PLAYERS = ("Music", "Spotify")


def _running(app):
    return subprocess.run(["pgrep", "-x", app], capture_output=True).returncode == 0


def _osa(script):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
    return r.stdout.strip() if r.returncode == 0 else ""


class Ducker:
    def __init__(self, level=15):
        self.level = level
        self.saved = {}

    def duck(self):
        """Lower any playing music. Safe to call twice."""
        for app in PLAYERS:
            if app in self.saved or not _running(app):      # never launch an app that isn't open
                continue
            try:
                vol = _osa(f'tell application "{app}" to if player state is playing then return sound volume')
                if vol.isdigit() and int(vol) > self.level:
                    self.saved[app] = int(vol)
                    _osa(f'tell application "{app}" to set sound volume to {self.level}')
            except Exception:
                pass

    def restore(self):
        for app, vol in list(self.saved.items()):
            try:
                _osa(f'tell application "{app}" to set sound volume to {vol}')
            except Exception:
                pass
        self.saved.clear()
