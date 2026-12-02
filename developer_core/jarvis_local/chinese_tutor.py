"""Chinese teacher: HSK1 lessons, voice quizzes, tone drills and LLM dialogue practice.

State lives in the workspace `state/` directory (JSON, never leaves the Mac):
  chinese_progress.json  — words seen + per-word quiz stats (a tiny spaced-repetition record)
  chinese_quiz.json      — an active quiz (its presence means: the next phrase is an ANSWER)
  chinese_dialogue.json  — dialogue mode flag + short history for the local LLM tutor
  chinese_echo.json      — an active tone drill (the next recording is the answer, checked by pitch)

Speech markup: hanzi segments are wrapped as [[zh:你好]]; the voice loop plays those
with the macOS Chinese voice (say -v Tingting) and everything else with the JARVIS voice.
The dialogue runs on the same local Ollama model as translation — nothing is sent out.
"""
from __future__ import annotations
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from . import platforms
from .session import Denied

ZH_SEG = re.compile(r'\[\[zh:(.{1,80}?)\]\]')
PROGRESS, QUIZ, DIALOGUE = 'chinese_progress.json', 'chinese_quiz.json', 'chinese_dialogue.json'
ECHO = 'chinese_echo.json'

# (hanzi, pinyin with tones, russian, quiz keywords). 12 topics x 5 words = HSK1 core.
LESSONS = (
    ('Приветствия', (
        ('你好', 'nǐ hǎo', 'здравствуйте', ('здравствуй', 'привет')),
        ('谢谢', 'xiè xie', 'спасибо', ('спасибо', 'благодар')),
        ('再见', 'zài jiàn', 'до свидания', ('свидания', 'прощай', 'пока')),
        ('请', 'qǐng', 'пожалуйста', ('пожалуйста',)),
        ('对不起', 'duì bu qǐ', 'извините', ('извини', 'прости', 'простите')),
    )),
    ('Люди', (
        ('我', 'wǒ', 'я', ('я', 'меня', 'мне')),
        ('你', 'nǐ', 'ты, вы', ('ты', 'вы', 'тебя', 'вас')),
        ('他', 'tā', 'он', ('он',)),
        ('她', 'tā', 'она', ('она',)),
        ('我们', 'wǒ men', 'мы', ('мы', 'нас', 'нам')),
    )),
    ('Семья', (
        ('妈妈', 'mā ma', 'мама', ('мам',)),
        ('爸爸', 'bà ba', 'папа', ('пап',)),
        ('家', 'jiā', 'дом, семья', ('дом', 'семь')),
        ('儿子', 'ér zi', 'сын', ('сын',)),
        ('女儿', 'nǚ ér', 'дочь', ('доч',)),
    )),
    ('Числа', (
        ('一', 'yī', 'один', ('один', 'одна', 'единица')),
        ('二', 'èr', 'два', ('два', 'две', 'двойка')),
        ('三', 'sān', 'три', ('три', 'тройка')),
        ('四', 'sì', 'четыре', ('четыр',)),
        ('五', 'wǔ', 'пять', ('пять', 'пятёрка', 'пятерка')),
    )),
    ('Числа 2', (
        ('六', 'liù', 'шесть', ('шесть', 'шестёрка', 'шестерка')),
        ('七', 'qī', 'семь', ('семь', 'семёрка', 'семерка')),
        ('八', 'bā', 'восемь', ('восемь', 'восьмёрка', 'восьмерка')),
        ('九', 'jiǔ', 'девять', ('девять', 'девятка')),
        ('十', 'shí', 'десять', ('десять', 'десятка')),
    )),
    ('Еда и напитки', (
        ('水', 'shuǐ', 'вода', ('вод',)),
        ('茶', 'chá', 'чай', ('чай', 'чаю', 'чаЯ'.replace('Я','я'))),
        ('饭', 'fàn', 'еда', ('еда', 'еды', 'еду', 'пища')),
        ('米饭', 'mǐ fàn', 'рис', ('рис',)),
        ('面', 'miàn', 'лапша', ('лапш',)),
    )),
    ('Время', (
        ('今天', 'jīn tiān', 'сегодня', ('сегодня',)),
        ('明天', 'míng tiān', 'завтра', ('завтра',)),
        ('昨天', 'zuó tiān', 'вчера', ('вчера',)),
        ('现在', 'xiàn zài', 'сейчас', ('сейчас', 'теперь')),
        ('年', 'nián', 'год', ('год',)),
    )),
    ('Глаголы', (
        ('是', 'shì', 'быть, являться', ('быть', 'является', 'являться', 'это')),
        ('有', 'yǒu', 'иметь', ('иметь', 'имею', 'есть')),
        ('看', 'kàn', 'смотреть', ('смотр',)),
        ('吃', 'chī', 'есть, кушать', ('есть', 'кушать', 'кушай', 'ем', 'ест')),
        ('喝', 'hē', 'пить', ('пить', 'пью', 'пей')),
    )),
    ('Прилагательные', (
        ('好', 'hǎo', 'хороший', ('хорош',)),
        ('大', 'dà', 'большой', ('больш',)),
        ('小', 'xiǎo', 'маленький', ('маленьк', 'малый')),
        ('多', 'duō', 'много', ('много',)),
        ('少', 'shǎo', 'мало', ('мало',)),
    )),
    ('Места', (
        ('中国', 'zhōng guó', 'Китай', ('китай', 'китае', 'китая')),
        ('北京', 'běi jīng', 'Пекин', ('пекин',)),
        ('学校', 'xué xiào', 'школа', ('школ',)),
        ('医院', 'yī yuàn', 'больница', ('больниц',)),
        ('商店', 'shāng diàn', 'магазин', ('магазин', 'лавка')),
    )),
    ('Общение', (
        ('名字', 'míng zi', 'имя', ('имя', 'имени')),
        ('什么', 'shén me', 'что', ('что', 'чего')),
        ('怎么', 'zěn me', 'как', ('как',)),
        ('谁', 'shéi', 'кто', ('кто', 'кого')),
        ('吗', 'ma', 'вопросительная частица', ('частиц', 'вопрос')),
    )),
    ('Полезное', (
        ('爱', 'ài', 'любить', ('люб',)),
        ('学习', 'xué xí', 'учиться', ('учи', 'учёб', 'учеб')),
        ('工作', 'gōng zuò', 'работать, работа', ('работ',)),
        ('钱', 'qián', 'деньги', ('деньг', 'денег')),
        ('朋友', 'péng you', 'друг', ('друг', 'друзья', 'приятель')),
    )),
)
# Flat list: each word gets its global index and its topic.
WORDS = [dict(zip(('hanzi', 'pinyin', 'russian', 'keywords'), w), topic=topic)
         for topic, words in LESSONS for w in words]
TONE = str.maketrans('āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü', 'aaaaeeeeiiiioooouuuuuuuuu')


def plain(pinyin):
    """nǐ hǎo -> ni hao: tone marks off, so the Russian voice does not stumble."""
    return pinyin.translate(TONE)


TONE_MARKS = {ch: n for chars, n in (('āēīōūǖ', 1), ('áéíóúǘ', 2), ('ǎěǐǒǔǚ', 3), ('àèìòùǜ', 4))
              for ch in chars}


def tones_of(pinyin):
    """'duì bu qǐ' -> [4, 0, 3]: the tone number of each syllable (0 = neutral)."""
    return [next((TONE_MARKS[ch] for ch in syllable if ch in TONE_MARKS), 0)
            for syllable in pinyin.split()]


def display(text):
    """Speech text as shown/pushed:  [[zh:你好]] -> 你好."""
    return ZH_SEG.sub(lambda m: m.group(1), text)


def _load(state, name, default):
    try:
        return json.loads((Path(state) / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _save(state, name, data):
    try:
        (Path(state) / name).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


def _progress(state):
    p = _load(state, PROGRESS, {})
    p.setdefault('seen', [])
    p.setdefault('stats', {})
    return p


def lesson(state, count=5):
    """The next portion of new words (or a review of the weakest ones when all are seen)."""
    p = _progress(state)
    fresh = [i for i in range(len(WORDS)) if i not in p['seen']]
    review = not fresh
    if review:
        weak = sorted(p['seen'], key=lambda i: (p['stats'].get(str(i), {}).get('ok', 0)
                                                - p['stats'].get(str(i), {}).get('no', 0),
                                                p['stats'].get(str(i), {}).get('last', 0)))
        chosen = weak[:count]
        number, topic = (len(p['seen']) - 1) // 5 + 1, 'повторение'
    else:
        chosen = fresh[:count]
        number = (len(p['seen']) // 5) + 1
        topic = next(WORDS[i]['topic'] for i in chosen)
    for i in chosen:
        if i not in p['seen']:
            p['seen'].append(i)
    _save(state, PROGRESS, p)
    words = [WORDS[i] for i in chosen]
    parts = ['[[zh:%s]], %s — %s' % (w['hanzi'], plain(w['pinyin']), w['russian']) for w in words]
    intro = 'Повторим самые трудные слова.' if review else 'Урок %d, тема «%s».' % (number, topic)
    text = intro + ' ' + ' '.join('%s (%s) — %s.' % (w['hanzi'], w['pinyin'], w['russian']) for w in words)
    return {'status': 'PASS', 'lesson': number, 'topic': topic, 'words': [w['hanzi'] for w in words],
            'speech': intro + ' ' + '. '.join(parts) +
                      '. Скажите «проверь меня», когда будете готовы к проверке.',
            'text': text}


def _question(quiz):
    w = WORDS[quiz['words'][quiz['i']]]
    return 'Вопрос %d. Что значит [[zh:%s]], %s?' % (quiz['i'] + 1, w['hanzi'], plain(w['pinyin']))


def quiz_start(state, count=5):
    """Weakest seen words first; needs at least 3 learned words («урок китайского» first)."""
    p = _progress(state)
    if len(p['seen']) < 3:
        raise Denied('Сначала скажите «урок китайского» — выучим первые слова')
    ranked = sorted(p['seen'], key=lambda i: (p['stats'].get(str(i), {}).get('ok', 0)
                                              - p['stats'].get(str(i), {}).get('no', 0),
                                              p['stats'].get(str(i), {}).get('last', 0)))
    quiz = {'words': ranked[:count], 'i': 0, 'ok': 0}
    _save(state, QUIZ, quiz)
    return {'status': 'PASS', 'total': len(quiz['words']),
            'speech': 'Начинаем проверку. Отвечайте по-русски. ' + _question(quiz)}


def quiz_answer(state, text):
    """One spoken answer: check it against the word's keywords, then ask the next question."""
    quiz = _load(state, QUIZ, None)
    if not quiz:
        raise Denied('Проверка не активна: скажите «проверь меня по китайскому»')
    w = WORDS[quiz['words'][quiz['i']]]
    said = re.sub(r'[^а-яёa-z0-9 ]', ' ', (text or '').lower())
    said = re.sub(r'\s+', ' ', said).strip()
    hit = any(k in said for k in w['keywords']) or w['hanzi'] in (text or '') \
        or plain(w['pinyin']) in said
    p = _progress(state)
    st = p['stats'].setdefault(str(quiz['words'][quiz['i']]), {'ok': 0, 'no': 0, 'last': 0})
    st['ok' if hit else 'no'] += 1
    st['last'] = time.time()
    _save(state, PROGRESS, p)
    verdict = ('Верно!' if hit else 'Неверно. [[zh:%s]], %s — это «%s».'
               % (w['hanzi'], plain(w['pinyin']), w['russian']))
    quiz['ok'] += 1 if hit else 0
    quiz['i'] += 1
    if quiz['i'] >= len(quiz['words']):
        try:
            (Path(state) / QUIZ).unlink()
        except OSError:
            pass
        n = len(quiz['words'])
        speech = '%s Проверка окончена: %d из %d.' % (verdict, quiz['ok'], n)
        if quiz['ok'] == n:
            speech += ' Безупречно, сэр.'
        elif quiz['ok'] * 2 < n:
            speech += ' Стоит повторить: скажите «урок китайского».'
        return {'status': 'PASS', 'ok': quiz['ok'], 'total': n, 'done': True, 'speech': speech}
    _save(state, QUIZ, quiz)
    return {'status': 'PASS', 'ok': quiz['ok'], 'done': False, 'speech': verdict + ' ' + _question(quiz)}


def quiz_stop(state):
    quiz = _load(state, QUIZ, None)
    try:
        (Path(state) / QUIZ).unlink()
    except OSError:
        pass
    if not quiz:
        return {'status': 'PASS', 'speech': 'Проверка и так не активна.'}
    return {'status': 'PASS', 'speech': 'Закончили проверку: %d из %d верно.' % (quiz['ok'], len(quiz['words']))}


# ---- tone drill: JARVIS voices a word, the user repeats it, the pitch contour is checked ----

TONE_RU = {0: 'нейтральный короткий', 1: 'первый (высокий ровный)', 2: 'второй (восходящий)',
           3: 'третий (вниз и снова вверх)', 4: 'четвёртый (падающий)'}


def _f0_track(x, rate):
    """Pitch per 30 ms frame (10 ms hop) by autocorrelation over 60..400 Hz, plus a voicing mask."""
    import numpy as np
    fl, hop = int(rate * 0.03), int(rate * 0.01)
    if len(x) < fl:
        return np.full(0, np.nan), np.zeros(0, dtype=bool)
    n = 1 + (len(x) - fl) // hop
    f0 = np.full(n, np.nan)
    energy = np.zeros(n)
    lo, hi = int(rate / 400), int(rate / 60)
    for i in range(n):
        frame = x[i * hop:i * hop + fl].astype(np.float64)
        energy[i] = np.sqrt(np.mean(frame * frame))
        frame = frame - frame.mean()
        ac = np.correlate(frame, frame, 'full')[fl - 1:]
        if ac[0] <= 1e-9:
            continue
        seg = ac[lo:hi]
        lag = lo + int(np.argmax(seg))
        if seg[lag - lo] > 0.35 * ac[0]:
            f0[i] = rate / lag
    voiced = (energy > max(0.015, energy.max() * 0.15)) & ~np.isnan(f0)
    return f0, voiced


def _syllables(f0, voiced):
    """Voiced runs = syllables: gaps under 0.12 s are merged, runs under 80 ms dropped."""
    import numpy as np
    idx = np.where(voiced)[0]
    if not len(idx):
        return []
    groups = [[idx[0]]]
    for k in idx[1:]:
        if k - groups[-1][-1] <= 12:
            groups[-1].append(k)
        else:
            groups.append([k])
    return [g for g in groups if len(g) >= 8]


def _tone_of(track, center):
    """One syllable's f0 against the speaker's middle pitch -> tone 1..4 (0 = short neutral)."""
    import numpy as np
    if len(track) < 5:
        return 0
    st = 12 * np.log2(track / center)  # semitones vs the speaker's middle pitch
    k = max(2, len(st) // 4)
    head, tail = float(st[:k].mean()), float(st[-k:].mean())
    low = int(np.argmin(st))
    if head - st[low] > 1.2 and st[-1] - st[low] > 0.8 and 0.15 < low / len(st) < 0.75:
        return 3  # dips down and comes back up
    if tail - head > 1.2:
        return 2
    if head - tail > 1.5:
        return 4
    if len(track) < 14 and abs(st.mean()) < 1.0:
        return 0  # short, flat, near the middle: a neutral syllable
    return 1 if st.mean() > -0.5 else 3  # high flat = tone 1; low flat = the spoken "half-third"


def analyze_tones(audio, rate=16000):
    """A recorded word (float mono) -> detected tone per syllable; [] = no speech heard."""
    import numpy as np
    x = np.asarray(audio, dtype=np.float64).ravel()
    if len(x) < rate * 0.08:
        return []
    f0, voiced = _f0_track(x, rate)
    if not voiced.any():
        return []
    center = float(np.median(f0[voiced]))
    return [_tone_of(f0[g], center) for g in _syllables(f0, voiced)]


def _echo_feedback(word, want, got):
    """Per-syllable verdicts -> (speech, True/False); (…, None) = not heard, not a mistake."""
    if not got:
        return 'Не расслышал — повторите громче: [[zh:%s]].' % word['hanzi'], None
    syls = plain(word['pinyin']).split()
    if len(got) != len(want):
        return ('Слышу слогов: %d, а в слове их %d. Скажите по слогам: %s.' %
                (len(got), len(want), ' - '.join(syls))), False
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got))
           if not (w == g or (w == 0 and g in (0, 1)))]  # a neutral tone: any short flat is fine
    if not bad:
        return 'Отлично: все тоны верные!', True
    parts = ['слог «%s»: нужен %s тон, у вас %s' % (syls[i], TONE_RU[w], TONE_RU[g]) for i, w, g in bad]
    return 'Почти. ' + '; '.join(parts) + '.', False


def echo_active(state):
    return (Path(state) / ECHO).is_file()


def _echo_prompt(e):
    w = WORDS[e['words'][e['i']]]
    return 'Повторите: [[zh:%s]], %s — «%s».' % (w['hanzi'], plain(w['pinyin']), w['russian'])


def echo_start(state, count=3):
    """Tone drill: the weakest learned words, one at a time («стоп» ends it)."""
    p = _progress(state)
    if len(p['seen']) < 3:
        raise Denied('Сначала скажите «урок китайского» — выучим первые слова')
    ranked = sorted(p['seen'], key=lambda i: (p['stats'].get(str(i), {}).get('ok', 0)
                                              - p['stats'].get(str(i), {}).get('no', 0),
                                              p['stats'].get(str(i), {}).get('last', 0)))
    e = {'words': ranked[:count], 'i': 0, 'ok': 0, 'tries': 0}
    _save(state, ECHO, e)
    return {'status': 'PASS', 'total': len(e['words']),
            'speech': 'Тренировка произношения. Скажите «Эй, Джарвис» и повторите слово — я проверю тоны. '
                      'Чтобы закончить, скажите «стоп». ' + _echo_prompt(e)}


def echo_stop(state):
    e = _load(state, ECHO, None)
    try:
        (Path(state) / ECHO).unlink()
    except OSError:
        pass
    if not e:
        return {'status': 'PASS', 'speech': 'Тренировка произношения и так не активна.'}
    return {'status': 'PASS', 'ok': e['ok'], 'total': len(e['words']),
            'speech': 'Тренировка окончена: чисто звучат %d из %d слов.' % (e['ok'], len(e['words']))}


def echo_note(state):
    """A typed phrase while the drill runs (e.g. from the phone): the drill needs the Mac's mic."""
    return {'status': 'PASS', 'speech': 'Идёт тренировка произношения: повторите слово вслух у компьютера '
                                        'или скажите «стоп».'}


def echo_claims(state, text):
    """True while the drill is on and the phrase is not a stop word — the RECORDING is the answer."""
    return echo_active(state) and not STOP_QUIZ.match((text or '').strip().lower().strip(' .!?'))


def echo_check(state, audio, rate=16000, analyze=None):
    """The user's recorded attempt at the current word: compare the tone contour with the model."""
    e = _load(state, ECHO, None)
    if not e:
        raise Denied('Тренировка не активна: скажите «потренируем произношение»')
    w = WORDS[e['words'][e['i']]]
    got = (analyze or analyze_tones)(audio, rate)
    verdict, good = _echo_feedback(w, tones_of(w['pinyin']), got)
    if good is None:
        return {'status': 'PASS', 'speech': verdict}
    p = _progress(state)
    st = p['stats'].setdefault(str(e['words'][e['i']]), {'ok': 0, 'no': 0, 'last': 0})
    key = 'pron_ok' if good else 'pron_no'
    st[key] = st.get(key, 0) + 1
    st['last'] = time.time()
    _save(state, PROGRESS, p)
    e['tries'] = 0 if good else e.get('tries', 0) + 1
    e['ok'] += 1 if good else 0
    if good or e['tries'] >= 2:  # two misses: move on, the weak word will return via the ranking
        e['i'] += 1
        if e['i'] >= len(e['words']):
            try:
                (Path(state) / ECHO).unlink()
            except OSError:
                pass
            return {'status': 'PASS', 'ok': e['ok'], 'total': len(e['words']), 'done': True,
                    'speech': '%s Тренировка окончена: чисто звучат %d из %d слов.' % (verdict, e['ok'],
                                                                                       len(e['words']))}
        more = ('Следующее слово. ' if good else 'Пока оставим его. ') + _echo_prompt(e)
        _save(state, ECHO, e)
        return {'status': 'PASS', 'ok': e['ok'], 'done': False, 'speech': '%s %s' % (verdict, more)}
    _save(state, ECHO, e)
    return {'status': 'PASS', 'ok': e['ok'], 'done': False,
            'speech': '%s Послушайте ещё раз и повторите: [[zh:%s]].' % (verdict, w['hanzi'])}


DIALOGUE_SYSTEM = (
    'Ты — терпеливый учитель китайского языка для абсолютного новичка (уровень HSK1). '
    'Веди короткий учебный диалог. Отвечай СТРОГО двумя строками:\n'
    'ZH: <одна простая китайская фраза из 2-6 слов, продолжающая диалог>\n'
    'RU: <перевод этой фразы на русский; если в реплике ученика была ошибка или он ответил не по теме, '
    'добавь мягкую поправку одним коротким предложением>\n'
    'Используй только простейшую лексику HSK1. Если ученик пишет по-русски — мягко верни его к китайскому, '
    'подсказав нужное слово.')
DIALOGUE_GREETING = ('Начинаем разговорную практику. [[zh:你好！]] Здравствуйте! '
                     'Спросите меня: [[zh:你好吗？]] — как дела? Чтобы закончить, скажите «закончи диалог».')


def _parse_dialogue(raw):
    zh = re.search(r'ZH:\s*(.+)', raw or '')
    ru = re.search(r'RU:\s*(.+)', raw or '', re.S)
    if not zh or not ru:
        raise ValueError('no ZH/RU lines')
    hanzi = ' '.join(re.findall(r'[一-鿿。？！，、]+', zh.group(1))).strip(' ，、')
    if not hanzi:
        raise ValueError('no hanzi in ZH line')
    return hanzi[:80], ' '.join(ru.group(1).split())[:300]


def dialogue(state, text='', chat=None):
    """One dialogue turn. text='' starts the mode, 'stop' ends it; the rest goes to the local LLM."""
    d = _load(state, DIALOGUE, {'on': False, 'history': []})
    if text == 'stop':
        if not d.get('on'):
            return {'status': 'PASS', 'speech': 'Диалог и так не активен.'}
        _save(state, DIALOGUE, {'on': False, 'history': []})
        return {'status': 'PASS', 'speech': 'Диалог окончен. [[zh:再见！]] До свидания!'}
    if not text:
        if d.get('on'):
            return {'status': 'PASS', 'speech': 'Мы уже говорим по-китайски. Ваша реплика?'}
        _save(state, DIALOGUE, {'on': True, 'history': []})
        return {'status': 'PASS', 'speech': DIALOGUE_GREETING}
    if not d.get('on'):
        raise Denied('Сначала скажите «давай поговорим по-китайски»')
    if chat is None:
        from .llm_planner import _ollama as chat
    messages = [{'role': 'system', 'content': DIALOGUE_SYSTEM}] + d.get('history', [])[-8:] + \
        [{'role': 'user', 'content': text}]
    try:
        raw = chat(messages, timeout=90)
        hanzi, ru = _parse_dialogue(raw)
    except (OSError, ValueError, KeyError) as exc:
        raise Denied('Учитель не ответил (%s). Повторите реплику.' % type(exc).__name__) from None
    d['history'] = (d.get('history', []) + [{'role': 'user', 'content': text},
                                            {'role': 'assistant', 'content': raw}])[-8:]
    _save(state, DIALOGUE, d)
    return {'status': 'PASS', 'speech': '[[zh:%s]] %s' % (hanzi, ru), 'text': '%s — %s' % (hanzi, ru)}


def progress(state):
    """How far the student is: words seen, quiz accuracy."""
    p = _progress(state)
    ok = sum(s.get('ok', 0) for s in p['stats'].values())
    no = sum(s.get('no', 0) for s in p['stats'].values())
    acc = ' — проверок ещё не было.' if not ok + no else ' Точность в проверках: %d%%.' % round(100 * ok / (ok + no))
    done = len(p['seen'])
    return {'status': 'PASS', 'learned': done, 'total': len(WORDS), 'ok': ok, 'no': no,
            'speech': 'Выучено слов: %d из %d.%s%s' % (
                done, len(WORDS), acc,
                ' Скажите «урок китайского», чтобы продолжить.' if done < len(WORDS)
                else ' Весь базовый курс пройден — скажите «урок китайского» для повторения.')}


STOP_QUIZ = re.compile(r'^(?:закончи|заверши|хватит)(?:\s+(?:квиз|тест|викторин\w*))?$|^стоп$')
STOP_DIALOGUE = re.compile(r'^(?:закончи|заверши)\s*(?:диалог|разговор|практик\w*)$|^хватит\s+по-?китайски$')


def route(state, text):
    """The next phrase is a quiz ANSWER, a drill note or a dialogue line while the mode is active.

    Returns (task, args) for the router, or None when no Chinese mode is pending —
    the phrase then goes through the normal planner. A stop phrase closes the mode.
    """
    t = (text or '').strip()
    low = t.lower().strip(' .!?')
    if not low:
        return None
    if (Path(state) / ECHO).is_file():
        return ('zh-echo', {'action': 'stop'}) if STOP_QUIZ.match(low) else ('zh-echo', {'action': 'note'})
    if (Path(state) / QUIZ).is_file():
        return ('zh-quiz', {'action': 'stop'}) if STOP_QUIZ.match(low) else ('zh-answer', {'text': t[:200]})
    d = _load(state, DIALOGUE, {})
    if d.get('on'):
        return ('zh-dialogue', {'text': 'stop'}) if STOP_DIALOGUE.match(low) else ('zh-dialogue', {'text': t[:300]})
    return None


ZH_VOICES = ('Tingting', 'Mei-Jia', 'Sinji')  # built-in macOS Chinese voices


def zh_audio(text, run=subprocess.run):
    """Hanzi -> WAV bytes via the macOS Chinese voice (say + afconvert). Raises OSError when unavailable."""
    if not platforms.IS_MACOS:
        raise OSError('Chinese voice is macOS-only')
    text = str(text).strip()[:80]
    if not text:
        raise OSError('empty hanzi')
    tmp = Path(tempfile.mkdtemp(prefix='jarvis-zh-'))
    aiff, wav = tmp / 'zh.aiff', tmp / 'zh.wav'
    try:
        for voice in ZH_VOICES:
            out = run(['say', '-v', voice, '-o', str(aiff), text],
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if getattr(out, 'returncode', 1) == 0 and aiff.is_file():
                break
        else:
            raise OSError('no Chinese voice: Настройки → Специальные возможности → Проговаривание')
        out = run(['afconvert', '-f', 'WAVE', '-d', 'LEI16', str(aiff), str(wav)],
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if getattr(out, 'returncode', 1) != 0 or not wav.is_file():
            raise OSError('afconvert failed')
        return wav.read_bytes()
    finally:
        aiff.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
        try:
            tmp.rmdir()
        except OSError:
            pass
