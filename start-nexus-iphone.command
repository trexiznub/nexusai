#!/bin/bash
# Turns on iPhone access (same as Nexus → Settings → iPhone) and opens the pairing screen.
cd "$(dirname "$0")" || exit 1
mkdir -p .nexus && touch .nexus/iphone
/bin/bash nexus-engine.sh restart && open "http://127.0.0.1:8000/#pair-iphone"
