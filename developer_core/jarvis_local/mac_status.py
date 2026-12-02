"""Read-only Mac status for the phone panel: battery, output volume/mute, what is playing.

The PWA gateway is a read + queue surface, so this module only ASKS (pmset, osascript getters,
the JARVIS journal for the last music request) — it can change nothing. Every probe is bounded
by a short timeout and reports None on failure: the panel shows what it could read.
"""
from __future__ import annotations
import re
import subprocess
from . import platforms


def _osascript(script, timeout=5):
    try:
        out = subprocess.run(['osascript', '-e', script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             encoding='utf-8', errors='replace', timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _battery():
    try:
        out = subprocess.run(['pmset', '-g', 'batt'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             encoding='utf-8', errors='replace', timeout=5, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'(\d+)%', out.stdout if out.returncode == 0 else '')
    return {'percent': int(m.group(1)), 'charging': 'AC Power' in out.stdout} if m else None


def _volume():
    raw = _osascript('get volume settings')  # "output volume:30, input volume:..., alert volume:..., output muted:false"
    if not raw:
        return None
    vol = re.search(r'output volume:(\d+)', raw)
    muted = re.search(r'output muted:(true|false)', raw)
    return {'volume': int(vol.group(1)) if vol else None,
            'muted': (muted.group(1) == 'true') if muted else None}


def _music_app():
    """The Music app, when it is actually playing (JARVIS usually plays via the browser — see journal)."""
    raw = _osascript('tell application "System Events" to (name of processes) contains "Music"')
    if raw != 'true':
        return None
    track = _osascript('tell application "Music" to if player state is playing then '
                       '(name of current track & " — " & artist of current track)')
    return track[:120] if track else None


def _last_music_request(ws):
    """The last track JARVIS was asked to play (journal), so the panel shows it even for browser playback."""
    try:
        for entry in reversed(ws.journal.entries()[-200:]):
            if entry.get('task') == 'music-play' and entry.get('status') == 'PASS':
                args = entry.get('args') or {}
                query = str(args.get('query') or '').strip()
                if query:
                    return query[:120]
    except (OSError, ValueError, TypeError):
        pass
    return None


def status(ws=None):
    if not platforms.IS_MACOS:
        return {'status': 'PASS', 'available': False}
    return {'status': 'PASS', 'available': True,
            'battery': _battery(),
            'sound': _volume(),
            'playing': _music_app(),
            'last_music': _last_music_request(ws) if ws is not None else None}
