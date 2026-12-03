"""Feature 6: free Russian speech -> the same validated plan JSON, via an LLM.

Rules (intent.py) go first; an LLM is used only when they do not understand the phrase.
Brain order: Gemini API (smarter, free tier) -> DeepSeek API (paid backup, both leave the Mac) ->
local Ollama (offline fallback, nothing leaves the Mac). understand_smart(chat=...) forces one backend (tests).
CaMeL-lite guards:
  * the model sees ONLY the user's own words (never document/web/screen content);
  * validate_plan(): only known tasks, 1..8 steps;
  * provenance check: every string argument (path, text, host) must literally occur in the
    user's phrase, so the model cannot invent a file or smuggle text; numbers must be small.
The plan is executed by the same router with the same approvals.
"""
from __future__ import annotations
import http.client
import json
import re
from .intent import DANGEROUS, QUOTED, UNSUPPORTED, understand, validate_plan
from .session import Denied

MODEL = 'qwen3:8b'
TASK_HELP = '''Доступные задачи (task и args):
status {} — статус JARVIS; audit {} — журнал действий; doctor {} — самопроверка; briefing {} — сводка дня;
weather-now {"city": ""} — ТЕКУЩАЯ погода: город из фразы после «в/во» ("" — мой город); прогноз на завтра — web-answer;
search {"pattern": "*.xlsx" или "*слово*"} — поиск файлов;
file-plan {"entries": [{"op": "copy"|"move"|"rename", "src": путь, "dst": путь}]};
office-read {"path": путь .docx/.xlsx}; office-plan {"src","dst","op","payload"} (op: docx-append-paragraph {"text"},
xlsx-append-row {"cells": [...]}, xlsx-set-cell {"cell","value"}; dst = src с суффиксом -jarvis перед расширением);
browser-read {"url": "https://..."} — ТОЛЬКО адрес сайта, названный во фразе дословно; нет адреса — не используй;
notepad-open-if-needed {}; notepad-set-text {"text"};
media-status {}; media-power {"on": true|false}; media-volume {"level": 0..60} или {"delta": -10..10};
media-mute {"on": true|false}; media-bass {"level": 0..12} или {"delta": -6..6} — басы/сабвуфер;
media-ps5 {} — включить PlayStation (только приставку); media-scene {"name": "game"|"movie"|"night"} — сценарии;
web-answer {"question"} — ЛЮБОЙ вопрос (погода, новости, факты, советы, "расскажи про ..."): question дословно из фразы;
phone-queue {} — запросы, пришедшие с телефона; browser-selftest {} — проверить браузер;
browser-allow-host {"host"} — разрешить сайт; notepad-open {} — открыть блокнот;
windows-inspect {} — проверить тестовое окно; windows-invoke-test {} — нажать кнопку тестового окна;
rollback-last {} — отменить последнее действие.
mac-volume {"level": 0..100} или {"delta": -50..50} — громкость мака; mac-mute {"on": true|false} — звук мака;
mac-screenshot {} — скриншот экрана; mac-type {"text"} — напечатать текст в активном окне;
music-play {"query"} — включить музыку по названию: query дословно из фразы;
list-add {"name", "item"} — добавить пункт в список; list-show {"name"} — показать список ("" — все списки);
list-remove {"name", "item"} — убрать пункт; list-clear {"name"} — очистить список.
cal-events {"day": "today"|"tomorrow"} — события календаря мака; note-create {"text"} — заметка в Заметки;
mac-battery {} — заряд батареи; mac-wifi {"on": true|false} — Wi-Fi; mac-dark {"on": true|false} — тёмная тема;
translate {"text", "lang": "en"|"ru"} — перевести фразу; repeat-last {} — повторить мой последний ответ.
zh-lesson {} — урок китайского (новые слова); zh-quiz {} — проверь меня по китайскому;
zh-dialogue {} — начать разговорную практику по-китайски; zh-progress {} — мой прогресс в китайском;
zh-echo {} — тренировка произношения и тонов («потренируем произношение», «проверь мои тоны»).
scan-inbox {} — обработать сканы/чеки, присланные с телефона (OCR, раскладка по папкам);
watch-add {"query", "target": 0} — следить за ценой/темой (target 0 — без порога), query дословно из фразы;
watch-list {} — что отслеживается; watch-remove {"query"} — перестать следить; watch-check {} — проверить сейчас;
idea-add {"text"} — записать мысль дословно; idea-list {} — прочитать мысли;
mail-digest {} — обзор непрочитанной почты; code-write {"spec"} — написать скрипт по описанию (не запускается);
code-explain {"text"} — объяснить ошибку/код; improve-report {} — предложения по самоулучшению.'''
SYSTEM = ('Ты планировщик ассистента JARVIS. Переведи русскую фразу пользователя в JSON-план. '
          'Отвечай ТОЛЬКО JSON: {"intent":"plan","steps":[{"task":...,"args":{...}}]} или '
          '{"intent":"unknown","reason":"..."}. Используй только задачи из списка. Не выдумывай пути, файлы, '
          'тексты и сайты: бери их дословно из фразы. Вопросы (погода, новости, рецепты, советы, "что такое", '
          '"расскажи", "ты знаешь ...", "как приготовить ...") — это web-answer, а не отказ. '
          '«Что-то в интернете» без адреса сайта — тоже web-answer. '
          'Отказ (intent unknown) ТОЛЬКО для удаления, паролей, платежей и отправки сообщений.\n'
          + TASK_HELP)
# Few-shot examples: deliberately different from tests/data/jarvis_ru_commands.json (the eval set).
EXAMPLES = [
    ('как ты, всё работает?', {'intent': 'plan', 'steps': [{'task': 'doctor', 'args': {}}]}),
    ('что я делал сегодня?', {'intent': 'plan', 'steps': [{'task': 'audit', 'args': {}}]}),
    ('чуть громче сделай пожалуйста', {'intent': 'plan', 'steps': [{'task': 'media-volume', 'args': {'delta': 3}}]}),
    ('потише немного', {'intent': 'plan', 'steps': [{'task': 'media-volume', 'args': {'delta': -3}}]}),
    ('выруби звук на минутку', {'intent': 'plan', 'steps': [{'task': 'media-mute', 'args': {'on': True}}]}),
    ('погасите телик', {'intent': 'plan', 'steps': [{'task': 'media-power', 'args': {'on': False}}]}),
    ('давай сыграем в приставку', {'intent': 'plan', 'steps': [{'task': 'media-scene', 'args': {'name': 'game'}}]}),
    ('всё, я спать', {'intent': 'plan', 'steps': [{'task': 'media-scene', 'args': {'name': 'night'}}]}),
    ('глянь, какие есть таблицы xlsx', {'intent': 'plan', 'steps': [{'task': 'search', 'args': {'pattern': '*.xlsx'}}]}),
    ('продублируй файл docs/plan.docx', {'intent': 'plan', 'steps': [{'task': 'file-plan', 'args': {'entries': [
        {'op': 'copy', 'src': 'docs/plan.docx', 'dst': 'docs/plan-копия.docx'}]}}]}),
    ('допиши в docs/x.docx строчку «Срок — пятница»', {'intent': 'plan', 'steps': [{'task': 'office-plan', 'args': {
        'src': 'docs/x.docx', 'dst': 'docs/x-jarvis.docx', 'op': 'docx-append-paragraph',
        'payload': {'text': 'Срок — пятница'}}}]}),
    ('черкни в блокнот «позвонить врачу»', {'intent': 'plan', 'steps': [
        {'task': 'notepad-open-if-needed', 'args': {}}, {'task': 'notepad-set-text', 'args': {'text': 'позвонить врачу'}}]}),
    ('погода на завтра в питере', {'intent': 'plan', 'steps': [
        {'task': 'web-answer', 'args': {'question': 'погода на завтра в питере'}}]}),
    ('какая сейчас погода в москве', {'intent': 'plan', 'steps': [
        {'task': 'weather-now', 'args': {'city': 'москве'}}]}),
    ('сколько градусов за окном', {'intent': 'plan', 'steps': [
        {'task': 'weather-now', 'args': {'city': ''}}]}),
    ('расскажи про чёрные дыры', {'intent': 'plan', 'steps': [
        {'task': 'web-answer', 'args': {'question': 'расскажи про чёрные дыры'}}]}),
    ('ты знаешь рецепт сладкой колбасы?', {'intent': 'plan', 'steps': [
        {'task': 'web-answer', 'args': {'question': 'ты знаешь рецепт сладкой колбасы?'}}]}),
    ('сказки в интернете', {'intent': 'plan', 'steps': [
        {'task': 'web-answer', 'args': {'question': 'сказки в интернете'}}]}),
    ('включи что-нибудь из рока, например металлику', {'intent': 'plan', 'steps': [
        {'task': 'music-play', 'args': {'query': 'металлику'}}]}),
    ('добавь хлеб и сыр в список покупок', {'intent': 'plan', 'steps': [
        {'task': 'list-add', 'args': {'name': 'покупки', 'item': 'хлеб и сыр'}}]}),
    ('громкость мака на 30', {'intent': 'plan', 'steps': [{'task': 'mac-volume', 'args': {'level': 30}}]}),
    ('что у меня на экране сейчас', {'intent': 'plan', 'steps': [{'task': 'screen-describe', 'args': {}}]}),
    ('напечатай «забрать посылку завтра»', {'intent': 'plan', 'steps': [
        {'task': 'mac-type', 'args': {'text': 'забрать посылку завтра'}}]}),
    ('сотри все мои фотографии', {'intent': 'unknown', 'reason': 'удаление запрещено'}),
    ('какие планы на завтра', {'intent': 'plan', 'steps': [{'task': 'cal-events', 'args': {'day': 'tomorrow'}}]}),
    ('переведи на английский до встречи', {'intent': 'plan', 'steps': [
        {'task': 'translate', 'args': {'text': 'до встречи', 'lang': 'en'}}]}),
    ('выруби вайфай', {'intent': 'plan', 'steps': [{'task': 'mac-wifi', 'args': {'on': False}}]}),
    ('сколько осталось заряда', {'intent': 'plan', 'steps': [{'task': 'mac-battery', 'args': {}}]}),
    ('давай позанимаемся китайским языком', {'intent': 'plan', 'steps': [{'task': 'zh-lesson', 'args': {}}]}),
    ('устрой мне проверку по китайскому', {'intent': 'plan', 'steps': [{'task': 'zh-quiz', 'args': {}}]}),
    ('как продвигается мой китайский', {'intent': 'plan', 'steps': [{'task': 'zh-progress', 'args': {}}]}),
    ('потренируем произношение', {'intent': 'plan', 'steps': [{'task': 'zh-echo', 'args': {}}]}),
]
SCHEMA = {'type': 'object', 'properties': {
    'intent': {'type': 'string', 'enum': ['plan', 'unknown']},
    'reason': {'type': 'string'},
    'steps': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'task': {'type': 'string'}, 'args': {'type': 'object'}}, 'required': ['task', 'args']}}},
    'required': ['intent']}


def _ollama(messages, model=MODEL, timeout=60):
    c = http.client.HTTPConnection('127.0.0.1', 11434, timeout=timeout)
    try:
        # same keep_alive as web_answer: a request without it resets the model's VRAM lifetime to 5 min
        body = {'model': model, 'messages': messages, 'stream': False, 'format': SCHEMA, 'think': False,
                'keep_alive': '2h', 'options': {'temperature': 0, 'num_ctx': 4096}}
        c.request('POST', '/api/chat', body=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                  headers={'Content-Type': 'application/json'})
        r = c.getresponse()
        data = json.loads(r.read(2_000_000))
        if r.status != 200:
            raise OSError('ollama HTTP %d: %s' % (r.status, str(data)[:200]))
        return data['message']['content']
    finally:
        c.close()


GEMINI_MODELS = ('gemini-3.8-flash', 'gemini-3.5-flash')  # a used-up quota on the first moves to the next


def _gemini_post(path, body, key, timeout):
    """POST to the Gemini API. The planner's prompt (system + examples) needs 60 s, unlike the TTS's 20."""
    conn = http.client.HTTPSConnection('generativelanguage.googleapis.com', timeout=timeout)
    try:
        conn.request('POST', path, body=json.dumps(body).encode('utf-8'),
                     headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
        r = conn.getresponse()
        raw = r.read(4_000_001)
        if r.status != 200:
            try:
                msg = json.loads(raw).get('error', {}).get('message', '')
            except ValueError:
                msg = ''
            raise Denied('Gemini HTTP %d %s' % (r.status, msg[:160].replace(key, '***')))
        return json.loads(raw)
    except (OSError, http.client.HTTPException) as exc:
        raise Denied('Gemini unreachable: ' + type(exc).__name__) from None
    finally:
        conn.close()


def _gemini(messages, timeout=60, post=None, key=None):
    """Same chat contract as _ollama, through the Gemini API (free tier). The phrase text leaves the Mac."""
    if key is None:
        from .gemini_voice import KeyStore
        key = KeyStore().load()  # Denied when not configured -> understand_smart falls back to Ollama
    if post is None:
        post = lambda path, body, k: _gemini_post(path, body, k, timeout)  # noqa: E731
    system = '\n'.join(m['content'] for m in messages if m['role'] == 'system')
    contents = [{'role': 'model' if m['role'] == 'assistant' else 'user', 'parts': [{'text': m['content']}]}
                for m in messages if m['role'] != 'system']
    body = {'contents': contents,
            'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'}}
    if system:
        body['systemInstruction'] = {'parts': [{'text': system}]}
    last = None
    for model in GEMINI_MODELS:
        try:
            data = post('/v1beta/models/%s:generateContent' % model, body, key)
        except Denied as exc:
            last = exc
            if 'unreachable' in str(exc):
                raise  # offline: the next model would be just as unreachable
            continue  # quota / unknown model: try the next one
        parts = (data.get('candidates') or [{}])[0].get('content', {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise OSError('Gemini: empty answer')
        return text
    raise last or OSError('Gemini: no model answered')


DEEPSEEK_HOST = 'api.deepseek.com'
DEEPSEEK_MODEL = 'deepseek-chat'


def _deepseek_keys():
    from .gemini_voice import ROOT, KeyStore
    return KeyStore(ROOT, name='deepseek-key', label='JARVIS DeepSeek DEV', service='DeepSeek')


def _deepseek(messages, timeout=60, key=None):
    """OpenAI-compatible paid backup: DeepSeek chat completions. The phrase text leaves the Mac."""
    if key is None:
        key = _deepseek_keys().load()  # Denied when not configured -> the chain falls through to Ollama
    conn = http.client.HTTPSConnection(DEEPSEEK_HOST, timeout=timeout)
    try:
        body = {'model': DEEPSEEK_MODEL, 'messages': messages, 'temperature': 0, 'stream': False,
                'response_format': {'type': 'json_object'}}
        conn.request('POST', '/v1/chat/completions',
                     body=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                     headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        r = conn.getresponse()
        raw = r.read(4_000_001)
        if r.status != 200:
            try:
                msg = json.loads(raw).get('error', {}).get('message', '')
            except ValueError:
                msg = ''
            raise Denied('DeepSeek HTTP %d %s' % (r.status, msg[:160].replace(key, '***')))
        text = (json.loads(raw).get('choices') or [{}])[0].get('message', {}).get('content', '').strip()
        if not text:
            raise OSError('DeepSeek: empty answer')
        return text
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(exc, OSError) and 'empty answer' in str(exc):
            raise
        raise Denied('DeepSeek unreachable: ' + type(exc).__name__) from None
    finally:
        conn.close()


def _norm(s):
    s = re.sub(r'[«»"“”„]', '', s.lower().replace('ё', 'е'))
    return re.sub(r'\s+', ' ', s).strip()


def provenance_ok(plan, phrase):
    """Every string argument must come from the user's phrase (paths, texts, hosts); derived dst allowed."""
    said = _norm(phrase)
    problems = []

    def walk(value, key=''):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif isinstance(value, str):
            v = _norm(value)
            if key in ('op', 'name', 'cell', 'lang', 'day'):
                return  # enums / cell refs: checked by the task validators downstream
            for suffix in ('-jarvis.', '-копия.'):
                if key == 'dst' and suffix in v and v.replace(suffix, '.') in said:
                    return
            if key == 'url':
                host = re.sub(r'^https://', '', v).split('/')[0]
                if host and host in said:
                    return
            if key == 'pattern':
                core = v.strip('*.').strip()
                if not core or core in said:
                    return
            if v and v not in said:
                problems.append('%s=%r' % (key, value[:60]))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if abs(value) > 100:
                problems.append('%s=%r' % (key, value))
    for step in plan.get('steps', []):
        walk(step.get('args', {}))
    return problems


def llm_plan(phrase, chat=_ollama):
    # Independent second barrier: dangerous phrases never reach the model, whatever calls this.
    unquoted = re.sub(QUOTED, ' ', phrase)
    if DANGEROUS.search(unquoted) or UNSUPPORTED.search(unquoted):
        return {'intent': 'refused', 'steps': [], 'source': 'llm-guard',
                'reason': 'Удаление, платежи, пароли и отправка сообщений не выполняются.'}
    messages = [{'role': 'system', 'content': SYSTEM}]
    for said, plan_example in EXAMPLES:
        messages += [{'role': 'user', 'content': said},
                     {'role': 'assistant', 'content': json.dumps(plan_example, ensure_ascii=False)}]
    raw = chat(messages + [{'role': 'user', 'content': phrase}])
    plan = json.loads(raw)
    if plan.get('intent') != 'plan':
        return {'intent': 'unknown', 'steps': [], 'reason': 'LLM: ' + str(plan.get('reason', 'не понял'))[:200],
                'source': 'llm'}
    plan = {'intent': 'plan', 'steps': [{'task': s.get('task'), 'args': s.get('args') or {}} for s in plan.get('steps', [])]}
    try:
        validate_plan(plan)
    except ValueError as exc:
        return {'intent': 'refused', 'steps': [], 'source': 'llm', 'reason': 'Недопустимый план: ' + str(exc)}
    bad = provenance_ok(plan, phrase)
    if bad:
        return {'intent': 'refused', 'steps': [], 'source': 'llm',
                'reason': 'План ссылается на то, чего не было во фразе: ' + ', '.join(bad)}
    from .intent import describe
    plan['summary'] = describe(plan['steps'])
    plan['source'] = 'llm'
    return plan


def _safe_llm(phrase, chat, plan):
    """One LLM backend call with graceful degradation; plan is the rules-stage answer for the reason text."""
    try:
        return llm_plan(phrase, chat)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return {'intent': 'unknown', 'steps': [],
                'reason': plan.get('reason', '') + ' (LLM недоступна: %s)' % type(exc).__name__}


def understand_smart(phrase, chat=None):
    """Rules first (fast, exact); then Gemini, with the local Ollama model as the offline fallback.
    Refusals stay refusals. An explicit chat= forces a single backend (tests inject a fake LLM)."""
    plan = understand(phrase)
    if plan['intent'] in ('plan', 'refused'):
        plan.setdefault('source', 'rules')
        return plan
    if chat is not None:
        return _safe_llm(phrase, chat, plan)
    for backend, source in ((_gemini, 'llm-gemini'), (_deepseek, 'llm-deepseek')):
        try:
            plan = llm_plan(phrase, chat=backend)
            plan['source'] = source
            return plan
        except (OSError, ValueError, KeyError, json.JSONDecodeError, Denied):
            continue  # no key, offline or quota used up: the next backend takes over
    return _safe_llm(phrase, _ollama, plan)


if __name__ == '__main__':
    import getpass
    print(json.dumps(_deepseek_keys().save(getpass.getpass('DeepSeek API key (input hidden): '))))
