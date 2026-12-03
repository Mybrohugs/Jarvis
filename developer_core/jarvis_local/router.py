"""Unified Task Router: one local entry point for file / office / browser / windows tasks.

Each task declares its privilege. Nothing here is registered in Workbench, MCP, Telegram
or mobile dispatch; status() checks that by reading those sources.
"""
from __future__ import annotations
from pathlib import Path
from .browser import BrowserAgent
from .home_media import MediaOperator
from .notepad import NotepadOperator
from .push import Push
from .pwa_gateway import PhoneQueue
from .session import Denied, TrustedLocalSession
from .v8 import V8Engine
from .windows import WindowsOperator
from .workspace import Workspace, execute_rollback, plan_rollback

RESEARCH = Path.home() / 'Documents' / 'Codex' / 'UFO-Research'
DEFAULT_V8 = RESEARCH / 'JARVIS_UFO_Unified_Functional_V8'
DEFAULT_V2 = RESEARCH / 'UFO_JARVIS_WindowsOperator_V2'
REMOTE_SURFACES = ('workbench.py', 'mcp_server.py', 'mobile_gateway.py', 'telegram_bridge.py', 'telegram_runtime.py',
                   'telegram_service.py', 'telegram_ai.py', 'telegram_buttons.py', 'telegram_views.py')

# privilege: read = no side effects outside internal state; write = approval + audit + rollback;
# ui = real Windows action (keyboard session only); local = opens/closes the dedicated test window.
TASKS = {
    'status': 'read', 'search': 'read', 'office-read': 'read', 'file-plan': 'read', 'office-plan': 'read',
    'browser-status': 'read', 'browser-selftest': 'read', 'browser-read': 'read', 'windows-check': 'read',
    'windows-inspect': 'read', 'windows-snapshot': 'read', 'audit': 'read',
    'file-apply': 'write', 'office-apply': 'write', 'browser-allow-host': 'write', 'rollback': 'write',
    'windows-test-window': 'local', 'windows-close-test-window': 'local', 'windows-invoke-test': 'ui',
    'notepad-inspect': 'read', 'notepad-open': 'local', 'notepad-set-text': 'ui',
    'notepad-selftest': 'selftest',  # fixed marker text only; owner-authorised, audited
    'phone-queue': 'read', 'phone-queue-close': 'local',
    'media-status': 'read', 'media-power': 'write', 'media-volume': 'write', 'media-mute': 'write',
    'media-bass': 'write', 'media-ps5': 'write', 'media-scene': 'write',
    'doctor': 'read', 'briefing': 'read', 'briefing-city': 'selftest', 'weather-now': 'read', 'push-test': 'selftest',
    'pc-find': 'write', 'pc-send': 'write', 'pc-clip-get': 'write', 'pc-clip-set': 'write', 'pc-screen': 'write',
    'profile-show': 'read', 'profile-remember': 'write', 'profile-forget': 'write', 'profile-style': 'write',
    'speech-create': 'write',  # sends the topic to Claude (paid), writes new files only
    'reminder-add': 'write', 'reminder-list': 'read', 'reminder-cancel': 'write',  # speak/push only, never execute
    'music': 'write', 'music-status': 'read',  # any PC player via Windows media controls
    'home-devices': 'read', 'home-switch': 'write', 'home-brightness': 'write', 'home-scenario': 'write',  # Yandex
    'home-routine': 'write',  # fixed routines: lights/sockets via Yandex, TV off, speaker via a Yandex scenario
    'screen-describe': 'write',  # local vision model reads the screen; approval like other pc-* tasks
    'web-answer': 'write',  # the question leaves the PC (own SearXNG -> search engines); answer is text only
    'app-open': 'write', 'file-open': 'write', 'desktop-show': 'write', 'windows-list': 'read',  # allowlisted apps
    # Explorer: the owner's real folders (Downloads, Documents, ...); writes never overwrite and roll back
    'explorer-list': 'read', 'explorer-duplicates': 'read', 'explorer-mkdir': 'write', 'explorer-sort': 'write',
    'explorer-copy': 'write', 'explorer-move': 'write',
    # Browser operator: the owner's own browser; downloads/saved answers roll back like Explorer copies
    'web-search': 'write', 'web-open': 'write', 'web-open-result': 'write', 'web-site-search': 'write',
    'web-download': 'write', 'web-save': 'write',
    # Mac control: system volume/mute, screenshot, typing into the active window
    'mac-volume': 'write', 'mac-mute': 'write', 'mac-screenshot': 'local', 'mac-type': 'ui',
    # Music by name: SearXNG -> YouTube link opened in the default browser
    'music-play': 'write',
    # Named lists (покупки/дела/…): stored locally, never executed
    'list-add': 'write', 'list-show': 'read', 'list-remove': 'write', 'list-clear': 'write',
    # macOS built-in apps and system: calendar, notes, battery, Wi-Fi, dark mode
    'cal-events': 'read', 'note-create': 'write', 'mac-battery': 'read', 'mac-wifi': 'write', 'mac-dark': 'write',
    'translate': 'read',  # local Ollama model, the text never leaves the Mac
    'repeat-last': 'read',  # the last spoken answer, from local state
    # Chinese teacher: lessons/quiz/dialogue; progress and quiz state are internal, the LLM is local
    'zh-lesson': 'read', 'zh-quiz': 'read', 'zh-answer': 'read', 'zh-dialogue': 'read', 'zh-progress': 'read',
    'zh-echo': 'read',  # tone drill start/stop; the mic check itself runs in the voice loop
    # Excel: the owner's real tables (Documents/Desktop/Downloads); edits keep a backup and roll back
    'excel-summary': 'read', 'excel-column': 'read', 'excel-find': 'read',
    'excel-create': 'write', 'excel-append': 'write', 'excel-open': 'write',
    # Word/PDF: the same folders; new files never overwrite, edits keep a backup; retelling sends text out
    'doc-read': 'read', 'doc-find': 'read', 'doc-summary': 'write', 'doc-create': 'write', 'doc-append': 'write',
    'doc-pdf': 'write', 'pdf-merge': 'write', 'pdf-ocr': 'write', 'doc-open': 'write',
    'chat-reply': 'read',  # greetings / thanks: a fixed polite reply, nothing runs or leaves the PC
    # Money tracking: the user's own notes; local JSON, never any payment
    'money-add': 'write', 'money-sum': 'read', 'money-list': 'read', 'money-remove': 'write',
    'profile-persona': 'write',  # named communication style, the user's own setting
    'voice-set': 'write',  # switch the JARVIS voice on this Mac's voice server (127.0.0.1:10791)
    # Smart scanner: phone-inbox photos/PDFs -> OCR in Docker (no network) -> Documents/JARVIS, receipts into money
    'scan-inbox': 'write',
    # Price/link watchers: a local list, SearXNG checks, push only — JARVIS never buys or books
    'watch-add': 'write', 'watch-list': 'read', 'watch-remove': 'write', 'watch-check': 'write',
    # Voice notepad: local JSON + a copy in Notes.app
    'idea-add': 'write', 'idea-list': 'read',
    # Mail.app: unread senders/subjects only, nothing is marked or moved
    'mail-digest': 'read',
    # Coding helper: scripts into the workspace only (never run); explanations are spoken
    'code-write': 'write', 'code-explain': 'read',
    # Self-improvement: a report from the missed-commands journal; nothing changes by itself
    'improve-report': 'read',
}


def remote_registration(package_dir=None):
    package_dir = Path(package_dir or Path(__file__).resolve().parents[1])
    hits = []
    for name in REMOTE_SURFACES:
        p = package_dir / name
        if p.is_file() and 'jarvis_local' in p.read_text(encoding='utf-8', errors='replace'):
            hits.append(name)
    return hits


class UnifiedTaskRouter:
    def __init__(self, session, workspace, v8_root=DEFAULT_V8, v2_root=DEFAULT_V2):
        if not isinstance(session, TrustedLocalSession):
            raise Denied('Trusted Local Session required')
        self.session = session
        self.ws = Workspace(workspace)
        self.files = self.office = V8Engine(v8_root, self.ws)
        self.browser = BrowserAgent(self.ws)
        self.windows = WindowsOperator(v2_root, self.ws)
        self.notepad = NotepadOperator(self.ws)
        self.media = MediaOperator(self.ws)
        self.push = Push(self.ws)

    def dispatch(self, task, **kw):
        self.session.check()
        privilege = TASKS.get(task)
        if privilege is None:
            raise Denied('Unknown task: ' + str(task))
        if privilege == 'local' and self.session.approval_mode == 'read-only':
            raise Denied('Opening/closing the test window needs an interactive local session')
        handler = getattr(self, '_' + task.replace('-', '_'))
        if privilege == 'read':
            return handler(**kw)
        try:
            return handler(**kw)
        except Exception as exc:
            # Every refused or failed write/UI attempt is audited too (declined code, TV error, ...).
            self.ws.journal.record(task, 'DENIED', reason=type(exc).__name__ + ': ' + str(exc)[:300],
                                   approval_mode=self.session.approval_mode, rollback=[])
            raise

    def _status(self):
        v8 = self.files.capability()
        hits = remote_registration()
        return {'status': 'PASS' if v8['v8_available'] else 'DEGRADED', 'local_only': True,
                'workbench_registered': bool(hits), 'remote_surfaces_referencing': hits,
                'v8_available': v8['v8_available'], 'v8': v8,
                'office_writes': 'copies only, approval hash + local keyboard',
                'windows_write_enabled': 'test-window-only' if self.windows.root.is_dir() else False,
                'windows_v2_present': (self.windows.root / 'Operator.ps1').is_file(),
                'browser_interactive_control': False,
                'session': {'approval_mode': self.session.approval_mode, 'interactive': self.session.interactive},
                'workspace': str(self.ws.root)}

    def _search(self, pattern):
        return self.files.search(pattern)

    def _office_read(self, path):
        return self.office.office_read(path)

    def _file_plan(self, entries):
        return self.files.file_plan(entries)

    def _file_apply(self, entries, approval):
        return self.files.file_apply(entries, approval, self.session)

    def _office_plan(self, src, dst, op, payload):
        return self.office.office_plan(src, dst, op, payload)

    def _office_apply(self, src, dst, op, payload, approval):
        return self.office.office_apply(src, dst, op, payload, approval, self.session)

    def _browser_status(self):
        return self.browser.status()

    def _browser_selftest(self):
        return self.browser.selftest()

    def _browser_read(self, url):
        return self.browser.read(url)

    def _browser_allow_host(self, host):
        return self.browser.allow_host(host, self.session)

    def _windows_check(self):
        return self.windows.check()

    def _windows_inspect(self):
        return self.windows.inspect()

    def _windows_snapshot(self, report):
        return self.windows.snapshot_summary(report)

    def _windows_test_window(self):
        return self.windows.open_test_window()

    def _windows_close_test_window(self):
        return self.windows.close_test_window()

    def _windows_invoke_test(self):
        return self.windows.invoke_test_button(self.session)

    def _notepad_inspect(self):
        return self.notepad.inspect()

    def _notepad_open(self):
        return self.notepad.open()

    def _notepad_selftest(self):
        return self.notepad.self_test()

    def _notepad_set_text(self, text):
        return self.notepad.set_text(text, self.session)

    def _media_status(self):
        return self.media.status()

    def _media_power(self, on):
        return self.media.power(on, self.session)

    def _media_volume(self, level=None, delta=None):
        return self.media.volume(self.session, level, delta)

    def _media_mute(self, on):
        return self.media.mute(on, self.session)

    def _media_bass(self, level=None, delta=None):
        return self.media.bass(self.session, level, delta)

    def _media_ps5(self):
        return self.media.ps5(self.session)

    SCENE_LIGHTS = {'movie': 20, 'game': 40, 'night': 0}  # brightness %, 0 = all lights off

    def _media_scene(self, name):
        result = self.media.scene(name, self.session)
        level = self.SCENE_LIGHTS.get(name)
        try:
            from .yandex_iot import keys as yandex_keys
            if level is None or not (hasattr(self, '_yandex') or yandex_keys().configured()):
                return result
            lights = [d for d in self.yandex.info()['devices'] if d['kind'] == 'light']
            if not lights:
                return result
            done, failed = self.yandex.act(lights, on=False) if level == 0 else                 self.yandex.act(lights, on=True, brightness=level)
            self.ws.journal.record('scene-lights', 'PASS' if done and not failed else 'WARN', scene=name, level=level,
                                   devices=done, failed=failed, rollback=[])
            if done:
                result['speech'] = result['speech'].rstrip() + (' Свет выключен.' if level == 0 else
                                                                ' Свет приглушён до %d%%.' % level)
        except Exception as exc:  # lights are a bonus: the TV part of the scene already happened
            self.ws.journal.record('scene-lights', 'FAILED', scene=name, reason=type(exc).__name__, rollback=[])
        return result

    def _pc(self, task, fn):
        """pc-* tasks reach the phone, so even reads go through an approval (allowlist or keyboard)."""
        self.session.confirm({'task': task})
        from .pc_tools import PCTools
        if not hasattr(self, 'pc'):
            self.pc = PCTools(self.ws)
        return fn(self.pc)

    def _pc_find(self, query):
        return self._pc('pc-find', lambda pc: pc.find(query))

    def _pc_send(self, index):
        return self._pc('pc-send', lambda pc: pc.send(index))

    def _pc_clip_get(self):
        return self._pc('pc-clip-get', lambda pc: pc.clip_get())

    def _pc_clip_set(self, text):
        return self._pc('pc-clip-set', lambda pc: pc.clip_set(text))

    def _screen_describe(self, question=''):
        def run(pc):
            from PIL import ImageGrab
            from .screen_vision import describe, png_of
            grab = pc.grab or (lambda: ImageGrab.grab(all_screens=False))
            png = png_of(grab())
            text = getattr(self, 'vision', describe)(png, question)
            link = pc._publish(data=png, name='screen-%s.png' % __import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S'))
            self.ws.journal.record('screen-describe', 'PASS', chars=len(text), rollback=[])
            return {'status': 'PASS', 'speech': text, 'text': text, 'link': link}
        return self._pc('screen-describe', run)

    @property
    def apps(self):
        if not hasattr(self, '_apps'):
            from .apps import Apps
            self._apps = Apps(self.ws)
        return self._apps

    def _app_open(self, target):
        from .apps import resolve
        kind, value, _ = resolve(target)  # refuse before asking for approval
        self.session.confirm({'task': 'app-open', 'kind': kind, 'target': target[:40]})
        return self.apps.open(target)

    def _file_open(self, index):
        self.session.confirm({'task': 'file-open', 'index': index})
        return self.apps.open_found(index)

    def _desktop_show(self):
        self.session.confirm({'task': 'desktop-show'})
        return self.apps.show_desktop()

    def _windows_list(self):
        return self.apps.windows()

    CHAT = {'greet': 'Здравствуйте, сэр. Чем могу помочь?',
            'how': 'Всё в порядке, сэр, системы работают. Чем займёмся?',
            'thanks': 'Всегда пожалуйста, сэр.',
            'bye': 'До связи, сэр.',
            'stop': 'Хорошо, молчу.'}

    def _chat_reply(self, kind):
        if kind not in self.CHAT:
            raise Denied('Unknown chat reply')
        return {'status': 'PASS', 'speech': self.CHAT[kind]}

    @property
    def explorer(self):
        if not hasattr(self, '_explorer'):
            from .explorer import Explorer
            self._explorer = Explorer(self.ws)
        return self._explorer

    def _explorer_list(self, folder):
        return self.explorer.listing(folder)

    def _explorer_duplicates(self, folder):
        return self.explorer.duplicates(folder)

    def _explorer_mkdir(self, folder, name):
        return self.explorer.mkdir(folder, name, self.session)

    def _explorer_sort(self, folder):
        return self.explorer.sort_apply(folder, self.session)

    def _explorer_copy(self, src, name, dst):
        return self.explorer.transfer('copy', src, name, dst, self.session)

    def _explorer_move(self, src, name, dst):
        return self.explorer.transfer('move', src, name, dst, self.session)

    def _web_answer(self, question):
        self.session.confirm({'task': 'web-answer', 'question': question[:200],
                              'sent_to': 'SearXNG -> search engines; snippets -> Claude Haiku (if key set, ~$0.001)'})
        answer = getattr(self, 'web', None)
        if answer is None:
            from .web_answer import answer
        result = answer(question)
        self.ws.journal.record('web-answer', 'PASS', chars=len(question), sources=[s['url'] for s in result['sources']],
                               rollback=[])
        import json, time  # "...и сохрани в документы" saves exactly this answer
        (self.ws.state / 'web_last_answer.json').write_text(json.dumps(
            {'question': question, 'text': result.get('text') or result['speech'], 'at': time.time()},
            ensure_ascii=False), encoding='utf-8')
        return result

    @property
    def docs(self):
        if not hasattr(self, '_docs_ops'):
            from .docs_ops import DocsOps
            self._docs_ops = DocsOps(self.ws, explorer=self.explorer)
        return self._docs_ops

    def _doc_read(self, name):
        return self.docs.read(name)

    def _doc_find(self, name, text):
        return self.docs.find_text(name, text)

    def _doc_summary(self, name):
        return self.docs.summary(name, self.session)

    def _doc_create(self, name, text='', folder='Documents'):
        return self.docs.create(name, text, self.session, folder)

    def _doc_append(self, name, text):
        return self.docs.append(name, text, self.session)

    def _doc_pdf(self, name):
        return self.docs.to_pdf(name, self.session)

    def _pdf_merge(self, names):
        return self.docs.merge(names, self.session)

    def _pdf_ocr(self, name):
        return self.docs.ocr(name, self.session)

    def _doc_open(self, name):
        self.docs.find(name)  # refuse before asking for approval
        self.session.confirm({'task': 'doc-open', 'name': name[:60]})
        return self.docs.open(name)

    @property
    def excel(self):
        if not hasattr(self, '_excel_ops'):
            from .excel_ops import ExcelOps
            self._excel_ops = ExcelOps(self.ws, explorer=self.explorer)
        return self._excel_ops

    def _excel_summary(self, name, sheet=''):
        return self.excel.summary(name, sheet)

    def _excel_column(self, name, column, func='sum', sheet=''):
        return self.excel.column(name, column, func, sheet)

    def _excel_find(self, name, text, sheet=''):
        return self.excel.find_rows(name, text, sheet)

    def _excel_create(self, name, headers, folder='Documents'):
        return self.excel.create(name, headers, self.session, folder)

    def _excel_append(self, name, cells, sheet=''):
        return self.excel.append(name, cells, self.session, sheet)

    def _excel_open(self, name):
        self.excel.find(name)  # refuse before asking for approval
        self.session.confirm({'task': 'excel-open', 'name': name[:60]})
        return self.excel.open(name)

    @property
    def webops(self):
        if not hasattr(self, '_web_ops'):
            from .web_ops import WebOps
            self._web_ops = WebOps(self.ws, explorer=self.explorer)
        return self._web_ops

    def _web_search(self, query):
        self.session.confirm({'task': 'web-search', 'query': query[:200], 'sent_to': 'SearXNG -> search engines'})
        return self.webops.search(query)

    def _web_open(self, url):
        from .web_ops import clean_url
        url = clean_url(url)  # refuse before asking for approval
        self.session.confirm({'task': 'web-open', 'url': url})
        return self.webops.open_url(url)

    def _web_open_result(self, index):
        self.session.confirm({'task': 'web-open-result', 'index': index})
        return self.webops.open_result(index)

    def _web_site_search(self, site, query):
        self.session.confirm({'task': 'web-site-search', 'site': site, 'query': query[:200]})
        return self.webops.site_search(site, query)

    def _web_download(self, url):
        return self.webops.download(url, self.session)

    def _web_save(self, name=''):
        return self.webops.save_answer(self.session, name)

    def _pc_screen(self):
        return self._pc('pc-screen', lambda pc: pc.screen())

    @property
    def profile(self):
        if not hasattr(self, '_profile'):
            from .profile import Profile
            self._profile = Profile(self.ws)
        return self._profile

    def _profile_show(self):
        return self.profile.show()

    def _profile_remember(self, kind, text):
        self.session.confirm({'task': 'profile-remember', 'kind': kind})
        return self.profile.remember(kind, text)

    def _profile_forget(self, what=None):
        self.session.confirm({'task': 'profile-forget'})
        return self.profile.forget(what)

    def _profile_style(self, style):
        self.session.confirm({'task': 'profile-style'})
        return self.profile.set_style(style)

    def _speech_create(self, topic, minutes=10, audience='', tone='', notes='', themes=('hud',)):
        from .presentation import THEMES, create
        from .slide_images import providers
        if not themes or any(t not in THEMES for t in themes):
            raise Denied('Themes must be from: ' + ', '.join(THEMES))
        images = getattr(self, 'speech_images', None)
        images = providers() if images is None else images
        self.session.confirm({'task': 'speech-create', 'topic': topic[:120], 'minutes': minutes,
                              'sent_to': 'Anthropic Claude API (paid, about $0.3-0.6)', 'notes_chars': len(notes),
                              'pictures_from': [p.name for p in images] or 'none', 'themes': list(themes)})
        planner = getattr(self, 'speech_planner', None)
        if planner is None:
            from .claude_writer import speech_plan as planner
        plan = planner(topic, minutes, audience=audience, tone=tone, notes=notes)
        return create(self.ws, plan, minutes, themes=tuple(themes), image_providers=images)

    @property
    def reminders(self):
        from .reminders import Reminders
        return Reminders(self.ws.state)

    def _reminder_add(self, phrase):
        from .reminders import parse, when_words
        parsed = parse(phrase)
        if parsed is None:
            raise Denied('Не понял время напоминания: скажите «через 20 минут …» или «в 18:30 …»')
        self.session.confirm({'task': 'reminder-add', 'text': parsed['text'], 'due': parsed['due'].isoformat(),
                              'repeat': parsed['repeat']})
        item = self.reminders.add(parsed)
        self.ws.journal.record('reminder-add', 'PASS', reminder=item['id'], due=item['due'], repeat=item['repeat'],
                               rollback=[])
        synced = False
        try:
            from . import platforms
            if platforms.IS_MACOS and not item['repeat']:
                from .mac_apps import reminders_add
                synced = bool(reminders_add(item['text'], parsed['due']))  # iCloud -> the reminder reaches the iPhone
        except Exception:
            synced = False  # no Reminders.app access: the internal reminder still speaks and pushes
        every = 'каждый день, начиная ' if item['repeat'] == 'daily' else 'каждую неделю, начиная ' if item['repeat'] else ''
        return {'status': 'PASS', 'reminder': item, 'synced': synced,
                'speech': 'Напомню %s%s: %s.%s' % (every, when_words(parsed['due']), item['text'],
                                                   ' Записал в Напоминания.' if synced else '')}

    def _reminder_list(self):
        import datetime
        from .reminders import when_words
        items = self.reminders.items()
        if not items:
            return {'status': 'PASS', 'items': [], 'speech': 'Напоминаний нет.'}
        parts = ['%s — %s' % (when_words(datetime.datetime.fromisoformat(i['due'])), i['text']) for i in items[:5]]
        return {'status': 'PASS', 'items': items,
                'speech': 'Напоминаний: %d. %s.' % (len(items), '; '.join(parts))}

    def _reminder_cancel(self, what=''):
        self.session.confirm({'task': 'reminder-cancel', 'what': what})
        n = self.reminders.cancel(what)
        self.ws.journal.record('reminder-cancel', 'PASS', cancelled=n, rollback=[])
        return {'status': 'PASS', 'cancelled': n,
                'speech': ('Отменил напоминаний: %d.' % n) if n else 'Таких напоминаний нет.'}

    # ---- Mac control (macOS only) ----

    def _mac_volume(self, level=None, delta=None):
        from .mac_control import volume
        return volume(self.session, level, delta)

    def _mac_mute(self, on):
        from .mac_control import mute
        return mute(self.session, on)

    def _mac_screenshot(self):
        from .mac_control import screenshot
        self.session.confirm({'task': 'mac-screenshot'})
        return screenshot(self.ws)

    def _mac_type(self, text):
        from .mac_control import type_text
        return type_text(self.session, text)

    def _music_play(self, query):
        from .music_web import play
        result = play(self.session, query)
        self.ws.journal.record('music-play', 'PASS', query=query[:80], url=result['url'], rollback=[])
        return result

    # ---- named lists ----

    @property
    def lists(self):
        from .lists import Lists
        return Lists(self.ws.state)

    def _list_add(self, name, item):
        self.session.confirm({'task': 'list-add', 'list': name})
        try:
            result = self.lists.add(name, item)
        except ValueError as exc:
            raise Denied(str(exc)) from None
        self.ws.journal.record('list-add', 'PASS', list=name, added=result['added'], rollback=[])
        if result['added']:
            speech = 'Добавил в список %s: %s.' % (name, result['item'])
        else:
            speech = 'В списке %s уже есть: %s.' % (name, result['item'])
        return {'status': 'PASS', **result, 'speech': speech}

    def _list_show(self, name=''):
        if not name:
            names = self.lists.names()
            if not names:
                return {'status': 'PASS', 'lists': [], 'speech': 'Списков пока нет.'}
            counts = {n: len(self.lists.show(n)) for n in names}
            return {'status': 'PASS', 'lists': counts,
                    'speech': 'У вас списки: %s.' % ', '.join('%s (%d)' % (n, c) for n, c in counts.items())}
        items = self.lists.show(name)
        if not items:
            return {'status': 'PASS', 'items': [], 'speech': 'Список %s пуст.' % name}
        return {'status': 'PASS', 'items': items,
                'speech': 'Список %s: %s.' % (name, '; '.join(items[:15]))}

    def _list_remove(self, name, item):
        self.session.confirm({'task': 'list-remove', 'list': name})
        n = self.lists.remove(name, item)
        self.ws.journal.record('list-remove', 'PASS', list=name, removed=n, rollback=[])
        return {'status': 'PASS', 'removed': n,
                'speech': ('Убрал из списка %s: %s.' % (name, item)) if n else 'В списке %s такого нет.' % name}

    def _list_clear(self, name):
        self.session.confirm({'task': 'list-clear', 'list': name})
        n = self.lists.clear(name)
        self.ws.journal.record('list-clear', 'PASS', list=name, removed=n, rollback=[])
        return {'status': 'PASS', 'removed': n,
                'speech': ('Очистил список %s, было %d.' % (name, n)) if n else 'Список %s и так пуст.' % name}

    # ---- money tracking (the user's own notes, never any payment) ----

    @property
    def money(self):
        from .money import Money
        return Money(self.ws.state)

    def _money_add(self, amount, note=''):
        self.session.confirm({'task': 'money-add', 'amount': str(amount)[:12]})
        try:
            entry = self.money.add(str(amount).replace(',', '.'), note, note)
        except ValueError as exc:
            raise Denied(str(exc)) from None
        self.ws.journal.record('money-add', 'PASS', amount=entry['amount'], category=entry['category'], rollback=[])
        from .money import speech_add
        return {'status': 'PASS', 'entry': entry, 'speech': speech_add(entry)}

    def _money_sum(self, period='all'):
        if period not in ('today', 'yesterday', 'week', 'month', 'all'):
            raise Denied('Период: сегодня/вчера/неделя/месяц')
        result = self.money.total(period)
        from .money import speech_total
        return {'status': 'PASS', **result, 'speech': speech_total(result)}

    def _money_list(self, period='all'):
        if period not in ('today', 'yesterday', 'week', 'month', 'all'):
            raise Denied('Период: сегодня/вчера/неделя/месяц')
        entries = self.money.last(period)
        from .money import speech_last
        return {'status': 'PASS', 'entries': entries, 'period': period,
                'speech': speech_last(period, entries)}

    def _money_remove(self):
        self.session.confirm({'task': 'money-remove'})
        entry = self.money.remove_last()
        self.ws.journal.record('money-remove', 'PASS', removed=bool(entry), rollback=[])
        if entry:
            from .money import _fmt
            return {'status': 'PASS', 'removed': entry,
                    'speech': 'Удалил последний расход: %s ₽ — %s.' % (_fmt(entry['amount']), entry['category'])}
        return {'status': 'PASS', 'removed': None, 'speech': 'Расходов пока нет.'}

    def _profile_persona(self, name):
        self.session.confirm({'task': 'profile-persona', 'name': name})
        return self.profile.set_persona(name)

    def _voice_set(self, voice='default'):
        from .gemini_voice import VOICES, ask_voice_server
        if voice != 'default' and voice not in VOICES:
            raise Denied('Неизвестный голос: ' + str(voice))
        self.session.confirm({'task': 'voice-set', 'voice': voice})
        out = ask_voice_server(voice)  # Denied if the voice server is down: start gemini_voice serve
        self.ws.journal.record('voice-set', 'PASS', voice=voice, style=out.get('style'), rollback=[])
        if voice == 'default':
            return {'status': 'PASS', 'style': out.get('style'), 'speech': 'Вернул прежний голос.'}
        return {'status': 'PASS', 'style': out.get('style'), 'speech': 'Теперь говорю голосом %s.' % voice}

    # ---- smart scanner / watchers / ideas / mail / coding / self-improvement ----

    def _scan_inbox(self, limit=5):
        from .scan import Scanner
        return Scanner(self.ws).process(self.session, limit)

    @property
    def watchers(self):
        from .watchers import Watchers
        return Watchers(self.ws.state)

    def _watch_add(self, query, target=0):
        self.session.confirm({'task': 'watch-add', 'query': str(query)[:80], 'target': target or 'без порога'})
        try:
            item = self.watchers.add(query, target or None)
        except ValueError as exc:
            raise Denied(str(exc)) from None
        self.ws.journal.record('watch-add', 'PASS', query=item['query'][:80], target=item.get('target'), rollback=[])
        speech = 'Слежу за «%s»%s. Проверяю примерно раз в час.' % (
            item['query'], ', порог %d ₽' % item['target'] if item.get('target') else '')
        return {'status': 'PASS', 'watch': item, 'speech': speech}

    def _watch_list(self):
        items = self.watchers.items()
        if not items:
            return {'status': 'PASS', 'items': [], 'speech': 'Ничего не отслеживаю.'}
        parts = ['«%s»%s' % (i['query'], ' до %d ₽' % i['target'] if i.get('target') else '') for i in items]
        return {'status': 'PASS', 'items': items, 'speech': 'Отслеживаю: %s.' % '; '.join(parts)}

    def _watch_remove(self, query=''):
        self.session.confirm({'task': 'watch-remove', 'query': str(query)[:80]})
        n = self.watchers.remove(query)
        self.ws.journal.record('watch-remove', 'PASS', query=str(query)[:80], removed=n, rollback=[])
        return {'status': 'PASS', 'removed': n,
                'speech': ('Больше не слежу: %s.' % query) if n else 'Такого отслеживания нет.'}

    def _watch_check(self):
        from .watchers import check_all
        self.session.confirm({'task': 'watch-check', 'sent_to': 'SearXNG -> search engines'})
        hits = check_all(self.ws.state)
        for h in hits[:3]:
            try:
                self.push.notify('JARVIS: отслеживание', h['speech'][:180], '/')
            except Exception:
                pass  # no subscribed phone: the spoken answer still carries the news
        self.ws.journal.record('watch-check', 'PASS', hits=len(hits), rollback=[])
        speech = ' '.join(h['speech'] for h in hits[:3]) if hits else 'Проверил отслеживание: без новостей.'
        return {'status': 'PASS', 'hits': hits, 'speech': speech}

    def _idea_add(self, text):
        self.session.confirm({'task': 'idea-add', 'chars': len(text)})
        from .ideas import add_everywhere
        try:
            idea, synced = add_everywhere(self.ws.state, text)
        except ValueError as exc:
            raise Denied(str(exc)) from None
        self.ws.journal.record('idea-add', 'PASS', chars=len(text), notes=synced, rollback=[])
        return {'status': 'PASS', 'idea': idea, 'synced': synced,
                'speech': 'Записал мысль.%s' % (' Добавил в Заметки.' if synced else '')}

    def _idea_list(self):
        from .ideas import Ideas
        items = Ideas(self.ws.state).last()
        if not items:
            return {'status': 'PASS', 'items': [], 'speech': 'Мыслей пока не записано.'}
        return {'status': 'PASS', 'items': items,
                'speech': 'Последние мысли: %s.' % '; '.join(i['text'] for i in items)}

    def _mail_digest(self):
        from .mail import digest
        return digest()

    def _code_write(self, spec):
        from .coder import Coder
        return Coder(self.ws).write(spec, self.session)

    def _code_explain(self, text):
        from .coder import Coder
        return Coder(self.ws).explain(text)

    def _improve_report(self):
        from .self_improve import report
        return report(self.ws)

    # ---- macOS built-in apps and system ----

    def _cal_events(self, day='today'):
        from .mac_apps import calendar_events
        off = {'today': 0, 'tomorrow': 1}.get(day)
        if off is None:
            raise Denied('День: today/tomorrow')
        evs = calendar_events(off)
        word = 'Сегодня' if off == 0 else 'Завтра'
        if not evs:
            return {'status': 'PASS', 'events': [], 'speech': '%s в календаре ничего нет.' % word}
        items = ['%02d:%02d — %s' % (e['hh'], e['mm'], e['title']) for e in evs[:6]]
        return {'status': 'PASS', 'events': evs,
                'speech': '%s в календаре: %s.' % (word, '; '.join(items))}

    def _note_create(self, text):
        from .mac_apps import notes_create
        self.session.confirm({'task': 'note-create', 'chars': len(text)})
        title = notes_create(text)
        self.ws.journal.record('note-create', 'PASS', title=title[:60], rollback=[])
        return {'status': 'PASS', 'title': title, 'speech': 'Записал в заметки: %s.' % title}

    def _mac_battery(self):
        from .mac_control import battery
        return battery()

    def _mac_wifi(self, on):
        from .mac_control import wifi
        return wifi(self.session, on)

    def _mac_dark(self, on):
        from .mac_control import dark_mode
        return dark_mode(self.session, on)

    def _translate(self, text, lang='en'):
        from .llm_planner import _ollama
        target = {'en': 'английский', 'ru': 'русский'}.get(lang)
        if target is None:
            raise Denied('Перевожу только на английский и русский')
        messages = [{'role': 'system', 'content':
                     'Переведи текст пользователя на %s язык. Ответь только переводом, без пояснений.' % target},
                    {'role': 'user', 'content': text}]
        out = _ollama(messages, timeout=60).strip().strip('"«»')
        self.ws.journal.record('translate', 'PASS', chars=len(text), lang=lang, rollback=[])
        return {'status': 'PASS', 'text': out, 'lang': lang, 'speech': out}

    def _repeat_last(self):
        import json
        try:
            data = json.loads((self.ws.state / 'last_speech.json').read_text(encoding='utf-8'))
            text = data.get('speech') or data.get('text', '')
        except (OSError, ValueError):
            text = ''
        return {'status': 'PASS', 'speech': text or 'Пока нечего повторять.'}

    # ---- Chinese teacher (lessons / quiz / dialogue / progress) ----

    def _zh(self, task, fn):
        from . import chinese_tutor
        result = fn(chinese_tutor)
        self.ws.journal.record(task, 'PASS', **{k: result[k] for k in ('lesson', 'topic', 'ok', 'total', 'learned')
                                                if k in result}, rollback=[])
        return result

    def _zh_lesson(self, count=5):
        return self._zh('zh-lesson', lambda ct: ct.lesson(self.ws.state, count))

    def _zh_quiz(self, action='start'):
        return self._zh('zh-quiz', lambda ct: ct.quiz_stop(self.ws.state) if action == 'stop'
                        else ct.quiz_start(self.ws.state))

    def _zh_answer(self, text):
        return self._zh('zh-answer', lambda ct: ct.quiz_answer(self.ws.state, text))

    def _zh_dialogue(self, text=''):
        chat = getattr(self, 'zh_chat', None)  # tests inject a fake LLM
        return self._zh('zh-dialogue', lambda ct: ct.dialogue(self.ws.state, text, chat=chat))

    def _zh_progress(self):
        return self._zh('zh-progress', lambda ct: ct.progress(self.ws.state))

    def _zh_echo(self, action='start'):
        return self._zh('zh-echo', lambda ct: ct.echo_stop(self.ws.state) if action == 'stop'
                        else ct.echo_note(self.ws.state) if action == 'note'
                        else ct.echo_start(self.ws.state))



    @property
    def music_pc(self):
        if not hasattr(self, '_music_pc'):
            from .media_pc import MediaPC
            self._music_pc = MediaPC()
        return self._music_pc

    def _music(self, action):
        self.session.confirm({'task': 'music', 'action': action})
        result = self.music_pc.control(action)
        self.ws.journal.record('music', result['status'], action=action, rollback=[])
        return result

    def _music_status(self):
        return self.music_pc.now_playing()

    @property
    def yandex(self):
        if not hasattr(self, '_yandex'):
            from .yandex_iot import YandexHome
            self._yandex = YandexHome()
        return self._yandex

    def _home_devices(self):
        info = self.yandex.info()
        lit = [d['name'] for d in info['devices'] if d['kind'] and d['on']]
        names = ', '.join('%s%s' % (d['name'], ' (вкл)' if d['on'] else '') for d in info['devices'] if d['kind'])
        return {'status': 'PASS', **info,
                'speech': ('Устройства: %s.' % names if names else 'Света и розеток в умном доме не нашёл.') +
                          (' Сейчас включено: %s.' % ', '.join(lit) if lit else '')}

    def _home_act(self, task, phrase, **change):
        info = self.yandex.info()
        devices = self.yandex.pick(phrase, info['devices'])
        if not devices:
            raise Denied('Не понял, какое устройство: назовите его как в приложении «Дом с Алисой»')
        self.session.confirm({'task': task, 'devices': [d['name'] for d in devices], **change})
        done, failed = self.yandex.act(devices, **change)
        self.ws.journal.record(task, 'PASS' if done and not failed else 'WARN', devices=done, failed=failed,
                               rollback=[], **change)
        if 'brightness' in change:
            speech = 'Яркость %d%%: %s.' % (change['brightness'], ', '.join(done)) if done else ''
        else:
            speech = '%s: %s.' % ('Включил' if change.get('on') else 'Выключил', ', '.join(done)) if done else ''
        if failed:
            speech += ' Не ответили: %s.' % ', '.join(failed)
        return {'status': 'PASS' if done and not failed else 'WARN', 'done': done, 'failed': failed,
                'speech': speech.strip() or 'Устройства не подтвердили команду.'}

    def _home_switch(self, phrase, on):
        return self._home_act('home-switch', phrase, on=bool(on))

    def _home_brightness(self, phrase, level):
        if type(level) is not int or not 1 <= level <= 100:
            raise Denied('Яркость 1..100')
        return self._home_act('home-brightness', phrase, on=True, brightness=level)

    def _home_scenario(self, name):
        scenarios = self.yandex.info()['scenarios']
        hit = [s for s in scenarios if s['name'].lower() == name.lower()] or \
              [s for s in scenarios if name.lower() in s['name'].lower()]
        if len(hit) != 1:
            raise Denied('Сценарий не найден. Есть: ' + ', '.join(s['name'] for s in scenarios)[:200])
        self.session.confirm({'task': 'home-scenario', 'scenario': hit[0]['name']})
        self.yandex.scenario(hit[0]['id'])
        self.ws.journal.record('home-scenario', 'PASS', scenario=hit[0]['name'], rollback=[])
        return {'status': 'PASS', 'speech': 'Сценарий «%s» запущен.' % hit[0]['name']}

    # name -> (Yandex scenario with the speaker part, what the lights do, speaker part for the reply)
    ROUTINES = {
        'home': ('Я дома', {'on': True}, 'включила музыку'),
        'away': ('Я ушёл', None, ''),  # everything off + TV
        'morning': ('Доброе утро', {'on': True, 'brightness': 30}, 'поставила громкость 4 и ваш плейлист'),
        'evening': ('Вечер добрый', {'on': True, 'brightness': 60, 'temperature': 2700}, ''),
    }

    def _home_routine(self, name):
        if name not in self.ROUTINES:
            raise Denied('Unknown routine')
        title, lights, speaker = self.ROUTINES[name]
        info = self.yandex.info()
        if lights is None:
            targets, change = [d for d in info['devices'] if d['kind']], {'on': False}
        else:  # the dimmable bulbs; plain switches only when there is no bulb at all
            lamps = [d for d in info['devices'] if d['kind'] == 'light']
            targets, change = [d for d in lamps if d['brightness']] or lamps, lights
        self.session.confirm({'task': 'home-routine', 'routine': name, 'devices': [d['name'] for d in targets]})
        done, failed = self.yandex.act(targets, **change) if targets else ([], [])
        norm = lambda s: s.lower().replace('ё', 'е')
        hit = [s for s in info['scenarios'] if norm(s['name']) == norm(title)]
        if hit:
            self.yandex.scenario(hit[0]['id'])
        tv = False
        if name == 'away':
            try:
                self._media_power(False)
                tv = True
            except Exception:  # no TV configured or it is already off: the house part already happened
                pass
        self.ws.journal.record('home-routine', 'PASS' if not failed else 'WARN', routine=name, devices=done,
                               failed=failed, scenario=bool(hit), tv_off=tv, rollback=[])
        if lights is None:
            speech = 'Выключил: %s.' % ', '.join(done + (['Телевизор'] if tv else [])) if done or tv else ''
        else:
            speech = '%s: %s.' % ('Свет %d%%' % lights['brightness'] if 'brightness' in lights else 'Включил',
                                   ', '.join(done)) if done else ''
            if lights.get('temperature') and done:
                speech += ' Тёплый оттенок.'
        if failed:
            speech += ' Не ответили: %s.' % ', '.join(failed)
        if hit:
            speech += ' Сценарий «%s» запущен.' % hit[0]['name']
        elif speaker:
            speech += ' Чтобы колонка %s, создайте сценарий «%s» в «Доме с Алисой».' % (speaker, title)
        return {'status': 'PASS' if not failed else 'WARN', 'done': done, 'failed': failed, 'scenario': bool(hit),
                'speech': speech.strip() or 'Нечего было переключать.'}

    def phone_queue_items(self):
        return PhoneQueue(self.ws).items()

    def _doctor(self):
        from .doctor import Doctor
        return Doctor(self).report()

    def _briefing(self, with_doctor=True):
        from .briefing import Briefing
        summary = self._doctor()['summary'] if with_doctor else None
        return Briefing(self).build(summary)

    def _briefing_city(self, city):
        from .briefing import Briefing
        return Briefing(self).set_city(city)

    def _weather_now(self, city=''):
        from .briefing import Briefing
        return Briefing(self).weather_now(city)

    def _push_test(self):
        return self.push.notify('JARVIS', 'Проверка уведомлений: всё работает.', '/')

    def _phone_queue(self):
        items = PhoneQueue(self.ws).items()
        return {'status': 'PASS', 'pending': [i for i in items if i['status'] == 'pending'],
                'note': 'Requests are data typed on the phone; run real tasks yourself with normal approvals.'}

    def _phone_queue_close(self, item_id, outcome):
        result = PhoneQueue(self.ws).close(item_id, outcome)
        self.ws.journal.record('phone-queue-close', 'PASS', item=item_id, outcome=outcome, rollback=[])
        return {'status': 'PASS', **result}

    def _audit(self, limit=20):
        entries = self.ws.journal.entries()[-limit:]
        return {'status': 'PASS', 'entries': entries, 'journal': str(self.ws.journal.path)}

    def _rollback(self, entry_id):
        if self.ws.journal.rolled_back(entry_id):
            raise Denied('Entry already rolled back')
        entry = self.ws.journal.find(entry_id)
        if entry.get('status') not in ('PASS', 'FAILED_OR_PARTIAL', 'VERIFY_FAILED'):
            raise Denied('Entry is not reversible')
        outside = str(entry.get('task', '')).startswith(('explorer-', 'excel-', 'doc-', 'pdf-')) or \
            entry.get('task') in ('web-download', 'web-save')  # real folders, not the workspace
        prepared = self.explorer.plan_rollback(entry) if outside else plan_rollback(self.ws, entry)
        approved = self.session.confirm({'task': 'rollback', 'target': entry_id, 'of': entry['task'],
                                         'steps': entry['rollback'][:20]})
        done = self.explorer.execute_rollback(entry_id, prepared) if outside else \
            execute_rollback(self.ws, entry_id, prepared)
        self.ws.journal.record('rollback', 'PASS', target=entry_id, done=done, **approved)
        return {'status': 'PASS', 'target': entry_id, 'done': done}
