from contextlib import ExitStack
import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from reportlab.platypus import Paragraph

from pdf_output.pdf_generate_task import _build_pdf


def render_sample(first_name, last_name, capture=None, signature=None):
    """Real PDF renderer, synthetic rows, no database, email or storage access."""
    user = SimpleNamespace(pk=123, first_name=first_name, last_name=last_name)
    with ExitStack() as stack:
        for model in ('AllTotal', 'AircraftTotal', 'Regs', 'Power', 'Weight', 'AircraftAttributeTotal'):
            stack.enter_context(patch('pdf_output.pdf_generate_task.' + model + '.objects.filter', return_value=[]))
        signatures = stack.enter_context(patch('pdf_output.pdf_generate_task.Profile.objects.filter'))
        signatures.return_value.exists.return_value = signature is not None
        stack.enter_context(patch('pdf_output.pdf_generate_task.Profile.objects.get',
                                  return_value=SimpleNamespace(signature=signature, rendered_signature=signature)))
        flights = stack.enter_context(patch('pdf_output.pdf_generate_task.Flight.objects.filter'))
        rows = []
        for day in range(1, 4):
            rows.append(SimpleNamespace(date=datetime.date(2026, 10, day), aircraft_type='C172',
                registration='N1234', route='KJFK-KBOS', duration=1.2,
                night=0, instrument=0, landings_day=1, landings_night=0,
                simulated_instrument=0, simulator=0, pilot_in_command=True,
                approach_set=SimpleNamespace(all=lambda: []), holding_set=SimpleNamespace(all=lambda: [])))
        flights.return_value.order_by.return_value = rows
        if capture is not None:
            stack.enter_context(patch('pdf_output.pdf_generate_task.Paragraph', side_effect=capture))
        return _build_pdf(user)


class PDFRenderingSecurityTests(SimpleTestCase):
    def test_user_name_markup_is_rendered_as_literal_text(self):
        first = '<b>Alex</b>'
        last = "O'Neil & Co"
        paragraphs = []

        def capture(text, *args, **kwargs):
            paragraph = Paragraph(text, *args, **kwargs)
            paragraphs.append(paragraph)
            return paragraph

        result = render_sample(first, last, capture=capture)
        self.assertTrue(result.startswith(b'%PDF-'))
        self.assertEqual(paragraphs[0].getPlainText(), f'Logbook for {first} {last}')
        self.assertNotIn('<b>Alex</b>', paragraphs[0].text)

    def test_malformed_tags_and_entities_do_not_break_pdf_generation(self):
        for first, last in [('A <font color="red">', 'B &unknown;'), ('<&', '> &amp;')]:
            with self.subTest(first=first):
                result = render_sample(first, last)
                self.assertTrue(result.startswith(b'%PDF-'))
                self.assertIn(b'%%EOF', result[-30:])

    def test_normal_names_and_logbook_rows_still_build(self):
        result = render_sample('Alex', 'Pilot')
        self.assertTrue(result.startswith(b'%PDF-'))
        self.assertGreater(len(result), 2000)

    def test_page_numbers_are_below_right_aligned_branding_on_every_page(self):
        from io import BytesIO
        import pdfplumber
        with pdfplumber.open(BytesIO(render_sample('Alex', 'Pilot'))) as document:
            self.assertGreaterEqual(len(document.pages),2)
            for number,page in enumerate(document.pages,1):
                footer_numbers=[word for word in page.extract_words()
                                if word['text']==str(number) and word['top']>page.height-45]
                self.assertEqual(len(footer_numbers),1)
                branding=[word for word in page.extract_words() if word['text']=='Direct2Logbook.com' and word['top']>page.height-45]
                self.assertEqual(len(branding),1)
                self.assertAlmostEqual(footer_numbers[0]['x1'],page.width-30,places=1)
                self.assertAlmostEqual(branding[0]['x1'],footer_numbers[0]['x1'],places=1)
                self.assertGreater(footer_numbers[0]['top'],branding[0]['bottom'])

    def test_png_signature_is_embedded_by_the_upgraded_renderer(self):
        import base64
        from io import BytesIO
        from PIL import Image
        from reportlab.pdfgen.canvas import Canvas

        image = BytesIO()
        Image.new('RGB', (10, 10), color='white').save(image, format='PNG')
        signature = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode('ascii')
        draw_image = Canvas.drawImage
        calls = []

        def capture(canvas, *args, **kwargs):
            calls.append(args)
            return draw_image(canvas, *args, **kwargs)

        with patch.object(Canvas, 'drawImage', autospec=True, side_effect=capture):
            result = render_sample('Alex', 'Pilot', signature=signature)
        self.assertTrue(result.startswith(b'%PDF-'))
        self.assertGreaterEqual(len(calls), 2)

    def test_footer_prints_pilot_name_and_exact_signature_image_hash(self):
        import base64
        import hashlib
        from io import BytesIO
        from PIL import Image
        import pdfplumber
        image = BytesIO()
        Image.new('RGB', (10, 10), color='white').save(image, format='PNG')
        signature = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode('ascii')
        pdf = render_sample('Alex', 'Pilot', signature=signature)
        expected = hashlib.sha256(image.getvalue()).hexdigest()
        with pdfplumber.open(BytesIO(pdf)) as document:
            signed_pages = [page for page in document.pages if 'I certify' in (page.extract_text() or '')]
            self.assertTrue(signed_pages)
            for page in signed_pages:
                text = page.extract_text()
                self.assertIn('Alex Pilot', text)
                self.assertIn('Signature Hash (SHA-256): ' + expected, text)

    def test_missing_signature_does_not_claim_a_signature_hash(self):
        from io import BytesIO
        import pdfplumber
        with pdfplumber.open(BytesIO(render_sample('Alex', 'Pilot'))) as document:
            self.assertNotIn('Signature Hash (SHA-256)', '\n'.join(page.extract_text() or '' for page in document.pages))

    def test_legacy_stored_signature_has_the_same_hash_footer(self):
        import hashlib
        from io import BytesIO
        from PIL import Image
        import pdfplumber
        image = BytesIO()
        Image.new('RGB', (10, 10), color='white').save(image, format='PNG')
        data = image.getvalue()
        with patch('pdf_output.pdf_generate_task._derive_storage_key_from_signature', return_value='test-signature.png'),              patch('pdf_output.pdf_generate_task.default_storage.open', side_effect=lambda *args, **kwargs: BytesIO(data)):
            result = render_sample('Alex', 'Pilot', signature='test-signature.png')
        with pdfplumber.open(BytesIO(result)) as document:
            text = '\n'.join(page.extract_text() or '' for page in document.pages)
        self.assertIn(hashlib.sha256(data).hexdigest(), text)
