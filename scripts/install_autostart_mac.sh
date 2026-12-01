#!/bin/bash
# Autostart JARVIS on macOS login: two LaunchAgents (voice loop + phone executor).
# Run once:  bash scripts/install_autostart_mac.sh
# Undo:      bash scripts/install_autostart_mac.sh --remove
# Note: under launchd the responsible process is python itself, so macOS may ask
# once more for Microphone / Accessibility for ~/jarvis/.venv-integrations/bin/python.
set -euo pipefail

JARVIS_DIR="$HOME/jarvis"
WORKSPACE="$HOME/Documents/Codex/UFO-Research/FunctionalWorkspace"
PYTHON="$JARVIS_DIR/.venv-integrations/bin/python"
AGENTS="$HOME/Library/LaunchAgents"
LOG_DIR="$HOME/Library/Application Support/JARVIS"

plist() {  # $1 = label, $2 = module, $3 = log name
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PYTHON</string>
    <string>-m</string>
    <string>developer_core.jarvis_local.$2</string>
    <string>--workspace</string>
    <string>$WORKSPACE</string>
  </array>
  <key>WorkingDirectory</key><string>$JARVIS_DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG_DIR/$3.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/$3.log</string>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string></dict>
</dict>
</plist>
EOF
}

if [ "${1:-}" = "--remove" ]; then
  for label in ru.jarvis.voiceloop ru.jarvis.phoneexecutor; do
    launchctl bootout "gui/$UID/$label" 2>/dev/null || true
    rm -f "$AGENTS/$label.plist"
  done
  echo "JARVIS autostart removed."
  exit 0
fi

[ -x "$PYTHON" ] || { echo "No python at $PYTHON — create .venv-integrations first."; exit 1; }
mkdir -p "$AGENTS" "$LOG_DIR"
plist ru.jarvis.voiceloop voice_loop voice_loop > "$AGENTS/ru.jarvis.voiceloop.plist"
plist ru.jarvis.phoneexecutor phone_executor phone_executor > "$AGENTS/ru.jarvis.phoneexecutor.plist"
for label in ru.jarvis.voiceloop ru.jarvis.phoneexecutor; do
  launchctl bootout "gui/$UID/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$UID" "$AGENTS/$label.plist"
done
echo "JARVIS autostart installed: voice loop + phone executor start at login."
launchctl print "gui/$UID/ru.jarvis.voiceloop" 2>/dev/null | grep -m1 state || true
