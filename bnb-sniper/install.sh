#!/usr/bin/env bash
set -e
trap 'echo ""; read -p "Press Enter to close this window..." _' EXIT
cd "$(dirname "$0")"
if [ ! -f requirements.txt ] || [ ! -f setup_wizard.py ]; then
  echo "Bot files are missing here: extract the .zip first (right click > Extract all),"
  echo "then run install.sh from the extracted folder."
  exit 1
fi
PYTHON_BIN=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then PYTHON_BIN="$candidate"; break; fi
done
if [ -z "$PYTHON_BIN" ]; then echo "Python 3 is not installed (python.org)."; exit 1; fi
if [ ! -d .venv ]; then echo "Creating the Python environment..."; "$PYTHON_BIN" -m venv .venv; fi
if [ -f .venv/bin/python ]; then VENV_PYTHON=.venv/bin/python; else VENV_PYTHON=.venv/Scripts/python.exe; fi
echo "Installing dependencies..."
"$VENV_PYTHON" -m pip install --upgrade pip -q || echo "(pip update skipped)"
if ! "$VENV_PYTHON" -m pip install -r requirements.txt -q; then
  echo "Dependency install failed (see above). Check your internet and run ./install.sh again."
  exit 1
fi
if [ -n "$MSYSTEM" ] && command -v winpty >/dev/null 2>&1; then
  winpty "$VENV_PYTHON" setup_wizard.py
else
  "$VENV_PYTHON" setup_wizard.py
fi
