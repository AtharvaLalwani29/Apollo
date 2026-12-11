#!/bin/bash
# APOLLO update 9: installs the Kokoro natural voice in its own small Python environment.
# Run from the apollo folder:   ./install_update_9.sh
set -e
cd "$(dirname "$0")"
echo "── APOLLO update 9 ──"

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is needed. Install it from https://brew.sh, then run this again."
  exit 1
fi

# Kokoro needs Python 3.10, 3.11 or 3.12
PY=""
for v in 3.12 3.11 3.10; do
  for p in "/opt/homebrew/bin/python$v" "$(command -v python$v 2>/dev/null)"; do
    if [ -n "$p" ] && [ -x "$p" ]; then PY="$p"; break 2; fi
  done
done
if [ -z "$PY" ]; then
  echo "Installing Python 3.11 for the voice (one time)…"
  brew install python@3.11
  PY="/opt/homebrew/bin/python3.11"
fi
echo "Using $PY for the voice."

if ! command -v espeak-ng >/dev/null 2>&1; then
  echo "Installing espeak-ng (helps Kokoro pronounce unusual words)…"
  brew install espeak-ng
fi

if [ ! -x kokoro-env/bin/python ]; then
  "$PY" -m venv kokoro-env
fi
echo "Installing Kokoro (downloads PyTorch, a few minutes the first time)…"
kokoro-env/bin/pip install --quiet --upgrade pip
kokoro-env/bin/pip install --quiet "kokoro>=0.9.4" soundfile sounddevice numpy

echo "Downloading the voice and saying hello…"
kokoro-env/bin/python kokoro_speaker.py --test "Hello Atharva. This is Apollo's new voice." bm_george

echo
echo "Done. Restart APOLLO and it will speak with the natural voice."
echo "Try:  'Apollo, change your voice'  to hear George, Lewis and Fable."
