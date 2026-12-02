"""Expense tracking: local notes the user dictated, never any payment."""
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local.intent import understand
from developer_core.jarvis_local.money import Money, norm_category, period_of
from developer_core.jarvis_local.phone_executor import validate
from developer_core.jarvis_local.session import Denied
from developer_core.jarvis_local.voice_loop import VoiceAssistant


class MoneyStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Money(Path(self.tmp.name))

    def test_add_and_total_by_period(self):
        self.m.add(500, 'на такси')
        self.m.add('300,50', 'на еду')
        self.assertEqual(self.m.total('today')['total'], 800.5)
        self.assertEqual(self.m.total('today')['count'], 2)
        self.assertEqual(self.m.total('week')['total'], 800.5)

    def test_category_aliases_fold(self):
        self.assertEqual(norm_category('на продукты в магазине'), 'еда')
        self.assertEqual(norm_category('на такси до дома'), 'такси')
        self.assertEqual(norm_category('на билеты в кино'), 'развлечения')
        self.assertEqual(norm_category('на что-то странное'), 'что-то')

    def test_last_and_remove_last(self):
        self.m.add(100, 'на еду')
        entry = self.m.add(200, 'на такси')
        self.assertEqual(self.m.last()[0]['amount'], 100)
        self.assertEqual(self.m.remove_last()['id'], entry['id'])
        self.assertEqual(self.m.remove_last()['amount'], 100)
        self.assertIsNone(self.m.remove_last())

    def test_bad_amount_refused(self):
        with self.assertRaises(ValueError):
            self.m.add('много', 'на еду')
        with self.assertRaises(ValueError):
            self.m.add(0, 'на еду')

    def test_period_words(self):
        self.assertEqual(period_of('на этой неделе'), 'week')
        self.assertEqual(period_of('вчера'), 'yesterday')
        self.assertEqual(period_of('за месяц'), 'month')
        self.assertEqual(period_of(''), 'all')


class MoneyIntentTests(unittest.TestCase):
    def test_add_phrases(self):
        plan = understand('запиши расход 500 на такси')
        self.assertEqual(plan['steps'], [{'task': 'money-add', 'args': {'amount': '500', 'note': 'такси'}}])
        plan = understand('потратил 300 рублей на еду')
        self.assertEqual(plan['steps'], [{'task': 'money-add', 'args': {'amount': '300', 'note': 'еду'}}])
        plan = understand('Джарвис, потратил 1500 на билеты в кино')
        self.assertEqual(plan['steps'][0]['task'], 'money-add')
        self.assertEqual(plan['steps'][0]['args']['note'], 'билеты в кино')

    def test_sum_list_remove(self):
        self.assertEqual(understand('сколько я потратил на этой неделе')['steps'],
                         [{'task': 'money-sum', 'args': {'period': 'week'}}])
        self.assertEqual(understand('расходы')['steps'], [{'task': 'money-sum', 'args': {'period': 'all'}}])
        self.assertEqual(understand('покажи расходы за месяц')['steps'],
                         [{'task': 'money-list', 'args': {'period': 'month'}}])
        self.assertEqual(understand('удали последний расход')['steps'], [{'task': 'money-remove', 'args': {}}])

    def test_lists_and_home_not_broken(self):
        self.assertEqual(understand('добавь молоко в список покупок')['steps'][0]['task'], 'list-add')


class MoneyVoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.va = VoiceAssistant(Path(self.tmp.name), planner=understand, speak=lambda t: None)

    def test_add_sum_remove_round_trip(self):
        self.assertIn('500 ₽ — такси', self.va.handle('потратил 500 на такси'))
        answer = self.va.handle('сколько я потратил сегодня')
        self.assertIn('500 ₽', answer)
        self.assertIn('записей 1', answer)
        self.assertIn('Удалил последний расход', self.va.handle('удали последний расход'))
        self.assertIn('не записано', self.va.handle('сколько я потратил сегодня'))


class MoneyAllowlistTests(unittest.TestCase):
    def test_validate_bounds(self):
        task, args = validate({'task': 'money-add', 'args': {'amount': '500', 'note': 'на такси'}})
        self.assertEqual((task, args), ('money-add', {'amount': '500', 'note': 'на такси'}))
        with self.assertRaises(Denied):
            validate({'task': 'money-add', 'args': {'amount': 'x' * 20, 'note': 'на такси'}})
        with self.assertRaises(Denied):
            validate({'task': 'money-sum', 'args': {'period': 'year'}})
        task, args = validate({'task': 'money-remove', 'args': {}})
        self.assertEqual((task, args), ('money-remove', {}))


if __name__ == '__main__':
    unittest.main()
