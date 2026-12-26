#!/bin/bash
# Kippa terminal — double-click starter for macOS.
# Right-click → Open the first time (macOS blocks downloaded scripts once).

cd "$(dirname "$0")" || exit 1
clear
echo "Kippa terminal"
echo "=============="
echo

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)' 2>/dev/null; then
      PY="$candidate"; break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "Python 3.10 or newer is not installed."
  echo
  echo "Install it from https://www.python.org/downloads/ then run this again."
  echo
  read -r -p "Press Return to close."
  exit 1
fi

if ! "$PY" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  echo "First run — installing what the screen needs (a minute or two)..."
  "$PY" -m pip install --quiet -r requirements.txt || {
    echo
    echo "The install failed. Check your internet connection and try again."
    read -r -p "Press Return to close."
    exit 1
  }
  echo "Done."
  echo
fi

if [ ! -f .env ]; then
  echo "NOTE: no .env file, so live data will be limited."
  echo "      Copy .env.example to .env and put your EIA key in it."
  echo
fi

echo "Opening your browser. Keep THIS window open while you use the screen."
echo "It pulls fresh data by itself every 30 minutes, so you can leave it open."
echo "The top of the screen always says when the data was last refreshed."
echo "Close this window (or press Control-C) to stop it."
echo
exec "$PY" src/cli/oil.py terminal serve
