"""Kokoro voice helper for APOLLO.

Runs in its own small Python environment (kokoro-env/, made by install_update_9.sh) because
Kokoro needs Python 3.10-3.12 and brings PyTorch along. APOLLO starts it in the background and
sends it one JSON line per thing to say:

    {"text": "Hello Atharva.", "voice": "bm_george", "speed": 1.05}

It speaks the text and answers "@@done" (or "@@error <reason>"). It prints "@@ready" once loaded.
Only lines starting with "@@" mean anything; any other output (library warnings) goes to stderr.

Try it by hand:   kokoro-env/bin/python kokoro_speaker.py --test "Hello Atharva" [voice]
"""
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

RATE = 24000
REPO = "hexgrad/Kokoro-82M"


def log(*a):
    print(*a, file=sys.stderr, flush=True)


class Speaker:
    def __init__(self):
        import numpy as np
        import sounddevice as sd
        from loguru import logger
        logger.remove()                     # Kokoro is chatty; keep the terminal clean
        logger.add(sys.stderr, level="ERROR")
        from kokoro import KModel, KPipeline
        self.np, self.sd, self.KPipeline = np, sd, KPipeline
        self.model = KModel(repo_id=REPO).eval()
        self.pipes = {}

    def pipe(self, voice):
        lang = voice[0] if voice[:1] in ("a", "b") else "a"     # af_/am_ = American, bf_/bm_ = British
        if lang not in self.pipes:
            self.pipes[lang] = self.KPipeline(lang_code=lang, repo_id=REPO, model=self.model)
        return self.pipes[lang]

    def speak(self, text, voice="bm_george", speed=1.0, play=True):
        np, sd = self.np, self.sd
        first = True
        # One chunk per sentence: the next sentence is generated while the current one plays.
        for result in self.pipe(voice)(text, voice=voice, speed=speed, split_pattern=r"(?<=[.!?])\s+"):
            audio = result.audio if hasattr(result, "audio") else result[2]
            if audio is None:
                continue
            audio = audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio)
            if not play:
                continue
            if not first:
                sd.wait()
            sd.play(audio.astype("float32"), RATE)
            first = False
        if play and not first:
            sd.wait()


_OUT = None


def reply(msg):
    _OUT.write("@@" + msg + "\n")
    _OUT.flush()


def main():
    global _OUT
    if len(sys.argv) > 1 and sys.argv[1] == "--test":
        text = sys.argv[2] if len(sys.argv) > 2 else "Hello Atharva. Apollo's new voice is ready."
        voice = sys.argv[3] if len(sys.argv) > 3 else "bm_george"
        log("Loading Kokoro (the first time downloads about 330 MB)…")
        Speaker().speak(text, voice, 1.05)
        log("OK")
        return

    # Keep a private copy of stdout for answers to APOLLO, and send everything else that
    # libraries print (including C code) to stderr so it can't confuse the conversation.
    _OUT = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    try:
        sp = Speaker()
        sp.speak("Ready.", "bm_george", 1.0, play=False)      # warm up: first synthesis is slow
    except Exception as e:
        reply(f"error {type(e).__name__}: {e}")
        return
    reply("ready")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            sp.speak(req.get("text", ""), req.get("voice") or "bm_george", float(req.get("speed") or 1.0))
            reply("done")
        except Exception as e:
            reply(f"error {type(e).__name__}: {str(e)[:200]}")


if __name__ == "__main__":
    main()
