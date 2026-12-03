"""Price and link watchers: «следи за билетами Москва-Пекин дешевле 30000».

The watch list is local JSON (<state>/watchers.json). A check round searches through the owner's
own SearXNG and only NOTIFIES (push / spoken) when a price at or below the target appears in the
snippets, or — without a target — when new top results appear. JARVIS never books, buys or
reserves anything: he watches and tells.
"""
from __future__ import annotations
import datetime
import json
import re
import secrets
import threading

MAX_WATCHES = 20
PRICE = re.compile(r'(\d[\d\s]{1,12})\s*(?:₽|руб(?:\.|л\w*)?)', re.I)


def lowest_price(text):
    """Smallest plausible price in a text (10 .. 100 000 000 ₽), else None."""
    vals = []
    for m in PRICE.finditer(text or ''):
        try:
            v = int(re.sub(r'\s', '', m.group(1)))
        except ValueError:
            continue
        if 10 <= v <= 10 ** 8:
            vals.append(v)
    return min(vals) if vals else None


def rub(amount):
    """28000 -> '28 000' (thin Russian grouping with plain spaces)."""
    return '{:,}'.format(int(amount)).replace(',', ' ')


class Watchers:
    def __init__(self, state_dir):
        self.path = state_dir / 'watchers.json'
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return [i for i in data if isinstance(i, dict) and i.get('query')] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def add(self, query, target=None):
        query = str(query or '').strip(' .,')
        if not 2 <= len(query) <= 200:
            raise ValueError('Запрос слежения: от 2 до 200 символов')
        if target in (None, 0, ''):
            target = None
        else:
            target = int(target)
            if not 1 <= target <= 10 ** 8:
                raise ValueError('Порог цены: от 1 до 100 миллионов')
        with self.lock:
            items = self._load()
            for i in items:
                if i['query'].lower() == query.lower():
                    i['target'] = target
                    i['notified'] = False
                    self._save(items)
                    return i
            if len(items) >= MAX_WATCHES:
                raise ValueError('Уже отслеживается %d запросов, сначала уберите лишние' % MAX_WATCHES)
            item = {'id': secrets.token_hex(4), 'query': query, 'target': target,
                    'created': datetime.datetime.now().astimezone().isoformat(), 'seen': [], 'notified': False}
            items.append(item)
            self._save(items)
            return item

    def remove(self, query):
        low = str(query or '').strip().lower()
        with self.lock:
            items = self._load()
            keep = [i for i in items if low and low not in i['query'].lower()] if low else []
            n = len(items) - len(keep)
            if n:
                self._save(keep)
            return n

    def items(self):
        return self._load()

    def mark(self, item_id, seen, notified):
        with self.lock:
            items = self._load()
            for i in items:
                if i['id'] == item_id:
                    i['seen'] = list(seen)[:10]
                    i['notified'] = bool(notified)
            self._save(items)


def check_all(state_dir, search=None, limit=6):
    """One check round over the watch list -> hits worth a notification. Marks everything checked."""
    if search is None:
        from .web_answer import search
    w = Watchers(state_dir)
    hits = []
    for item in w.items():
        try:
            results = search(item['query'])
        except Exception:
            continue  # offline / SearXNG down: this watch waits for the next round
        if not results:
            continue
        text = '\n'.join(str(r.get('title', '')) + ' ' + str(r.get('snippet', '')) for r in results[:limit])
        price = lowest_price(text)
        urls = [str(r.get('url', '')) for r in results[:3] if r.get('url')]
        target = item.get('target')
        notified = item.get('notified', False)
        if target:
            if price is not None and price <= target and not notified:
                hits.append({'id': item['id'], 'query': item['query'], 'price': price, 'url': urls[0] if urls else '',
                             'speech': '%s: нашёл за %s ₽, цель была %s ₽.' % (item['query'], rub(price), rub(target))})
                notified = True
            elif price is None or price > target:
                notified = False  # price went back up: the next drop notifies again
        else:
            new = [u for u in urls if u not in item.get('seen', [])]
            if item.get('seen') and new:
                hits.append({'id': item['id'], 'query': item['query'], 'price': price, 'url': new[0],
                             'speech': 'Новое по запросу «%s».' % item['query']})
        w.mark(item['id'], urls, notified)
    return hits
