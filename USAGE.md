# APOLLO — your local voice assistant for the Mac

Everything runs on your MacBook and is free: speech recognition (Whisper), the AI brain (Ollama),
voice lock (SpeechBrain) and the voice (macOS). Nothing you say is sent to a cloud AI.
Only lookups you ask for (weather, news, prices, Wikipedia, your email) touch the internet.

## Everyday use

- **Start:** double-click `Apollo.command`. **Ⓐ** appears in the menu bar (top-right).
- **Talk:** say **"Apollo, …"**. After he answers you have 6 seconds to follow up without saying "Apollo" again.
- **Menu-bar icon:** Ⓐ waiting · Ⓐ ● listening · Ⓐ ⋯ thinking · Ⓐ ♪ speaking · Ⓐ ‖ paused · Ⓐ ⚠ problem (click it to see what).
- **Menu:** Talk now (no wake word) · Pause/Resume listening · Mute voice · Voice lock on/off · Train my voice · Show conversation · Quit.
- **Start automatically at login:** System Settings → General → Login Items → **+** → choose `Apollo.command`.
- Say **"go to sleep"** to pause him, **"goodbye"** to quit.

On a MacBook with a notch, menu-bar icons can hide behind it if there are too many. Quit a few other menu-bar apps if you can't see Ⓐ.

## Things to try

- **Mac:** "Open Safari" · "Volume to 30" · "Take a screenshot" · "Find my CV file" · "How's the battery?"
- **Websites:** "Open VTOP" · "Open Gmail" · "Search Google for the RBI repo rate" · "Play Mohammed Rafi on YouTube"
- **Apple Music:** "Play my Morning playlist" · "Play Kishore Kumar" · "Pause" · "Next song" · "What's playing?"
- **Pages:** "Write a leave application letter in Pages" · "Draft a one-page note on India's trade deficit in Pages"
- **Numbers:** "Make a monthly household budget in Numbers" · "Create a table comparing three mutual funds"
- **Keynote:** "Make a 6-slide presentation on trade finance basics"
- **Notes:** "Take a note: jewellery supplier ideas…" · "Search my notes for passport" · "Read my notes about the business"
- **Reminders & calendar:** "Remind me to pay the electricity bill on Friday at 10" · "What are my reminders?" · "What's on my calendar tomorrow?"
- **Info:** "What's the weather?" · "Market news" · "How's the Nifty?" · "HDFC Bank share price" · "Dollar to rupee" · "Tell me about the Chola dynasty"
- **Email:** "Any important emails?" · "Check mail from the last 3 days"
- **Memory:** "Remember that I prefer short answers" · "What do you know about me?" · "Forget what you know about tea"
- **Building:** "Help me build a Python expense tracker" · "Run it" · "Open the project"
- **Anything else:** for apps without a dedicated skill, Apollo writes a small AppleScript and shows it to you in an **Allow / Deny** box. Nothing runs until you click Allow.

Documents he creates are saved in **Documents → Apollo**.
Apple Music can only auto-play songs in your library; for anything else he opens the Apple Music search for you to tap play.

## Voice lock

Train once: menu → **Train my voice…** (or `./run.sh --enroll`). You read 7 sentences, which takes about a minute.
After that, Apollo ignores other voices. Turn it off and on from the menu.

- It stores a voiceprint (numbers), not a recording, in `~/.apollo/voiceprint.json`.
- **It's a convenience filter, not security.** A recording of your voice could fool it, which is why Apollo
  never sends emails, messages or money, and asks before running commands.
- If he ignores you too often, train again sitting where you normally use him, or lower `"threshold"` in
  `voiceprint.json` by 0.05. If others still get through, raise it by 0.05.

## Gmail

Apollo reads email (read-only: never sends, deletes or marks as read).

1. Turn on 2-Step Verification in your Google account, then create an **App Password**:
   myaccount.google.com → Security → App passwords → name it "Apollo" → copy the 16-letter password.
2. In Terminal:
   ```bash
   security add-generic-password -s apollo-email -a YOUR_ADDRESS@gmail.com -w
   ```
   Paste the app password when asked (nothing appears as you paste, which is normal) and press Enter.
3. Then:
   ```bash
   echo 'export APOLLO_EMAIL=YOUR_ADDRESS@gmail.com' >> ~/.zprofile
   ```
4. Quit Apollo from the menu bar and start him again.

Without this, Apollo reads unread mail from the Apple Mail app instead (if you've added accounts there).

## How he learns

After each exchange he saves lasting facts about you (preferences, people, projects, routines) to
`~/.apollo/memory.json`. He skips passwords, account numbers and health details. Ask "what do you know
about me?" or say "forget …". Turn learning off with `LEARN_FROM_CONVERSATIONS = False` in `config.py`.
Conversations are in menu → **Show conversation**.

## Customise (`config.py`)

Your name and city, the AI model, voice (`say -v '?'` lists voices, e.g. `"Rishi"` for Indian English),
speech speed, wake words, website shortcuts (add your own), important-email rules.
After editing, quit Apollo from the menu and start him again.

**Add a new skill:** drop a function into any file in `tools/`:
```python
@tool("Tell a random fact about Indian history.")
def history_fact():
    return "The Iron Pillar of Delhi has resisted rust for over 1,600 years."
```

## Troubleshooting

| Problem | Fix |
|---|---|
| Ⓐ ⚠ "Ollama isn't running" | In Terminal: `brew services start ollama`, then quit and restart Apollo. |
| Ⓐ never appears | In Terminal: `cd ~/apollo && ./run.sh --menubar`, then check `~/.apollo/apollo.log`. |
| He never hears "Apollo" | System Settings → Privacy & Security → Microphone → turn on **Terminal**. Try menu → Talk now. |
| He wakes up randomly | Remove soundalikes from `WAKE_WORDS` in `config.py`, or turn on voice lock. |
| Mishears words | Set `WHISPER_MODEL = "small.en"` in `config.py` (slower, more accurate). |
| Pages/Keynote/Music/Notes/Reminders error | System Settings → Privacy & Security → **Automation** → Terminal → allow that app. |
| Slow replies | The first reply is slower while the model loads. Close heavy apps. |
| Test without the mic | `./run.sh --text` lets you type to him in Terminal. |

Logs: `~/.apollo/apollo.log`. Everything Apollo stores lives in `~/.apollo` (delete it to reset him).
