"""Voice lock: Apollo only obeys the voice he was trained on.

Uses a free speaker-recognition model (SpeechBrain ECAPA, runs on the Mac). Training stores a
"voiceprint" (a list of numbers, not a recording) in ~/.apollo/voiceprint.json.
"""
import datetime
import json
import logging
import warnings

import numpy as np

import config

ENROLL_SENTENCES = [
    "Good morning. What does my schedule look like today?",
    "Please open my notes and play some music.",
    "What is the weather going to be like in Vellore tomorrow?",
    "Remind me to submit my assignment at nine tonight.",
    "Apollo, what time is it?",
    "Apollo, check my emails.",
    "Play some music on YouTube.",
    "Yes, read the first one.",
    "Create a presentation about machine learning.",
    "Apollo, open Safari and search for internships.",
]
# Short commands like "yes" or "Apollo" are hard to recognise from voice alone, so the
# sentences above include short, everyday ones as well as longer ones.


class VoiceLock:
    def __init__(self):
        self._model = None
        self.voiceprint = None
        self.base = None
        self.threshold = config.VOICE_LOCK_THRESHOLD
        self._mtime = None
        self.last_score = None
        self.needed = self.threshold
        self.samples = np.zeros((0,), dtype=np.float32)
        self.adapted = []
        self.data = {}
        self.reload()

    # ── state ────────────────────────────────────────────────────────
    def reload(self):
        """Pick up a new voiceprint if training ran in another window."""
        p = config.VOICEPRINT_FILE
        if not p.exists():
            self.voiceprint, self._mtime = None, None
            return
        m = p.stat().st_mtime
        if m == self._mtime:
            return
        try:
            d = json.loads(p.read_text())
            self.data = d
            self.voiceprint = np.asarray(d["embedding"], dtype=np.float32)
            self.base = np.asarray(d.get("base_embedding", d["embedding"]), dtype=np.float32)
            self.samples = np.asarray(d.get("samples_emb") or [], dtype=np.float32)
            self.adapted = [np.asarray(x, dtype=np.float32) for x in d.get("adapted", [])]
            self.threshold = float(d.get("threshold", config.VOICE_LOCK_THRESHOLD))
            self._mtime = m
        except (OSError, ValueError, KeyError):
            self.voiceprint = None

    @property
    def trained(self):
        self.reload()
        return self.voiceprint is not None

    @property
    def active(self):
        return bool(config.get_setting("voice_lock")) and self.trained

    # ── model ────────────────────────────────────────────────────────
    def _encoder(self):
        if self._model is None:
            warnings.filterwarnings("ignore")                       # library deprecation chatter
            logging.getLogger("speechbrain").setLevel(logging.ERROR)
            from speechbrain.inference.speaker import EncoderClassifier
            self._model = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir=str(config.DATA_DIR / "models" / "spkrec-ecapa"),
                run_opts={"device": "cpu"},
            )
        return self._model

    def warm_up(self):
        if self.trained:
            self._encoder()

    def embed(self, audio):
        import torch
        audio = trim_silence(np.asarray(audio, dtype=np.float32))
        wav = torch.from_numpy(audio).unsqueeze(0)
        with torch.no_grad():
            v = self._encoder().encode_batch(wav).squeeze().cpu().numpy()
        return v / (np.linalg.norm(v) + 1e-9)

    # ── checking ─────────────────────────────────────────────────────
    def score_embedding(self, e):
        """How much this sounds like you: the best of (your average voice) and
        (your 3 closest training samples). Matching against individual samples copes much better
        with a different room, a tired voice or a short sentence than one average alone."""
        best = float(np.dot(e, self.voiceprint))
        pool = list(self.samples) + self.adapted
        if len(pool) >= 3:
            sims = sorted(float(np.dot(e, x)) for x in pool)
            best = max(best, float(np.mean(sims[-3:])))
        return best

    def score(self, audio):
        self.reload()
        return self.score_embedding(self.embed(audio))

    def is_owner(self, audio, recent=False):
        """True if the voice lock is off/untrained, or the voice matches.
        recent=True: you were recognised in the last minute or so, so a short reply
        ("yes", "the second one") gets more benefit of the doubt."""
        if not self.active or audio is None:
            self.last_score = None
            return True
        e = self.embed(audio)
        self.last_score = self.score_embedding(e)
        seconds = len(audio) / 16000
        allowance = 0.10 if seconds < 1.2 else 0.05 if seconds < 2.0 else 0.0
        if recent:
            allowance += 0.04
        self.needed = self.threshold - allowance
        ok = self.last_score >= self.needed
        # Learn: a long, clearly-you sentence is added to your voiceprint, so it keeps up with
        # different rooms, mics and moods. Only very confident matches, so no one else creeps in.
        if ok and seconds >= 1.5 and self.last_score >= self.threshold + 0.12:
            self._learn(e)
        return ok

    def _learn(self, e):
        self.adapted.append(e.astype(np.float32))
        self.adapted = self.adapted[-40:]
        self._pending = getattr(self, "_pending", 0) + 1
        if self._pending >= 3:            # write to disk every few samples
            self._pending = 0
            self._write(update_centroid=True)

    def _write(self, update_centroid=False):
        d = dict(getattr(self, "data", {}) or {})
        if update_centroid:
            # your training always outweighs what was learned later (older voiceprints only
            # have the average, so it counts as 7 samples)
            base = list(self.samples) if len(self.samples) else [self.base] * 7
            pool = base + self.adapted
            if pool:
                c = np.mean(np.stack(pool), axis=0)
                self.voiceprint = (c / (np.linalg.norm(c) + 1e-9)).astype(np.float32)
        d.update({"embedding": self.voiceprint.tolist(), "base_embedding": self.base.tolist(),
                  "threshold": round(self.threshold, 3),
                  "samples_emb": [x.tolist() for x in self.samples],
                  "adapted": [x.tolist() for x in self.adapted]})
        config.VOICEPRINT_FILE.write_text(json.dumps(d))
        self.data = d
        self._mtime = config.VOICEPRINT_FILE.stat().st_mtime

    def adjust(self, delta):
        """'Voice lock stricter' / 'looser'. Returns the new level."""
        self.reload()
        self.threshold = round(min(0.75, max(0.15, self.threshold + delta)), 2)
        self._write()
        return self.threshold

    # ── training ─────────────────────────────────────────────────────
    def save(self, embeddings, add=False):
        """Store the training samples. add=True keeps the earlier ones (training in another room)."""
        self.reload()
        old = list(self.samples) if (add and self.voiceprint is not None) else []
        E = np.stack(old + list(embeddings))
        centroid = E.mean(axis=0)
        centroid /= np.linalg.norm(centroid) + 1e-9
        # how well each sample matches the others → pick a threshold that fits this voice
        self_scores = []
        for i in range(len(E)):
            others = np.delete(E, i, axis=0).mean(axis=0)
            others /= np.linalg.norm(others) + 1e-9
            self_scores.append(float(np.dot(E[i], others)))
        typical = float(np.median(self_scores))
        threshold = round(min(0.50, max(0.25, typical - 0.30)), 2)
        config.VOICEPRINT_FILE.write_text(json.dumps({
            "embedding": centroid.tolist(),
            "base_embedding": centroid.tolist(),
            "threshold": threshold,
            "samples": len(E),
            "samples_emb": E.tolist(),
            "adapted": [x.tolist() for x in (self.adapted if add else [])],
            "self_match": round(typical, 3),
            "trained": datetime.datetime.now().isoformat(timespec="seconds"),
        }))
        config.set_setting("voice_lock", True)
        self._mtime = None
        self.reload()
        return typical, threshold


def trim_silence(audio, rate=16000):
    """Cut quiet stretches at the start and end so the voiceprint hears only your voice."""
    if len(audio) < rate // 2:
        return audio
    frame = rate // 50
    n = len(audio) // frame
    if n < 3:
        return audio
    levels = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1))
    loud = np.where(levels > max(levels.max() * 0.1, 1e-4))[0]
    if len(loud) == 0:
        return audio
    start, end = max(0, loud[0] - 5) * frame, min(n, loud[-1] + 6) * frame
    return audio[start:end] if end - start >= rate // 2 else audio


def enroll(ears, mouth, add=False):
    """Interactive voice training in the terminal. Takes about a minute.
    add=True (./run.sh --enroll --add) keeps your earlier training and adds to it; do this in a
    different place or at a different time of day (hostel room, library, with a fan on…)."""
    lock = VoiceLock()
    if add and not lock.trained:
        add = False
    print("\n🎙  Voice training — APOLLO will learn to recognise your voice.\n"
          + ("Adding to your existing training. " if add else "")
          + "Speak naturally, the way you normally talk to Apollo, one sentence at a time.\n")
    mouth.speak("Let's learn your voice. Read each sentence on the screen after I say go.")
    print("Loading the speaker-recognition model (first time downloads ~80 MB)…")
    lock._encoder()
    ears.calibrate()

    embeddings = []
    for i, sentence in enumerate(ENROLL_SENTENCES, 1):
        while True:
            print(f"\n[{i}/{len(ENROLL_SENTENCES)}]  Read aloud:\n    “{sentence}”")
            mouth.speak("Go.")
            audio = ears.record(wait_seconds=10, max_seconds=12)
            if audio is None or len(audio) < 0.8 * 16000:
                print("   Didn't catch that — let's try again.")
                continue
            embeddings.append(lock.embed(audio))
            print("   ✓ got it")
            break

    typical, threshold = lock.save(embeddings, add=add)
    print(f"\n✅ Voiceprint saved. Consistency {typical:.2f}, unlock level {threshold:.2f}.")

    # quick test
    print("\nNow a test: say anything (for example 'Apollo, what time is it?').")
    mouth.speak("Trained. Now say anything, so we can test it.")
    audio = ears.record(wait_seconds=10, max_seconds=10)
    if audio is not None:
        s = lock.score(audio)
        ok = lock.is_owner(audio)
        print(f"   Match score {s:.2f} → {'✅ that is you' if ok else '❌ not recognised'}")
        mouth.speak("Recognised. Voice lock is on." if ok else
                    "Hmm, I didn't recognise that. Try training again in a quieter spot.")
    print("\nTips: if Apollo still ignores you sometimes, train again somewhere else with\n"
          "   ./run.sh --enroll --add\n"
          "or say \"Apollo, make the voice lock less strict\". Apollo also keeps learning your voice\n"
          "a little every time it clearly recognises you.\n")
