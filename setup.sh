#!/bin/bash
# One-time setup for APOLLO on macOS (Apple Silicon).  Run:  bash setup.sh
set -e
cd "$(dirname "$0")"
# files downloaded from the internet are "quarantined" by macOS; clear that so Apollo.command opens
xattr -dr com.apple.quarantine . 2>/dev/null || true
MODEL="${APOLLO_MODEL:-qwen2.5:7b}"

say_step() { echo ""; echo "▶ $1"; }

# Homebrew on Apple Silicon lives in /opt/homebrew
if [ -x /opt/homebrew/bin/brew ]; then eval "$(/opt/homebrew/bin/brew shellenv)"; fi
if ! command -v brew >/dev/null; then
  echo "❌ Homebrew isn't installed yet. Do Step 2 of the guide first, then run this again."
  exit 1
fi

say_step "Installing Python 3.12 and Ollama (skipped if already there)…"
brew list python@3.12 >/dev/null 2>&1 || brew install python@3.12
brew list ollama >/dev/null 2>&1 || command -v ollama >/dev/null || brew install ollama
PY="$(brew --prefix python@3.12)/bin/python3.12"
"$PY" --version

say_step "Creating APOLLO's private Python environment…"
"$PY" -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -q
echo "  Installing packages (a few minutes, ~1 GB)…"
pip install -r requirements.txt -q
echo "  ✓ Python packages installed."

say_step "Starting Ollama (the AI brain)…"
if ! curl -s http://localhost:11434/api/tags >/dev/null; then
  if [ -d /Applications/Ollama.app ]; then open -a Ollama; else brew services start ollama; fi
  for i in $(seq 1 20); do curl -s http://localhost:11434/api/tags >/dev/null && break; sleep 1; done
fi
curl -s http://localhost:11434/api/tags >/dev/null || { echo "❌ Ollama didn't start. Run: brew services start ollama"; exit 1; }
echo "  ✓ Ollama is running."

say_step "Downloading the AI model $MODEL (one time, about 4.7 GB)…"
ollama pull "$MODEL"

say_step "Downloading the speech and voice-lock models…"
python3 - <<'PY'
from faster_whisper import WhisperModel
WhisperModel("base.en", device="cpu", compute_type="int8")
print("  ✓ speech recognition ready")
import config
from speechbrain.inference.speaker import EncoderClassifier
EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                               savedir=str(config.DATA_DIR / "models" / "spkrec-ecapa"),
                               run_opts={"device": "cpu"})
print("  ✓ voice lock ready")
PY

chmod +x run.sh Apollo.command
echo ""
echo "✅ APOLLO is installed."
echo "   Next: test him by typing →   ./run.sh --text"
