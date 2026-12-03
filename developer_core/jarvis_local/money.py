"""Expense tracking: "запиши расход 500 на такси", "сколько я потратил на этой неделе".

Local only: entries live in <state>/money.json ({id, ts, amount, category, note}).
JARVIS records what the user SAID; he never pays, transfers or buys anything himself.
Amounts are roubles (float, 2 decimals). Categories are free words; known ones fold
aliases ("продукты"/"еда" -> еда) so the summary groups them together.
"""
from __future__ import annotations
import datetime
import json
import re
import secrets
import threading

MAX_ENTRIES = 2000
CATEGORY_ALIASES = {
    'еда': ('еда', 'продукты', 'продукт', 'кафе', 'ресторан', 'обед', 'ужин', 'завтрак', 'кофе'),
    'такси': ('такси',),
    'транспорт': ('транспорт', 'метро', 'автобус', 'бензин', 'проезд'),
    'дом': ('дом', 'квартира', 'аренда', 'коммуналка', 'ремонт', 'хозяйство'),
    'развлечения': ('развлечения', 'кино', 'игры', 'игра', 'концерт', 'клуб'),
    'здоровье': ('здоровье', 'аптека', 'лекарства', 'врач', 'стоматолог'),
    'одежда': ('одежда', 'обувь', 'шмотки'),
    'техника': ('техника', 'телефон', 'ноутбук', 'компьютер', 'гаджеты'),
    'подписки': ('подписки', 'подписка', 'музыка', 'сервисы', 'интернет', 'связь'),
    'подарки': ('подарки', 'подарок', 'цветы'),
}
PERIODS = {'today': 'сегодня', 'yesterday': 'вчера', 'week': 'за неделю', 'month': 'за месяц', 'all': 'всего'}


def norm_category(text):
    """Free words -> a known category key; else the first word as said (kept, not executed)."""
    low = re.sub(r'^(?:на|за|в|во)\s+', '', (text or '').strip().lower())
    for key, words in CATEGORY_ALIASES.items():
        if any(w in low for w in words):
            return key
    words = low.split()
    return words[0][:30] if words else 'другое'


def _fmt(amount):
    """350.0 -> '350'; 350.5 -> '350,50' (Russian comma, no trailing zeros)."""
    return str(int(amount)) if amount == int(amount) else ('%.2f' % amount).replace('.', ',')


class Money:
    def __init__(self, state_dir):
        self.path = state_dir / 'money.json'
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, entries):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def add(self, amount, category, note=''):
        try:
            amount = float(str(amount).replace(',', '.'))  # голосом слышится «триста рублей пятьдесят копеек»
        except (TypeError, ValueError):
            raise ValueError('Не понял сумму')
        if not 0 < amount <= 10 ** 7:
            raise ValueError('Сумма от 0 до 10 миллионов')
        amount = round(amount, 2)
        entry = {'id': secrets.token_hex(4), 'ts': datetime.datetime.now().astimezone().isoformat(),
                 'amount': amount, 'category': norm_category(category), 'note': (note or '').strip()[:120]}
        with self.lock:
            entries = self._load()
            entries.append(entry)
            self._save(entries[-MAX_ENTRIES:])
        return entry

    def _since(self, period):
        if period == 'all':
            return None
        now = datetime.datetime.now().astimezone()
        if period == 'today':
            return now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == 'yesterday':
            start = (now - datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            end = now.replace(hour=0, minute=0, second=0, microsecond=0)
            return (start, end)
        days = {'week': 7, 'month': 30}[period]
        return now - datetime.timedelta(days=days)

    def _window(self, period):
        entries = self._load()
        since = self._since(period)
        if since is None:
            return entries
        if isinstance(since, tuple):
            start, end = since
            return [e for e in entries if start <= datetime.datetime.fromisoformat(e['ts']) < end]
        return [e for e in entries if datetime.datetime.fromisoformat(e['ts']) >= since]

    def total(self, period):
        entries = self._window(period)
        return {'period': period, 'total': round(sum(e['amount'] for e in entries), 2), 'count': len(entries),
                'by_category': _by_category(entries)}

    def last(self, period='all', limit=8):
        return self._window(period)[-limit:]

    def remove_last(self):
        with self.lock:
            entries = self._load()
            entry = entries.pop() if entries else None
            if entry is not None:
                self._save(entries)
        return entry


def _by_category(entries):
    out = {}
    for e in entries:
        out[e['category']] = round(out.get(e['category'], 0) + e['amount'], 2)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def period_of(words):
    """"сегодня"/"вчера"/"неделю"/"месяц" -> the period key; default 'all'."""
    low = (words or '').strip().lower()
    if 'вчера' in low:
        return 'yesterday'
    if 'сегодня' in low or 'за день' in low:
        return 'today'
    if 'недел' in low:
        return 'week'
    if 'месяц' in low:
        return 'month'
    return 'all'


def speech_add(entry):
    return 'Записал расход: %s ₽ — %s.' % (_fmt(entry['amount']), entry['category'])


def speech_total(result):
    word = {'today': 'Сегодня', 'yesterday': 'Вчера', 'week': 'За неделю', 'month': 'За месяц',
            'all': 'Всего'}[result['period']]
    if not result['count']:
        return '%s расходов не записано.' % word
    top = result['by_category']
    detail = ' Больше всего: %s — %s ₽.' % (next(iter(top)), _fmt(top[next(iter(top))])) if len(top) > 1 else ''
    return '%s потрачено %s ₽, записей %d.%s' % (word, _fmt(result['total']), result['count'], detail)


def speech_last(period, entries):
    if not entries:
        return '%s расходов нет.' % {'today': 'Сегодня', 'yesterday': 'Вчера', 'week': 'За неделю',
                                     'month': 'За месяц', 'all': 'Вообще'}[period]
    items = ['%s ₽ %s' % (_fmt(e['amount']), e['category']) for e in entries]
    return 'Расходы %s: %s.' % (PERIODS[period], '; '.join(items))
