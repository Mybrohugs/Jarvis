"""Coding helper: «напиши скрипт, который …» and «объясни ошибку …».

Scripts are written by the local Ollama model (the request never leaves the Mac) into the WORKSPACE
scripts folder only — never into the user's folders, and they are never run: the owner reads and
launches them himself. A static guard refuses generated code with destructive calls. Explanations
are spoken answers over the same local model.
"""
from __future__ import annotations
import re
from .session import Denied

SYSTEM_CODE = ('Ты JARVIS, программист. Напиши скрипт на Python по описанию пользователя. Ответ — ТОЛЬКО код, '
               'без пояснений и markdown-ограждений. Скрипт должен быть безопасным: без удаления файлов, сети '
               'и системных вызовов, если об этом явно не просили.')
SYSTEM_EXPLAIN = ('Ты JARVIS, программист. Объясни по-русски, в 2-4 коротких предложениях, что значит ошибка или '
                  'код пользователя и как это исправить. Ответ произнесут вслух: без разметки и блоков кода.')
MAX_CODE = 20000
DANGER = re.compile(r'\brm\s+-rf|shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir|os\.system|subprocess|'
                    r'\beval\s*\(|\bexec\s*\(|shutil\.move|os\.rename', re.I)


def _chat(system, user):
    from .web_answer import _chat as chat, _http
    return chat(system, user, _http)


def _strip_md(code):
    m = re.search(r'```(?:python|py)?\s*(.*?)```', code or '', re.S)
    return (m.group(1) if m else (code or '')).strip()


class Coder:
    def __init__(self, ws, chat=None):
        self.ws, self.chat = ws, chat

    def write(self, spec, session):
        spec = str(spec or '').strip()
        if not 2 <= len(spec) <= 500:
            raise Denied('Опишите скрипт в 2–500 символов')
        approved = session.confirm({'task': 'code-write', 'spec': spec[:200],
                                    'sent_to': 'локальная модель Ollama', 'run': 'never'})
        raw = (self.chat or _chat)(SYSTEM_CODE, 'Описание: %s' % spec)
        code = _strip_md(raw)
        if len(code) < 10 or len(code) > MAX_CODE:
            raise Denied('Модель не смогла написать скрипт')
        if DANGER.search(code):
            raise Denied('В сгенерированном скрипте есть опасные вызовы (удаление/система), не сохраняю')
        folder = self.ws.root / 'scripts'
        folder.mkdir(exist_ok=True)
        n = len(list(folder.glob('script-*.py'))) + 1
        dst = folder / ('script-%02d.py' % n)
        with dst.open('x', encoding='utf-8') as f:  # 'x': never overwrites
            f.write('# Сгенерировано JARVIS по запросу: %s\n# Проверьте код перед запуском.\n\n%s\n'
                    % (spec.replace('\n', ' ')[:200], code))
        entry = self.ws.journal.record('code-write', 'PASS', file=dst.name, spec=spec[:120], rollback=[], **approved)
        return {'status': 'PASS', 'audit_id': entry['id'], 'path': str(dst), 'file': dst.name,
                'speech': 'Написал скрипт «%s» в папке scripts рабочей области. Проверьте его перед запуском — '
                          'сам я его не запускаю.' % dst.name}

    def explain(self, text):
        text = str(text or '').strip()
        if not 2 <= len(text) <= 2000:
            raise Denied('Пришлите текст ошибки или кода (до 2000 символов)')
        out = ((self.chat or _chat)(SYSTEM_EXPLAIN, text) or '').strip()
        if not out:
            raise Denied('Не смог объяснить')
        self.ws.journal.record('code-explain', 'PASS', chars=len(text), rollback=[])
        return {'status': 'PASS', 'text': out, 'speech': out}
