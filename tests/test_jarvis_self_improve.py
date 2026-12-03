"""Self-improvement report: missed-commands journal -> clustered proposals (report only)."""
import json
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.missed import MissedLog
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.self_improve import report
from developer_core.jarvis_local.session import Denied
from developer_core.jarvis_local.workspace import Workspace


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / 'ws'
        root.mkdir()
        self.ws = Workspace(root)

    def test_empty_journal(self):
        out = report(self.ws, chat=lambda s, u: 'should not be called')
        self.assertEqual(out['missed'], 0)
        self.assertIn('пуст', out['speech'])

    def test_report_saved(self):
        log = MissedLog(self.ws)
        log.add('включи кофемашину', 'LLM: не удалось распознать', 'test')
        log.add('закажи уборку', 'LLM: не удалось распознать', 'test')
        seen = {}

        def chat(system, user):
            seen['user'] = user
            return '- «включи кофемашину» -> управление кофемашиной\n- «закажи уборку» -> заявка в клининг'
        out = report(self.ws, chat=chat)
        self.assertEqual(out['missed'], 2)
        self.assertIn('кофемашину', seen['user'])
        self.assertIn('кофемашин', out['speech'])
        saved = json.loads((self.ws.state / 'improve_report.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['missed'], 2)
        self.assertIn('клининг', saved['report'])

    def test_model_silent(self):
        MissedLog(self.ws).add('что-то непонятное', '', 'test')
        with self.assertRaises(Denied):
            report(self.ws, chat=lambda s, u: '')


class IntentTests(unittest.TestCase):
    def test_phrases(self):
        for phrase in ('предложи улучшения', 'чему тебе ещё научиться', 'проведи самоанализ'):
            self.assertEqual(intent.understand(phrase)['steps'], [{'task': 'improve-report', 'args': {}}])
        self.assertEqual(intent.improve_plan('какая погода'), [])

    def test_validate(self):
        self.assertEqual(validate({'task': 'improve-report', 'args': {}}), ('improve-report', {}))

    def test_speech(self):
        self.assertEqual(speech_for('improve-report', {'speech': 'Разобрал.'}), 'Разобрал.')


if __name__ == '__main__':
    unittest.main()
