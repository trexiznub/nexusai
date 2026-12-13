#!/bin/bash
# Nexus — one-step installer for a new Mac.
#
#   bash install.command        (or double-click it in Finder)
#
# Needs an internet connection once. Afterwards Nexus runs fully offline.
# Re-running it is safe: finished steps are skipped or quickly refreshed.

set -u
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

step() { printf "\n\033[1;38;5;208m▸ %s\033[0m\n" "$1"; }
fail() { printf "\n\033[1;31m✗ %s\033[0m\n" "$1"; exit 1; }

step "Checking this Mac"
[ "$(uname -s)" = "Darwin" ] || fail "Nexus runs on macOS only."
[ "$(uname -m)" = "arm64" ] || fail "Nexus needs a Mac with Apple Silicon (M1 or newer)."
case "$ROOT" in
  "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*)
    echo "Nexus is in $ROOT."
    echo "macOS stops background apps from opening Desktop, Documents and Downloads, so Nexus can't start by itself from there."
    fail "Move this folder to your home folder (for example ~/NexusAI), then run install.command again." ;;
esac

PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PYTHON="$(command -v "$candidate")"; break
  fi
done
[ -n "$PYTHON" ] || fail "Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/macos/ and run this again."
echo "Python: $("$PYTHON" --version)"

command -v npm >/dev/null 2>&1 || fail "Node.js is needed to build the interface. Install the LTS version from https://nodejs.org and run this again."
echo "Node: $(node --version)"

if ! [ -d "/Applications/Ollama.app" ] && ! command -v ollama >/dev/null 2>&1; then
  fail "Ollama runs the AI models. Install it from https://ollama.com/download, open it once, then run this again."
fi
echo "Ollama: found"

step "Installing the Nexus engine (Python packages, a few minutes)"
[ -x backend/.venv/bin/python ] || "$PYTHON" -m venv backend/.venv || fail "Couldn't create the Python environment."
backend/.venv/bin/python -m pip install --quiet --upgrade pip
backend/.venv/bin/python -m pip install --quiet -r backend/requirements.txt || fail "Installing Python packages failed. Check the messages above."

step "Installing the interface (Node packages)"
(cd frontend && npm install --no-audit --no-fund --silent) || fail "npm install failed. Check the messages above."

step "Starting Ollama"
if ! curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null; then
  open -ga Ollama 2>/dev/null || (nohup ollama serve >/dev/null 2>&1 &)
  for _ in $(seq 1 60); do curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null && break; sleep 0.5; done
fi
curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null || fail "Ollama didn't start. Open the Ollama app, then run this again."

step "Downloading the AI models and voice (about 6–10 GB, once)"
backend/.venv/bin/python -m backend.setup_offline --fresh

step "Installing Nexus as a Mac app"
bash install-mac-app.command
