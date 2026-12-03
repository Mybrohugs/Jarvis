"""Misunderstanding journal: unknown phrases are logged for the weekly self-review."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from developer_core.jarvis_local import missed
from developer_core.jarvis_local.missed import MissedLog
from developer_core.jarvis_local.phone_executor import PhoneExecutor
from developer_core.jarvis_local.pwa_gateway import PhoneQueue
from developer_core.jarvis_local.router import UnifiedTaskRouter
from developer_core.jarvis_local.session import TrustedLocalSession
from developer_core.jarvis_local.workspace import Workspace


class MissedLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / 'ws'
        root.mkdir()
        self.ws = Workspace(root)

    def test_add_and_items_newest_first(self):
        log = MissedLog(self.ws)
        log.add('свари кофе', 'LLM: не понял', 'llm-deepseek')
        log.add('закажи такси', 'LLM: не понял', 'llm-gemini')
        items = log.items()
        self.assertEqual([i['text'] for i in items], ['закажи такси', 'свари кофе'])
        self.assertEqual(set(items[0]), {'utc', 'text', 'reason', 'source'})  # nothing else is stored
        self.assertEqual(items[0]['source'], 'llm-gemini')

    def test_input_is_bounded_and_empty_skipped(self):
        log = MissedLog(self.ws)
        log.add('x' * 1000, 'r' * 500, 's' * 100)
        log.add('   ')
        log.add('')
        items = log.items()
        self.assertEqual(len(items), 1)
        self.assertEqual(len(items[0]['text']), missed.MAX_TEXT)
        self.assertEqual(len(items[0]['reason']), missed.MAX_REASON)

    def test_file_is_bounded(self):
        log = MissedLog(self.ws, keep=10)
        for i in range(400):  # ~500 bytes per event: the file crosses the 200 KB bound
            log.add('фраза номер %d ' % i + 'я' * 500)
        self.assertLessEqual(log.path.stat().st_size, 210_000)  # bound + one in-flight event
        self.assertLess(len(log.items()), 100)  # most of the 400 events were trimmed away

    def test_broken_state_dir_never_raises(self):
        class BrokenWs:
            state = Path('/nonexistent-dir-for-jarvis/x')
        log = MissedLog(BrokenWs())
        log.add('что угодно')  # must not raise
        self.assertEqual(log.items(), [])
        log.clear()  # must not raise either

    def test_record_only_unknown(self):
        log_path = self.ws.state / 'missed_intents.jsonl'
        missed.record(self.ws, 'свари кофе', {'intent': 'unknown', 'reason': 'LLM: не понял', 'source': 'llm'})
        missed.record(self.ws, 'удали всё', {'intent': 'refused', 'reason': 'запрещено'})
        missed.record(self.ws, 'статус', {'intent': 'plan', 'steps': []})
        items = MissedLog(self.ws).items()
        self.assertEqual([i['text'] for i in items], ['свари кофе'])
        self.assertTrue(log_path.is_file())

    def test_clear_removes_processed(self):
        log = MissedLog(self.ws)
        log.add('свари кофе')
        log.clear()
        self.assertEqual(log.items(), [])


class ExecutorJournalTests(unittest.TestCase):
    def test_phone_unknown_phrase_is_journaled(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / 'ws'
        root.mkdir()
        ws = Workspace(root)
        router = UnifiedTaskRouter(TrustedLocalSession.phone_allowlist(('status',)), ws.root)
        q = PhoneQueue(router.ws)
        q.add('подбери мне дешёвые билеты в пекин', interpret=True)
        PhoneExecutor(router.ws.root, router=router, clock=time.monotonic,
                      chat=lambda m: '{"intent":"unknown","reason":"нет такой задачи"}').tick()
        items = MissedLog(router.ws).items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['text'], 'подбери мне дешёвые билеты в пекин')
        self.assertIn('нет такой задачи', items[0]['reason'])


if __name__ == '__main__':
    unittest.main()
