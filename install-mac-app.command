#!/bin/bash
# One-time setup: turns Nexus into a normal Mac app.
#   • builds the interface
#   • creates "Nexus Engine" in ~/Applications (runs Nexus quietly in the background)
#   • starts it automatically every time you log in
#   • starts it now and opens Nexus so you can add it to your Dock
#
# Run once from Terminal:   bash install-mac-app.command   (from the Nexus folder)

set -u
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
APP="$HOME/Applications/Nexus Engine.app"
mkdir -p .nexus "$HOME/Applications"
chmod +x nexus-engine.sh start-nexus.command start-nexus-iphone.command 2>/dev/null

step() { printf "\n\033[1;38;5;208m▸ %s\033[0m\n" "$1"; }

step "1/5  Stopping any Nexus already running from Terminal"
/bin/bash nexus-engine.sh stop >/dev/null

step "2/5  Building the Nexus interface"
if ! (cd frontend && npm run build --silent); then
  echo "Build failed — installing missing packages (needs internet once) and retrying…"
  (cd frontend && npm install --no-audit --no-fund && npm run build --silent) || { echo "Interface build failed. Send me the messages above."; exit 1; }
fi

step "3/5  Creating Nexus Engine in your Applications folder"
ICONSET="$(mktemp -d)/Nexus.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
  sips -z $size $size frontend/public/nexus-icon.png --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z $double $double frontend/public/nexus-icon.png --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o .nexus/Nexus.icns

# The engine app: starts Nexus quietly. If macOS blocks it from the NEXUS folder,
# it explains how to allow it instead of showing a raw error.
cat > .nexus/engine.applescript <<APPLESCRIPT
try
	do shell script "/bin/bash " & quoted form of "$ROOT/nexus-engine.sh" & " start"
on error errorMessage
	activate
	if errorMessage contains "Operation not permitted" then
		set choice to button returned of (display dialog "Nexus Engine needs permission to open the Nexus folder." & return & return & "In System Settings → Privacy & Security → Full Disk Access, switch on Nexus Engine. Then open Nexus Engine again from Applications." buttons {"Not Now", "Open Settings"} default button "Open Settings" with title "Nexus" with icon caution)
		if choice is "Open Settings" then open location "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
	else
		display dialog "Nexus couldn't start:" & return & return & errorMessage buttons {"OK"} default button "OK" with title "Nexus" with icon stop
	end if
end try
APPLESCRIPT

# Only rebuild the app when it changed — macOS ties the permission to this exact copy.
NEW_HASH="$(shasum .nexus/engine.applescript | cut -d' ' -f1)"
if [ ! -d "$APP" ] || [ "$(cat .nexus/engine.sha 2>/dev/null)" != "$NEW_HASH" ]; then
  rm -rf "$APP"
  osacompile -o "$APP" .nexus/engine.applescript
  cp .nexus/Nexus.icns "$APP/Contents/Resources/applet.icns"
  # Run without a Dock icon — it just starts the engine and quits.
  /usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$APP/Contents/Info.plist" >/dev/null 2>&1 \
    || /usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$APP/Contents/Info.plist"
  /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier local.nexusai.engine" "$APP/Contents/Info.plist" >/dev/null 2>&1
  /usr/libexec/PlistBuddy -c "Add :NSDesktopFolderUsageDescription string 'Nexus keeps its app files and your data in its own folder.'" "$APP/Contents/Info.plist" >/dev/null 2>&1
  codesign --force --sign - "$APP" >/dev/null 2>&1
  touch "$APP"
  echo "$NEW_HASH" > .nexus/engine.sha
  echo "Created $APP"
else
  echo "Nexus Engine is up to date (keeping your permissions)."
fi

step "4/5  Starting Nexus Engine automatically at login"
osascript -e 'tell application "System Events" to delete (every login item whose name is "Nexus Engine")' >/dev/null 2>&1
if osascript -e "tell application \"System Events\" to make login item at end with properties {path:\"$APP\", hidden:true}" >/dev/null 2>&1; then
  echo "Added to System Settings → General → Login Items."
else
  echo "Couldn't add the login item automatically."
  echo "Add it yourself: System Settings → General → Login Items → + → Applications → Nexus Engine."
fi

step "5/5  Starting Nexus"
open "$APP"
running() { curl -s --max-time 1 http://127.0.0.1:8000/api >/dev/null; }
for _ in $(seq 1 30); do running && break; sleep 0.5; done

if ! running; then
  cat <<'PERMISSION'

macOS needs your permission for Nexus Engine to open the Nexus folder:
  1. System Settings → Privacy & Security → Full Disk Access
     (a dialog from Nexus Engine has an "Open Settings" button that goes straight there)
  2. Switch on  Nexus Engine  (if it isn't listed: click +, choose Applications → Nexus Engine)
  3. Open  Nexus Engine  from your Applications folder

Waiting for Nexus to start… (this window continues by itself; press Ctrl+C to stop waiting)
PERMISSION
  for _ in $(seq 1 600); do running && break; sleep 1; done
fi
if ! running; then
  echo "Nexus didn't start. Details: $ROOT/backend/logs/server.log"
  exit 1
fi
echo "Nexus is running."

open -a Safari "http://127.0.0.1:8000"
cat <<'DONE'

✓ Nexus is installed.

Last step — make it an app in your Dock:
  In the Safari window that just opened, choose  File → Add to Dock…  → name it "Nexus" → Add.

From now on:
  • Click Nexus in your Dock (or find it in Spotlight with ⌘Space → "Nexus").
  • Nexus Engine starts by itself when you log in. You never need Terminal.
  • If Nexus ever says the engine isn't running, open "Nexus Engine" from Applications.

DONE
