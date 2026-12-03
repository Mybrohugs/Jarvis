"""Real programs, the safe way: open an allowlisted app, folder or site, open a found file, show the
desktop, list open windows. No free-form clicking or typing into other programs.

Allowlist (the owner's first five apps + a harmless helper): Проводник (known folders only),
browser (known sites only), Excel, Word, Telegram Desktop, Калькулятор. Files open only from
the last "найди на компьютере" result and only with document/media extensions (no macros, scripts,
executables or shortcuts). After each launch JARVIS verifies that a matching window appeared.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import subprocess
import time
from . import platforms
from .session import Denied

HOME = Path.home()
FOLDERS = {'загрузки': HOME / 'Downloads', 'документы': HOME / 'Documents', 'рабочий стол': HOME / 'Desktop',
           'изображения': HOME / 'Pictures', 'картинки': HOME / 'Pictures', 'фото': HOME / 'Pictures',
           'музыка': HOME / 'Music', 'видео': HOME / 'Videos'}
FOLDER_TITLES = {'Downloads': 'Загрузки', 'Documents': 'Документы', 'Desktop': 'Рабочий стол',
                 'Pictures': 'Изображения', 'Music': 'Музыка', 'Videos': 'Видео'}  # Russian Explorer/Finder titles
SITES = {'youtube': 'https://www.youtube.com', 'ютуб': 'https://www.youtube.com', 'гугл': 'https://www.google.com',
         'google': 'https://www.google.com', 'яндекс': 'https://ya.ru', 'почту': 'https://mail.google.com',
         'почта': 'https://mail.google.com', 'gmail': 'https://mail.google.com', 'вк': 'https://vk.com',
         'вконтакте': 'https://vk.com', 'кинопоиск': 'https://www.kinopoisk.ru', 'github': 'https://github.com',
         'гитхаб': 'https://github.com', 'карты': 'https://yandex.ru/maps', 'погоду': 'https://yandex.ru/pogoda'}
APPS = {  # spoken name -> (launch token, window-title marker for verification); tokens are per-OS, see launch()
    'excel': ('excel', 'Excel'), 'эксель': ('excel', 'Excel'), 'word': ('word', 'Word'), 'ворд': ('word', 'Word'),
    'телеграм': ('telegram', 'Telegram'), 'telegram': ('telegram', 'Telegram'),
    'калькулятор': ('calc', 'Калькулятор'),  # "блокнот" stays with the JARVIS Notepad tab operator
    'проводник': ('files', ''), 'браузер': ('https://ya.ru', ''),
    'сафари': ('safari', 'Safari'), 'safari': ('safari', 'Safari'),
    'хром': ('chrome', 'Chrome'), 'chrome': ('chrome', 'Chrome'),
    'заметки': ('notes', 'Заметки'), 'календарь': ('calendar', 'Календарь'), 'напоминания': ('reminders', 'Напоминания'),
    'spotify': ('spotify', 'Spotify'), 'спотифай': ('spotify', 'Spotify'),
}
# launch token -> ShellExecute verb (Windows) / application name (macOS)
LAUNCH = {
    'win32': {'excel': 'excel', 'word': 'winword', 'calc': 'calc', 'files': 'explorer', 'chrome': 'chrome',
              'spotify': 'spotify'},
    'darwin': {'excel': 'app:Microsoft Excel', 'word': 'app:Microsoft Word', 'calc': 'app:Calculator',
               'files': 'app:Finder', 'safari': 'app:Safari', 'chrome': 'app:Google Chrome',
               'notes': 'app:Notes', 'calendar': 'app:Calendar', 'reminders': 'app:Reminders',
               'spotify': 'app:Spotify'},
    'linux': {'excel': 'libreoffice --calc', 'word': 'libreoffice --writer', 'calc': 'gnome-calculator',
              'files': 'xdg-open', 'chrome': 'google-chrome', 'spotify': 'spotify'},
}
OPEN_EXT = {'.docx', '.doc', '.xlsx', '.xls', '.csv', '.pdf', '.txt', '.md', '.pptx', '.jpg', '.jpeg', '.png',
            '.gif', '.webp', '.mp3', '.mp4', '.mkv', '.avi', '.mov', '.wav', '.flac'}


def launch(token):
    """An allowlisted launch token -> what this OS actually starts."""
    if token == 'telegram':
        return platforms.telegram_app()
    table = LAUNCH['win32' if platforms.IS_WINDOWS else 'darwin' if platforms.IS_MACOS else 'linux']
    if token not in table:
        raise platforms.Unsupported('На этой системе нет запуска для: ' + token)
    return table[token]


def default_start(target):
    """os.startfile equivalent: also understands 'app:Name' (macOS/Linux app launches)."""
    if isinstance(target, str) and target.startswith('app:'):
        name = target[4:]
        if platforms.IS_MACOS:
            subprocess.Popen(['open', '-a', name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return
        cmd = name.split()
        if not cmd or not __import__('shutil').which(cmd[0]):
            raise platforms.Unsupported('Application not found: ' + name)
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    if target == 'xdg-open':  # Linux "file manager": open the home folder
        target = str(HOME)
    platforms.open_path(target)


def window_titles():
    return platforms.window_titles()


def resolve(target):
    """Spoken target -> ('folder'|'site'|'app', value, marker) from the allowlists only."""
    t = re.sub(r'^(?:папк\w*|сайт|программ\w*|приложени\w*)\s+', '', target.strip().lower())
    if t in FOLDERS:
        return 'folder', str(FOLDERS[t]), FOLDER_TITLES[FOLDERS[t].name]
    if t in SITES:
        return 'site', SITES[t], ''
    if t in APPS:
        value = launch(APPS[t][0])
        return ('site' if value.startswith('https://') else 'app'), value, APPS[t][1]
    raise Denied('Этого нет в разрешённом списке. Могу открыть: папки (%s), сайты (%s), программы (%s).'
                 % (', '.join(sorted(set(FOLDERS))[:6]), ', '.join(sorted({'ютуб', 'гугл', 'яндекс', 'почту', 'вк'})),
                    'Excel, Word, Telegram, калькулятор, блокнот'))


class Apps:
    def __init__(self, ws, start=None, titles=window_titles, sleep=time.sleep, keys=None):
        self.ws, self.start, self.titles, self.sleep = ws, start or default_start, titles, sleep
        self.keys = keys

    def _verify(self, marker, wait=6.0):
        """Post-action check: a window whose title contains the marker is open (new or brought forward)."""
        if not marker:
            return None  # sites/Explorer home: nothing reliable to check
        for _ in range(int(wait / 0.5)):
            if any(marker.lower() in t.lower() for t in self.titles()):
                return True
            self.sleep(0.5)
        return False

    def open(self, target):
        kind, value, marker = resolve(target)
        self.start(value)
        ok = self._verify(marker)
        self.ws.journal.record('app-open', 'PASS' if ok is not False else 'WARN', kind=kind, target=target[:40],
                               verified=ok, rollback=[])
        name = target.strip()
        speech = {True: 'Открыл %s.' % name, None: 'Открываю %s в браузере.' % name,
                  False: 'Запустил %s, но окно пока не появилось.' % name}[ok]
        return {'status': 'PASS' if ok is not False else 'WARN', 'kind': kind, 'verified': ok, 'speech': speech}

    def open_found(self, index):
        try:
            files = json.loads((self.ws.state / 'pc_last_search.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise Denied('Сначала найдите файл: «найди на компьютере …»') from None
        if type(index) is not int or not 1 <= index <= len(files):
            raise Denied('Нет файла с таким номером')
        from .pc_tools import sensitive
        path = Path(files[index - 1])
        if path.suffix.lower() not in OPEN_EXT or sensitive(str(path)) or path.is_symlink() or not path.is_file():
            raise Denied('Этот файл открывать не буду (тип %s)' % (path.suffix or 'без расширения'))
        self.start(str(path))
        ok = self._verify(path.stem[:30])
        self.ws.journal.record('file-open', 'PASS' if ok else 'WARN', file=path.name, verified=ok, rollback=[])
        return {'status': 'PASS' if ok else 'WARN', 'verified': ok,
                'speech': ('Открыл %s.' if ok else 'Открываю %s, окно пока не подтвердилось.') % path.name}

    def show_desktop(self):
        send = self.keys
        if send is None:
            send = platforms.send_combo
        combo = 'windows+d' if platforms.IS_WINDOWS else ('command+f3' if platforms.IS_MACOS else 'super+d')
        try:
            send(combo)
        except Exception as exc:  # e.g. macOS needs accessibility rights for synthetic keys
            self.ws.journal.record('desktop-show', 'WARN', reason=type(exc).__name__, rollback=[])
            return {'status': 'WARN',
                    'speech': 'Не смог свернуть окна: нет доступа к клавиатуре (проверьте разрешения системы).'}
        self.ws.journal.record('desktop-show', 'PASS', rollback=[])
        return {'status': 'PASS', 'speech': 'Свернул все окна.'}

    def windows(self):
        known = ('Excel', 'Word', 'Telegram', 'Проводник', 'Chrome', 'Edge', 'Firefox', 'Блокнот', 'Калькулятор',
                 'PowerPoint', 'Visual Studio Code', 'Яндекс')
        seen = []
        for t in self.titles():
            app = next((k for k in known if k.lower() in t.lower()), None)
            if app and app not in seen:
                seen.append(app)
        return {'status': 'PASS', 'apps': seen,
                'speech': ('Открыто: %s.' % ', '.join(seen)) if seen else 'Из знакомых программ ничего не открыто.'}
