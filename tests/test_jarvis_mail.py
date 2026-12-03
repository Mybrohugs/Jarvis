"""Mail digest: AppleScript output parsing, classification, intent + validation."""
import unittest
from unittest import mock
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.mail import digest, parse
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.session import Denied

SAMPLE = '3\nСогласование договора|Иван Петров <ivan@firm.ru>\nСкидки недели|Shop News <noreply@shop.ru>\n\n'


class Proc:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


class ParseTests(unittest.TestCase):
    def test_parse(self):
        total, items = parse(SAMPLE)
        self.assertEqual(total, 3)
        self.assertEqual(len(items), 2)
        self.assertFalse(items[0]['bulk'])
        self.assertTrue(items[1]['bulk'])

    def test_parse_empty(self):
        self.assertEqual(parse('0\n'), (0, []))
        self.assertEqual(parse(''), (0, []))


class DigestTests(unittest.TestCase):
    def test_digest(self):
        with mock.patch('developer_core.jarvis_local.mail.platforms.IS_MACOS', True):
            out = digest(run=lambda script, timeout=25: Proc(SAMPLE))
        self.assertEqual(out['unread'], 3)
        self.assertIn('Непрочитанных: 3', out['speech'])
        self.assertIn('Иван Петров', out['speech'])
        self.assertIn('Рассылок', out['speech'])

    def test_no_unread(self):
        with mock.patch('developer_core.jarvis_local.mail.platforms.IS_MACOS', True):
            out = digest(run=lambda script, timeout=25: Proc('0\n'))
        self.assertEqual(out['speech'], 'Непрочитанных писем нет.')

    def test_mail_not_answered(self):
        with mock.patch('developer_core.jarvis_local.mail.platforms.IS_MACOS', True):
            with self.assertRaises(Denied):
                digest(run=lambda script, timeout=25: Proc('', returncode=1))

    def test_mac_only(self):
        with mock.patch('developer_core.jarvis_local.mail.platforms.IS_MACOS', False):
            with self.assertRaises(Denied):
                digest(run=lambda script, timeout=25: Proc(SAMPLE))


class IntentTests(unittest.TestCase):
    def test_phrases(self):
        for phrase in ('проверь почту', 'что в почте', 'есть непрочитанные письма'):
            self.assertEqual(intent.understand(phrase)['steps'], [{'task': 'mail-digest', 'args': {}}])
        self.assertEqual(intent.mail_plan('какая погода'), [])

    def test_validate(self):
        self.assertEqual(validate({'task': 'mail-digest', 'args': {}}), ('mail-digest', {}))
        with self.assertRaises(Denied):
            validate({'task': 'mail-digest', 'args': {'folder': 'spam'}})

    def test_speech(self):
        self.assertEqual(speech_for('mail-digest', {'speech': 'Непрочитанных: 3.'}), 'Непрочитанных: 3.')


if __name__ == '__main__':
    unittest.main()
