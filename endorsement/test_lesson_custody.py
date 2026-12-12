from datetime import timedelta
from unittest.mock import patch
import json

from django.core import mail
from django.db import transaction, IntegrityError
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
        # Lesson entry may select Dual on the persisted flight before signing.
        self.flight.refresh_from_db()
        return Endorsement.objects.latest('pk')

    def test_pending_expired_lesson_can_be_found_and_resent_from_lessons(self):
        invitation, _, _ = self.invite(kind='LES', detail_1='Test lesson', issuer_role='flight_instructor')
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(
            expires_at=timezone.now()-timedelta(hours=1), last_sent_at=timezone.now()-timedelta(minutes=2))
        self.client.force_login(self.user)
        response = self.client.get(reverse('training')+'?tab=lessons')
        self.assertEqual([item.pk for item in response.context['lesson_pending']], [invitation.pk])
        self.assertContains(response, reverse('endorsement_invitation_resend', args=[invitation.pk]))
        response = self.client.post(reverse('endorsement_invitation_resend', args=[invitation.pk]), HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 200)
        invitation.refresh_from_db()
        self.assertGreater(invitation.expires_at, timezone.now())
        self.assertEqual(len(mail.outbox), 2)

    def test_signed_lesson_is_listed_in_lessons_without_email_copies(self):
        item = self.lesson()
        self.client.force_login(self.user)
        page = self.client.get(reverse('training')+'?tab=lessons')
        self.assertEqual([row['endorsement'].pk for row in page.context['lessons']], [item.pk])
        self.assertFalse(item.deliveries.exists())
        self.assertEqual(len(mail.outbox), 1)  # Signing invitation only.

    def test_flight_detail_polls_the_flight_lesson_section(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        self.invite(kind='LES', detail_1='Live lesson test', issuer_role='flight_instructor')
        page = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(page, 'data-signoff-records-target="#flight-lesson-records"')
        self.assertContains(page, 'id="flight-lesson-records"')
        self.assertContains(page, 'js/signoff_updates.js')
        self.assertContains(page, 'Awaiting Instructor Signature">Pending</span>')
        self.assertNotContains(page, 'href="'+reverse('flight_update', args=[self.flight.pk])+'"')

    def test_expired_invitation_restores_update_instead_of_pending(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        invitation, _, _ = self.invite(kind='LES', detail_1='Expired lesson request', issuer_role='flight_instructor')
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        page = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(page, 'href="'+reverse('flight_update', args=[self.flight.pk])+'"')
        self.assertNotContains(page, 'Awaiting Instructor Signature">Pending</span>')

    def test_current_lesson_has_one_link_and_prior_versions_live_in_collapsed_history(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        first = self.lesson()
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, first, 'Correct test lesson')
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        current = self.lesson()
        page = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertEqual([item.pk for item in page.context['lesson_history']], [first.pk])
        self.assertContains(page, 'View Lesson Details', count=1)
        self.assertContains(page, 'href="'+reverse('endorsement_detail', args=[current.pk])+'"', count=1)
        self.assertContains(page, '<details class="card lesson-history mt-3">')
        self.assertContains(page, 'Lesson History')
        self.assertNotContains(page, 'data-flight-lesson-lock-note')

    def test_lessons_have_independent_stable_numbers(self):
        first = self.lesson()
        self.assertEqual(first.lesson_number, 1)
        self.assertEqual(first.flight_number, self.flight.logbook_number)
        self.assertEqual(first.signed_data['flight_reference'], str(self.flight.logbook_number))
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, first, 'Correct lesson')
        EndorsementInvitation.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        second = self.lesson()
        self.assertEqual(second.lesson_number, 2)
        self.assertEqual(first.lesson_number, 1)

    def test_changed_flight_is_blocked_and_signed_snapshot_is_preserved(self):
        item = self.lesson()
        original = item.encrypted_data, item.fingerprint, item.signed_data
        with self.assertRaises(IntegrityError), transaction.atomic():
            Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data, item.fingerprint, item.signed_data), original)
        self.flight.refresh_from_db()
        self.assertEqual(str(self.flight.duration), '1.5')

    def test_noop_cache_and_empty_holding_do_not_invalidate(self):
        self.lesson()
        Flight.objects.filter(pk=self.flight.pk).update(duration='1.5', map_error=False)
        Holding.objects.create(flight_object=self.flight, hold=False)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_explicit_invalidation_unlocks_without_changing_signed_snapshot(self):
        item = self.lesson()
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, item, 'Correct lesson record')
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.flight.refresh_from_db()
        self.assertEqual(str(self.flight.duration), '2.0')

    def test_independent_formal_endorsement_is_not_invalidated(self):
        self.sign('BFR')
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_approach_and_holding_changes_are_blocked(self):
        approach = Approach.objects.create(flight_object=self.flight, approach_type='ILS', number=1)
        self.lesson()
        for change in (
            lambda: Approach.objects.create(flight_object=self.flight, approach_type='RNAV', number=1),
            lambda: Approach.objects.filter(pk=approach.pk).update(number=2),
            lambda: approach.delete(),
            lambda: Holding.objects.create(flight_object=self.flight, hold=True),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                change()
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_mobile_sync_edit_is_rejected_without_invalidating(self):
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
        self.assertIn(response.status_code, (200, 400, 409), response.data)
        self.flight.refresh_from_db()
        self.assertEqual(str(self.flight.duration), '1.5')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertIn('signed lesson', str(response.data).lower())

    def test_web_update_is_hidden_and_direct_edit_is_blocked_but_delete_remains(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        self.lesson()
        detail = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertNotContains(detail, 'href="'+reverse('flight_update', args=[self.flight.pk])+'"')
        self.assertContains(detail, 'href="'+reverse('flight_delete', args=[self.flight.pk])+'"')
        self.assertContains(detail, 'View Lesson Details')
        self.assertNotContains(detail, 'Add Lesson Details')
        self.assertEqual(self.client.post(reverse('flight_update', args=[self.flight.pk]), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse('flight_update', args=[self.flight.pk])).status_code, 302)

    def test_deletion_preserves_lesson_and_public_flight_reference(self):
        Approach.objects.create(flight_object=self.flight, approach_type='ILS', number=1)
        item = self.lesson()
        number = self.flight.logbook_number
        self.flight.delete()
        item.refresh_from_db()
        self.assertIsNone(item.flight_id)
        self.assertEqual(item.flight_number, number)
        self.assertTrue(EndorsementInvalidation.objects.filter(endorsement=item).exists())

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
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, item, 'Correct signed lesson')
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
        self.assertEqual(response.status_code, 302)

    def test_lock_icon_only_marks_a_valid_signed_lesson(self):
        self.user.profile.active = True
        self.user.profile.expired = False
        self.user.profile.save()
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('flight_list')), 'site-lock-icon')
        self.lesson()
        self.assertContains(self.client.get(reverse('flight_list')), 'site-lock-icon')
        detail = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(detail, 'site-lock-icon')
        self.assertNotContains(detail, 'This flight is locked. Delete remains available.')
        from .custody import invalidate_signed_record
        invalidate_signed_record(self.user, self.flight.endorsements.get(), 'Correct signed lesson')
        self.assertNotContains(self.client.get(reverse('flight_list')), 'site-lock-icon')
        self.assertNotContains(self.client.get(reverse('flight_detail', args=[self.flight.pk])), 'site-lock-icon')

    def test_replace_lesson_keeps_current_signature_until_replacement_is_signed(self):
        first = self.lesson()
        original = first.encrypted_data, first.fingerprint
        self.client.force_login(self.user)
        page = self.client.get(reverse('endorsement_correct', args=[first.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'stays current until its replacement is signed')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        invitation, path, _ = self.invite(kind='LES', detail_1='Corrected lesson details',
            issuer_role='flight_instructor', supersedes=first.pk, correction_reason='')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.flight.refresh_from_db()
        self.assertTrue(self.flight.has_signed_lesson)
        response = Client().post(path, {'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3, 'signed_at':timezone.now().isoformat(), 'consent':'on'})
        self.assertEqual(response.status_code, 302)
        replacement = Endorsement.objects.latest('pk')
        self.assertEqual(replacement.supersedes_id, first.pk)
        first.refresh_from_db()
        self.assertEqual((first.encrypted_data, first.fingerprint), original)
        self.assertFalse(EndorsementInvalidationDelivery.objects.exists())
        self.assertFalse(replacement.deliveries.exists())
        from .solo_rescission import status
        self.assertEqual(status(first), 'previous')
        self.assertEqual(status(replacement), 'signed')
        detail = self.client.get(reverse('endorsement_detail', args=[first.pk]))
        self.assertContains(detail, 'Previous Version')
        self.assertNotContains(detail, 'endorsement-watermark')
        self.assertNotContains(detail, 'Invalidate Endorsement')
        from .endorsement_pdf import endorsement_pdf
        pdf = endorsement_pdf(first)
        self.assertIn(b'Previous Version', pdf)
        self.assertNotIn(b'INVALID', pdf)
        self.assertNotIn(b'Wording:', pdf)
        self.assertEqual(self.client.get(reverse('endorsement_status')+f'?id={first.pk}').json()['endorsements'][0]['state'], 'previous')

    def test_correct_flight_requires_confirmation_preserves_signature_and_opens_editor(self):
        first = self.lesson()
        original = first.encrypted_data, first.fingerprint
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        url = reverse('lesson_correct_flight', args=[first.pk])
        self.assertContains(self.client.get(url), 'Previous Version')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        response = self.client.post(url, {'reason':''})
        editor = reverse('flight_update', args=[self.flight.pk])+f'?lesson_correction={first.pk}'
        self.assertRedirects(response, editor)
        self.flight.refresh_from_db()
        self.assertFalse(self.flight.has_signed_lesson)
        first.refresh_from_db()
        self.assertEqual((first.encrypted_data, first.fingerprint), original)
        self.assertFalse(EndorsementInvalidationDelivery.objects.exists())
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        form = self.client.get(reverse('endorsement_correct', args=[first.pk])).context['form']
        self.assertEqual(form.selected_flight.pk, self.flight.pk)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_lesson_pdf_separates_version_and_lesson_text_without_changing_snapshot(self):
        from reportlab.platypus import Paragraph
        from .endorsement_pdf import endorsement_pdf
        item = self.lesson()
        original = item.encrypted_data, item.fingerprint
        with patch('endorsement.endorsement_pdf.Paragraph', wraps=Paragraph) as paragraphs:
            pdf = endorsement_pdf(item)
        parts = [call.args[0] for call in paragraphs.call_args_list]
        self.assertIn('Lesson details: Slow flight and stalls.', parts)
        self.assertTrue(any(part.startswith('On ') and part.endswith('C172.') for part in parts))
        self.assertNotIn(b'Wording:', pdf)
        instructor = next(i for i, part in enumerate(parts) if part.startswith('Instructor:'))
        self.assertLess(parts.index('Lesson details: Slow flight and stalls.'), instructor)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data, item.fingerprint), original)

    def test_lesson_invitation_and_resend_identify_public_flight_index_and_date(self):
        from logbook.date_formats import display_date
        from .test_delivery_support import resend_invitation
        invitation, _, _ = self.invite(kind='LES', detail_1='Lesson email wording', issuer_role='flight_instructor')
        expected = f'Pat Pilot has requested your signature for Training Record — Flight {self.flight.logbook_number} on {display_date(self.day)}.'
        for text in (mail.outbox[-1].body, mail.outbox[-1].alternatives[0].content):
            self.assertIn(expected, text)
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(last_sent_at=timezone.now()-timedelta(minutes=2))
        resend_invitation(self.user, invitation, lambda path:'http://testserver'+path)
        self.assertIn('Awaiting Signature (Resent)', mail.outbox[-1].subject)
        for text in (mail.outbox[-1].body, mail.outbox[-1].alternatives[0].content):
            self.assertIn(expected, text)
