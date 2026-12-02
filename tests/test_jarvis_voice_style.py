"""Offline fallback voice: macOS `say` when the Piper engine (Windows tree) is absent."""
import shutil
import unittest
from developer_core.jarvis_local import platforms, voice_dsp, voice_style
from developer_core.jarvis_local.session import Denied


class FallbackVoiceTests(unittest.TestCase):
    def test_import_works_without_piper(self):
        self.assertTrue(callable(voice_style.synthesize))  # the module must import on the Mac port

    def test_text_bounds(self):
        with self.assertRaises(Denied):
            voice_style.synthesize('')
        with self.assertRaises(Denied):
            voice_style.synthesize('x' * 501)

    @unittest.skipUnless(platforms.IS_MACOS and shutil.which('say'), 'macOS say unavailable')
    def test_mac_say_fallback_synthesizes(self):
        x = voice_style.synthesize('проверка резервного голоса')
        self.assertGreater(len(x), 8000)  # a real utterance, not silence
        wav = voice_dsp.to_wav(x)
        self.assertEqual(wav[:4], b'RIFF')
        self.assertGreater(len(wav), 16000)

    @unittest.skipUnless(platforms.IS_MACOS and shutil.which('say'), 'macOS say unavailable')
    def test_styled_voice_wav(self):
        wav = voice_style.speak_wav('проверка стиля', 'hologram')
        self.assertEqual(wav[:4], b'RIFF')


if __name__ == '__main__':
    unittest.main()
