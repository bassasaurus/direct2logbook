"""The export retains recorded evidence without altering signed payloads."""
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase
from endorsement.test_async_custody import SigningFixtures
from endorsement import test_lesson_custody
from endorsement.training_snapshot import signed_flight_details
from pdf_output.training_rows import flight_record_details, flight_route_cell, signed_record_content
from pdf_output.pdf_generate_task import _build_pdf


class TrainingDetailPresentationTests(SimpleTestCase):
    def test_remarks_full_stops_and_tracking_remain_visible_and_escaped(self):
        from reportlab.lib.styles import ParagraphStyle
        flight=SimpleNamespace(route='IAH-MEM',remarks='Safety Pilot: Pat <Test>\nILS at MEM',
            night_full_stop_count=3,intercepting_tracking=True,
            approach_set=SimpleNamespace(all=lambda:[object()]))
        cell=flight_route_cell(flight,ParagraphStyle('Test'))
        self.assertIn('Safety Pilot: Pat &lt;Test&gt;',cell.text)
        self.assertIn('ILS at MEM',cell.getPlainText())
        self.assertIn('Night Full Stops: 3',cell.getPlainText())
        self.assertIn('Intercepting / Tracking: Yes',cell.getPlainText())
        self.assertIn('Not Recorded Separately',cell.getPlainText())

    def test_omitting_remarks_preserves_other_flight_details(self):
        from reportlab.lib.styles import ParagraphStyle
        flight=SimpleNamespace(route='IAH-MEM',remarks='PRIVATE REMARK', night_full_stop_count=2,
            intercepting_tracking=True, approach_set=SimpleNamespace(all=lambda:[object()]))
        cell=flight_route_cell(flight,ParagraphStyle('Test'),include_remarks=False)
        self.assertNotIn('PRIVATE REMARK',cell.getPlainText())
        self.assertNotIn('See Remarks',cell.getPlainText())
        self.assertIn('Night Full Stops: 2',cell.getPlainText())
        self.assertIn('Intercepting / Tracking: Yes',cell.getPlainText())

    def test_historical_signed_context_is_never_invented_from_live_flight(self):
        payload={'document':{'kind':'LES'}}
        self.assertEqual(signed_flight_details(payload),
            ['Linked Flight Details: Not Preserved in This Historical Signature.'])
        self.assertEqual(payload,{'document':{'kind':'LES'}})

    def test_detached_copy_uses_only_context_inside_the_signed_snapshot(self):
        payload={'document':{'kind':'LES'},'signing_audit':{'training_record':{
            'duration':'1.5','aircraft':'C172','registration':'N123', 'route':'IAH-MEM',
            'remarks':'Safety Pilot: Sample Instructor'}}}
        result=signed_flight_details(payload)
        self.assertIn('1.5 hr · C172 · N123 · IAH-MEM',result[0])
        self.assertEqual(result[1],'Remarks at Signing: Safety Pilot: Sample Instructor')


class SimulatorSignedPDFTests(SigningFixtures):
    lesson = test_lesson_custody.LessonCustodyTests.lesson

    def test_signing_review_uses_the_public_flight_sequence(self):
        from django.test import Client
        _, path, _ = self.invite(kind='LES', detail_1='Sample instrument training', issuer_role='flight_instructor')
        page=Client().get(path)
        self.assertContains(page,f'Flight {self.flight.logbook_number} ·')
        if self.flight.pk != self.flight.logbook_number:
            self.assertNotContains(page,f'Flight {self.flight.pk} ·')

    def test_real_simulator_signoff_survives_the_logbook_addendum_and_detached_copy(self):
        self.flight.simulator=True
        self.flight.registration=None
        self.flight.route=''
        self.flight.device_type='FFS'
        self.flight.device_id='TEST-FFS-42'
        self.flight.operating_rule=''
        self.flight.night=0;self.flight.instrument=0
        self.flight.landings_day=0;self.flight.landings_night=0
        self.flight.night_full_stop_count=None
        self.flight.remarks='Training Location: TEST ONLY KEFD lab'
        self.flight.save()
        item=self.lesson()
        original=(item.encrypted_data,item.fingerprint)
        with patch('pdf_output.training_rows.signed_record_content',wraps=signed_record_content) as signed:
            result=_build_pdf(self.user,sample=True,include_training=True)
        self.assertTrue(result.startswith(b'%PDF-'))
        self.assertIn(item.pk,[call.args[0].pk for call in signed.call_args_list])
        from endorsement.endorsement_pdf import endorsement_pdf
        from reportlab.platypus import Paragraph
        with patch('endorsement.endorsement_pdf.Paragraph',wraps=Paragraph) as parts:
            result=endorsement_pdf(item)
        text=' '.join(call.args[0] for call in parts.call_args_list)
        self.assertIn('TEST-FFS-42',text)
        self.assertIn('1.5 hr',text)
        self.assertIn('Training Location: TEST ONLY KEFD lab',text)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data,item.fingerprint),original)

    def test_selected_sections_include_or_omit_signed_lesson_without_changing_it(self):
        from io import BytesIO
        import pdfplumber
        record=self.lesson()
        original=(record.encrypted_data,record.fingerprint)
        def text(sections):
            with pdfplumber.open(BytesIO(_build_pdf(self.user,sections=sections))) as document:
                return '\n'.join(page.extract_text() or '' for page in document.pages)
        included=text(['flights','lessons'])
        omitted=text(['flights'])
        self.assertNotIn(f'Training Record — Flight {self.flight.logbook_number}',included)
        self.assertIn(record.signed_data['document']['details']['detail_1'],included)
        self.assertIn(record.fingerprint,included)
        self.assertNotIn(record.fingerprint,omitted)
        self.assertNotIn('Training Record — Flight',omitted)
        record.refresh_from_db()
        self.assertEqual((record.encrypted_data,record.fingerprint),original)
