from datetime import timedelta
from unittest.mock import patch
import json

from django.core import mail
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from flights.models import Flight, Approach, Holding
from .models import Endorsement, EndorsementInvalidation, EndorsementInvalidationDelivery, EndorsementInvitation
from .tasks import deliver_lesson_invalidation_warnings
from .test_async_custody import SigningFixtures


class LessonCustodyTests(SigningFixtures):
    def lesson(self):
        _, path, _ = self.invite(kind='LES', detail_1='Slow flight and stalls', issuer_role='flight_instructor')
        response = Client().post(path, {
            'strokes': json.dumps([[[.1, .2], [.7, .5]]]), 'stroke_aspect_ratio': 3,
            'signed_at': timezone.now().isoformat(), 'consent': 'on',
        })
        self.assertEqual(response.status_code, 302)
        return Endorsement.objects.latest('pk')

    def test_changed_flight_invalidates_once_and_preserves_signed_snapshot(self):
        item = self.lesson()
        original = item.encrypted_data, item.fingerprint, item.signed_data
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        event = EndorsementInvalidation.objects.get(endorsement=item)
        self.assertIn('Linked flight record changed', event.reason)
        self.assertEqual(event.source, 'flight_change')
        self.assertEqual(event.deliveries.count(), 0)
        Flight.objects.filter(pk=self.flight.pk).update(remarks='Updated lesson')
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data, item.fingerprint, item.signed_data), original)
        self.assertContains(self.client.get(reverse('endorsement_detail', args=[item.pk])), 'Invalidated')

    def test_noop_cache_and_empty_holding_do_not_invalidate(self):
        self.lesson()
        Flight.objects.filter(pk=self.flight.pk).update(duration='1.5', map_error=False)
        Holding.objects.create(flight_object=self.flight, hold=False)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_rollback_does_not_invalidate_or_queue_mail(self):
        self.lesson()
        with self.assertRaises(RuntimeError), transaction.atomic():
            Flight.objects.filter(pk=self.flight.pk).update(date=self.day - timedelta(days=1))
            raise RuntimeError('Abort edit')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertFalse(EndorsementInvalidationDelivery.objects.exists())

    def test_independent_formal_endorsement_is_not_invalidated(self):
        self.sign('BFR')
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_approach_creation_invalidates(self):
        self.lesson()
        Approach.objects.create(flight_object=self.flight, approach_type='ILS', number=1)
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)

    def test_approach_update_and_delete_invalidate_but_noop_does_not(self):
        approach = Approach.objects.create(flight_object=self.flight, approach_type='ILS', number=1)
        self.lesson()
        Approach.objects.filter(pk=approach.pk).update(number=1)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        Approach.objects.filter(pk=approach.pk).update(number=2)
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)
        EndorsementInvitation.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        replacement = self.lesson()
        approach.delete()
        self.assertTrue(EndorsementInvalidation.objects.filter(endorsement=replacement).exists())

    def test_logged_holding_invalidates(self):
        self.lesson()
        Holding.objects.create(flight_object=self.flight, hold=True)
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)

    def test_mobile_sync_edit_uses_the_same_custody_rules(self):
        self.lesson()
        import uuid
        from api.revisions import flight_revision
        self.flight.refresh_from_db()
        operation = {
            'operation_id': str(uuid.uuid4()), 'action': 'update', 'flight_id': self.flight.pk,
            'base_revision': flight_revision(self.flight),
            'data': {'date': self.day.strftime('%m/%d/%Y'), 'duration': '2.0', 'route': self.flight.route,
                     'aircraft_type': str(self.aircraft), 'registration': str(self.tail),
                     'operating_rule': '91', 'pilot_in_command': True, 'approaches': []},
        }
        response = self.api.post('/api/mobile/flight-sync/', operation, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)
        self.assertEqual(self.api.post('/api/mobile/flight-sync/', operation, format='json').data, response.data)
        self.assertEqual(EndorsementInvalidationDelivery.objects.count(), 0)

    def test_warning_delivery_retries_failed_recipient_without_resending_success(self):
        item, _ = self.sign('BFR')
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, item, 'Test formal endorsement correction')
        mail.outbox.clear()
        original_send = __import__('django.core.mail', fromlist=['EmailMessage']).EmailMessage.send
        def send(message, *args, **kwargs):
            if message.to == ['instructor@example.test']:
                raise RuntimeError('Mail unavailable')
            return original_send(message, *args, **kwargs)
        with patch('endorsement.tasks.EmailMessage.send', send):
            deliver_lesson_invalidation_warnings()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['pilot@example.test'])
        self.assertIn('Invalidated', mail.outbox[0].subject)
        failed = EndorsementInvalidationDelivery.objects.get(recipient='instructor')
        self.assertTrue(failed.failed)
        EndorsementInvalidationDelivery.objects.filter(pk=failed.pk).update(last_attempt=timezone.now() - timedelta(minutes=2))
        deliver_lesson_invalidation_warnings()
        deliver_lesson_invalidation_warnings()
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, ['instructor@example.test'])
        self.assertEqual(item.invalidation.deliveries.filter(sent_at__isnull=False).count(), 2)

    def test_lesson_signature_creates_no_email_copies_and_legacy_jobs_send_nothing(self):
        from .models import EndorsementDelivery
        from .tasks import deliver_endorsement, retry_pending_endorsements
        item = self.lesson()
        self.assertEqual(item.deliveries.count(), 0)
        self.queue.assert_not_called()
        # The instructor invitation is still required to obtain the signature.
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Awaiting Signature', mail.outbox[0].subject)
        for recipient in ('pilot','instructor'):
            EndorsementDelivery.objects.create(endorsement=item, recipient=recipient)
        mail.outbox.clear()
        deliver_endorsement(item.pk)
        retry_pending_endorsements()
        self.assertEqual(len(mail.outbox), 0)
        self.queue.assert_not_called()
        self.client.force_login(self.user)
        detail = self.client.get(reverse('endorsement_detail', args=[item.pk]))
        self.assertNotContains(detail, 'Retry Email Delivery')

    def test_lesson_invalidation_keeps_custody_without_notifications(self):
        item = self.lesson()
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertEqual(EndorsementInvalidation.objects.count(), 1)
        self.assertEqual(EndorsementInvalidationDelivery.objects.count(), 0)
        # Even jobs queued before the policy change must not send lesson notices.
        for recipient in ('pilot','instructor'):
            EndorsementInvalidationDelivery.objects.create(invalidation=item.invalidation,recipient=recipient)
        mail.outbox.clear()
        deliver_lesson_invalidation_warnings()
        self.assertEqual(len(mail.outbox), 0)

    def test_previously_issued_lesson_invitation_survives_copy_policy_change(self):
        from .invitations import invitation_form
        from .verification import details_digest
        from .encryption import decrypt_payload, encrypt_payload
        invitation, path, _ = self.invite(kind='LES',detail_1='Test lesson',issuer_role='flight_instructor')
        review = invitation_form(invitation,details_only=True)
        legacy = ('I am the person named above. I am authorized to make this certification, '
            'have reviewed all details and limitations, and intend to sign it. Send a copy to the pilot and me.')
        payload = decrypt_payload(invitation.encrypted_data,self.user.pk)
        payload['invitation']['_details_digest'] = details_digest(review,consent_text=legacy)
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(encrypted_data=encrypt_payload(
            {'invitation':payload['invitation']},self.user.pk))
        invitation.refresh_from_db()
        self.assertTrue(invitation_form(invitation,details_only=True).is_valid())
        response = Client().post(path, {'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(response.status_code,302)
        record = Endorsement.objects.latest('pk')
        self.assertEqual(record.deliveries.count(),0)
        self.assertNotIn('Send a copy',record.signed_data['signing_audit']['consent_text'])

    def test_update_form_warns_before_changing_a_signed_lesson(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.lesson()
        response = self.client.get(reverse('flight_update', args=[self.flight.pk]))
        self.assertContains(response, 'Changing this flight will invalidate its signed Lesson Details.')

    def test_lock_icon_only_marks_a_valid_signed_lesson(self):
        self.user.profile.active = True
        self.user.profile.expired = False
        self.user.profile.save()
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('flight_list')), 'ion-ios-locked-outline')
        self.lesson()
        self.assertContains(self.client.get(reverse('flight_list')), 'ion-ios-locked-outline')
        detail = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(detail, 'ion-ios-locked-outline')
        self.assertContains(detail, 'Editing this flight invalidates the signature.')
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertNotContains(self.client.get(reverse('flight_list')), 'ion-ios-locked-outline')
        self.assertNotContains(self.client.get(reverse('flight_detail', args=[self.flight.pk])), 'ion-ios-locked-outline')
