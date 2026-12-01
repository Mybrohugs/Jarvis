"""macOS built-in apps: Calendar events, Reminders, Notes — via AppleScript.

These are the system apps, so everything syncs with the iPhone through iCloud by itself.
macOS asks for access (Calendar/Reminders/Notes automation) once; a refusal becomes a clear
spoken hint instead of a crash.
"""
from __future__ import annotations
import subprocess
from . import platforms
from .session import Denied


def _run(script, timeout=25):
    try:
        return subprocess.run(['osascript', '-e', script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding='utf-8', errors='replace', timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _need_mac():
    if not platforms.IS_MACOS:
        raise Denied('Эта команда работает только на Mac')


def _quote(s):
    return str(s).replace('\\', '\\\\').replace('"', '\\"')


CAL_SCRIPT = '''set d0 to (current date) - (time of (current date)) + (%d * days)
set d1 to d0 + 1 * days
set out to ""
tell application "Calendar"
    repeat with c in calendars
        try
            set evs to (every event of c whose start date ≥ d0 and start date < d1)
            repeat with e in evs
                set sd to start date of e
                set out to out & (hours of sd as string) & "|" & (minutes of sd as string) & "|" & (summary of e) & linefeed
            end repeat
        end try
    end repeat
end tell
return out'''


def calendar_events(day_offset=0, run=_run):
    """Events of one day: [{'hh': 9, 'mm': 30, 'title': ...}], sorted. 0 = today, 1 = tomorrow."""
    _need_mac()
    if type(day_offset) is not int or not 0 <= day_offset <= 7:
        raise Denied('День: от сегодня до недели вперёд')
    out = run(CAL_SCRIPT % day_offset, timeout=25)
    if out is None or out.returncode:
        raise Denied('Календарь не ответил: разрешите доступ — Настройки → Конфиденциальность → Календарь')
    events = []
    for line in out.stdout.splitlines():
        parts = line.split('|', 2)
        if len(parts) == 3 and parts[0].strip().isdigit() and parts[1].strip().isdigit():
            events.append({'hh': int(parts[0]), 'mm': int(parts[1]), 'title': parts[2].strip()})
    return sorted(events, key=lambda e: (e['hh'], e['mm']))


def reminders_add(text, due, run=_run):
    """Create a reminder in the system Reminders.app (syncs to the iPhone). due = datetime."""
    _need_mac()
    text = (text or '').strip()
    if not 1 <= len(text) <= 200:
        raise Denied('Текст напоминания: до 200 символов')
    script = ('set d to current date\n'
              'set year of d to %d\nset month of d to %d\nset day of d to %d\n'
              'set hours of d to %d\nset minutes of d to %d\nset seconds of d to 0\n'
              'tell application "Reminders" to make new reminder with properties {name:"%s", due date:d}'
              % (due.year, due.month, due.day, due.hour, due.minute, _quote(text)))
    out = run(script)
    if out is None or out.returncode:
        raise Denied('Напоминания не ответили: разрешите доступ — Настройки → Конфиденциальность → Напоминания')
    return True


def notes_create(text, run=_run):
    """Create a note in Notes.app (default folder, syncs to the iPhone). Returns the note title."""
    _need_mac()
    text = (text or '').strip()
    if not 1 <= len(text) <= 2000:
        raise Denied('Текст заметки: от 1 до 2000 символов')
    title = text.splitlines()[0][:60]
    script = 'tell application "Notes" to make new note with properties {name:"%s", body:"%s"}' % \
        (_quote(title), _quote(text))
    out = run(script)
    if out is None or out.returncode:
        raise Denied('Заметки не ответили: разрешите доступ к Заметкам — Настройки → Конфиденциальность')
    return title
