"""APOLLO settings — edit these to taste.

Most values can also be overridden with environment variables so you
never have to touch code (e.g. `export APOLLO_MODEL=llama3.2:3b`).
"""
import json
import os
from pathlib import Path

# ── You ──────────────────────────────────────────────────────────────
USER_NAME = os.getenv("APOLLO_USER", "Atharva")
HOME_CITY = os.getenv("APOLLO_CITY", "Vellore")

# ── Brain (Ollama, runs locally and free) ────────────────────────────
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
# qwen3.5:4b: fast and good with skills (3.4 GB). For a smarter but ~2x slower brain use "qwen3.5:9b".
MODEL = os.getenv("APOLLO_MODEL", "qwen3.5:4b")
THINKING = False            # "thinking" models reason before answering: smarter but much slower
TEMPERATURE = 0.4
MAX_HISTORY = 20            # recent messages kept in short-term context
MAX_TOOL_ROUNDS = 8         # tool calls Apollo may chain for one request

# ── Learning ─────────────────────────────────────────────────────────
LEARN_FROM_CONVERSATIONS = True   # extract durable facts after each exchange
MAX_FACTS = 300

# ── Voice ────────────────────────────────────────────────────────────
WHISPER_MODEL = os.getenv("APOLLO_WHISPER", "base.en")  # tiny.en = faster, small.en = more accurate
VOICE = os.getenv("APOLLO_VOICE", "Daniel")             # run `say -v '?'` to list voices (e.g. "Rishi")
SPEECH_RATE = 190                                       # words per minute
WAKE_WORDS = ["apollo", "apolo", "appollo", "a polo", "a pollo", "upollo", "apollos"]  # soundalikes Whisper may hear
FOLLOW_UP_SECONDS = 6      # after replying, listen this long for a follow-up without the wake word
MAX_SPOKEN_CHARS = 450     # longer replies are spoken in part, the rest stays on screen

# Natural voice. "kokoro" = human-sounding AI voice that runs on your Mac (free, offline after
# the first download). "mac" = the built-in `say` voice above. If Kokoro isn't installed or
# fails, Apollo falls back to the Mac voice automatically.
VOICE_ENGINE = os.getenv("APOLLO_VOICE_ENGINE", "kokoro")
KOKORO_VOICE = os.getenv("APOLLO_KOKORO_VOICE", "bm_george")
KOKORO_SPEED = 1.05        # 1.0 = normal; a touch faster sounds more alert
# Names you can say: "Apollo, change your voice to Lewis"
KOKORO_VOICES = {
    "george": "bm_george",    # British male, warm and composed (default)
    "lewis": "bm_lewis",      # British male, deeper
    "fable": "bm_fable",      # British male, lighter and friendlier
    "daniel": "bm_daniel",    # British male
    "michael": "am_michael",  # American male, relaxed
    "adam": "am_adam",        # American male
    "emma": "bf_emma",        # British female
    "isabella": "bf_isabella",  # British female
    "heart": "af_heart",      # American female
}

# ── Voice lock ───────────────────────────────────────────────────────
# After you train your voice (`./run.sh --enroll`), Apollo ignores other people.
VOICE_LOCK_THRESHOLD = 0.40   # 0–1; higher = stricter. Training sets a value tuned to you.

# ── Websites Apollo can open by name ("Apollo, open VTOP") ──────────
WEBSITE_SHORTCUTS = {
    "vtop": "https://vtop.vit.ac.in/vtop/",
    "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com",
    "youtube": "https://www.youtube.com",
    "whatsapp": "https://web.whatsapp.com",
    "linkedin": "https://www.linkedin.com",
    "moneycontrol": "https://www.moneycontrol.com",
    "nse": "https://www.nseindia.com",
}

# ── Email ────────────────────────────────────────────────────────────
# Leave APOLLO_EMAIL empty to read unread mail from the Apple Mail app instead.
EMAIL_ADDRESS = os.getenv("APOLLO_EMAIL", "")
IMAP_HOST = os.getenv("APOLLO_IMAP_HOST", "imap.gmail.com")
KEYCHAIN_SERVICE = "apollo-email"   # password is read from macOS Keychain (see README)
VIP_SENDERS = []    # names or addresses that are always important, e.g. ["boss@company.com"]
IMPORTANT_KEYWORDS = [
    "urgent", "asap", "action required", "deadline", "due", "invoice", "payment",
    "interview", "offer", "contract", "approval", "approve", "meeting", "reminder",
    "otp", "verification", "security alert", "statement", "tax", "admission", "fee",
    # college
    "VIT", "VTOP", "exam", "CAT", "FAT", "quiz", "assignment", "DA", "lab", "internship",
    "placement", "hostel", "attendance", "result", "results", "registration", "scholarship",
]
# Emails from these domains always count as important
IMPORTANT_DOMAINS = ["vit.ac.in", "vitstudent.ac.in"]

# ── Proactive mode: Apollo works without being asked ────────────────
PROACTIVE = True
MAIL_CHECK_MINUTES = 10          # how often to look for new important email
AWAY_AFTER_MINUTES = 10          # no keyboard/mouse for this long (or screen locked) = you're away
WELCOME_BACK_AFTER_MINUTES = 20  # after an absence this long, Apollo greets you with what happened
SITE_CHECK_MINUTES = 30          # how often watched websites are checked
KEEP_AWAKE_ON_POWER = True       # stop the Mac sleeping while plugged in, so monitoring continues
# Important emails with these words also go to your iPhone while you're away (if phone alerts are on)
URGENT_KEYWORDS = ["urgent", "placement", "internship", "interview", "offer", "exam", "CAT", "FAT",
                   "deadline", "fee", "result", "results"]
# Websites to watch for changes. You can also say "Apollo, watch internshala.com".
# Each entry: {"name": "...", "url": "...", "keyword": "optional word to look for"}
WATCH_SITES = []
NTFY_SERVER = "https://ntfy.sh"   # free push notifications to the ntfy iPhone app

# ── Paths ────────────────────────────────────────────────────────────
DATA_DIR = Path.home() / ".apollo"
WORKSPACE = Path.home() / "ApolloProjects"          # where "help me build" projects live
DOCS_DIR = Path.home() / "Documents" / "Apollo"     # Pages / Numbers / Keynote files Apollo creates
NOTES_FILE = DATA_DIR / "notes.md"
MEMORY_FILE = DATA_DIR / "memory.json"
VOICEPRINT_FILE = DATA_DIR / "voiceprint.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
TRANSCRIPT_FILE = DATA_DIR / "conversation.txt"
PID_FILE = DATA_DIR / "apollo.pid"
LOG_DIR = DATA_DIR / "logs"

for _p in (DATA_DIR, WORKSPACE, DOCS_DIR, LOG_DIR):
    _p.mkdir(parents=True, exist_ok=True)


# ── Settings you toggle from the menu bar (remembered between runs) ─
_DEFAULTS = {"voice_lock": True, "muted": False, "voice_engine": None, "kokoro_voice": None,
             "phone_alerts": False, "ntfy_topic": "", "watch_sites": []}


def get_setting(key):
    try:
        return json.loads(SETTINGS_FILE.read_text()).get(key, _DEFAULTS.get(key))
    except (OSError, ValueError):
        return _DEFAULTS.get(key)


def set_setting(key, value):
    try:
        data = json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data[key] = value
    SETTINGS_FILE.write_text(json.dumps(data, indent=2))
