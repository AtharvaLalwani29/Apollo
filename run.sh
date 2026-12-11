#!/bin/bash
# Start APOLLO in Terminal.  ./run.sh (voice)  |  ./run.sh --text (typing)  |  ./run.sh --menubar  |  ./run.sh --enroll
cd "$(dirname "$0")"
source .venv/bin/activate
python3 main.py "$@"
