"""New Mac-era skills: lists, music-by-name, macOS volume/screenshot/typing, briefing rules."""
from pathlib import Path
import tempfile
import unittest

from developer_core.jarvis_local import intent, lists, mac_control, music_web
from developer_core.jarvis_local.router import TASKS, UnifiedTaskRouter
from developer_core.jarvis_local.session import Denied, TrustedLocalSession
from developer_core.jarvis_local.platforms import IS_MACOS


class ListsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lists = lists.Lists(Path(self.tmp.name))

    def test_parse_add_show_remove_clear(self):
        self.assertEqual(lists.parse('добавь молоко в список покупок'),
                         {'op': 'add', 'list': 'покупки', 'item': 'молоко'})
        self.assertEqual(lists.parse('добавь паспорт в список документов')['list'], 'документов')
        self.assertEqual(lists.parse('что в списке дел'), {'op': 'show', 'list': 'дела'})
        self.assertEqual(lists.parse('покажи список покупок'), {'op': 'show', 'list': 'покупки'})
        self.assertEqual(lists.parse('удали молоко из списка покупок'),
                         {'op': 'remove', 'list': 'покупки', 'item': 'молоко'})
        self.assertEqual(lists.parse('очисти список покупок'), {'op': 'clear', 'list': 'покупки'})
        self.assertIsNone(lists.parse('включи свет'))

    def test_add_show_remove_flow_and_dedup(self):
        self.assertTrue(self.lists.add('покупки', 'молоко')['added'])
        self.assertFalse(self.lists.add('покупки', 'Молоко')['added'])  # no duplicates, any case
        self.lists.add('покупки', 'хлеб')
        self.assertEqual(self.lists.show('покупки'), ['молоко', 'хлеб'])
        self.assertEqual(self.lists.remove('покупки', 'молок'), 1)
        self.assertEqual(self.lists.show('покупки'), ['хлеб'])
        self.assertEqual(self.lists.clear('покупки'), 1)
        self.assertEqual(self.lists.show('покупки'), [])


class IntentNewTests(unittest.TestCase):
    def steps(self, phrase):
        plan = intent.understand(phrase)
        self.assertEqual(plan['intent'], 'plan', plan.get('reason'))
        return plan['steps']

    def test_lists(self):
        s = self.steps('Джарвис, добавь молоко в список покупок')
        self.assertEqual(s, [{'task': 'list-add', 'args': {'name': 'покупки', 'item': 'молоко'}}])
        self.assertEqual(self.steps('что в списке дел')[0]['task'], 'list-show')
        self.assertEqual(self.steps('очисти список покупок')[0]['task'], 'list-clear')
        self.assertEqual(self.steps('какие у меня списки'), [{'task': 'list-show', 'args': {'name': ''}}])

    def test_music_play_by_name(self):
        s = self.steps('включи Rammstein')
        self.assertEqual(s, [{'task': 'music-play', 'args': {'query': 'Rammstein'}}])
        s = self.steps('поставь песню nothing else matters')
        self.assertEqual(s[0]['task'], 'music-play')
        self.assertEqual(s[0]['args']['query'], 'nothing else matters')

    def test_music_play_does_not_steal_devices_and_apps(self):
        self.assertEqual(self.steps('включи музыку')[0], {'task': 'music', 'args': {'action': 'play'}})
        plan = intent.understand('включи телеграм')
        self.assertEqual(plan['steps'][0]['task'], 'app-open')
        self.assertEqual(self.steps('поставь музыку на паузу')[0], {'task': 'music', 'args': {'action': 'pause'}})

    def test_briefing(self):
        self.assertEqual(self.steps('сводка дня')[0]['task'], 'briefing')
        self.assertEqual(self.steps('что у меня сегодня')[0]['task'], 'briefing')
        s = self.steps('мой город Санкт-Петербург')
        self.assertEqual(s, [{'task': 'briefing-city', 'args': {'city': 'санкт-петербург'}}])

    @unittest.skipUnless(IS_MACOS, 'macOS-only rules')
    def test_mac_rules(self):
        self.assertEqual(self.steps('сделай скриншот на маке')[0]['task'], 'mac-screenshot')
        self.assertEqual(self.steps('что у меня на экране')[0]['task'], 'screen-describe')
        self.assertEqual(self.steps('громкость мака 40'),
                         [{'task': 'mac-volume', 'args': {'level': 40}}])
        self.assertEqual(self.steps('на маке потише'),
                         [{'task': 'mac-volume', 'args': {'delta': -10}}])
        self.assertEqual(self.steps('выключи звук на маке'),
                         [{'task': 'mac-mute', 'args': {'on': True}}])
        s = self.steps('напечатай забрать посылку')
        self.assertEqual(s, [{'task': 'mac-type', 'args': {'text': 'забрать посылку'}}])
        # classic media rules still win for plain volume phrases
        self.assertEqual(self.steps('громкость 20')[0]['task'], 'media-volume')

    def test_tasks_registered(self):
        for task in ('mac-volume', 'mac-mute', 'mac-screenshot', 'mac-type', 'music-play',
                     'list-add', 'list-show', 'list-remove', 'list-clear'):
            self.assertIn(task, TASKS)
            self.assertIn(task, intent.PLANNABLE)


class MusicWebTests(unittest.TestCase):
    def test_watch_url_strict(self):
        self.assertEqual(music_web._watch_url('https://www.youtube.com/watch?v=abc123_-X'),
                         'https://www.youtube.com/watch?v=abc123_-X')
        self.assertIsNone(music_web._watch_url('https://evil.com/watch?v=x'))
        self.assertIsNone(music_web._watch_url('https://www.youtube.com/results?search_query=x'))
        self.assertIsNone(music_web._watch_url('https://www.youtube.com/watch?v='))

    def test_play_opens_first_youtube_hit(self):
        opened = []

        def fake_search(q, limit=8):
            if 'site:youtube.com' in q:
                return [{'url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'title': 'Rick Astley — Never Gonna'}]
            return []

        session = TrustedLocalSession.for_tests(lambda s, c: True)
        r = music_web.play(session, 'Rick Astley', search=fake_search, opener=opened.append)
        self.assertEqual(r['url'], 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        self.assertIn('Rick Astley', r['speech'])
        self.assertEqual(opened, [r['url']])

    def test_play_falls_back_to_search_page(self):
        session = TrustedLocalSession.for_tests(lambda s, c: True)
        opened = []
        r = music_web.play(session, 'ничего не найдётся', search=lambda q, limit=8: [], opener=opened.append)
        self.assertTrue(r['url'].startswith(music_web.YOUTUBE_SEARCH))


class MacControlTests(unittest.TestCase):
    def setUp(self):
        self.session = TrustedLocalSession.for_tests(lambda s, c: True)

    class FakeProc:
        def __init__(self, stdout='', returncode=0):
            self.stdout, self.returncode = stdout, returncode

    def test_volume_set_and_delta(self):
        calls = []
        old = mac_control._osascript
        mac_control._osascript = lambda s, timeout=10: (
            calls.append(s) or (self.FakeProc('30') if 'get volume' in s else self.FakeProc()))
        try:
            r = mac_control.volume(self.session, delta=5)
            self.assertEqual(r['volume'], 35)
            self.assertIn('set volume output volume 35', calls[-1])
            r = mac_control.volume(self.session, level=200)  # noqa — must raise
        except Denied:
            pass
        finally:
            mac_control._osascript = old

    def test_volume_bounds(self):
        old = mac_control._osascript
        mac_control._osascript = lambda s, timeout=10: self.FakeProc('95')
        try:
            self.assertEqual(mac_control.volume(self.session, delta=50)['volume'], 100)
            with self.assertRaises(Denied):
                mac_control.volume(self.session, level=101)
        finally:
            mac_control._osascript = old

    def test_mute(self):
        old = mac_control._osascript
        seen = []
        mac_control._osascript = lambda s, timeout=10: seen.append(s) or self.FakeProc()
        try:
            self.assertTrue(mac_control.mute(self.session, True)['muted'])
            self.assertIn('with output muted', seen[-1])
        finally:
            mac_control._osascript = old

    def test_type_text_uses_clipboard_and_paste(self):
        old_clip, clipboard = platforms_clipboard_set(), []
        pasted = []
        mac_control.platforms.clipboard_set = clipboard.append
        try:
            r = mac_control.type_text(self.session, 'привет',
                                      paste_keys=lambda: (pasted.append(1) or self.FakeProc()))
            self.assertEqual((r['chars'], clipboard, pasted), (6, ['привет'], [1]))
            with self.assertRaises(Denied):  # macOS blocked the keystroke
                mac_control.type_text(self.session, 'x', paste_keys=lambda: self.FakeProc(returncode=1))
        finally:
            mac_control.platforms.clipboard_set = old_clip

    def test_screenshot_denied_without_file(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class WS:
            state = Path(tmp.name)

            class journal:
                @staticmethod
                def record(*a, **k):
                    pass

        with self.assertRaises(Denied):
            mac_control.screenshot(WS(), run=lambda *a, **k: self.FakeProc(returncode=1))


def platforms_clipboard_set():
    return mac_control.platforms.clipboard_set


class PhoneValidateNewTasksTests(unittest.TestCase):
    def test_new_tasks_validated(self):
        from developer_core.jarvis_local.phone_executor import validate
        self.assertEqual(validate({'task': 'briefing', 'args': {}}), ('briefing', {}))
        self.assertEqual(validate({'task': 'briefing-city', 'args': {'city': 'Питер'}}),
                         ('briefing-city', {'city': 'Питер'}))
        self.assertEqual(validate({'task': 'mac-volume', 'args': {'level': 80}}), ('mac-volume', {'level': 80}))
        self.assertEqual(validate({'task': 'mac-volume', 'args': {}}), ('mac-volume', {}))
        self.assertEqual(validate({'task': 'mac-mute', 'args': {'on': True}}), ('mac-mute', {'on': True}))
        self.assertEqual(validate({'task': 'mac-screenshot', 'args': {}}), ('mac-screenshot', {}))
        self.assertEqual(validate({'task': 'mac-type', 'args': {'text': 'привет'}}),
                         ('mac-type', {'text': 'привет'}))
        self.assertEqual(validate({'task': 'music-play', 'args': {'query': 'Rammstein'}}),
                         ('music-play', {'query': 'Rammstein'}))
        self.assertEqual(validate({'task': 'list-add', 'args': {'name': 'покупки', 'item': 'молоко'}}),
                         ('list-add', {'name': 'покупки', 'item': 'молоко'}))
        self.assertEqual(validate({'task': 'list-show', 'args': {}}), ('list-show', {'name': ''}))
        for bad in ({'task': 'mac-volume', 'args': {'level': 300}},
                    {'task': 'mac-type', 'args': {'text': ''}},
                    {'task': 'music-play', 'args': {'query': 'x'}},
                    {'task': 'list-add', 'args': {'name': 'покупки'}},
                    {'task': 'briefing', 'args': {'x': 1}}):
            with self.assertRaises(Denied, msg=str(bad)):
                validate(bad)


class RouterWiringTests(unittest.TestCase):
    def test_handlers_exist(self):
        router_cls = UnifiedTaskRouter
        for task in ('mac-volume', 'mac-mute', 'mac-screenshot', 'mac-type', 'music-play',
                     'list-add', 'list-show', 'list-remove', 'list-clear'):
            self.assertTrue(hasattr(router_cls, '_' + task.replace('-', '_')), task)


if __name__ == '__main__':
    unittest.main()
