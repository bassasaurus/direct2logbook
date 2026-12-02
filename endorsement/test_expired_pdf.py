from copy import deepcopy
from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pdfplumber
from django.test import SimpleTestCase
from .endorsement_pdf import endorsement_pdf


def sample_endorsement(expires='2026-11-01', body=None):
    document = {'kind':'A06','pilot_name':'Sample Pilot - TEST ONLY','completed_date':'2026-08-03','instructor_name':'Sample Instructor - TEST ONLY',
                'instructor_certificate':'0000000CFI','instructor_date_type':'RE','instructor_end_date':'2027-08-31',
                'details':{'issuer_role':'flight_instructor'},'reference':'FAA AC 61-65K A.6'}
    if expires:
        document['authorization_expires'] = expires
    payload = {'document':document,'body':body or 'I certify that Sample Pilot - TEST ONLY has received the required training to qualify for solo flying in a C172. SAMPLE ONLY - NOT A VALID ENDORSEMENT.',
               'strokes':[[[.1,.6],[.25,.2],[.4,.7],[.6,.3],[.8,.5]]], 'aspect_ratio':3,
               'signed_at':'2026-08-03T18:00:00+00:00'}
    return SimpleNamespace(signed_data=payload,kind=document['kind'],lesson_number=None,flight_number=None,pk=None,flight_index=None,fingerprint='a'*64,is_sample=True)


class ExpiredEndorsementPDFTests(SimpleTestCase):
    def render(self, item):
        with patch('endorsement.endorsement_pdf.timezone.localdate',return_value=date(2026,11,29)):
            return endorsement_pdf(item)

    def test_signed_expired_and_void_copies_share_the_same_landscape_orientation(self):
        from django.utils import timezone
        for state in ('signed', 'expired', 'void'):
            item = sample_endorsement('2026-12-29' if state == 'signed' else '2026-11-01')
            if state == 'void':
                item.invalidation = SimpleNamespace(source='instructor_void', reason='Withdrawn', created_at=timezone.now())
            with self.subTest(state=state), pdfplumber.open(BytesIO(self.render(item))) as pdf:
                self.assertEqual(len(pdf.pages), 1)
                for page in pdf.pages:
                    self.assertEqual((page.width, page.height), (396, 306))
                    self.assertEqual(page.rotation, 0)

    def test_filename_uses_endorsement_title_and_status(self):
        from .endorsement_pdf import endorsement_pdf_filename
        from .catalog import display_label
        from django.utils import timezone
        with patch('endorsement.expiry.timezone.localdate',return_value=date(2026,11,29)):
            item = sample_endorsement('2027-01-01')
            self.assertEqual(endorsement_pdf_filename(item), display_label('A06')+' - Sample Pilot - TEST ONLY - Signed.pdf')
            item = sample_endorsement()
            self.assertEqual(endorsement_pdf_filename(item), display_label('A06')+' - Sample Pilot - TEST ONLY - EXPIRED.pdf')
            item.invalidation = SimpleNamespace(source='instructor_void',reason='Test',created_at=timezone.now())
            self.assertEqual(endorsement_pdf_filename(item), display_label('A06')+' - Sample Pilot - TEST ONLY - VOID.pdf')
            with patch('endorsement.record_names.display_label',return_value='../Unsafe/Name\r\n'):
                name = endorsement_pdf_filename(item)
                self.assertNotIn('/',name);self.assertNotIn('\r',name);self.assertNotIn('\n',name)

    def test_sha256_aligns_with_the_left_edge_of_the_signature(self):
        with pdfplumber.open(BytesIO(self.render(sample_endorsement()))) as pdf:
            page = pdf.pages[0]
            sha = next(word for word in page.extract_words() if word['text'] == 'SHA-256:')
            self.assertAlmostEqual(sha['x0'], page.images[0]['x0'], places=2)

    def test_expired_authorization_overlays_red_diagonal_text_without_changing_payload(self):
        item=sample_endorsement();original=deepcopy(item.signed_data)
        content=self.render(item)
        with pdfplumber.open(BytesIO(content)) as pdf:
            watermark=[char for char in pdf.pages[0].chars if char['size']>40]
            self.assertEqual(''.join(char['text'] for char in watermark),'EXPIRED')
            self.assertTrue(all(char['non_stroking_color'][0]>.7 and char['non_stroking_color'][1]<.2 for char in watermark))
            first=watermark[0];last=watermark[-1]
            self.assertGreater(last['x0'],first['x0'])
            self.assertGreater(last['y0'],first['y0'])
            self.assertIn('Authorization Expired Nov 1, 2026',pdf.pages[0].extract_text())
        self.assertEqual(item.signed_data,original)

    def test_expiry_day_and_future_authorizations_have_no_watermark(self):
        for expires in ('2026-11-29','2026-11-30'):
            with self.subTest(expires=expires),pdfplumber.open(BytesIO(self.render(sample_endorsement(expires)))) as pdf:
                self.assertFalse([char for char in pdf.pages[0].chars if char['size']>40])

    def test_instructor_expiry_alone_does_not_expire_the_endorsement(self):
        item=sample_endorsement(None)
        item.signed_data['document']['instructor_end_date']='2020-01-31'
        with pdfplumber.open(BytesIO(self.render(item))) as pdf:
            self.assertFalse([char for char in pdf.pages[0].chars if char['size']>40])

    def test_watermark_is_present_on_every_page(self):
        item=sample_endorsement(body='Sample lesson information for visual pagination. '*500)
        with pdfplumber.open(BytesIO(self.render(item))) as pdf:
            self.assertGreater(len(pdf.pages),1)
            for page in pdf.pages:
                self.assertEqual(''.join(char['text'] for char in page.chars if char['size']>40),'EXPIRED')

    def test_void_overrides_expired_and_uses_quarter_letter_landscape_pages(self):
        from django.utils import timezone
        item=sample_endorsement()
        item.invalidation=SimpleNamespace(source='instructor_void',reason='TEST ONLY: withdrawn solo authorization',created_at=timezone.now())
        with pdfplumber.open(BytesIO(self.render(item))) as pdf:
            self.assertEqual(pdf.pages[0].width,396)
            self.assertEqual(pdf.pages[0].height,306)
            for page in pdf.pages:
                self.assertEqual(''.join(char['text'] for char in page.chars if char['size']>40),'VOID')


    def test_invalidated_overrides_expired_and_preserves_the_signed_payload(self):
        from django.utils import timezone
        for source in ('manual', 'flight_change'):
            item = sample_endorsement()
            original = deepcopy(item.signed_data)
            item.invalidation = SimpleNamespace(source=source, reason='Sample correction', created_at=timezone.now())
            with self.subTest(source=source), pdfplumber.open(BytesIO(self.render(item))) as pdf:
                for page in pdf.pages:
                    watermark = [char for char in page.chars if char['size'] > 40]
                    self.assertEqual(''.join(char['text'] for char in watermark), 'INVALID')
            self.assertEqual(item.signed_data, original)

    def test_title_separator_precedes_the_endorsement_wording(self):
        item=sample_endorsement(expires=None)
        with pdfplumber.open(BytesIO(self.render(item))) as pdf:
            page=pdf.pages[0]
            title_bottom=max(char['bottom'] for char in page.chars if char['fontname'].endswith('Bold') and char['size']==11)
            body_top=next(word['top'] for word in page.extract_words() if word['text']=='I')
            rules=[line for line in page.lines if line['x1']-line['x0']>300 and title_bottom < line['top'] < body_top]
            self.assertEqual(len(rules),1)
