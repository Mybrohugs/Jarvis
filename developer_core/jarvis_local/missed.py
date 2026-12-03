"""Misunderstanding journal: phrases JARVIS could not turn into a plan.

Every 'unknown' from the planner (phone executor, local CLI) lands here as JSONL
{utc, text, reason, source}. The weekly self-review reads this file, clusters the
phrases and PROPOSES new rules/skills — a human approves before anything changes.
Recording must never break a reply: every failure is swallowed.
"""
from __future__ import annotations
import datetime
import json
import threading

MAX_TEXT = 500  # phone requests are <= 500 chars; keep the same bound
MAX_REASON = 200


class MissedLog:
    """Append-only JSONL of phrases the planner answered 'unknown' to."""

    def __init__(self, ws, keep=200):
        self.path = ws.state / 'missed_intents.jsonl'
        self.keep = keep

    _lock = threading.Lock()

    def add(self, text, reason='', source=''):
        text = str(text).strip()[:MAX_TEXT]
        if not text:
            return
        event = {'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 'text': text,
                 'reason': str(reason).strip()[:MAX_REASON],
                 'source': str(source).strip()[:40]}
        with self._lock:
            try:
                with self.path.open('a', encoding='utf-8') as f:
                    f.write(json.dumps(event, ensure_ascii=False) + '\n')
                if self.path.stat().st_size > 200_000:  # bound the file: keep the newest events
                    lines = self.path.read_text(encoding='utf-8').splitlines()[-self.keep:]
                    self.path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            except OSError:
                pass  # the journal must never break a reply

    def items(self, last=200):
        try:
            lines = self.path.read_text(encoding='utf-8').splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-last:]:
            try:
                e = json.loads(line)
                if isinstance(e.get('text'), str):
                    out.append({'utc': e.get('utc', ''), 'text': e['text'],
                                'reason': e.get('reason', ''), 'source': e.get('source', '')})
            except json.JSONDecodeError:
                continue
        return out[::-1]  # newest first

    def clear(self):
        """After a weekly review the processed phrases go away (the proposals live in the reply)."""
        with self._lock:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


def record(ws, text, plan):
    """One call from a planner consumer: log only real 'unknown' answers, never refusals."""
    if plan.get('intent') != 'unknown':
        return
    MissedLog(ws).add(text, plan.get('reason', ''), plan.get('source', ''))
