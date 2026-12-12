from flights.tests.factories import with_part_91_default
from datetime import date, timedelta
from io import BytesIO
import uuid
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from flights.models import Aircraft, Flight, TailNumber
from profile.models import Reminder
from endorsement.models import Endorsement, EndorsementDelivery
from endorsement.forms import EndorsementForm
from endorsement.documents import endorsement_text
from endorsement.signing_service import sign_endorsement
from endorsement.endorsement_pdf import endorsement_pdf
from endorsement.tasks import deliver_endorsement
from endorsement.encryption import SignatureDecryptionError


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class EndorsementTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('pilot-endorsement', email='pilot@example.test'))
        self.other = with_part_91_default(get_user_model().objects.create_user('other-endorsement'))
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N12345', is_91=True)
        self.day = timezone.localdate() - timedelta(days=1)
        self.flight = Flight.objects.bulk_create([Flight(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=self.day, route='IAH-IAH', duration='1.5')])[0]
        from .test_delivery_support import InvitationEmailClient, InvitationEmailAPIClient
        self.client = InvitationEmailClient()
        self.api = InvitationEmailAPIClient()
        self.api.force_authenticate(self.user)
        self.queue = patch('endorsement.tasks.queue_endorsement_delivery').start()
        self.addCleanup(patch.stopall)

    def payload(self, kind='BFR'):
        data = dict(submission_id=str(uuid.uuid4()), kind=kind, pilot_name='Pat Pilot', pilot_grade='Private Pilot',
            pilot_certificate='1234567', pilot_email='pilot@example.test', aircraft_model='C172',
            instructor_name='Indy Instructor', instructor_certificate='7654321CFI', instructor_email='instructor@example.test',
            instructor_date_type='RE', instructor_end_date=(self.day+timedelta(days=400)).isoformat(),
            strokes=[[[.1,.2],[.3,.4],[.7,.2]]], stroke_aspect_ratio=3, consent=True, signed_at=timezone.now().isoformat())
        document = {**data, 'completed_date': self.day.isoformat(), 'platform': self.flight.device_type if self.flight.simulator else 'aircraft'}
        data['expected_body'] = endorsement_text(document)
        return data

    def sign(self, kind='BFR'):
        data = self.payload(kind)
        form = EndorsementForm(data, flight=self.flight)
        self.assertTrue(form.is_valid(), form.errors)
        item, data = self.sign_form(form, data)
        return item, data

    def sign_form(self, form, data):
        from .test_signing_security import prepare_signing
        form, invitation, data = prepare_signing(self.user, form, data)
        with self.captureOnCommitCallbacks(execute=True):
            item = sign_endorsement(self.user, form.flight, form, invitation=invitation)
        return item, data

    def test_sign_encrypts_snapshot_hashes_it_and_links_reference_outside_text(self):
        item, data = self.sign()
        self.assertNotIn('Pat Pilot', item.encrypted_data)
        self.assertNotIn('strokes', item.encrypted_data)
        self.assertEqual(len(item.fingerprint), 64)
        self.assertEqual(item.signed_data['body'], data['expected_body'])
        self.assertEqual(item.flight_index, self.flight.pk)
        self.assertNotIn('reference', item.signed_data['body'])
        self.assertEqual(item.deliveries.count(), 2)
        self.queue.assert_called_once_with(item.pk)
        reminder = Reminder.objects.get(user=self.user, kind='flight_review')
        self.assertEqual(reminder.last_qualifying_date, self.day)
        self.assertEqual(reminder.completion_type, 'flight_review')
        with self.assertRaises(ValidationError):
            item.save()
        from django.db import DatabaseError
        with self.assertRaises(DatabaseError), transaction.atomic():
            Endorsement.objects.filter(pk=item.pk).update(fingerprint='0'*64)
        item.fingerprint = '0'*64
        with self.assertRaises(SignatureDecryptionError):
            _ = item.signed_data

    def test_ipc_updates_matching_category_and_never_moves_newer_completion_backwards(self):
        later = self.day + timedelta(days=1)
        reminder = Reminder.objects.create(user=self.user, title='IPC', kind='ipc', ipc_category='A', ipc_completed_date=later)
        self.sign('IPC')
        reminder.refresh_from_db()
        self.assertEqual(reminder.ipc_completed_date, later)
        reminder.ipc_completed_date = self.day-timedelta(days=20)
        reminder.save()
        self.sign('IPC')
        reminder.refresh_from_db()
        self.assertEqual(reminder.ipc_completed_date, self.day)

    def test_retry_after_lost_response_and_changed_flight_is_idempotent(self):
        data = self.payload('IPC')
        url = f'/api/mobile/flights/{self.flight.pk}/endorsements/'
        item, data = self.sign_form(EndorsementForm(data, flight=self.flight), data)
        first = self.api.post(url, data, format='json')
        self.assertEqual(first.status_code, 200, first.data)
        Flight.objects.filter(pk=self.flight.pk).update(date=self.day-timedelta(days=5))
        retry = self.api.post(url, data, format='json')
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(retry.data, first.data)
        self.assertEqual(Endorsement.objects.count(), 1)
        data['instructor_name'] = 'Someone Else'
        self.assertEqual(self.api.post(url, data, format='json').status_code, 409)

    def test_authorization_and_exact_text_signature_and_consent_are_required(self):
        url = f'/api/mobile/flights/{self.flight.pk}/endorsements/'
        for changes in [dict(consent=False), dict(strokes=[]), dict(expected_body='Altered text'), dict(instructor_email='not an email')]:
            data = {**self.payload(), **changes}
            self.assertEqual(self.api.post(url, data, format='json').status_code, 400)
        self.assertFalse(Endorsement.objects.exists())
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(url, self.payload(), format='json').status_code, 404)
        self.assertEqual(self.api.get(url).status_code, 404)

    def test_pdf_delivery_separates_recipients_and_retries_without_resending_accepted_mail(self):
        item, data = self.sign('IPC')
        deliver_endorsement(item.pk)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ['pilot@example.test'])
        self.assertEqual(mail.outbox[1].to, ['instructor@example.test'])
        self.assertEqual(mail.outbox[0].attachments[0][2], 'application/pdf')
        self.assertEqual(mail.outbox[0].subject, mail.outbox[0].attachments[0][0][:-4])
        deliver_endorsement(item.pk)
        self.assertEqual(len(mail.outbox), 2)
        pdf = endorsement_pdf(item)
        self.assertTrue(pdf.startswith(b'%PDF'))
        text = pdf.decode('latin1')
        self.assertIn('Pat Pilot', text)
        self.assertIn('Indy Instructor', text)
        self.assertIn(item.fingerprint[:16], text)
        self.assertIn('correlation only', text)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/').status_code, 404)

    def test_flight_deletion_preserves_signed_snapshot_and_reference(self):
        item, data = self.sign()
        Flight.objects.filter(pk=self.flight.pk).delete()
        item.refresh_from_db()
        self.assertIsNone(item.flight_id)
        self.assertEqual(item.signed_data['body'], data['expected_body'])
        self.assertEqual(item.signed_data['flight_index'], item.flight_index)

    def test_web_entry_and_card_actions_and_readonly_record(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        detail = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(detail, 'Add Lesson Details')
        response = self.client.get(reverse('endorsement_create', args=[self.flight.pk]))
        self.assertContains(response, 'Email Instructor to Sign')
        self.assertContains(response, 'site-page-card')
        data = self.payload()
        data.update(completed_date=self.day.isoformat(),platform='aircraft')
        import json
        data['strokes'] = json.dumps(data['strokes'])
        saved = self.client.post(reverse('endorsement_new'), data)
        self.assertEqual(saved.status_code, 302)
        self.assertFalse(Endorsement.objects.exists())
        item, _ = self.sign()
        self.assertContains(self.client.get(reverse('endorsement_detail', args=[item.pk])), 'Download / Print PDF')
        response = self.client.get(reverse('endorsement_pdf', args=[item.pk]))
        self.assertEqual(response.status_code, 200)
        from endorsement.endorsement_pdf import endorsement_pdf_filename
        from django.utils.http import content_disposition_header
        self.assertEqual(response['Content-Disposition'], content_disposition_header(True, endorsement_pdf_filename(item)))

    def test_endorsement_list_shows_separate_records_and_training_breadcrumb(self):
        bfr,_=self.sign('BFR')
        ipc,_=self.sign('IPC')
        self.user.profile.free_access=True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        response=self.client.get(reverse('endorsement_list'))
        self.assertEqual(len(response.context['endorsements']),2)
        self.assertEqual({row['endorsement'].kind for row in response.context['endorsements']},{'BFR','IPC'})
        self.assertContains(response,reverse('flight_detail',args=[self.flight.pk]))
        self.assertContains(response,reverse('endorsement_detail',args=[ipc.pk]))
        self.assertEqual(response.context['parent_link'],reverse('training'))
        self.assertEqual(response.context['parent_name'],'Training')
        self.assertEqual(response.context['home_link'],reverse('home'))
        logbook=self.client.get(reverse('flight_list'))
        self.assertContains(logbook,f'<a href="{reverse("remarks")}">All Remarks</a>',html=True)
        self.assertNotContains(logbook,f'<a href="{reverse("endorsement_list")}">Endorsements</a>',html=True)
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse('endorsement_list')),'No endorsements found.')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('endorsement_list')).status_code,302)

    def test_endorsement_list_keeps_access_to_signed_copy_after_flight_removal(self):
        item,_=self.sign()
        self.flight.delete()
        self.client.force_login(self.user)
        response=self.client.get(reverse('endorsement_list'))
        self.assertContains(response,'entry removed')
        self.assertContains(response,reverse('endorsement_detail',args=[item.pk]))

    def test_web_ipc_signs_prints_delivers_and_updates_only_the_matching_reminder(self):
        self.client.force_login(self.user)
        url=reverse('endorsement_new')+'?kind=IPC'
        response=self.client.get(url)
        self.assertEqual(response.context['form']['kind'].value(),'IPC')
        self.assertFalse(response.context['form']['category'].value())
        self.assertContains(response,'Completion of an Instrument Proficiency Check (IPC)')
        data=self.payload('IPC')
        data.update(completed_date=self.day.isoformat(),platform='aircraft',category='A')
        import json
        data['strokes']=json.dumps(data['strokes'])
        response=self.client.post(url,data)
        self.assertEqual(response.status_code,302)
        self.assertFalse(Endorsement.objects.exists())
        item,_=self.sign('IPC')
        mail.outbox.clear()
        self.assertEqual(item.kind,'IPC')
        self.assertIn('61.57(d)',item.signed_data['body'])
        self.assertIn('C172 aircraft',item.signed_data['body'])
        self.assertNotIn('flight review',item.signed_data['body'])
        reminder=Reminder.objects.get(user=self.user,kind='ipc')
        self.assertEqual((reminder.ipc_category,reminder.ipc_completed_date),('A',self.day))
        self.assertFalse(Reminder.objects.filter(user=self.user,kind='flight_review').exists())
        from home.currency import instrument_recency
        currency=instrument_recency(self.user,category='A')
        self.assertEqual(currency['instrument_currency_source'],'ipc')
        self.assertTrue(currency['ifr_current'])
        self.assertEqual(currency['ifr_current_until'],reminder.due_date)
        self.assertEqual(self.client.get(reverse('endorsement_pdf',args=[item.pk])).status_code,200)
        deliver_endorsement(item.pk)
        self.assertEqual(len(mail.outbox),2)
        for message in mail.outbox:
            self.assertIn('IPC',message.subject)
            self.assertIn(b'Completion of an Instrument Proficiency Check',message.attachments[0][1])

    def test_ipc_device_platform_and_helicopter_category_are_preserved(self):
        airplane=Reminder.objects.create(user=self.user,kind='ipc',title='IPC',ipc_category='A',ipc_completed_date=self.day-timedelta(days=30))
        self.aircraft.aircraft_category='R'
        self.aircraft.aircraft_class='HELO'
        self.aircraft.save()
        for device,label in [('FFS','full flight simulator'),('FTD','flight training device')]:
            self.flight.simulator=True
            self.flight.device_type=device
            self.flight.device_id='IPC-SIM'
            self.flight.registration=None
            self.flight.save()
            item,_=self.sign('IPC')
            self.assertIn('C172 '+label,item.signed_data['body'])
            self.assertEqual(item.signed_data['document']['category'],'R')
        helicopter=Reminder.objects.get(user=self.user,kind='ipc',ipc_category='R')
        self.assertEqual(helicopter.ipc_completed_date,self.day)
        airplane.refresh_from_db()
        self.assertEqual(airplane.ipc_completed_date,self.day-timedelta(days=30))

    def test_ipc_does_not_misclassify_gyroplanes_and_rejects_atd(self):
        self.aircraft.aircraft_category='R'
        self.aircraft.aircraft_class='GYRO'
        self.aircraft.save()
        form=EndorsementForm(self.payload('IPC'),flight=self.flight)
        self.assertFalse(form.is_valid())
        self.assertIn('kind',form.errors)
        self.aircraft.aircraft_category='A'
        self.aircraft.aircraft_class='SEL'
        self.aircraft.save()
        self.flight.simulator=True
        self.flight.device_type='ATD'
        # Build a submitted body without attempting to render an unsupported platform.
        data=self.payload('BFR');data['kind']='IPC'
        form=EndorsementForm(data,flight=self.flight)
        self.assertFalse(form.is_valid())
        self.assertIn('approved FFS or FTD',str(form.errors))
        self.assertFalse(Endorsement.objects.exists())
