"""Cross-platform helpers: one place where JARVIS decides HOW to talk to the OS.

Windows keeps its native backends (os.startfile, win32clipboard, DPAPI, winsound, WinRT),
macOS gets the equivalents (open, pbpaste/pbcopy, Keychain, afplay, AppleScript) and Linux
the usual freedesktop tools. Everything degrades loudly-but-safely: if a capability has no
backend on this OS the caller gets a clear error, never a half-broken action.
"""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import sys

IS_WINDOWS = sys.platform == 'win32'
IS_MACOS = sys.platform == 'darwin'
IS_LINUX = sys.platform.startswith('linux')

CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # subprocess flag; 0 elsewhere


class Unsupported(OSError):
    """This OS has no backend for the requested capability."""


def _run(argv, **kw):
    return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding='utf-8', errors='replace', timeout=kw.pop('timeout', 15),
                          shell=False, **kw)


# ---- opening files / folders / URLs (os.startfile on Windows) ----
def open_path(target):
    """Open a file, folder or URL with the OS default handler (the os.startfile equivalent)."""
    target = str(target)
    if IS_WINDOWS:
        os.startfile(target)  # noqa: S606 - the target is allowlisted by the caller
        return
    opener = 'open' if IS_MACOS else 'xdg-open'
    if shutil.which(opener) is None:
        raise Unsupported('No opener found (%s)' % opener)
    subprocess.Popen([opener, target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


# ---- per-user data directory (logs, key blobs) ----
def data_dir(app='JARVIS'):
    """%LOCALAPPDATA%\JARVIS on Windows, ~/Library/Application Support/JARVIS on macOS."""
    if IS_WINDOWS:
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        return Path(base) / app
    if IS_MACOS:
        return Path.home() / 'Library' / 'Application Support' / app
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / app


# ---- clipboard (text only) ----
def clipboard_get():
    if IS_WINDOWS:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            try:
                return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
            except TypeError:
                return None
        finally:
            win32clipboard.CloseClipboard()
    tool, argv = ('pbpaste', ['pbpaste']) if IS_MACOS else ('xclip', ['xclip', '-selection', 'clipboard', '-o'])
    if shutil.which(tool) is None:
        raise Unsupported('No clipboard tool (%s)' % tool)
    return _run(argv).stdout or None


def clipboard_set(text):
    if IS_WINDOWS:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            if text is not None:
                win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return
    tool, argv = ('pbcopy', ['pbcopy']) if IS_MACOS else ('xclip', ['xclip', '-selection', 'clipboard'])
    if shutil.which(tool) is None:
        raise Unsupported('No clipboard tool (%s)' % tool)
    subprocess.run(argv, input=(text or '').encode('utf-8'), stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=15, shell=False)


# ---- window titles (verification after launches) ----
def window_titles():
    """Visible window titles; used only to confirm that an app opened."""
    if IS_WINDOWS:
        import win32gui
        out = []
        win32gui.EnumWindows(lambda h, acc: acc.append(win32gui.GetWindowText(h))
                             if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) else None, out)
        return out
    if IS_MACOS:
        script = ('tell application "System Events" to get name of every window of '
                  '(every process whose visible is true)')
        try:
            out = _run(['osascript', '-e', script], timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if out.returncode:
            return []  # Accessibility permission not granted: launches go unverified, never blocked
        return [t.strip() for t in out.stdout.split(',') if t.strip()]
    return []


# ---- sounds (voice replies, the wake-word beep) ----
def play_wav(data):
    """Play WAV bytes; blocking, like winsound.PlaySound(..., SND_MEMORY)."""
    if IS_WINDOWS:
        import winsound
        winsound.PlaySound(data, winsound.SND_MEMORY)
        return
    if IS_MACOS and shutil.which('afplay'):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
            f.write(data)
            tmp = f.name
        try:
            subprocess.run(['afplay', tmp], timeout=60, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, shell=False)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return
    raise Unsupported('No WAV player backend')


def beep(freq=880, ms=120):
    if IS_WINDOWS:
        import winsound
        winsound.Beep(freq, ms)
    elif IS_MACOS:
        subprocess.Popen(['afplay', '/System/Library/Sounds/Tink.aiff'], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        print('\a', end='', flush=True)


# ---- secret storage (DPAPI on Windows, Keychain on macOS) ----
def protect_data(secret, label, blob_path):
    """Encrypt-and-store a secret for the current OS user only. Returns the storage name."""
    if IS_WINDOWS:
        import win32crypt
        blob = win32crypt.CryptProtectData(secret.encode(), label, None, None, None, 1)
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = blob_path.with_name(blob_path.stem + '.' + os.urandom(8).hex() + '.bin')
        try:
            with tmp.open('xb') as stream:
                stream.write(blob)
            os.replace(tmp, blob_path)
        finally:
            tmp.unlink(missing_ok=True)
        return 'WINDOWS_USER_DPAPI'
    if IS_MACOS:
        if shutil.which('security') is None:
            raise Unsupported('macOS Keychain tool (security) not found')
        # generic password items: account = label, service = file name; -U updates in place
        proc = _run(['security', 'add-generic-password', '-U', '-a', label, '-s', blob_path.stem,
                     '-w', secret], timeout=15)
        if proc.returncode:
            raise Unsupported('Keychain refused the secret: ' + (proc.stderr or '').strip()[:120])
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_text('keychain:%s\n' % label, encoding='ascii')  # marker for configured()
        return 'MACOS_KEYCHAIN'
    raise Unsupported('No secret store backend on this OS')


def unprotect_data(blob_path, label):
    if IS_WINDOWS:
        import win32crypt
        return win32crypt.CryptUnprotectData(Path(blob_path).read_bytes(), None, None, None, 1)[1].decode()
    if IS_MACOS:
        proc = _run(['security', 'find-generic-password', '-a', label, '-s', Path(blob_path).stem, '-w'],
                    timeout=15)
        if proc.returncode or not proc.stdout:
            raise Unsupported('Keychain has no secret for ' + label)
        return proc.stdout.rstrip('\n')
    raise Unsupported('No secret store backend on this OS')


# ---- synthetic keys (show-desktop combo, dictation paste, hold-to-dictate) ----
# Windows uses the `keyboard` package. That package's macOS backend hard-crashes modern
# macOS at import time, so elsewhere JARVIS uses pynput (needs Accessibility for sending,
# Input Monitoring for global listening).
def send_combo(combo):
    """Send a key combo like 'command+f3' / 'ctrl+v' as if typed by the user."""
    if IS_WINDOWS:
        import keyboard
        keyboard.send(combo)
        return
    from pynput.keyboard import Controller, Key
    parts = str(combo).lower().split('+')
    mods = {'command': Key.cmd, 'cmd': Key.cmd, 'super': Key.cmd, 'windows': Key.cmd,
            'ctrl': Key.ctrl, 'control': Key.ctrl, 'alt': Key.alt, 'option': Key.alt,
            'shift': Key.shift}
    held = [mods[p] for p in parts[:-1] if p in mods]
    key = getattr(Key, parts[-1], None) or parts[-1]  # Key.f3 etc., or a plain character
    ctl = Controller()
    for m in held:
        ctl.press(m)
    ctl.press(key)
    ctl.release(key)
    for m in reversed(held):
        ctl.release(m)


def hold_key(name):
    """Return held()->bool for a physical key like 'f9'. Listener starts immediately."""
    name = str(name).lower()
    if IS_WINDOWS:
        import keyboard
        return lambda: keyboard.is_pressed(name)
    from pynput.keyboard import Key, Listener
    target = getattr(Key, name, None) or name
    state = {'held': False}

    def _match(k):
        return k == target or getattr(k, 'char', None) == name

    def on_press(k):
        if _match(k):
            state['held'] = True

    def on_release(k):
        if _match(k):
            state['held'] = False

    Listener(on_press=on_press, on_release=on_release, daemon=True).start()
    return lambda: state['held']


# ---- misc paths ----
def telegram_app():
    """Telegram Desktop launch target (path or URL scheme)."""
    if IS_WINDOWS:
        p = Path(os.environ.get('APPDATA', '')) / 'Telegram Desktop' / 'Telegram.exe'
        return str(p) if p.is_file() else 'tg://'
    if IS_MACOS:
        for p in (Path('/Applications/Telegram.app'), Path.home() / 'Applications' / 'Telegram.app'):
            if p.is_dir():
                return str(p)
    return 'tg://'


def tailscale_cli():
    if IS_WINDOWS:
        return r'C:\Program Files\Tailscale\tailscale.exe'
    found = shutil.which('tailscale')
    if found:
        return found
    p = '/Applications/Tailscale.app/Contents/MacOS/Tailscale'
    return p if IS_MACOS and Path(p).is_file() else ('tailscale' if IS_LINUX else p)


def docker_cli():
    found = shutil.which('docker')
    if found:
        return Path(found)
    if IS_WINDOWS:
        return Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'DockerDesktop' / 'resources' / 'bin' / 'docker.exe'
    if IS_MACOS:
        for p in ('/usr/local/bin/docker', '/opt/homebrew/bin/docker',
                  str(Path.home() / '.docker' / 'bin' / 'docker')):
            if Path(p).is_file():
                return Path(p)
    return Path('docker')


def start_script():
    """The phone-side starter for this OS (.ps1 on Windows, .sh elsewhere)."""
    return str(Path('scripts') / ('jarvis_phone_start.ps1' if IS_WINDOWS else 'jarvis_phone_start.sh'))