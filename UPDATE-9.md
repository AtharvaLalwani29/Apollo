# APOLLO update 9: proactive mode, natural voice, browser search

## Install
```bash
cd ~ && unzip -o ~/Downloads/apollo-update-9.zip && cd ~/apollo
chmod +x install_update_9.sh && ./install_update_9.sh
```
Then restart APOLLO (quit it from the menu bar and start it again).

## What's new

**Greeting and important email**
- When APOLLO starts: "Good evening, Atharva. Apollo online. You received three important emails: one from VIT about…, … Want me to read any of them?"
- The greeting follows the clock: morning before 12, afternoon until 5 PM, evening until 10 PM, then "Hey Atharva, working late?"
- Every 10 minutes it checks for new important mail and tells you straight away.
- Say "read the first one", "read the second email", "read it", or "summarize them".
- Important means: emails from vit.ac.in, or a subject with words like CAT, FAT, exam, deadline, placement, internship, fee, hostel, attendance. Promotions and OTP codes are skipped. Edit `IMPORTANT_KEYWORDS`, `IMPORTANT_DOMAINS` and `VIP_SENDERS` in config.py.
- Nothing in your mailbox is changed: emails stay unread.

**When you're away**
- Away means the screen is locked or there's been no keyboard or mouse use for 10 minutes.
- APOLLO keeps checking email and the websites you asked it to watch.
- When you're back after 20+ minutes: "Welcome back, Atharva. While you were away for 2 hours, you received… Want me to read any of them?"
- Ask "what did I miss?" to hear it again.
- While plugged in, the Mac stays awake so monitoring continues (the display can still switch off). On battery, or with the lid closed, the Mac sleeps and monitoring pauses.

**iPhone alerts (optional, free)**
- Say "turn on phone alerts". A private topic name appears on screen.
- Install the free **ntfy** app on your iPhone, tap +, type that topic, then Subscribe.
- Say "send a test alert" to check it works.
- While you're away, urgent emails (placement, internship, interview, exam, CAT, FAT, deadline, fee, result) and website changes are sent to your phone.
- "Turn off phone alerts" stops them.

**Watching websites**
- "Watch internshala dot com", or "watch internshala dot com for data science" to only hear about matching lines.
- "What websites are you watching?" and "stop watching internshala".
- Websites are checked every 30 minutes. Only public pages work: VTOP needs a login, so APOLLO watches your VIT emails instead.

**Browser search**
- "Search Google for data science internships" opens the results in your browser.
- "Search for Python tutorials on YouTube", "look up DSA syllabus in Chrome", "google best laptop stand".
- Questions like "what's the capital of Peru" are still answered by speaking, as before.

**Natural voice (Kokoro)**
- The default voice is George (British male), much more human than the Mac voice.
- "Change your voice" plays George, Lewis and Fable so you can compare.
- "Change your voice to Lewis" or "use Fable's voice". Others: Daniel, Michael, Adam, Emma, Isabella, Heart.
- "Use the Mac voice" or "use your natural voice" switches between the two.
- If Kokoro isn't installed, APOLLO uses the Mac voice automatically.

**Fixes**
- Times like "16:27 PM" are now said as "4:27 PM".

## Settings (config.py)
`PROACTIVE`, `MAIL_CHECK_MINUTES`, `AWAY_AFTER_MINUTES`, `WELCOME_BACK_AFTER_MINUTES`,
`SITE_CHECK_MINUTES`, `KEEP_AWAKE_ON_POWER`, `URGENT_KEYWORDS`, `WATCH_SITES`,
`VOICE_ENGINE`, `KOKORO_VOICE`, `KOKORO_SPEED`.

## Files in this update
New: `proactive.py`, `mailwatch.py`, `sitewatch.py`, `presence.py`, `phone.py`, `commands.py`,
`kokoro_speaker.py`, `install_update_9.sh`.
Changed: `main.py`, `voice.py`, `config.py`, `brain.py`.

Note: if you changed config.py yourself, those changes are overwritten by this update, so copy them back in.
