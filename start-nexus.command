#!/bin/bash
# Nexus launcher — double-click in Finder (run `chmod +x start-nexus.command` once first).
# Builds the interface if it changed, starts Ollama and the local backend, then opens Nexus.
# Works with Wi-Fi off once models are downloaded (see backend/setup_offline.py).

cd "$(dirname "$0")" || exit 1
PORT=8000
HOST=127.0.0.1
if [ "$NEXUS_IPHONE" = "1" ]; then
  # iPhone mode: reachable from devices on the same Wi-Fi that have the pairing link.
  HOST=0.0.0.0
  export NEXUS_ALLOW_LAN=1
fi

if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Nexus is already running. (To switch between Mac-only and iPhone mode, close the other Nexus window first.)"
  open "http://127.0.0.1:$PORT"
  exit 0
fi

# Rebuild the interface only when its source is newer than the last build.
if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html frontend/public -newer frontend/dist/index.html 2>/dev/null | head -1)" ]; then
  echo "Building the Nexus interface…"
  (cd frontend && npm run build --silent) || { echo "Interface build failed — see the messages above."; exit 1; }
fi

# Ollama speed settings for Apple Silicon (read by the Ollama app when it starts):
#   flash attention · 8-bit conversation cache (half the memory) · 2 requests at once
launchctl setenv OLLAMA_FLASH_ATTENTION 1
launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0
launchctl setenv OLLAMA_NUM_PARALLEL 2
mkdir -p .nexus
if [ ! -f .nexus/ollama-tuned ] && curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null; then
  echo "Restarting Ollama once to apply speed settings…"
  osascript -e 'quit app "Ollama"' >/dev/null 2>&1; pkill -x ollama >/dev/null 2>&1; sleep 2
fi
touch .nexus/ollama-tuned

# Start Ollama quietly if it isn't running.
if ! curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null; then
  open -ga Ollama 2>/dev/null || (command -v ollama >/dev/null && (ollama serve >/dev/null 2>&1 &))
  for _ in $(seq 1 40); do curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null && break; sleep 0.25; done
fi

echo "Starting Nexus on http://127.0.0.1:$PORT"
backend/.venv/bin/python -m uvicorn backend.main:app --host $HOST --port $PORT --log-level warning &
SERVER=$!
if [ "$NEXUS_IPHONE" = "1" ]; then
  caffeinate -i -w $SERVER &   # keep the Mac awake while the iPhone may need it
fi
trap 'kill $SERVER 2>/dev/null' EXIT INT TERM

for _ in $(seq 1 40); do
  curl -s --max-time 1 "http://127.0.0.1:$PORT/api" >/dev/null && break
  sleep 0.25
done
if [ "$NEXUS_IPHONE" = "1" ]; then
  open "http://127.0.0.1:$PORT/#pair-iphone"
  echo ""
  echo "iPhone mode is on. In Nexus, open Settings → iPhone for the pairing link."
  echo "If macOS asks whether Python may accept incoming connections, choose Allow."
else
  open "http://127.0.0.1:$PORT"
fi
echo "Nexus is running. Close this window (or press Ctrl+C) to stop it."
wait $SERVER
