#!/bin/bash
# macOS/Linux counterpart of jarvis_phone_start.ps1. Starts the iPhone side of JARVIS
# in the background (logs in ~/Library/Application Support/JARVIS or ~/.local/share/JARVIS):
#   1) phone gateway (127.0.0.1:10790, reached via "tailscale serve", read + queue only)
#   2) phone executor (runs ONLY volume / mute quick commands; volume <= 40)
#   3) voice server (Gemini key in the macOS Keychain) and the "Hey JARVIS" voice loop, if installed
# Tailnet name: <DEV>/.jarvis-local.json {"tailnet_host": "...", "mobile_origin": "https://..."}
# Usage: scripts/jarvis_phone_start.sh [--tailnet-host NAME.ts.net] [--no-voice-loop]
set -euo pipefail

TAILNET_HOST=""
NO_VOICE_LOOP=0
while [ $# -gt 0 ]; do
    case "$1" in
        --tailnet-host) TAILNET_HOST="$2"; shift 2 ;;
        --no-voice-loop) NO_VOICE_LOOP=1; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

DEV="$(cd "$(dirname "$0")/.." && pwd)"
CFG="$DEV/.jarvis-local.json"
read_cfg() {  # read_cfg key -> value or empty
    [ -f "$CFG" ] && /usr/bin/python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ''))" "$CFG" "$1" 2>/dev/null || true
}
[ -z "$TAILNET_HOST" ] && TAILNET_HOST="$(read_cfg tailnet_host)"
if [ -z "$TAILNET_HOST" ]; then
    echo "Set the Tailscale name: --tailnet-host <name>.ts.net or $CFG" >&2; exit 1
fi

PY="$DEV/.venv-integrations/bin/python"
[ -x "$PY" ] || PY="$(command -v python3 || true)"
[ -n "$PY" ] || { echo "python3 not found" >&2; exit 1; }

WS="$HOME/Documents/Codex/UFO-Research/FunctionalWorkspace"
case "$(uname -s)" in
    Darwin) LOGDIR="$HOME/Library/Application Support/JARVIS" ;;
    *)      LOGDIR="${XDG_DATA_HOME:-$HOME/.local/share}/JARVIS" ;;
esac
mkdir -p "$LOGDIR" "$WS"

start_bg() {  # start_bg logname command...
    local log="$LOGDIR/$1.log"; shift
    (cd "$DEV" && PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1 nohup "$@" >>"$log" 2>&1 &)
    echo "started: $* (log: $log)"
}

ORIGIN="$(read_cfg mobile_origin)"
GW_ARGS=(--workspace "$WS" --port 10790 --allow-host "$TAILNET_HOST")
[[ "$ORIGIN" =~ ^https://[a-z0-9.-]+$ ]] && GW_ARGS+=(--allow-origin "$ORIGIN")

start_bg gateway   "$PY" -B -m developer_core.jarvis_local.pwa_gateway "${GW_ARGS[@]}"
start_bg executor  "$PY" -B -m developer_core.jarvis_local.phone_executor --workspace "$WS"

# GigaAM speech recognition (127.0.0.1:10792), if its venv exists; Whisper on CPU is the fallback
SPY="$HOME/jarvis-addons/.venv-speech/bin/python"
if [ -x "$SPY" ]; then
    start_bg gigaam "$SPY" -I "$DEV/developer_core/jarvis_local/gigaam_server.py" --port 10792
fi

# Voice server on 127.0.0.1:10791: the Gemini voice if its key is stored (Keychain on macOS)
if [ -f "$DEV/.gemini-dev/gemini-key.bin" ]; then
    start_bg voice "$PY" -B -m developer_core.jarvis_local.gemini_voice serve --port 10791 --voice Algenib --effect film-3
fi

# "Hey JARVIS" voice loop, if its packages are installed
if [ "$NO_VOICE_LOOP" -eq 0 ] && "$PY" -c "import importlib.util as u,sys; sys.exit(0 if all(u.find_spec(m) for m in ('openwakeword','sounddevice')) else 1)"; then
    start_bg voice_loop "$PY" -B -m developer_core.jarvis_local.voice_loop --workspace "$WS"
fi

# tailscale serve: the phone reaches the gateway over the tailnet
TS="$(command -v tailscale || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale)"
[ -x "$TS" ] && "$TS" serve --bg --yes "http://127.0.0.1:10790" >/dev/null || true
# Funnel too: the phone panel also opens over plain internet (iOS allows only one VPN tunnel
# at a time, so the owner's own VPN and the Tailscale app cannot both be active on the phone)
[ -x "$TS" ] && "$TS" funnel --bg --yes 10790 >/dev/null || true

echo "JARVIS phone: https://$TAILNET_HOST  (gateway + executor started)"
echo "A new pairing code is shown in $LOGDIR/gateway.log (only needed for a new phone)."
