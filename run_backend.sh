#!/usr/bin/env bash
# POSIX launcher for the DuCheck backend (targets Python 3.14.3).
set -e
cd "$(dirname "$0")/backend"

# Prefer python3.14 when it is installed so the app runs on the target
# version; fall back to python3 then python.
if command -v python3.14 >/dev/null 2>&1; then
  PY=python3.14
elif command -v python3 >/dev/null 2>&1; then
  PY=python3
else
  PY=python
fi

if [ ! -d .venv ]; then
  "$PY" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
exec python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
