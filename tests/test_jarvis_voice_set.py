"""Voice switching by voice command: intent -> executor validation -> router -> voice server."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from developer_core.jarvis_local import gemini_voice, intent
from developer_core.jarvis_local.gemini_voice import GeminiVoice
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.router import UnifiedTaskRouter
from developer_core.jarvis_local.session import Denied, TrustedLocalSession


class VoicePlanTests(unittest.TestCase):
    def test_male_female_default(self):
        self.assertEqual(intent.understand('говори мужским голосом')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'Charon'}}])
        self.assertEqual(intent.understand('смени голос на женский')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'Kore'}}])
        self.assertEqual(intent.understand('верни прежний голос')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'default'}}])
        self.assertEqual(intent.understand('говори как раньше')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'default'}}])

    def test_misheard_wake_word_and_named_voice(self):
        self.assertEqual(intent.understand('Джорс, говори мужским голосом.')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'Charon'}}])
        self.assertEqual(intent.understand('смени голос на algenib')['steps'],
                         [{'task': 'voice-set', 'args': {'voice': 'Algenib'}}])

    def test_no_collision_with_persona_and_style(self):
        self.assertEqual(intent.understand('говори как учитель')['steps'],
                         [{'task': 'profile-persona', 'args': {'name': 'teacher'}}])
        self.assertEqual(intent.understand('отвечай короче')['steps'],
                         [{'task': 'profile-style', 'args': {'style': 'short'}}])

    def test_unknown_voice_falls_through(self):
        self.assertEqual(intent.voice_plan('смени голос на бэтмена'), [])
        self.assertEqual(intent.voice_plan('какая погода'), [])


class ValidateTests(unittest.TestCase):
    def test_voice_set_args(self):
        self.assertEqual(validate({'task': 'voice-set', 'args': {'voice': 'Charon'}}),
                         ('voice-set', {'voice': 'Charon'}))
        self.assertEqual(validate({'task': 'voice-set', 'args': {'voice': 'default'}}),
                         ('voice-set', {'voice': 'default'}))

    def test_voice_set_refused(self):
        with self.assertRaises(Denied):
            validate({'task': 'voice-set', 'args': {'voice': 'Batman'}})
        with self.assertRaises(Denied):
            validate({'task': 'voice-set', 'args': {'voice': 'Charon', 'extra': 1}})
        with self.assertRaises(Denied):
            validate({'task': 'voice-set', 'args': {}})

    def test_speech_uses_result(self):
        self.assertEqual(speech_for('voice-set', {'speech': 'Теперь говорю голосом Kore.'}),
                         'Теперь говорю голосом Kore.')


class SetVoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pref = Path(self.tmp.name) / 'voice-pref.json'
        patcher = mock.patch.object(gemini_voice, 'PREF_FILE', self.pref)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = GeminiVoice('Algenib', effect='film-3', transport=lambda *a: None)

    def test_switch_keeps_effect_and_persists(self):
        out = self.voice.set_voice('Kore')
        self.assertEqual(self.voice.voice, 'Kore')
        self.assertEqual(self.voice.effect, 'film-3')
        self.assertEqual(out['style'], 'Kore/film-3')
        self.assertEqual(json.loads(self.pref.read_text(encoding='utf-8'))['voice'], 'Kore')

    def test_default_restores_startup_voice(self):
        self.voice.set_voice('Kore')
        self.voice.set_voice('default')
        self.assertEqual((self.voice.voice, self.voice.effect), ('Algenib', 'film-3'))
        self.assertFalse(self.pref.exists())

    def test_bad_voice_refused_without_side_effects(self):
        with self.assertRaises(Denied):
            self.voice.set_voice('Batman')
        self.assertEqual(self.voice.voice, 'Algenib')
        self.assertFalse(self.pref.exists())

    def test_load_pref(self):
        self.pref.write_text(json.dumps({'voice': 'Puck', 'effect': 'film-1'}), encoding='utf-8')
        self.assertEqual(gemini_voice.load_pref(), ('Puck', 'film-1'))
        self.pref.write_text(json.dumps({'voice': 'Nobody'}), encoding='utf-8')
        self.assertIsNone(gemini_voice.load_pref())
        self.pref.write_text('not json', encoding='utf-8')
        self.assertIsNone(gemini_voice.load_pref())


class RouterVoiceTests(unittest.TestCase):
    def test_dispatch_calls_the_voice_server(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / 'ws'
        root.mkdir()
        router = UnifiedTaskRouter(TrustedLocalSession.phone_allowlist(('voice-set',)), root)
        reply = {'status': 'PASS', 'style': 'Kore/film-3'}
        with mock.patch.object(gemini_voice, 'ask_voice_server', return_value=reply) as ask:
            out = router.dispatch('voice-set', voice='Kore')
        ask.assert_called_once_with('Kore')
        self.assertEqual(out['speech'], 'Теперь говорю голосом Kore.')

    def test_unknown_voice_refused_before_network(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / 'ws'
        root.mkdir()
        router = UnifiedTaskRouter(TrustedLocalSession.phone_allowlist(('voice-set',)), root)
        with mock.patch.object(gemini_voice, 'ask_voice_server') as ask:
            with self.assertRaises(Denied):
                router.dispatch('voice-set', voice='Batman')
        ask.assert_not_called()


if __name__ == '__main__':
    unittest.main()
