"""Mac control: system volume/mute, screenshot, typing text into the active window.

Everything is AppleScript / standard macOS tools, no third-party software. Typing goes through
the clipboard + Cmd+V (System Events), so macOS asks for Accessibility permission once; without
it JARVIS says so instead of failing silently. Volume and screenshots need no special rights.
"""
from __future__ import annotations
import datetime
import re
import subprocess
from . import platforms
from .session import Denied

VOLUME_MIN, VOLUME_MAX = 0, 100


def _osascript(script, timeout=10):
    try:
        return subprocess.run(['osascript', '-e', script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding='utf-8', errors='replace', timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _need_mac():
    if not platforms.IS_MACOS:
        raise Denied('Эта команда работает только на Mac')


def volume(session, level=None, delta=None):
    """System output volume 0..100: set exactly or by a step; always answers with the new value."""
    _need_mac()
    out = _osascript('output volume of (get volume settings)')
    if out is None or out.returncode:
        raise Denied('macOS не ответила на запрос громкости')
    current = int(out.stdout.strip() or 0)
    if level is None and delta is None:
        return {'status': 'PASS', 'volume': current, 'speech': 'Громкость мака: %d%%.' % current}
    if level is not None:
        if type(level) is not int or not VOLUME_MIN <= level <= VOLUME_MAX:
            raise Denied('Громкость 0..100')
        new = level
    else:
        if type(delta) is not int or not -50 <= delta <= 50:
            raise Denied('Шаг громкости до ±50')
        new = max(VOLUME_MIN, min(VOLUME_MAX, current + delta))
    session.confirm({'task': 'mac-volume', 'from': current, 'to': new})
    out = _osascript('set volume output volume %d without output muted' % new)
    if out is None or out.returncode:
        raise Denied('macOS не дала изменить громкость')
    return {'status': 'PASS', 'volume': new,
            'speech': 'Громкость: %d%%.' % new if new else 'Звук на нуле.'}


def mute(session, on):
    _need_mac()
    session.confirm({'task': 'mac-mute', 'on': bool(on)})
    out = _osascript('set volume %s output muted' % ('with' if on else 'without'))
    if out is None or out.returncode:
        raise Denied('macOS не дала переключить звук')
    return {'status': 'PASS', 'muted': bool(on),
            'speech': 'Звук выключен.' if on else 'Звук включен.'}


def screenshot(ws, shots_dir=None, run=subprocess.run):
    """PNG of the main screen into <state>/shots; the file never leaves the Mac by itself."""
    _need_mac()
    folder = shots_dir or (ws.state / 'shots')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ('screen-%s.png' % datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    try:
        proc = run(['screencapture', '-x', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                   timeout=15, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Denied('screencapture не сработал') from None
    if proc.returncode or not path.is_file():
        raise Denied('Не удалось снять экран: проверьте «Запись экрана» в Настройках → Конфиденциальность')
    ws.journal.record('mac-screenshot', 'PASS', file=path.name, rollback=[])
    return {'status': 'PASS', 'file': str(path), 'speech': 'Снял экран: %s.' % path.name}


def type_text(session, text, paste_keys=None):
    """Type into the ACTIVE window: the text goes to the clipboard, then Cmd+V via System Events.

    Needs Accessibility rights for the terminal/app that runs JARVIS; without them macOS blocks
    the synthetic keystroke and we say what to enable.
    """
    _need_mac()
    text = (text or '').strip()
    if not 1 <= len(text) <= 2000:
        raise Denied('Текст для печати: от 1 до 2000 символов')
    session.confirm({'task': 'mac-type', 'chars': len(text), 'into': 'активное окно'})
    platforms.clipboard_set(text)
    if paste_keys is None:
        paste_keys = lambda: _osascript(
            'tell application "System Events" to keystroke "v" using command down', timeout=5)
    out = paste_keys()
    if out is None or out.returncode:
        raise Denied('macOS заблокировала ввод: разрешите «Универсальный доступ» для терминала '
                     '(Настройки → Конфиденциальность и безопасность → Универсальный доступ)')
    return {'status': 'PASS', 'chars': len(text), 'speech': 'Напечатал: %s.' % text[:80]}


def battery(run=subprocess.run):
    """Battery charge and whether the Mac is charging (pmset, no special rights)."""
    _need_mac()
    try:
        out = run(['pmset', '-g', 'batt'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                  encoding='utf-8', errors='replace', timeout=5, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        out = None
    m = re.search(r'(\d+)%', out.stdout if out is not None and not out.returncode else '')
    if not m:
        raise Denied('Не удалось узнать заряд батареи')
    pct = int(m.group(1))
    charging = 'AC Power' in out.stdout
    return {'status': 'PASS', 'percent': pct, 'charging': charging,
            'speech': 'Заряд %d%%, %s.' % (pct, 'заряжается' if charging else 'работаю от батареи')}


def wifi(session, on, run=subprocess.run):
    """Wi-Fi on/off via networksetup (no admin needed on the owner's own Mac)."""
    _need_mac()
    try:
        ports = run(['networksetup', '-listallhardwareports'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    encoding='utf-8', errors='replace', timeout=8, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        ports = None
    m = re.search(r'Hardware Port: Wi-Fi\s*\nDevice:\s*(\w+)', ports.stdout if ports is not None else '')
    if not m:
        raise Denied('Не нашёл Wi-Fi модуль на этом Маке')
    session.confirm({'task': 'mac-wifi', 'on': bool(on), 'device': m.group(1)})
    try:
        out = run(['networksetup', '-setairportpower', m.group(1), 'on' if on else 'off'],
                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=8, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        out = None
    if out is None or out.returncode:
        raise Denied('macOS не дала переключить Wi-Fi')
    return {'status': 'PASS', 'on': bool(on),
            'speech': 'Wi-Fi включён.' if on else 'Wi-Fi выключен. Помните: без сети я не найду ответы в интернете.'}


def dark_mode(session, on):
    """System dark/light appearance via System Events (automation permission asked once)."""
    _need_mac()
    session.confirm({'task': 'mac-dark', 'on': bool(on)})
    out = _osascript('tell application "System Events" to tell appearance preferences to set dark mode to %s'
                     % ('true' if on else 'false'))
    if out is None or out.returncode:
        raise Denied('macOS заблокировала смену темы: разрешите «Автоматизацию» для терминала '
                     '(Настройки → Конфиденциальность и безопасность → Автоматизация)')
    return {'status': 'PASS', 'dark': bool(on),
            'speech': 'Включил тёмную тему.' if on else 'Включил светлую тему.'}
