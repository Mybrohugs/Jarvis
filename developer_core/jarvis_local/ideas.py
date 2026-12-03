"""Voice notepad: «запиши мысль …» — ideas land in local JSON and in Notes.app (iCloud -> iPhone).

The spoken phrase is already recognised text by the time it gets here; JARVIS only stores it,
never acts on it. Local store: <state>/ideas.json, capped at 500 entries.
"""
from __future__ import annotations
import datetime
import json
import secrets
import threading

MAX_IDEAS = 500


class Ideas:
    def __init__(self, state_dir):
        self.path = state_dir / 'ideas.json'
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return [i for i in data if isinstance(i, dict) and i.get('text')] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def add(self, text):
        text = str(text or '').strip()
        if not 1 <= len(text) <= 2000:
            raise ValueError('Мысль: от 1 до 2000 символов')
        idea = {'id': secrets.token_hex(4), 'ts': datetime.datetime.now().astimezone().isoformat(), 'text': text}
        with self.lock:
            self._save((self._load() + [idea])[-MAX_IDEAS:])
        return idea

    def last(self, n=5):
        return self._load()[-n:]


def add_everywhere(state_dir, text, notes=None):
    """Local JSON first (always works), then a copy in Notes.app (best effort, syncs to the iPhone)."""
    idea = Ideas(state_dir).add(text)
    if notes is None:
        from .mac_apps import notes_create as notes
    synced = False
    try:
        notes('💡 ' + idea['text'])
        synced = True
    except Exception:
        pass  # no Notes access (or not a Mac): the local copy is still there
    return idea, synced
