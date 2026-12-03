"""Price/link watchers: the list, the price parser, check rounds with a fake search."""
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.session import Denied
from developer_core.jarvis_local.watchers import Watchers, check_all, lowest_price


def results(*rows):
    return [{'title': t, 'url': u, 'snippet': s} for t, u, s in rows]


class PriceTests(unittest.TestCase):
    def test_lowest(self):
        self.assertEqual(lowest_price('билеты от 25 000 ₽, были 31 500 руб.'), 25000)
        self.assertIsNone(lowest_price('без цен в тексте'))
        self.assertIsNone(lowest_price('5 ₽ слишком мало'))


class WatchersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.w = Watchers(self.state)

    def test_add_update_remove(self):
        item = self.w.add('билеты москва-пекин', 30000)
        self.assertEqual(item['target'], 30000)
        again = self.w.add('Билеты Москва-Пекин', 25000)  # same query, new target
        self.assertEqual(len(self.w.items()), 1)
        self.assertEqual(again['target'], 25000)
        self.assertEqual(self.w.remove('пекин'), 1)
        self.assertEqual(self.w.items(), [])

    def test_bounds(self):
        with self.assertRaises(ValueError):
            self.w.add('x')
        with self.assertRaises(ValueError):
            self.w.add('нормальный запрос', -5)
        with self.assertRaises(ValueError):
            self.w.add('нормальный запрос', 10 ** 9)

    def test_target_hit_notifies_once(self):
        self.w.add('билеты москва-пекин', 30000)
        search = lambda q: results(('Авиабилеты', 'https://a.example', 'цена 28 000 ₽'))
        hits = check_all(self.state, search=search)
        self.assertEqual(len(hits), 1)
        self.assertIn('28 000'.replace(' ', ' '), hits[0]['speech'])
        self.assertEqual(check_all(self.state, search=search), [])  # already notified
        # price back above the target -> re-arms; a new drop notifies again
        high = lambda q: results(('Авиабилеты', 'https://a.example', 'цена 41 000 ₽'))
        self.assertEqual(check_all(self.state, search=high), [])
        self.assertEqual(len(check_all(self.state, search=search)), 1)

    def test_no_target_notifies_on_new_results_only(self):
        self.w.add('новости марса')
        first = lambda q: results(('A', 'https://a.example', ''), ('B', 'https://b.example', ''))
        self.assertEqual(check_all(self.state, search=first), [])  # the first round just marks
        self.assertEqual(check_all(self.state, search=first), [])  # nothing new
        second = lambda q: results(('C', 'https://c.example', ''), ('A', 'https://a.example', ''))
        hits = check_all(self.state, search=second)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['url'], 'https://c.example')

    def test_search_failure_is_skipped(self):
        self.w.add('билеты', 1000)
        def down(q):
            raise OSError('offline')
        self.assertEqual(check_all(self.state, search=down), [])


class IntentTests(unittest.TestCase):
    def test_add_with_target(self):
        self.assertEqual(intent.understand('следи за билетами москва-пекин дешевле 30000')['steps'],
                         [{'task': 'watch-add', 'args': {'query': 'билетами москва-пекин', 'target': 30000}}])

    def test_add_without_target(self):
        self.assertEqual(intent.understand('следи за новостями марса')['steps'],
                         [{'task': 'watch-add', 'args': {'query': 'новостями марса', 'target': 0}}])

    def test_list_check_remove(self):
        self.assertEqual(intent.understand('что ты отслеживаешь')['steps'],
                         [{'task': 'watch-list', 'args': {}}])
        self.assertEqual(intent.understand('проверь цены')['steps'],
                         [{'task': 'watch-check', 'args': {}}])
        self.assertEqual(intent.understand('не следи за билетами')['steps'],
                         [{'task': 'watch-remove', 'args': {'query': 'билетами'}}])

    def test_validate(self):
        self.assertEqual(validate({'task': 'watch-add', 'args': {'query': 'билеты', 'target': 100}}),
                         ('watch-add', {'query': 'билеты', 'target': 100}))
        with self.assertRaises(Denied):
            validate({'task': 'watch-add', 'args': {'query': 'x', 'target': 0}})
        with self.assertRaises(Denied):
            validate({'task': 'watch-add', 'args': {'query': 'билеты', 'target': -1}})
        self.assertEqual(validate({'task': 'watch-list', 'args': {}}), ('watch-list', {}))

    def test_speech(self):
        self.assertEqual(speech_for('watch-add', {'speech': 'Слежу.'}), 'Слежу.')


if __name__ == '__main__':
    unittest.main()
