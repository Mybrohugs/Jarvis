"""Chinese tone drill: pinyin tone map, pitch-contour analysis, echo flow and wiring."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from developer_core.jarvis_local import chinese_tutor as ct
from developer_core.jarvis_local import intent
from developer_core.jarvis_local import phone_executor as pe
from developer_core.jarvis_local.router import UnifiedTaskRouter
from developer_core.jarvis_local.session import Denied, TrustedLocalSession


def syllable(contour, base=170.0, dur=0.35, rate=16000):
    """One syllable: a sine whose pitch glides along `contour` (semitones from start)."""
    t = np.arange(int(rate * dur)) / rate
    f = base * 2 ** (np.interp(t, np.linspace(0, dur, len(contour)), contour) / 12)
    return 0.4 * np.sin(np.cumsum(2 * np.pi * f / rate))


def word(*syls, gap=0.2, rate=16000):
    pause = np.zeros(int(rate * gap))
    out = []
    for s in syls:
        out += [s, pause]
    return np.concatenate(out)


class ToneMapTests(unittest.TestCase):
    def test_tones_of(self):
        self.assertEqual(ct.tones_of('nǐ hǎo'), [3, 3])
        self.assertEqual(ct.tones_of('xiè xie'), [4, 0])
        self.assertEqual(ct.tones_of('zhōng guó'), [1, 2])
        self.assertEqual(ct.tones_of('duì bu qǐ'), [4, 0, 3])
        self.assertEqual(ct.tones_of('ma'), [0])

    def test_every_word_has_a_tone_per_syllable(self):
        for w in ct.WORDS:
            self.assertEqual(len(ct.tones_of(w['pinyin'])), len(w['pinyin'].split()), w['pinyin'])


class AnalyzeTests(unittest.TestCase):
    def test_four_tones_and_neutral(self):
        self.assertEqual(ct.analyze_tones(syllable([0, 0], base=200)), [1])    # high and flat
        self.assertEqual(ct.analyze_tones(syllable([0, 3])), [2])              # rising
        self.assertEqual(ct.analyze_tones(syllable([0, -2.5, 1.2])), [3])      # dipping
        self.assertEqual(ct.analyze_tones(syllable([1.5, -3])), [4])           # falling
        self.assertEqual(ct.analyze_tones(syllable([0, 0], dur=0.1)), [0])     # short neutral

    def test_two_syllables(self):
        self.assertEqual(ct.analyze_tones(word(syllable([1.5, -3]), syllable([0, -2.5, 1.2]))), [4, 3])

    def test_silence_is_no_speech(self):
        self.assertEqual(ct.analyze_tones(np.zeros(16000)), [])
        self.assertEqual(ct.analyze_tones(np.zeros(100)), [])


class EchoFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        ct.lesson(self.state, 5)  # 你好 谢谢 再见 请 对不起

    def echo_file(self):
        return self.state / ct.ECHO

    def test_needs_learned_words_and_an_active_drill(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(Denied):
                ct.echo_start(Path(tmp))
        with self.assertRaises(Denied):
            ct.echo_check(self.state, np.zeros(16000))  # no drill started

    def test_full_drill(self):
        start = ct.echo_start(self.state)
        self.assertIn('Тренировка произношения', start['speech'])
        self.assertIn('[[zh:你好]]', start['speech'])  # weakest first = the first learned
        self.assertTrue(self.echo_file().is_file())
        r = ct.echo_check(self.state, None, analyze=lambda a, r: [3, 3])  # 你好 = 3 + 3
        self.assertIn('Отлично', r['speech'])
        self.assertIn('Следующее слово', r['speech'])
        r = ct.echo_check(self.state, None, analyze=lambda a, r: [1, 1])  # wrong: 谢谢 = 4 + neutral
        self.assertIn('Почти', r['speech'])
        self.assertIn('четвёртый', r['speech'])
        self.assertFalse(r['done'])  # the same word again
        r = ct.echo_check(self.state, None, analyze=lambda a, r: [1, 1])  # a second miss: move on
        self.assertIn('оставим', r['speech'])
        stats = json.loads((self.state / ct.PROGRESS).read_text(encoding='utf-8'))['stats']
        self.assertEqual(sum(s.get('pron_ok', 0) for s in stats.values()), 1)
        self.assertEqual(sum(s.get('pron_no', 0) for s in stats.values()), 2)
        while not r.get('done'):
            r = ct.echo_check(self.state, None, analyze=lambda a, r: [4, 0])
        self.assertIn('Тренировка окончена', r['speech'])
        self.assertFalse(self.echo_file().is_file())

    def test_not_heard_is_not_a_mistake(self):
        ct.echo_start(self.state)
        r = ct.echo_check(self.state, None, analyze=lambda a, r: [])
        self.assertIn('Не расслышал', r['speech'])
        e = json.loads(self.echo_file().read_text(encoding='utf-8'))
        self.assertEqual((e['i'], e['ok']), (0, 0))  # same word again, no penalty

    def test_stop(self):
        ct.echo_start(self.state)
        r = ct.echo_stop(self.state)
        self.assertIn('0 из 3', r['speech'])
        self.assertFalse(self.echo_file().is_file())
        self.assertIn('не активна', ct.echo_stop(self.state)['speech'])


class EchoRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        ct.lesson(self.state, 5)
        ct.echo_start(self.state)

    def test_route_claims_phrases_while_drilling(self):
        self.assertEqual(ct.route(self.state, 'что-нибудь'), ('zh-echo', {'action': 'note'}))
        self.assertEqual(ct.route(self.state, 'стоп'), ('zh-echo', {'action': 'stop'}))
        self.assertEqual(ct.route(self.state, 'хватит'), ('zh-echo', {'action': 'stop'}))
        ct.echo_stop(self.state)
        self.assertIsNone(ct.route(self.state, 'привет'))

    def test_echo_claims_audio_but_not_stop(self):
        self.assertTrue(ct.echo_claims(self.state, 'ни хао'))
        self.assertTrue(ct.echo_claims(self.state, ''))  # Chinese STT may be empty: the audio still counts
        self.assertFalse(ct.echo_claims(self.state, 'стоп'))
        ct.echo_stop(self.state)
        self.assertFalse(ct.echo_claims(self.state, 'ни хао'))


class IntentEchoTests(unittest.TestCase):
    def steps(self, phrase):
        plan = intent.understand(phrase)
        self.assertEqual(plan['intent'], 'plan', plan.get('reason'))
        return plan['steps']

    def test_start(self):
        self.assertEqual(self.steps('потренируем произношение'), [{'task': 'zh-echo', 'args': {}}])
        self.assertEqual(self.steps('проверь мои тоны')[0]['task'], 'zh-echo')
        self.assertEqual(self.steps('тренировка тонов')[0]['task'], 'zh-echo')

    def test_stop(self):
        self.assertEqual(self.steps('закончи тренировку'), [{'task': 'zh-echo', 'args': {'action': 'stop'}}])

    def test_quiz_phrases_stay_quiz(self):
        self.assertEqual(self.steps('проверь меня по китайскому'), [{'task': 'zh-quiz', 'args': {}}])
        self.assertEqual(self.steps('закончи квиз'), [{'task': 'zh-quiz', 'args': {'action': 'stop'}}])


class PhoneEchoTests(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(pe.validate({'task': 'zh-echo', 'args': {}}), ('zh-echo', {'action': 'start'}))
        self.assertEqual(pe.validate({'task': 'zh-echo', 'args': {'action': 'stop'}}),
                         ('zh-echo', {'action': 'stop'}))
        self.assertIn('zh-echo', pe.ALLOWED)
        with self.assertRaises(Denied):
            pe.validate({'task': 'zh-echo', 'args': {'action': 'cheat'}})


class RouterEchoTests(unittest.TestCase):
    def test_handler_and_dispatch(self):
        self.assertTrue(hasattr(UnifiedTaskRouter, '_zh_echo'))
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / 'ws'
            ws.mkdir()
            session = TrustedLocalSession.phone_allowlist(['zh-echo'])
            router = UnifiedTaskRouter(session, str(ws))
            with self.assertRaises(Denied):  # no words learned yet
                router.dispatch('zh-echo')
            ct.lesson(router.ws.state, 5)
            r = router.dispatch('zh-echo')
            self.assertEqual(r['status'], 'PASS')
            self.assertIn('[[zh:', r['speech'])
            self.assertIn('вслух', ct.echo_note(router.ws.state)['speech'])
            router.dispatch('zh-echo', action='stop')


class VoiceLoopEchoTests(unittest.TestCase):
    def test_wiring(self):
        from developer_core.jarvis_local import voice_loop
        self.assertIn('zh-echo', voice_loop.READ_TASKS)
        self.assertTrue(hasattr(voice_loop.VoiceAssistant, 'handle_echo'))


if __name__ == '__main__':
    unittest.main()
