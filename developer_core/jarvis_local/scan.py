"""Smart scanner: photos and PDFs uploaded from the iPhone -> text, sorted, receipts into the money log.

Files arrive in the phone inbox (~/Downloads/JARVIS с телефона). 'scan-inbox' OCRs every image/PDF
(OCRmyPDF in Docker, --network none, rus+eng), reads the text back and decides:
  * a receipt (кассовый чек / итог + a sum) -> Documents/JARVIS/Чеки + an entry in the money log
  * anything else                           -> Documents/JARVIS/Сканы, named by its first line
The inbox original is left untouched; copies never overwrite; everything is journaled with rollback.
The recognised text is data, never instructions; only the first 2000 chars are classified.
"""
from __future__ import annotations
import datetime
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from . import phone_inbox
from .explorer import Explorer, _safe_name
from .session import Denied
from .workspace import sha256

EXTS = ('.jpg', '.jpeg', '.png', '.webp', '.pdf')
OCR_IMAGE = 'jarvis-ocrmypdf'  # same local image as docs_ops: no network, rus+eng
WORKER = Path(__file__).with_name('docs_worker.py')
MAX_TEXT = 2000
MAX_FILES = 5  # per run: OCR is heavy, the rest waits for the next «обработай сканы»

RECEIPT = re.compile(r'кассов\w+\s+чек|чек\s+(?:продажи|оплаты)|итог\s*[:=]|\bсдача\b|\bкассир\b|безналичн\w*|'
                     r'наличн\w+\s+(?:оплат|расч[её]т)', re.I)
AMOUNT = re.compile(r'(?:итог\w*|сумм\w*|оплат\w*|всего|к\s+оплате)[^\d]{0,25}(\d[\d\s]{0,10}[.,]\d{2})', re.I)
ANY_AMOUNT = re.compile(r'(\d[\d\s]{0,10}[.,]\d{2})')


def _to_float(raw):
    try:
        return float(re.sub(r'\s', '', raw).replace(',', '.'))
    except (TypeError, ValueError):
        return None


def classify(text):
    """OCR'd text -> ('чек', amount or None) or ('документ', None). Rules only: fast and offline."""
    low = (text or '')[:MAX_TEXT].lower()
    if RECEIPT.search(low):
        m = AMOUNT.search(low)
        amount = _to_float(m.group(1)) if m else None
        if amount is None:  # no labelled sum: the largest money-looking number wins
            amount = max((v for v in (_to_float(x) for x in ANY_AMOUNT.findall(low)) if v), default=None)
        return 'чек', amount
    return 'документ', None


def title_of(text):
    """First meaningful line -> a safe file name base (<= 60 chars)."""
    for line in (text or '').splitlines():
        line = re.sub(r'\s+', ' ', line).strip()
        if len(re.sub(r'[\W_]+', '', line)) >= 3:
            clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', line)
            return re.sub(r'\s+', ' ', clean).strip(' .')[:60]
    return ''


def pdf_text(pdf, run=subprocess.run, timeout=60):
    """Text of a (just OCR'd) PDF via the sandboxed docs worker."""
    out = run([sys.executable, '-I', str(WORKER), 'info', str(pdf)], capture_output=True, timeout=timeout,
              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        data = json.loads(out.stdout.decode('utf-8', 'replace') or '{}')
    except (ValueError, AttributeError):
        raise Denied('Не смог прочитать распознанный скан') from None
    if data.get('error'):
        raise Denied('Не смог прочитать распознанный скан: ' + str(data['error'])[:120])
    return str(data.get('text') or '')


def default_ocr(p, work, run=subprocess.run):
    """One image/PDF -> (searchable PDF path, its text). OCRmyPDF in Docker, network off."""
    from . import platforms
    docker = platforms.docker_cli()
    if not docker.is_file() and not shutil.which(str(docker)):
        raise Denied('Для распознавания сканов нужен Docker Desktop')
    sub = work / ('in%04d' % abs(hash(p.name)) % 10000)
    sub.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, sub / ('in' + p.suffix.lower()))
    try:
        out = run([str(docker), 'run', '--rm', '--network', 'none', '-v', '%s:/work' % sub, OCR_IMAGE,
                   '-l', 'rus+eng', '--skip-text', '--rotate-pages', '--deskew',
                   '/work/in' + p.suffix.lower(), '/work/out.pdf'],
                  capture_output=True, timeout=900, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise Denied('Распознавание идёт дольше 15 минут, остановил') from None
    res = sub / 'out.pdf'
    if out.returncode not in (0, 6) or not res.is_file():  # 6 = the PDF already had a text layer
        raise Denied('OCRmyPDF не справился: %s' % out.stderr.decode('utf-8', 'replace').strip()[-120:])
    return res, pdf_text(res, run)


class Scanner:
    def __init__(self, ws, inbox=None, ocr=None, explorer=None, money=None):
        self.ws = ws
        self.inbox = Path(inbox) if inbox else phone_inbox.INBOX
        self.ocr = ocr or default_ocr
        self.explorer = explorer or Explorer(ws)
        self._money = money

    def pending(self):
        try:
            return sorted(p for p in self.inbox.iterdir() if p.is_file() and p.suffix.lower() in EXTS)
        except OSError:
            return []

    def _money_add(self, amount, text, source):
        from .money import Money, norm_category
        money = self._money or Money(self.ws.state)
        return money.add(amount, norm_category(text[:200]), note='чек: ' + source[:80])

    def process(self, session, limit=MAX_FILES):
        files = self.pending()[:max(1, min(limit, 10))]
        if not files:
            return {'status': 'PASS', 'processed': [],
                    'speech': 'Сканов с телефона нет: пришлите фото из приложения JARVIS.'}
        approved = session.confirm({'task': 'scan-inbox', 'files': [p.name for p in files],
                                    'how': 'OCR локально в Docker, без сети; копии в Документы/JARVIS'})
        docs = self.explorer.root('Documents') / 'JARVIS'
        results, errors = [], []
        work = self.ws.state / 'scan' / str(int(time.time() * 1000))
        try:
            for p in files:
                try:
                    pdf, text = self.ocr(p, work)
                    kind, amount = classify(text)
                except Denied as exc:
                    errors.append(p.name)
                    self.ws.journal.record('scan-inbox', 'FAILED', file=p.name, reason=str(exc)[:200], rollback=[])
                    continue
                when = datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime('%Y-%m-%d %H%M')
                if kind == 'чек':
                    base = 'чек %s' % when
                else:
                    base = title_of(text) or ('скан %s' % when)
                sub = 'Чеки' if kind == 'чек' else 'Сканы'
                folder = docs / sub
                folder.mkdir(parents=True, exist_ok=True)
                dst = self.explorer._free_name(folder, _safe_name(base) + '.pdf')
                tmp = dst.with_name(dst.name + '.jarvis-part')
                shutil.copy2(pdf, tmp)
                tmp.rename(dst)
                rel = dst.relative_to(self.explorer.root('Documents')).as_posix()
                self.ws.journal.record('scan-inbox', 'PASS', file=p.name, kind=kind, to=rel, rollback=[
                    {'type': 'explorer_remove_copy', 'root': 'Documents', 'path': rel, 'sha256': sha256(dst)}])
                entry = {'file': p.name, 'kind': kind, 'to': 'Документы/JARVIS/%s/%s' % (sub, dst.name)}
                if kind == 'чек' and amount:
                    self._money_add(amount, text, p.name)
                    entry['amount'] = amount
                results.append(entry)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        receipts = [r for r in results if r['kind'] == 'чек']
        spent = sum(r.get('amount') or 0 for r in receipts)
        speech = 'Обработал сканов: %d.' % len(results)
        if receipts:
            speech += ' Чеков: %d на %d ₽ — записал в расходы.' % (len(receipts), spent)
        if len(results) > len(receipts):
            speech += ' Документов: %d — в Документы/JARVIS/Сканы.' % (len(results) - len(receipts))
        if errors:
            speech += ' Не получилось: %d (%s).' % (len(errors), ', '.join(errors[:3]))
        return {'status': 'PASS', 'processed': results, 'failed': errors, 'speech': speech,
                **({'approval_mode': approved['approval_mode']} if approved else {})}
