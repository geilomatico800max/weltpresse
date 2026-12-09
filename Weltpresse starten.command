#!/bin/bash
# Doppelklick startet Weltpresse und öffnet die Seite in Google Chrome.
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 fehlt. macOS fragt gleich, ob die Entwicklerwerkzeuge installiert werden sollen – bitte bestätigen und danach erneut starten."
  xcode-select --install 2>/dev/null
  read -p "Enter zum Schließen"
  exit 1
fi
( sleep 1.5; open -a "Google Chrome" "http://localhost:8765" 2>/dev/null || open "http://localhost:8765" ) &
python3 weltpresse.py --no-browser
