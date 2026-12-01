"""Chinese teacher: curriculum, lessons, quiz flow, dialogue mode, routing and wiring."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest import mock

from developer_core.jarvis_local import chinese_tutor as ct
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.router import UnifiedTaskRouter
from developer_core.jarvis_local.session import Denied, TrustedLocalSession


class CurriculumTests(unittest.TestCase):
    def test_word_bank_shape(self):
        self.assertEqual(len(ct.LESSONS), 12)
        self.assertEqual(len(ct.WORDS), 60)
        hanzi = [w['hanzi'] for w in ct.WORDS]
        self.assertEqual(len(set(hanzi)), 60)  # no duplicates
        for w in ct.WORDS:
            self.assertTrue(w['pinyin'] and w['russian'] and w['keywords'] and w['topic'])

    def test_plain_strips_tone_marks(self):
        self.assertEqual(ct.plain('nǐ hǎo'), 'ni hao')
        self.assertEqual(ct.plain('nǚ ér'), 'nu er')

    def test_display_strips_markers(self):
        self.assertEqual(ct.display('Слово: [[zh:你好]] — привет.'), 'Слово: 你好 — привет.')


class StateMixin:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def quiz_file(self):
        return self.state / ct.QUIZ

    def learn(self, n=5):
        ct.lesson(self.state, n)


class LessonTests(StateMixin, unittest.TestCase):
    def test_first_two_lessons_are_fresh_words(self):
        r1 = ct.lesson(self.state)
        self.assertEqual(r1['lesson'], 1)
        self.assertEqual(r1['topic'], 'Приветствия')
        self.assertEqual(len(r1['words']), 5)
        self.assertIn('[[zh:你好]]', r1['speech'])
        self.assertIn('ni hao', r1['speech'])  # tone marks off for the Russian voice
        self.assertIn('nǐ hǎo', r1['text'])  # but kept in the written text
        r2 = ct.lesson(self.state)
        self.assertEqual((r2['lesson'], r2['topic']), (2, 'Люди'))
        seen = json.loads((self.state / ct.PROGRESS).read_text(encoding='utf-8'))['seen']
        self.assertEqual(len(seen), 10)

    def test_review_when_all_seen(self):
        self.learn(60)
        r = ct.lesson(self.state)
        self.assertEqual(r['topic'], 'повторение')
        self.assertTrue(r['speech'].startswith('Повторим'))


class QuizTests(StateMixin, unittest.TestCase):
    def test_quiz_needs_learned_words(self):
        with self.assertRaises(Denied):
            ct.quiz_start(self.state)
        with self.assertRaises(Denied):
            ct.quiz_answer(self.state, 'привет')  # no active quiz

    def test_full_quiz_flow(self):
        self.learn(5)  # lesson 1: 你好 谢谢 再见 请 对不起
        start = ct.quiz_start(self.state)
        self.assertIn('Вопрос 1', start['speech'])
        self.assertTrue(self.quiz_file().is_file())
        answer = ct.quiz_answer(self.state, 'ну это здравствуйте вроде')
        quiz = json.loads(self.quiz_file().read_text(encoding='utf-8'))
        self.assertEqual(quiz['ok'], 1)
        self.assertIn('Верно', answer['speech'])
        self.assertIn('Вопрос 2', answer['speech'])
        answer = ct.quiz_answer(self.state, 'понятия не имею')
        self.assertIn('Неверно', answer['speech'])
        while True:
            r = ct.quiz_answer(self.state, 'хз')
            if r['done']:
                break
        self.assertEqual((r['ok'], r['total']), (1, 5))
        self.assertIn('Проверка окончена: 1 из 5', r['speech'])
        self.assertFalse(self.quiz_file().is_file())  # quiz closed after the last question
        stats = json.loads((self.state / ct.PROGRESS).read_text(encoding='utf-8'))['stats']
        self.assertEqual(sum(s['no'] for s in stats.values()), 4)

    def test_stop_mid_quiz(self):
        self.learn(5)
        ct.quiz_start(self.state)
        r = ct.quiz_stop(self.state)
        self.assertIn('Закончили проверку: 0 из 5', r['speech'])
        self.assertFalse(self.quiz_file().is_file())
        self.assertIn('не активна', ct.quiz_stop(self.state)['speech'])


class DialogueTests(StateMixin, unittest.TestCase):
    def fake_chat(self, messages, **kw):
        return 'ZH: 我很好，谢谢。\nRU: У меня хорошо, спасибо.'

    def test_start_turn_stop(self):
        r = ct.dialogue(self.state, '', chat=self.fake_chat)
        self.assertIn('[[zh:你好！]]', r['speech'])
        self.assertTrue(json.loads((self.state / ct.DIALOGUE).read_text(encoding='utf-8'))['on'])
        r = ct.dialogue(self.state, 'как сказать я тоже', chat=self.fake_chat)
        self.assertIn('[[zh:我很好，谢谢。]]', r['speech'])
        self.assertIn('У меня хорошо', r['speech'])
        r = ct.dialogue(self.state, 'stop', chat=self.fake_chat)
        self.assertIn('Диалог окончен', r['speech'])
        self.assertFalse(json.loads((self.state / ct.DIALOGUE).read_text(encoding='utf-8'))['on'])
        with self.assertRaises(Denied):  # a turn outside the mode
            ct.dialogue(self.state, 'привет', chat=self.fake_chat)

    def test_bad_llm_answer_is_a_clear_refusal(self):
        ct.dialogue(self.state, '', chat=self.fake_chat)
        with self.assertRaises(Denied):
            ct.dialogue(self.state, 'привет', chat=lambda m, **k: 'не знаю')
        with self.assertRaises(Denied):
            ct.dialogue(self.state, 'привет', chat=mock.Mock(side_effect=OSError('ollama down')))


class RouteTests(StateMixin, unittest.TestCase):
    def test_nothing_pending(self):
        self.assertIsNone(ct.route(self.state, 'спасибо'))

    def test_quiz_claims_the_next_phrase(self):
        self.learn(5)
        ct.quiz_start(self.state)
        self.assertEqual(ct.route(self.state, 'это мама'), ('zh-answer', {'text': 'это мама'}))
        self.assertEqual(ct.route(self.state, 'стоп'), ('zh-quiz', {'action': 'stop'}))
        self.assertEqual(ct.route(self.state, 'хватит'), ('zh-quiz', {'action': 'stop'}))

    def test_dialogue_claims_the_next_phrase(self):
        ct.dialogue(self.state, '', chat=lambda m, **k: 'ZH: 你好。\nRU: Привет.')
        self.assertEqual(ct.route(self.state, 'ни хао'), ('zh-dialogue', {'text': 'ни хао'}))
        self.assertEqual(ct.route(self.state, 'закончи диалог'), ('zh-dialogue', {'text': 'stop'}))
        ct.dialogue(self.state, 'stop')
        self.assertIsNone(ct.route(self.state, 'привет'))


class ProgressTests(StateMixin, unittest.TestCase):
    def test_progress_speech(self):
        self.assertIn('0 из 60', ct.progress(self.state)['speech'])
        self.learn(5)
        r = ct.progress(self.state)
        self.assertIn('5 из 60', r['speech'])
        self.assertIn('проверок ещё не было', r['speech'])


@unittest.skipUnless(ct.platforms.IS_MACOS, 'macOS-only voices')
class ZhAudioTests(unittest.TestCase):
    class FakeRun:
        def __init__(self, ok=True):
            self.ok, self.calls = ok, []

        def __call__(self, cmd, **kw):
            self.calls.append(cmd)
            if '-o' in cmd:  # say writes the aiff
                Path(cmd[cmd.index('-o') + 1]).write_bytes(b'FORM')
            if cmd[0] == 'afconvert':
                Path(cmd[-1]).write_bytes(b'RIFF....')
            class P:
                returncode = 0 if self.ok else 1
            return P()

    def test_audio_ok(self):
        run = self.FakeRun()
        data = ct.zh_audio('你好', run=run)
        self.assertTrue(data.startswith(b'RIFF'))
        self.assertEqual(run.calls[0][:3], ['say', '-v', 'Tingting'])

    def test_no_voice_is_an_error(self):
        with self.assertRaises(OSError):
            ct.zh_audio('你好', run=self.FakeRun(ok=False))


class IntentChineseTests(unittest.TestCase):
    def steps(self, phrase):
        plan = intent.understand(phrase)
        self.assertEqual(plan['intent'], 'plan', plan.get('reason'))
        return plan['steps']

    def test_lesson(self):
        self.assertEqual(self.steps('урок китайского'), [{'task': 'zh-lesson', 'args': {}}])
        self.assertEqual(self.steps('давай займёмся китайским')[0]['task'], 'zh-lesson')
        self.assertEqual(self.steps('хочу учить китайский язык')[0]['task'], 'zh-lesson')

    def test_quiz(self):
        self.assertEqual(self.steps('проверь меня по китайскому'), [{'task': 'zh-quiz', 'args': {}}])
        self.assertEqual(self.steps('устрой мне тест по китайскому')[0]['task'], 'zh-quiz')
        self.assertEqual(self.steps('закончи квиз'), [{'task': 'zh-quiz', 'args': {'action': 'stop'}}])

    def test_dialogue(self):
        self.assertEqual(self.steps('давай поговорим по-китайски'),
                         [{'task': 'zh-dialogue', 'args': {'text': ''}}])
        self.assertEqual(self.steps('разговорная практика')[0]['task'], 'zh-dialogue')
        self.assertEqual(self.steps('закончи диалог'), [{'task': 'zh-dialogue', 'args': {'text': 'stop'}}])

    def test_progress(self):
        self.assertEqual(self.steps('какой у меня прогресс по китайскому'),
                         [{'task': 'zh-progress', 'args': {}}])
        self.assertEqual(self.steps('сколько слов я выучил')[0]['task'], 'zh-progress')

    def test_no_false_friends(self):
        self.assertEqual(self.steps('переведи на английский привет')[0]['task'], 'translate')
        self.assertEqual(intent.understand('включи свет')['steps'][0]['task'], 'home-switch')


class PhoneValidateChineseTests(unittest.TestCase):
    def test_zh_tasks_validated(self):
        from developer_core.jarvis_local.phone_executor import validate
        self.assertEqual(validate({'task': 'zh-lesson', 'args': {}}), ('zh-lesson', {'count': 5}))
        self.assertEqual(validate({'task': 'zh-lesson', 'args': {'count': 3}}), ('zh-lesson', {'count': 3}))
        self.assertEqual(validate({'task': 'zh-quiz', 'args': {}}), ('zh-quiz', {'action': 'start'}))
        self.assertEqual(validate({'task': 'zh-quiz', 'args': {'action': 'stop'}}), ('zh-quiz', {'action': 'stop'}))
        self.assertEqual(validate({'task': 'zh-answer', 'args': {'text': 'спасибо'}}),
                         ('zh-answer', {'text': 'спасибо'}))
        self.assertEqual(validate({'task': 'zh-dialogue', 'args': {}}), ('zh-dialogue', {'text': ''}))
        self.assertEqual(validate({'task': 'zh-progress', 'args': {}}), ('zh-progress', {}))
        for bad in ({'task': 'zh-lesson', 'args': {'count': 99}},
                    {'task': 'zh-quiz', 'args': {'action': 'cheat'}},
                    {'task': 'zh-answer', 'args': {'text': ''}},
                    {'task': 'zh-dialogue', 'args': {'text': 5}},
                    {'task': 'zh-progress', 'args': {'x': 1}}):
            with self.assertRaises(Denied, msg=str(bad)):
                validate(bad)


class RouterChineseTests(unittest.TestCase):
    def test_handlers_exist(self):
        for task in ('zh-lesson', 'zh-quiz', 'zh-answer', 'zh-dialogue', 'zh-progress'):
            self.assertTrue(hasattr(UnifiedTaskRouter, '_' + task.replace('-', '_')), task)

    def test_dispatch_lesson_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / 'ws'
            ws.mkdir()
            session = TrustedLocalSession.phone_allowlist(
                ['zh-lesson', 'zh-quiz', 'zh-answer', 'zh-dialogue', 'zh-progress'])
            router = UnifiedTaskRouter(session, str(ws))
            r = router.dispatch('zh-lesson')
            self.assertEqual(r['status'], 'PASS')
            self.assertEqual(len(r['words']), 5)
            self.assertIn('5 из 60', router.dispatch('zh-progress')['speech'])
            with self.assertRaises(Denied):  # nothing to quiz yet? no — 5 seen, so quiz starts fine
                router.dispatch('zh-answer', text='привет')


class SpeechChunksTests(unittest.TestCase):
    def test_plain_text_is_one_chunk(self):
        from developer_core.jarvis_local.voice_loop import speech_chunks
        self.assertEqual(speech_chunks('Готово.', fetch=lambda t: t.encode()), ['Готово.'.encode()])

    def test_hanzi_segments_use_the_chinese_voice(self):
        from developer_core.jarvis_local.voice_loop import speech_chunks
        with mock.patch.object(ct, 'zh_audio', lambda t, **kw: ('ZH:' + t).encode()):
            chunks = speech_chunks('Слово: [[zh:你好]] — привет.', fetch=lambda t: ('RU:' + t).encode())
        self.assertEqual(chunks, ['RU:Слово:'.encode(), 'ZH:你好'.encode(), 'RU:привет'.encode()])


if __name__ == '__main__':
    unittest.main()
