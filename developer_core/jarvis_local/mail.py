"""Mail.app duty officer: an audible digest of unread mail — senders and subjects only.

Bodies are never read, nothing is marked as read, archived or deleted; macOS only (AppleScript).
Newsletters and notifications are recognised by the sender's address (no-reply, newsletter, promo…)
so the digest puts real people's letters first. macOS asks for Mail automation access once.
"""
from __future__ import annotations
import re
from . import platforms
from .mac_apps import _run
from .session import Denied

LIMIT = 10
SCRIPT = '''set total to 0
set out to ""
tell application "Mail"
    try
        set msgs to (messages of inbox whose read status is false)
        set total to count of msgs
        set n to total
        if n > %d then set n to %d
        repeat with i from 1 to n
            set m to item i of msgs
            try
                set out to out & (subject of m) & "|" & (sender of m) & linefeed
            end try
        end repeat
    end try
end tell
return (total as string) & linefeed & out''' % (LIMIT, LIMIT)

BULK = re.compile(r'no[-_]?reply|noreply|newsletter|news@|promo|marketing|rassyl|рассылк|notify|notification|'
                  r'donotreply|mailer-daemon', re.I)


def parse(out):
    """AppleScript output -> (total unread, [{subject, sender, bulk}])."""
    lines = [l for l in (out or '').splitlines() if l.strip()]
    total = 0
    if lines and lines[0].strip().isdigit():
        total = int(lines.pop(0))
    items = []
    for line in lines:
        subject, _, sender = line.partition('|')
        subject, sender = subject.strip()[:120], sender.strip()[:160]
        if subject or sender:
            items.append({'subject': subject or '(без темы)', 'sender': sender, 'bulk': bool(BULK.search(sender))})
    return total, items


def digest(run=_run):
    """Unread digest: {'unread', 'items', 'speech'}. Read-only: Mail is only asked, never changed."""
    if not platforms.IS_MACOS:
        raise Denied('Почта работает только на Mac')
    out = run(SCRIPT, timeout=25)
    if out is None or out.returncode:
        raise Denied('Почта не ответила: разрешите доступ — Настройки → Конфиденциальность → Автоматизация → Mail')
    total, items = parse(out.stdout)
    if not total:
        return {'status': 'PASS', 'unread': 0, 'items': [], 'speech': 'Непрочитанных писем нет.'}
    personal = [i for i in items if not i['bulk']]
    bulk = len([i for i in items if i['bulk']])
    speech = 'Непрочитанных: %d.' % total
    if personal:
        speech += ' Важные: ' + '; '.join('%s — «%s»' % (i['sender'].split('<')[0].strip() or i['sender'],
                                                       i['subject']) for i in personal[:3]) + '.'
    if bulk:
        speech += ' Рассылок и уведомлений: %d.' % (bulk + max(0, total - len(items)))
    return {'status': 'PASS', 'unread': total, 'items': items, 'speech': speech}
