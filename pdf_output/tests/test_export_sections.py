from datetime import date
from io import BytesIO
from unittest.mock import patch
import uuid

import pdfplumber
from celery.exceptions import Retry
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse
from flights.models import Flight
from flights.tests.factories import with_part_91_default
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from pdf_output.forms import PDFExportForm
from pdf_output.models import PDFRequest
from pdf_output.pdf_generate_task import _build_pdf, pdf_generate


class PDFSectionFormTests(SimpleTestCase):
    def test_flights_are_always_included_and_only_additional_sections_are_choices(self):
        self.assertNotIn('flights',dict(PDFExportForm().fields['sections'].choices))
        for sections in ([], ['flights'], ['lessons'], ['remarks'], ['cover','remarks'], ['ground'], ['endorsements']):
            form=PDFExportForm({'sections':sections})
            self.assertTrue(form.is_valid(),form.errors)
            self.assertIn('flights',form.cleaned_data['sections'])
            self.assertEqual(form.cleaned_data['sections'].count('flights'),1)
        self.assertFalse(PDFExportForm({'sections':['unknown']}).is_valid())
        self.assertTrue(PDFExportForm({}).is_valid())


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PDFSectionRequestTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('pdf_sections', email='test@example.invalid')
        self.client.force_login(self.user)
        self.url=reverse('pdf',args=[self.user.pk])

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_invalid_choices_never_create_or_enqueue_job(self, queue):
        for sections in (['unknown'], ['flights','unknown']):
            response=self.client.post(self.url,{'sections_present':'1','sections':sections})
            self.assertEqual(response.status_code,400,response.content)
            self.assertFalse(PDFRequest.objects.exists())
        queue.assert_not_called()

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_selected_sections_are_persisted_and_pending_request_cannot_change_them(self, queue):
        first=self.client.post(self.url,{'sections_present':'1','sections':['ground','endorsements']})
        self.assertEqual(first.status_code,202)
        job=PDFRequest.objects.get()
        self.assertEqual(job.sections,['flights','ground','endorsements'])
        second=self.client.post(self.url,{'sections_present':'1','sections':['flights']})
        self.assertEqual(second.status_code,202)
        job.refresh_from_db()
        self.assertEqual(job.sections,['flights','ground','endorsements'])
        queue.assert_called_once()

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_no_optional_sections_queues_flight_logbook_only(self, queue):
        response=self.client.post(self.url,{'sections_present':'1','layout':'standard'})
        self.assertEqual(response.status_code,202)
        self.assertEqual(PDFRequest.objects.get().sections,['flights'])
        queue.assert_called_once()

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_old_clients_without_selection_keep_legacy_export(self, queue):
        self.assertEqual(self.client.post(self.url).status_code,202)
        self.assertIsNone(PDFRequest.objects.get().sections)

    @patch('pdf_output.pdf_generate_task._build_pdf', side_effect=[TimeoutError('temporary'),b'%PDF-test'])
    @patch.object(pdf_generate,'retry',side_effect=Retry())
    def test_retry_keeps_selected_sections_and_only_sends_once(self, retry, render):
        job=PDFRequest.objects.create(user=self.user,task_id=str(uuid.uuid4()),sections=['ground'])
        for attempt in (0,1,1):
            pdf_generate.push_request(id=job.task_id,retries=attempt)
            try:
                if attempt==0:
                    with self.assertLogs('pdf_output.pdf_generate_task',level='WARNING'):
                        with self.assertRaises(Retry):
                            pdf_generate.run(self.user.pk,request_id=str(job.pk))
                else:
                    pdf_generate.run(self.user.pk,request_id=str(job.pk))
            finally:
                pdf_generate.pop_request()
        self.assertEqual(render.call_count,2)
        for call in render.call_args_list:
            self.assertEqual(call.kwargs,{'sections':['ground']})
        self.assertEqual(len(mail.outbox),1)


@override_settings(SECURE_SSL_REDIRECT=False)
class PDFSectionRenderingTests(TestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('pdf_section_render'))
        self.user.profile.free_access=True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft,self.tail=seed_records(self.user)
        self.flight=Flight.objects.create(user=self.user,date=date(2026,11,30),duration='1.5',
            aircraft_type=self.aircraft,registration=self.tail,route='IAH-MCO',pilot_in_command=True)
        self.sim=Flight.objects.create(user=self.user,date=date(2026,11,30),duration='0.5',
            aircraft_type=self.aircraft,simulator=True,device_type='FFS',device_id='TEST-SIM',
            simulated_instrument='0.2',dual=True,route='')

    def text(self, sections):
        data=_build_pdf(self.user,sections=sections)
        with pdfplumber.open(BytesIO(data)) as pdf:
            return '\n'.join(page.extract_text() or '' for page in pdf.pages),len(pdf.pages)

    def test_cover_and_totals_can_be_exported_independently(self):
        cover,cover_pages=self.text(['cover'])
        totals,totals_pages=self.text(['totals'])
        self.assertNotIn('Category and Class Summary',cover)
        self.assertIn('Category and Class Summary',totals)
        self.assertNotIn('IAH-MCO',cover)
        self.assertNotIn('IAH-MCO',totals)
        self.assertEqual(cover_pages,1)
        self.assertEqual(totals_pages,1)

    def test_flight_only_omits_cover_summary_and_simulators(self):
        text,pages=self.text(['flights'])
        self.assertIn('IAH-MCO',text)
        self.assertNotIn('TEST-SIM',text)
        self.assertNotIn('Category and Class Summary',text)
        self.assertNotIn('Simulator Sessions - Addendum',text)
        self.assertEqual(pages,1)

    def test_simulator_only_contains_no_flight_rows_or_empty_cover_page(self):
        text,pages=self.text(['simulators'])
        self.assertIn('Simulator Sessions - Addendum',text)
        self.assertIn('TEST-SIM',text)
        self.assertNotIn('IAH-MCO',text)
        self.assertNotIn('Category and Class Summary',text)
        self.assertEqual(pages,1)

    def test_empty_selected_portion_does_not_fall_back_to_full_logbook(self):
        text,pages=self.text(['endorsements'])
        self.assertIn('No Records for the Selected Portions',text)
        self.assertNotIn('IAH-MCO',text)
        self.assertNotIn('TEST-SIM',text)
        self.assertEqual(pages,1)

    def test_logbook_links_and_simulator_list_are_owner_scoped(self):
        other=with_part_91_default(get_user_model().objects.create_user('other_pdf_sim'))
        other_aircraft,_=seed_records(other)
        Flight.objects.create(user=other,date=date(2026,11,30),duration='1',aircraft_type=other_aircraft,
                              simulator=True,device_type='FFS',device_id='OTHER',dual=True)
        self.client.force_login(self.user)
        response=self.client.get(reverse('flight_list'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'pdf-export-modal')
        self.assertNotContains(response,'value="flights"')
        self.assertContains(response,'Optional Sections')
        self.assertNotContains(response,reverse('training')+'?tab=ground')
        self.assertNotContains(response,reverse('training')+'?tab=lessons')
        simulator=self.client.get(reverse('training'),{'tab':'simulators'})
        self.assertEqual(simulator.context['active_training_tab'],'simulators')
        self.assertContains(simulator,'id="training-simulators-tab"')
        self.assertEqual([row['session'] for row in simulator.context['simulator_rows']],[self.sim])

    def test_remarks_are_optional_for_both_flights_and_simulator_sessions(self):
        Flight.objects.filter(pk=self.flight.pk).update(remarks='FLIGHTNOTE')
        Flight.objects.filter(pk=self.sim.pk).update(remarks='SIMNOTE')
        for sections, marker in [(['flights'], 'FLIGHTNOTE'), (['simulators'], 'SIMNOTE')]:
            omitted, _ = self.text(sections)
            included, _ = self.text(sections + ['remarks'])
            self.assertNotIn(marker, omitted)
            self.assertIn(marker, included)
