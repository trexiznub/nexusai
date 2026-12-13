#!/bin/bash
# Nexus Engine — runs the Nexus backend (and makes sure Ollama is up) in the background.
#
#   nexus-engine.sh start     start if not already running (used at login and by Nexus Engine.app)
#   nexus-engine.sh stop      stop the backend
#   nexus-engine.sh restart   stop, then start (used when switching iPhone access on/off)
#   nexus-engine.sh status    print running / stopped
#
# iPhone access is on when the file .nexus/iphone exists (toggle it in Nexus → Settings → iPhone).

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT" || exit 1
mkdir -p .nexus backend/logs
PORT=8000
PID_FILE=".nexus/server.pid"
LOG="backend/logs/server.log"

# Login items start with a minimal PATH; add the usual places for node/npm and ollama.
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
[ -s "$HOME/.nvm/nvm.sh" ] && . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1

is_running() {
  curl -s --max-time 1 "http://127.0.0.1:$PORT/api" >/dev/null 2>&1
}

stop() {
  if [ -f "$PID_FILE" ]; then
    kill "$(cat "$PID_FILE")" 2>/dev/null
    rm -f "$PID_FILE"
  fi
  # Anything else still holding the port (e.g. started from Terminal)
  lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null
  for _ in $(seq 1 20); do is_running || break; sleep 0.25; done
}

start() {
  if is_running; then echo "running"; return 0; fi

  # Rebuild the interface only if its source changed and npm is available.
  if command -v npm >/dev/null 2>&1; then
    if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html frontend/public -newer frontend/dist/index.html 2>/dev/null | head -1)" ]; then
      (cd frontend && npm run build --silent) >>"$LOG" 2>&1
    fi
  fi

  # Ollama speed settings, then make sure Ollama is running.
  launchctl setenv OLLAMA_FLASH_ATTENTION 1
  launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0
  launchctl setenv OLLAMA_NUM_PARALLEL 2
  if ! curl -s --max-time 1 http://127.0.0.1:11434/api/version >/dev/null; then
    open -ga Ollama 2>/dev/null || (command -v ollama >/dev/null && nohup ollama serve >/dev/null 2>&1 &)
  fi

  HOST=127.0.0.1
  unset NEXUS_ALLOW_LAN   # never inherit it from a previous run
  if [ -f .nexus/iphone ]; then
    HOST=0.0.0.0
    export NEXUS_ALLOW_LAN=1
  fi

  nohup backend/.venv/bin/python -m uvicorn backend.main:app --host "$HOST" --port $PORT --log-level warning >>"$LOG" 2>&1 &
  SERVER=$!
  echo $SERVER > "$PID_FILE"
  if [ -f .nexus/iphone ]; then
    nohup caffeinate -i -w $SERVER >/dev/null 2>&1 &   # keep the Mac awake for the iPhone
  fi

  for _ in $(seq 1 60); do is_running && { echo "running"; return 0; }; sleep 0.25; done
  echo "Nexus didn't start — see $ROOT/$LOG"
  return 1
}

case "${1:-start}" in
  start) start ;;
  stop) stop; echo "stopped" ;;
  restart) stop; sleep 0.5; start ;;
  status) is_running && echo "running" || echo "stopped" ;;
  *) echo "usage: $0 start|stop|restart|status"; exit 2 ;;
esac
