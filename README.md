# APOLLO

A voice assistant for the Mac that runs entirely on your own laptop. You say "Apollo, …" and it listens, thinks with a local AI model, carries out the task on your Mac, and answers out loud.

Speech recognition, the AI model, speaker recognition and the voice all run on-device and are free. Nothing you say goes to a cloud AI.

Built by **Atharva Lalwani** (B.Tech CSE – Data Science, VIT Vellore).

## What it can do
- **Control the Mac:** open and quit apps, set the volume, take screenshots, find files, check the battery
- **Apple apps:** play Apple Music, create Notes, Reminders and Calendar events, and draft documents in Pages, Numbers and Keynote
- **Information:** weather, news, stock prices (via yfinance), currency rates, Wikipedia
- **Email:** checks Gmail over IMAP and flags important or urgent mail. The password is kept in the macOS Keychain, never in the code.
- **College helper:** imports a VIT timetable from VTOP text, tracks classes, assignments, exams and attendance, and gives reminders
- **Memory:** learns lasting facts from conversations (skipping passwords, account numbers and health details). You can ask what it knows and tell it to forget things.
- **Proactive mode:** greets you by time of day, notices when you're away and gives a welcome-back summary, watches websites, and sends alerts to your phone
- **Builder tools:** creates and edits files and runs commands inside a safe projects folder when you ask for help building something
- **Voice lock:** only responds to its owner's voice
- **Menu-bar app and dashboard:** menu-bar icon showing its state (listening, thinking, speaking), plus a local web dashboard that only works on this Mac and needs a secret token

## How it works
```
Microphone → Whisper (speech-to-text) → Voice lock check
          → Local LLM through Ollama (picks tools and chains them)
          → Tools (Mac, apps, mail, info, college, memory)
          → Kokoro / macOS voice (text-to-speech) → Speaker
```

| Part | Technology |
|---|---|
| Speech recognition | faster-whisper |
| AI model | Ollama, running a small local model (Qwen) with tool calling |
| Voice lock | SpeechBrain speaker embeddings, with a threshold tuned during voice training |
| Voice | Kokoro TTS, with the built-in macOS voice as backup |
| Mac control | AppleScript (osascript) |
| Menu bar | rumps |
| Phone alerts | ntfy |

## Project structure
| File | What it does |
|---|---|
| `main.py` | Starts everything and runs the listen → think → speak loop |
| `brain.py` | Talks to the local model, picks the right tools and runs multi-step tool calls |
| `voice.py` | Listening (Whisper) and speaking |
| `voicelock.py` | Voice training and speaker check |
| `tools/` | Actions the model can call: Mac, Apple apps, mail, info, memory, productivity, builder |
| `proactive.py`, `presence.py`, `mailwatch.py`, `sitewatch.py` | Background monitoring and greetings |
| `college.py`, `vtop.py`, `timetable_import.py` | VIT timetable, assignments and attendance |
| `dashboard.py`, `dashboard.html` | Local web dashboard |
| `menubar.py` | Menu-bar app |
| `config.py` | All settings in one place |

## Setup
Requires a Mac with Apple Silicon and Python 3.12.
1. Run `./setup.sh`. It installs Python and [Ollama](https://ollama.com) with Homebrew, installs the Python packages and downloads the AI model.
2. Double-click `Apollo.command` to start.

See [USAGE.md](USAGE.md) for everyday use, voice commands and email setup.

Personal data such as memory, voiceprint, notes and conversation history is stored in `~/.apollo` on your own Mac and is never part of this repository.
