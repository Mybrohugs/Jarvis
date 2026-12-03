"""Named lists: "добавь молоко в список покупок", "что в списке дел", "удали молоко из покупок".

Lists are plain named item collections stored in <state>/lists.json. They never run anything:
an item is just text the user said. Lists spoken by name: покупки, дела, идеи, кино — or any
word the user gives («добавь "паспорт" в список документы»).
"""
from __future__ import annotations
import json
import re
import threading

MAX_LISTS = 30
MAX_ITEMS = 100
KNOWN = {'покупки': 'покупки', 'покупок': 'покупки', 'дела': 'дела', 'дел': 'дела', 'задачи': 'задачи',
         'задач': 'задачи', 'идеи': 'идеи', 'идей': 'идеи', 'кино': 'кино', 'фильмы': 'кино', 'фильмов': 'кино',
         'книги': 'книги', 'книг': 'книги'}
LIST_WORD = r'(?:спис\w+\s+)?([а-яёa-z]{2,30})'


def norm_list(word):
    """Spoken list name -> canonical key (known aliases folded, the rest kept as said)."""
    w = (word or '').strip().lower()
    return KNOWN.get(w, w)


class Lists:
    def __init__(self, state_dir):
        self.path = state_dir / 'lists.json'
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def add(self, name, item):
        item = (item or '').strip(' ,.!?')[:200]
        if not item:
            raise ValueError('Что добавить в список?')
        with self.lock:
            data = self._load()
            if name not in data and len(data) >= MAX_LISTS:
                raise ValueError('Слишком много списков')
            items = data.setdefault(name, [])
            if len(items) >= MAX_ITEMS:
                raise ValueError('Список «%s» переполнен' % name)
            if item.lower() in (i.lower() for i in items):
                return {'added': False, 'name': name, 'item': item}
            items.append(item)
            self._save(data)
            return {'added': True, 'name': name, 'item': item, 'count': len(items)}

    def show(self, name):
        return self._load().get(name, [])

    def names(self):
        return sorted(self._load())

    def remove(self, name, item):
        item = (item or '').strip().lower()
        with self.lock:
            data = self._load()
            items = data.get(name, [])
            keep = [i for i in items if item not in i.lower()]
            data[name] = keep
            self._save(data)
            return len(items) - len(keep)

    def clear(self, name):
        with self.lock:
            data = self._load()
            n = len(data.get(name, []))
            data[name] = []
            self._save(data)
            return n


ADD = re.compile(r'^(?:добавь|запиши|внеси|закинь)\s+(.+?)\s+(?:в\s+(?:список\s+)?|к\s+)' + LIST_WORD + r'$', re.I)
SHOW = re.compile(r'^(?:что\s+(?:у меня\s+)?в\s+списке|(?:покажи|назови|прочитай)\s+список)\s+' + LIST_WORD + r'$', re.I)
SHOW_BARE = re.compile(r'^(?:покажи|прочитай|что там)\s+([а-яёa-z]{2,30})$', re.I)  # known list names only
REMOVE = re.compile(r'^(?:удали|убери|вычеркни|сними)\s+(.+?)\s+из\s+(?:списка\s+)?' + LIST_WORD + r'$', re.I)
CLEAR = re.compile(r'^(?:очисти|отчисти)\s+список\s+' + LIST_WORD + r'$', re.I)


def parse(phrase):
    """Phrase -> {'op': add|show|remove|clear, 'list', 'item'} or None."""
    t = (phrase or '').strip().rstrip('.!?').strip()
    m = CLEAR.match(t)
    if m:
        return {'op': 'clear', 'list': norm_list(m.group(1))}
    m = REMOVE.match(t)
    if m:
        return {'op': 'remove', 'list': norm_list(m.group(2)), 'item': m.group(1).strip(' «»"')}
    m = ADD.match(t)
    if m:
        return {'op': 'add', 'list': norm_list(m.group(2)), 'item': m.group(1).strip(' «»"')}
    m = SHOW.match(t)
    if m:
        return {'op': 'show', 'list': norm_list(m.group(1))}
    m = SHOW_BARE.match(t)  # "покажи покупки": only a bare known list name, never a file or document
    if m and m.group(1).lower() in KNOWN:
        return {'op': 'show', 'list': norm_list(m.group(1))}
    return None
