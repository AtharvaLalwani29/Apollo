"""Ears (microphone + local Whisper) and mouth (Kokoro natural voice, or macOS `say`)."""
import atexit
import collections
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import config

SAMPLE_RATE = 16000
BLOCK_SEC = 0.03
BLOCK = int(SAMPLE_RATE * BLOCK_SEC)

# Whisper sometimes "hears" these in background noise
HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "bye", "okay", "uh", "um", "hmm"}


class Ears:
    def __init__(self):
        import numpy as np
        import sounddevice as sd
        from faster_whisper import WhisperModel

        self.np, self.sd = np, sd
        print("Loading speech recognition (first run downloads the model)…")
        self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        self.threshold = 0.015
        self.levels = collections.deque(maxlen=100)   # recent background loudness (~3 s), kept between calls

    def calibrate(self, seconds=1.5):
        """Measure room noise so we know what counts as speech."""
        np, sd = self.np, self.sd
        audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
        sd.wait()
        noise = float(np.sqrt(np.mean(audio ** 2)))
        self.threshold = min(max(noise * 3.0, 0.008), 0.08)
        for chunk in np.array_split(audio.flatten(), 40):
            self.levels.append(float(np.sqrt(np.mean(chunk ** 2))))

    def record(self, wait_seconds=None, max_seconds=12, silence_seconds=0.65, should_stop=None):
        """Record one utterance. Returns audio, or None if nobody spoke within wait_seconds
        (or should_stop() became true before anyone spoke).

        The speech threshold adapts to background sound: with music playing, a voice has to stand
        out above the music (rather than the music itself counting as endless "speech")."""
        np, sd = self.np, self.sd
        q = queue.Queue()
        preroll = collections.deque(maxlen=10)      # keep ~0.3 s before speech starts
        levels = self.levels
        frames, started, quiet = [], False, 0
        quiet_limit = int(silence_seconds / BLOCK_SEC)
        max_blocks = int(max_seconds / BLOCK_SEC)
        end_threshold = self.threshold
        t0 = time.time()

        def callback(indata, n, t, status):
            q.put(indata.copy())

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            blocksize=BLOCK, callback=callback):
            while True:
                block = q.get()
                level = float(np.sqrt(np.mean(block ** 2)))
                if not started:
                    preroll.append(block)
                    levels.append(level)
                    if len(levels) < 15:            # don't know the room yet: just listen a moment
                        if should_stop and should_stop():
                            return None
                        continue
                    floor = float(np.percentile(levels, 20))
                    start_threshold = max(self.threshold, floor * 2.2)
                    if level > start_threshold:
                        started = True
                        frames.extend(preroll)
                        end_threshold = max(self.threshold * 0.8, floor * 1.6)
                    elif wait_seconds and time.time() - t0 > wait_seconds:
                        return None
                    elif should_stop and should_stop():
                        return None
                    continue
                frames.append(block)
                levels.append(level)               # keep learning the background while recording
                quiet = 0 if level > end_threshold else quiet + 1
                if quiet > quiet_limit or len(frames) > max_blocks:
                    break
        if len(frames) < 12:      # under ~0.35 s: a click or cough
            return None
        return np.concatenate(frames).flatten()

    def transcribe(self, audio):
        if audio is None:
            return ""
        opts = dict(language="en", beam_size=1, without_timestamps=True,
                    initial_prompt="Apollo, open Safari. Apollo, remind me tomorrow.")
        try:
            segments, _ = self.model.transcribe(audio, hotwords="Apollo", **opts)
        except TypeError:          # older faster-whisper without hotwords
            segments, _ = self.model.transcribe(audio, **opts)
        text = " ".join(s.text for s in segments).strip()
        return "" if text.lower().strip(" .!?,") in HALLUCINATIONS else text

    def listen(self, wait_seconds=None, should_stop=None, max_seconds=12):
        """Returns (text, audio)."""
        audio = self.record(wait_seconds=wait_seconds, should_stop=should_stop, max_seconds=max_seconds)
        return self.transcribe(audio), audio


def for_speech(text):
    """Make a reply pleasant to hear: no code, links or markdown; long replies trimmed."""
    t = re.sub(r"```.*?```", " (the code is on screen) ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"[*_#>|]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > config.MAX_SPOKEN_CHARS:
        cut = t[:config.MAX_SPOKEN_CHARS]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        t = (cut[:end + 1] if end > 100 else cut + "…") + " The rest is on screen."
    return t


KOKORO_DIR = Path(__file__).resolve().parent
KOKORO_PYTHON = Path(os.getenv("APOLLO_KOKORO_PYTHON", KOKORO_DIR / "kokoro-env" / "bin" / "python"))


class Mouth:
    """Speaks with Kokoro (natural AI voice) when available, otherwise the Mac's `say`."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.voice = config.VOICE
        self.lock = threading.Lock()
        self.kokoro = None                 # the helper process, once it's ready
        self.kokoro_ready = threading.Event()
        self.kokoro_problem = ""
        if enabled and self.engine() == "kokoro":
            threading.Thread(target=self._start_kokoro, daemon=True).start()
        else:
            self.kokoro_ready.set()

    # ── which voice ──────────────────────────────────────────────────
    def engine(self):
        return config.get_setting("voice_engine") or config.VOICE_ENGINE

    def kokoro_voice(self):
        return config.get_setting("kokoro_voice") or config.KOKORO_VOICE

    def wait_ready(self, seconds=30):
        """Called at start-up so the very first words already use the natural voice."""
        return self.kokoro_ready.wait(seconds)

    # ── Kokoro helper process ────────────────────────────────────────
    # The helper answers with lines starting "@@" (@@ready, @@done, @@error …). Anything else it
    # prints is ignored. Every wait has a time limit, so a stuck voice can never freeze Apollo:
    # it gets cut off and the Mac voice takes over.
    def _reader(self, proc, q):
        try:
            for line in proc.stdout:
                line = line.strip()
                if line.startswith("@@"):
                    q.put(line[2:])
        except (OSError, ValueError):
            pass
        q.put(None)                         # helper ended

    def _start_kokoro(self):
        proc = None
        try:
            if not KOKORO_PYTHON.exists():
                self.kokoro_problem = ("Kokoro isn't installed yet, so I'm using the Mac voice. "
                                       "Run ./install_update_9.sh in the apollo folder to get the natural voice.")
                return
            print("Loading Apollo's natural voice (Kokoro)…", flush=True)
            proc = subprocess.Popen([str(KOKORO_PYTHON), str(KOKORO_DIR / "kokoro_speaker.py")],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, bufsize=1)
            self._answers = queue.Queue()
            threading.Thread(target=self._reader, args=(proc, self._answers), daemon=True).start()
            try:
                first = self._answers.get(timeout=60)
            except queue.Empty:
                first = "took longer than a minute to load"
            if first == "ready":
                self.kokoro = proc
                atexit.register(proc.kill)
                print("✓ Natural voice ready.", flush=True)
            else:
                proc.kill()
                self.kokoro_problem = f"The natural voice didn't start ({first or 'it closed'}). Using the Mac voice."
        except Exception as e:
            if proc:
                proc.kill()
            self.kokoro_problem = f"The natural voice didn't start ({e}). Using the Mac voice."
        finally:
            if self.kokoro_problem:
                print(f"⚠️  {self.kokoro_problem}", flush=True)
            self.kokoro_ready.set()

    def _give_up_kokoro(self, why):
        proc, self.kokoro = self.kokoro, None
        if proc:
            proc.kill()
        self.kokoro_problem = f"The natural voice {why}, so I switched to the Mac voice. Restart me to try it again."
        print(f"⚠️  {self.kokoro_problem}", flush=True)

    def _say_kokoro(self, spoken, voice=None):
        """True if Kokoro spoke it."""
        proc = self.kokoro
        if proc is None or proc.poll() is not None:
            if proc is not None:
                self._give_up_kokoro("stopped")
            return False
        while not self._answers.empty():         # drop anything left over from before
            self._answers.get_nowait()
        try:
            proc.stdin.write(json.dumps({"text": spoken, "voice": voice or self.kokoro_voice(),
                                         "speed": config.KOKORO_SPEED}) + "\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            self._give_up_kokoro("stopped")
            return False
        limit = 12 + len(spoken) * 0.12          # far longer than the speech itself takes
        try:
            answer = self._answers.get(timeout=limit)
        except queue.Empty:
            self._give_up_kokoro("got stuck")
            return False
        if answer == "done":
            return True
        if answer is None:
            self._give_up_kokoro("stopped")
        else:
            print(f"  (natural voice: {answer})", flush=True)
        return False

    # ── speaking ─────────────────────────────────────────────────────
    speaking = False          # True while words are coming out (the dashboard's wave uses this)

    def speak(self, text):
        if not self.enabled or not text or config.get_setting("muted"):
            return
        with self.lock:
            self.speaking = True
            try:
                self._say(for_speech(text))
            finally:
                self.speaking = False

    def speak_as(self, text, kokoro_voice):
        """Say something in a particular Kokoro voice (used for voice samples)."""
        if not self.enabled or config.get_setting("muted"):
            return
        with self.lock:
            self.speaking = True
            try:
                if not self._say_kokoro(for_speech(text), kokoro_voice):
                    self._say_mac(for_speech(text))
            finally:
                self.speaking = False

    def _say(self, spoken):
        if self.engine() == "kokoro" and self._say_kokoro(spoken):
            return
        self._say_mac(spoken)

    def _say_mac(self, spoken):
        cmd = ["say", "-r", str(config.SPEECH_RATE)]
        if self.voice:
            cmd += ["-v", self.voice]
        try:
            r = subprocess.run(cmd, input=spoken, text=True, capture_output=True)
            if r.returncode != 0 and self.voice:      # voice not installed: use system default
                self.voice = None
                subprocess.run(["say", "-r", str(config.SPEECH_RATE)], input=spoken, text=True)
        except FileNotFoundError:
            self.enabled = False   # not on a Mac
