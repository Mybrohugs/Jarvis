"""Smart scanner: classification, naming, the full inbox run with a fake OCR."""
import json
from pathlib import Path
import tempfile
import unittest
from developer_core.jarvis_local import intent
from developer_core.jarvis_local.explorer import Explorer
from developer_core.jarvis_local.money import Money
from developer_core.jarvis_local.phone_executor import speech_for, validate
from developer_core.jarvis_local.scan import Scanner, classify, title_of
from developer_core.jarvis_local.session import Denied, TrustedLocalSession
from developer_core.jarvis_local.workspace import Workspace

RECEIPT_TEXT = 'КАССОВЫЙ ЧЕК\nПродукты у дома\nМолоко 89.90\nХлеб 45.00\nИТОГ: 134.90\nСдача 0.00'
LETTER_TEXT = 'Договор аренды квартиры\nг. Москва\nСтороны договорились о нижеследующем'


def fake_ocr(text):
    def ocr(p, work):
        sub = work / p.stem
        sub.mkdir(parents=True, exist_ok=True)
        pdf = sub / 'out.pdf'
        pdf.write_bytes(b'%PDF-fake')
        return pdf, text
    return ocr


class ClassifyTests(unittest.TestCase):
    def test_receipt_with_amount(self):
        self.assertEqual(classify(RECEIPT_TEXT), ('чек', 134.90))

    def test_document(self):
        self.assertEqual(classify(LETTER_TEXT), ('документ', None))

    def test_title(self):
        self.assertEqual(title_of(LETTER_TEXT), 'Договор аренды квартиры')
        self.assertEqual(title_of(' \n \n'), '')


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.inbox = root / 'inbox'
        self.inbox.mkdir()
        self.docs = root / 'Documents'
        self.docs.mkdir()
        wsroot = root / 'ws'
        wsroot.mkdir()
        self.ws = Workspace(wsroot)
        self.session = TrustedLocalSession.for_tests(lambda summary, challenge: True)

    def scanner(self, ocr):
        return Scanner(self.ws, inbox=self.inbox, ocr=ocr,
                       explorer=Explorer(self.ws, roots={'Documents': self.docs}))

    def test_empty_inbox(self):
        out = self.scanner(fake_ocr('')).process(self.session)
        self.assertEqual(out['processed'], [])
        self.assertIn('нет', out['speech'])

    def test_receipt_lands_in_cheki_and_money(self):
        (self.inbox / 'photo1.jpg').write_bytes(b'jpg')
        out = self.scanner(fake_ocr(RECEIPT_TEXT)).process(self.session)
        self.assertEqual(len(out['processed']), 1)
        entry = out['processed'][0]
        self.assertEqual((entry['kind'], entry['amount']), ('чек', 134.90))
        dst = self.docs / 'JARVIS' / 'Чеки' / Path(entry['to']).name
        self.assertTrue(dst.is_file())
        self.assertTrue((self.inbox / 'photo1.jpg').is_file())  # the original stays
        total = Money(self.ws.state).total('all')
        self.assertEqual((total['total'], total['count']), (134.90, 1))

    def test_document_named_by_first_line(self):
        (self.inbox / 'scan.pdf').write_bytes(b'pdf')
        out = self.scanner(fake_ocr(LETTER_TEXT)).process(self.session)
        entry = out['processed'][0]
        self.assertEqual(entry['kind'], 'документ')
        self.assertTrue((self.docs / 'JARVIS' / 'Сканы' / 'Договор аренды квартиры.pdf').is_file())

    def test_ocr_failure_is_reported_not_fatal(self):
        (self.inbox / 'bad.jpg').write_bytes(b'x')

        def broken(p, work):
            raise Denied('OCRmyPDF не справился')
        out = self.scanner(broken).process(self.session)
        self.assertEqual(out['processed'], [])
        self.assertEqual(out['failed'], ['bad.jpg'])
        self.assertIn('Не получилось', out['speech'])

    def test_needs_approval(self):
        (self.inbox / 'photo.jpg').write_bytes(b'jpg')
        denied = TrustedLocalSession.for_tests(lambda summary, challenge: False)
        with self.assertRaises(Denied):
            self.scanner(fake_ocr(RECEIPT_TEXT)).process(denied)


class IntentTests(unittest.TestCase):
    def test_phrases(self):
        self.assertEqual(intent.understand('обработай сканы с телефона')['steps'],
                         [{'task': 'scan-inbox', 'args': {}}])
        self.assertEqual(intent.understand('разбери чеки')['steps'],
                         [{'task': 'scan-inbox', 'args': {}}])
        self.assertEqual(intent.scan_plan('какая погода'), [])

    def test_validate(self):
        self.assertEqual(validate({'task': 'scan-inbox', 'args': {}}), ('scan-inbox', {}))
        with self.assertRaises(Denied):
            validate({'task': 'scan-inbox', 'args': {'limit': 99}})

    def test_speech(self):
        self.assertEqual(speech_for('scan-inbox', {'speech': 'Обработал сканов: 1.'}), 'Обработал сканов: 1.')


if __name__ == '__main__':
    unittest.main()
