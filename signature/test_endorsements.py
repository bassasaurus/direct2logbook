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
from signature.models import Endorsement, EndorsementDelivery
from signature.endorsements import EndorsementForm, endorsement_text, sign_endorsement
from signature.endorsement_pdf import endorsement_pdf
from signature.tasks import deliver_endorsement
from signature.encryption import SignatureDecryptionError


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class EndorsementTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('pilot-endorsement', email='pilot@example.test')
        self.other = get_user_model().objects.create_user('other-endorsement')
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N12345', is_91=True)
        self.day = timezone.localdate() - timedelta(days=1)
        self.flight = Flight.objects.bulk_create([Flight(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=self.day, route='IAH-IAH', duration='1.5')])[0]
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.queue = patch('signature.tasks.queue_endorsement_delivery').start()
        self.addCleanup(patch.stopall)

    def payload(self, kind='BFR'):
        data = dict(submission_id=str(uuid.uuid4()), kind=kind, pilot_name='Pat Pilot', pilot_grade='Private Pilot',
            pilot_certificate='1234567', pilot_email='pilot@example.test', aircraft_model='C172',
            instructor_name='Indy Instructor', instructor_certificate='7654321CFI', instructor_email='instructor@example.test',
            instructor_date_type='RE', instructor_end_date=(self.day+timedelta(days=400)).isoformat(),
            strokes=[[[.1,.2],[.3,.4],[.7,.2]]], stroke_aspect_ratio=3, consent=True, signed_at=timezone.now().isoformat())
        document = {**data, 'completed_date': self.day.isoformat(), 'platform': 'aircraft'}
        data['expected_body'] = endorsement_text(document)
        return data

    def sign(self, kind='BFR'):
        data = self.payload(kind)
        form = EndorsementForm(data, flight=self.flight)
        self.assertTrue(form.is_valid(), form.errors)
        with self.captureOnCommitCallbacks(execute=True):
            item = sign_endorsement(self.user, self.flight, form)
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
        Endorsement.objects.filter(pk=item.pk).update(fingerprint='0'*64)
        item.refresh_from_db()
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
        self.assertContains(detail, 'Add Endorsement')
        response = self.client.get(reverse('endorsement_create', args=[self.flight.pk]))
        self.assertContains(response, 'Instructor Signature')
        self.assertContains(response, 'site-page-card')
        data = self.payload()
        import json
        data['strokes'] = json.dumps(data['strokes'])
        saved = self.client.post(reverse('endorsement_create', args=[self.flight.pk]), data)
        self.assertEqual(saved.status_code, 302)
        item = Endorsement.objects.get()
        self.assertContains(self.client.get(saved.url), 'Download / Print PDF')
        self.assertEqual(self.client.get(reverse('endorsement_pdf', args=[item.pk])).status_code, 200)
