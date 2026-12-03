"""Voice notepad: local store, Notes.app copy, intent + validation."""
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.ideas import Ideas, add_everywhere
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.session import Denied


class IdeasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ideas = Ideas(Path(self.tmp.name))

    def test_add_and_last(self):
        self.ideas.add('первая мысль')
        self.ideas.add('вторая мысль')
        items = self.ideas.last()
        self.assertEqual([i['text'] for i in items], ['первая мысль', 'вторая мысль'])
        self.assertTrue(all(i['id'] and i['ts'] for i in items))

    def test_bounds(self):
        with self.assertRaises(ValueError):
            self.ideas.add(' ')
        with self.assertRaises(ValueError):
            self.ideas.add('x' * 2001)

    def test_add_everywhere_notes_best_effort(self):
        idea, synced = add_everywhere(Path(self.tmp.name), 'позвонить маме', notes=lambda t: True)
        self.assertTrue(synced)
        self.assertEqual(idea['text'], 'позвонить маме')
        def broken(t):
            raise RuntimeError('no Notes')
        idea, synced = add_everywhere(Path(self.tmp.name), 'ещё одна', notes=broken)
        self.assertFalse(synced)  # Notes down: the local copy still landed
        self.assertEqual(len(self.ideas.last(10)), 2)


class IntentTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(intent.understand('запиши мысль: купить дом у моря')['steps'],
                         [{'task': 'idea-add', 'args': {'text': 'купить дом у моря'}}])
        self.assertEqual(intent.understand('запиши идею сделать приложение')['steps'],
                         [{'task': 'idea-add', 'args': {'text': 'сделать приложение'}}])

    def test_list(self):
        self.assertEqual(intent.understand('какие мои идеи')['steps'],
                         [{'task': 'idea-list', 'args': {}}])
        self.assertEqual(intent.idea_plan('какая погода'), [])

    def test_notes_phrase_stays_a_note(self):
        # «запиши в заметки …» must keep going to Notes, not to the ideas log
        self.assertEqual(intent.understand('запиши в заметки купить молоко')['steps'],
                         [{'task': 'note-create', 'args': {'text': 'купить молоко'}}])

    def test_validate(self):
        self.assertEqual(validate({'task': 'idea-add', 'args': {'text': 'мысль'}}),
                         ('idea-add', {'text': 'мысль'}))
        with self.assertRaises(Denied):
            validate({'task': 'idea-add', 'args': {'text': ''}})
        self.assertEqual(validate({'task': 'idea-list', 'args': {}}), ('idea-list', {}))

    def test_speech(self):
        self.assertEqual(speech_for('idea-add', {'speech': 'Записал мысль.'}), 'Записал мысль.')


if __name__ == '__main__':
    unittest.main()
