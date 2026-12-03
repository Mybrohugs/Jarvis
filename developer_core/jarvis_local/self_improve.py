"""On-demand self-review: «предложи улучшения» / «чему тебе ещё научиться».

Reads the missed-commands journal (missed.py), asks the LOCAL model to cluster the phrases and draft
concrete new commands («фраза пользователя -> что делать»). A report only: nothing in JARVIS changes
by itself — a person reads the proposals and decides what to implement. Saved to
<state>/improve_report.json so the weekly self-review and the phone app can show it too.
"""
from __future__ import annotations
import datetime
import json
from .missed import MissedLog
from .session import Denied

PROMPT = ('Ты JARVIS, анализируешь журнал фраз, которые голосовой ассистент не понял. Сгруппируй их по смыслу '
          'и предложи до 5 конкретных новых команд в формате «фраза пользователя -> что ассистент должен делать». '
          'Только реалистичные предложения, без фантазий. Ответ по-русски, коротко, списком.')


def report(ws, chat=None, limit=50):
    items = MissedLog(ws).items(last=limit)
    if not items:
        return {'status': 'PASS', 'missed': 0,
                'speech': 'Непонятых команд нет — журнал промахов пуст.'}
    phrases = [i['text'] for i in reversed(items)]  # oldest first: clusters read naturally
    if chat is None:
        from .web_answer import _chat, _http
        chat = lambda system, user: _chat(system, user, _http)  # noqa: E731
    text = (chat(PROMPT, 'Фразы:\n' + '\n'.join('- ' + p for p in phrases)) or '').strip()
    if not text:
        raise Denied('Модель не смогла разобрать журнал')
    data = {'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'missed': len(items), 'report': text}
    (ws.state / 'improve_report.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    ws.journal.record('improve-report', 'PASS', missed=len(items), rollback=[])
    first = next((l.strip(' -•') for l in text.splitlines() if l.strip()), '')
    return {'status': 'PASS', 'missed': len(items), 'text': text,
            'speech': 'Разобрал непонятых команд: %d. Первое предложение: %s Полный отчёт сохранил.'
                      % (len(items), first[:150])}
