"""Is Atharva at the Mac? Uses keyboard/mouse idle time and the lock screen."""
import re
import subprocess

import config


def idle_seconds():
    """Seconds since the last key press, click or mouse move."""
    try:
        out = subprocess.run(["ioreg", "-r", "-c", "IOHIDSystem", "-k", "HIDIdleTime"],
                             capture_output=True, text=True, timeout=5).stdout
        m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        return int(m.group(1)) / 1e9 if m else 0.0
    except Exception:
        return 0.0


def screen_locked():
    try:
        import Quartz   # comes with pyobjc, which the menu-bar app already uses
        d = Quartz.CGSessionCopyCurrentDictionary()
        return bool(d and d.get("CGSSessionScreenIsLocked", 0))
    except Exception:
        return False


def is_away():
    return screen_locked() or idle_seconds() >= config.AWAY_AFTER_MINUTES * 60


def keep_awake_on_power():
    """While Apollo runs, stop the Mac sleeping when it's plugged in (no effect on battery).
    The display can still turn off. Closing the lid still sleeps the Mac."""
    import os
    try:
        return subprocess.Popen(["caffeinate", "-s", "-w", str(os.getpid())],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return None
