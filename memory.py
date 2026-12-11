"""Long-term memory: facts Apollo knows about you, kept in ~/.apollo/memory.json."""
import datetime
import json
import threading

import config


class Memory:
    def __init__(self, path=config.MEMORY_FILE):
        self.path = path
        self.lock = threading.Lock()
        self.facts = []
        if path.exists():
            try:
                self.facts = json.loads(path.read_text()).get("facts", [])
            except (ValueError, OSError):
                self.facts = []

    def _save(self):
        self.path.write_text(json.dumps({"facts": self.facts}, indent=2, ensure_ascii=False))

    def add(self, text, source="told"):
        """Add a fact. Returns False if empty or already known."""
        text = (text or "").strip().rstrip(".")
        if len(text) < 4:
            return False
        low = text.lower()
        with self.lock:
            for f in self.facts:
                known = f["text"].lower()
                if low == known or low in known:
                    return False
            # a more detailed version replaces a shorter one it contains
            self.facts = [f for f in self.facts if f["text"].lower() not in low]
            self.facts.append({"text": text, "source": source,
                               "added": datetime.date.today().isoformat()})
            self.facts = self.facts[-config.MAX_FACTS:]
            self._save()
        return True

    def forget(self, query):
        q = (query or "").lower().strip()
        if not q:
            return 0
        with self.lock:
            before = len(self.facts)
            self.facts = [f for f in self.facts if q not in f["text"].lower()]
            self._save()
            return before - len(self.facts)

    def as_text(self):
        with self.lock:
            return "\n".join(f"- {f['text']}" for f in self.facts) or "(nothing yet)"


MEMORY = Memory()
