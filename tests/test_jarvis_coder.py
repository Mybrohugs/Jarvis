"""Coding helper: script generation into the workspace, the safety guard, explanations."""
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.coder import Coder, _strip_md
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.session import Denied, TrustedLocalSession
from developer_core.jarvis_local.workspace import Workspace

GOOD_CODE = 'import datetime\n\nprint("Сейчас", datetime.datetime.now())\n'


class CoderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / 'ws'
        root.mkdir()
        self.ws = Workspace(root)
        self.yes = TrustedLocalSession.for_tests(lambda summary, challenge: True)

    def test_write_script(self):
        coder = Coder(self.ws, chat=lambda system, user: GOOD_CODE)
        out = coder.write('покажи текущее время', self.yes)
        path = Path(out['path'])
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.ws.root / 'scripts')
        self.assertIn('datetime', path.read_text(encoding='utf-8'))
        self.assertIn('не запускаю', out['speech'])

    def test_markdown_fences_stripped(self):
        coder = Coder(self.ws, chat=lambda system, user: '```python\n%s```' % GOOD_CODE)
        out = coder.write('покажи время', self.yes)
        self.assertNotIn('```', Path(out['path']).read_text(encoding='utf-8'))

    def test_dangerous_code_refused(self):
        coder = Coder(self.ws, chat=lambda system, user: 'import shutil\nshutil.rmtree("/")\n')
        with self.assertRaises(Denied):
            coder.write('удали всё', self.yes)
        self.assertEqual(list((self.ws.root / 'scripts').glob('*.py')), [])

    def test_needs_approval(self):
        no = TrustedLocalSession.for_tests(lambda summary, challenge: False)
        coder = Coder(self.ws, chat=lambda system, user: GOOD_CODE)
        with self.assertRaises(Denied):
            coder.write('покажи время', no)

    def test_bounds(self):
        coder = Coder(self.ws, chat=lambda system, user: GOOD_CODE)
        with self.assertRaises(Denied):
            coder.write('x', self.yes)
        with self.assertRaises(Denied):
            coder.write('y' * 501, self.yes)

    def test_explain(self):
        coder = Coder(self.ws, chat=lambda system, user: 'Это опечатка в имени переменной.')
        out = coder.explain('NameError: name "usr" is not defined')
        self.assertEqual(out['speech'], 'Это опечатка в имени переменной.')
        with self.assertRaises(Denied):
            Coder(self.ws, chat=lambda system, user: '').explain('some error')

    def test_strip_md(self):
        self.assertEqual(_strip_md('```py\ncode\n```'), 'code')
        self.assertEqual(_strip_md('plain code'), 'plain code')


class IntentTests(unittest.TestCase):
    def test_write(self):
        self.assertEqual(intent.understand('напиши скрипт который считает файлы')['steps'],
                         [{'task': 'code-write', 'args': {'spec': 'считает файлы'}}])

    def test_explain(self):
        self.assertEqual(intent.understand('объясни ошибку NameError: name x')['steps'],
                         [{'task': 'code-explain', 'args': {'text': 'NameError: name x'}}])

    def test_letter_stays_refused(self):
        # «напиши письмо» remains unsupported — it is not a coding task
        self.assertEqual(intent.understand('напиши письмо маме')['intent'], 'refused')

    def test_validate(self):
        self.assertEqual(validate({'task': 'code-write', 'args': {'spec': 'часы'}}),
                         ('code-write', {'spec': 'часы'}))
        with self.assertRaises(Denied):
            validate({'task': 'code-write', 'args': {'spec': 'x'}})
        with self.assertRaises(Denied):
            validate({'task': 'code-explain', 'args': {'text': ''}})

    def test_speech(self):
        self.assertEqual(speech_for('code-write', {'speech': 'Написал скрипт.'}), 'Написал скрипт.')


if __name__ == '__main__':
    unittest.main()
