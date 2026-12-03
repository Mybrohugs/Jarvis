#!/bin/bash
# macOS/Linux counterpart of jarvis_boot.ps1: one logon entry point for all of JARVIS,
# with a lightweight watchdog.
#   1) waits (up to WAIT_SECONDS) for DNS + Tailscale, because at logon both are often not ready yet
#   2) starts the phone side (jarvis_phone_start.sh --no-voice-loop) unless the gateway already answers
#   3) starts Ollama if it is installed, then warms the local model so the first question is fast
#   4) every 30 s: restarts the phone side if the gateway died (at most 5 restarts per 10 min)
# Usage: scripts/jarvis_boot.sh [--once] [--wait SECONDS]
# Stop: kill this process (Activity Monitor: bash jarvis_boot.sh) or run with --once.
set -uo pipefail

WAIT_SECONDS=180
ONCE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --once) ONCE=1; shift ;;
        --wait) WAIT_SECONDS="$2"; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

DEV="$(cd "$(dirname "$0")/.." && pwd)"
case "$(uname -s)" in
    Darwin) LOGDIR="$HOME/Library/Application Support/JARVIS" ;;
    *)      LOGDIR="${XDG_DATA_HOME:-$HOME/.local/share}/JARVIS" ;;
esac
mkdir -p "$LOGDIR"
LOG="$LOGDIR/boot.log"

log() {
    [ -f "$LOG" ] && [ "$(stat -f%z "$LOG" 2>/dev/null || echo 0)" -gt 2097152 ] && mv -f "$LOG" "$LOG.1"
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG"
}

port_open() { nc -z 127.0.0.1 "$1" >/dev/null 2>&1; }

# one watchdog at a time
LOCK="$LOGDIR/boot.lock"
exec 9>"$LOCK"
if ! flock -n 9 2>/dev/null; then
    if command -v shlock >/dev/null 2>&1; then
        shlock -f "$LOCK.pid" -p $$ || { log 'another jarvis_boot is already running; exit'; exit 0; }
    fi
fi

# 1) wait for the network to exist
log "boot: wait up to $WAIT_SECONDS s for network"
TS="$(command -v tailscale || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale)"
deadline=$(( $(date +%s) + WAIT_SECONDS ))
dns=1; ts_ok=1
while [ "$(date +%s)" -lt "$deadline" ]; do
    dns=1; dscacheutil -q host -a name generativelanguage.googleapis.com >/dev/null 2>&1 || \
        getent hosts generativelanguage.googleapis.com >/dev/null 2>&1 || dns=0
    ts_ok=0; [ ! -x "$TS" ] || { "$TS" status >/dev/null 2>&1 && ts_ok=1; }
    [ "$dns" -eq 1 ] && [ "$ts_ok" -eq 1 ] && break
    sleep 5
done
log "network: dns=$dns tailscale=$ts_ok"

# start the local model server if its app is installed (the manual install has no login entry)
OLLAMA="$HOME/Applications/Ollama.app/Contents/Resources/ollama"
if [ -x "$OLLAMA" ] && ! port_open 11434; then
    (nohup "$OLLAMA" serve >>"$LOGDIR/ollama.log" 2>&1 &)
    log 'ollama serve started'
fi

# warm the local answer model so the first phone question takes seconds, not a cold load
for _ in $(seq 1 30); do port_open 11434 && break; sleep 2; done
if port_open 11434; then
    curl -s -m 120 -X POST http://127.0.0.1:11434/api/generate \
        -H 'Content-Type: application/json' -d '{"model":"qwen3:8b","prompt":"","keep_alive":"2h"}' >/dev/null \
        && log 'model qwen3:8b warmed' || log 'model warm failed'
fi

start_phone() {
    log 'gateway down -> start phone side'
    "$DEV/scripts/jarvis_phone_start.sh" >>"$LOG" 2>&1 || log 'phone start failed'
}

# 2-4) start + watch (at most 5 restarts per 10 min)
RESTARTS_FILE="$LOGDIR/boot.restarts"
while true; do
    if ! port_open 10790; then
        now=$(date +%s)
        recent=$( { cat "$RESTARTS_FILE" 2>/dev/null; echo "$now"; } | awk -v cutoff="$((now - 600))" '$1 > cutoff' )
        count=$(printf '%s\n' "$recent" | grep -c . || true)
        printf '%s\n' "$recent" > "$RESTARTS_FILE"
        if [ "$count" -le 5 ]; then
            start_phone
        else
            log 'phone side keeps failing: gave up for 10 min'
        fi
    fi
    # SearXNG for web answers (127.0.0.1:8888): the local venv install, or Docker if present
    if ! port_open 8888; then
        SX="$HOME/jarvis-addons/.venv-searxng/bin/python"
        if [ -x "$SX" ]; then
            (cd "$HOME/jarvis-addons" && SEARXNG_SETTINGS_PATH="$HOME/jarvis-addons/settings-jarvis.yml" \
                PYTHONPATH="$HOME/jarvis-addons/searxng" PYTHONIOENCODING=utf-8 \
                nohup "$SX" -m searx.webapp >>"$LOGDIR/searxng.log" 2>&1 &)
            log 'searxng (venv) started'
        elif command -v docker >/dev/null 2>&1; then
            docker start jarvis-searxng >>"$LOG" 2>&1 || true
        fi
    fi
    [ "$ONCE" -eq 1 ] && break
    sleep 30
done
