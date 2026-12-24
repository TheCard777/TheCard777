#!/usr/bin/env bash
trap 'echo ""; read -p "Press Enter to close this window..." _' EXIT
cd "$(dirname "$0")"
if [ -f .venv/bin/python ]; then VENV_PYTHON=.venv/bin/python
elif [ -f .venv/Scripts/python.exe ]; then VENV_PYTHON=.venv/Scripts/python.exe
else echo "Run ./install.sh first."; exit 1; fi
if [ ! -f .env ]; then echo "Run ./install.sh first."; exit 1; fi
"$VENV_PYTHON" main.py
